"""The agent loop — explicit, ~300 lines, no framework.

Per inbound message:
  1. trace id, load/create conversation, persist the inbound message
  2. DETERMINISTIC opt-out gate (regex first, cheap classifier as a backstop)
  3. consent/DND gate
  4. build context (facts, conflicts, summary, history, simulated time)
  5. tool-calling loop (bounded steps + wall-clock budget)
  6. guardrail verifier on the final text, one regeneration, then safe fallback
  7. persist everything; hand off to post-processing (analysis/scoring/follow-ups)

The LLM decides what to say and which tool to call. Every consequential decision
(opt-out, consent, discount, price, booking validity) is made by code.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import guardrails, memory, prompts, router, tools
from app.agent.llm import LLMClient, LLMUnavailable, ToolCallRequest
from app.agent.tool_context import ToolContext
from app.audit import write as audit
from app.channels import outbox
from app.channels.router import reply_channel
from app.db.models import Conversation, Escalation, HallucinationFlag, Lead, Message
from app.observability import log_event, new_trace_id
from app.policy_store import get_policy

log = logging.getLogger(__name__)

PostProcessor = Callable[[Session, Lead, Conversation, str], None]


@dataclass
class AgentTurn:
    reply: str
    trace_id: str
    conversation_id: int
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    guardrail: dict[str, Any] = field(default_factory=dict)
    routing: dict[str, Any] = field(default_factory=dict)
    opt_out: bool = False
    escalated: bool = False
    blocked: bool = False
    llm_steps: int = 0
    latency_ms: int = 0
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "reply": self.reply,
            "trace_id": self.trace_id,
            "conversation_id": self.conversation_id,
            "tool_calls": self.tool_calls,
            "guardrail": self.guardrail,
            "routing": self.routing,
            "opt_out": self.opt_out,
            "escalated": self.escalated,
            "blocked": self.blocked,
            "llm_steps": self.llm_steps,
            "latency_ms": self.latency_ms,
            "error": self.error,
        }


class SalesAgent:
    def __init__(self, post_process: PostProcessor | None = None) -> None:
        self.post_process = post_process

    # ------------------------------------------------------------------ #
    def handle_message(
        self,
        db: Session,
        lead: Lead,
        text: str,
        *,
        channel: str = "web_chat",
        trace_id: str | None = None,
    ) -> AgentTurn:
        started = time.perf_counter()
        trace = trace_id or new_trace_id()
        policy = get_policy(db)
        # A reply can only go out on a consented channel; never fail at the gate silently.
        channel = reply_channel(lead, channel)
        conversation = self._conversation(db, lead, channel)
        inbound = Message(
            conversation_id=conversation.id,
            lead_id=lead.id,
            channel=channel,
            direction="inbound",
            text=text,
            trace_id=trace,
        )
        db.add(inbound)
        db.commit()

        client = LLMClient(trace_id=trace, lead_id=lead.id)
        ctx = ToolContext(
            db=db, lead=lead, conversation=conversation, trace_id=trace, channel=channel
        )

        # --- 2. opt-out gate (never reaches the model) ------------------
        match = guardrails.detect_opt_out(text)
        if (
            not match.matched
            and self._ambiguous_optout(text)
            and self._classifier_says_optout(client, text)
        ):
            match = guardrails.OptOutMatch(True, "classifier", "all")
        if match.matched:
            result = tools.execute_tool(ctx, "record_opt_out", {"scope": match.scope})
            reply = self._optout_reply(match.scope)
            self._persist_outbound(
                db, lead, conversation, reply, channel, trace, transactional=True
            )
            return self._finish(
                db, lead, conversation, trace, reply, started,
                tool_calls=[{"name": "record_opt_out", "ok": result["ok"]}],
                opt_out=True,
                guardrail={"action": "opt_out", "matched": match.as_dict(), "result": result["data"]},
            )  # fmt: skip

        # --- 3. DND gate -------------------------------------------------
        if lead.do_not_contact:
            reply = ""
            log.info("inbound_from_dnd_lead_suppressed", extra={"lead_id": lead.id})
            return self._finish(
                db, lead, conversation, trace, reply, started,
                guardrail={"action": "blocked", "reason": "do_not_contact"},
                blocked=True,
            )  # fmt: skip

        # --- 4. context ---------------------------------------------------
        context = memory.build_context(db, lead, conversation)
        routing = router.decide(lead=lead, user_text=text)
        system_prompt = prompts.build_system_prompt(
            lead,
            context,
            channel=channel,
            routing_note=f"\nModel routing: {routing.reason}.\n" if routing.escalated else "",
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            *prompts.history_messages(context["history"]),
        ]

        # --- 5. tool loop --------------------------------------------------
        max_steps = int(policy["attempts"].get("max_agent_steps", 6))
        budget = float(policy["attempts"].get("turn_timeout_seconds", 45))
        # Evidence for the numeric verifier: tool results *and* facts the customer has
        # already told us. Quoting "you said ~25 km a day" is traceable, not invented.
        evidence: list[dict[str, Any]] = [
            {"source": "memory", "key": fact.key, "value": fact.value}
            for fact in memory.active_facts(db, lead.id)
        ]
        used_tools: list[dict[str, Any]] = []
        final_text = ""
        steps = 0
        reply_error: str | None = None

        for step in range(max_steps):
            steps = step + 1
            try:
                result = client.complete(
                    messages,
                    purpose="chat",
                    tools=tools.llm_tool_specs() if step < max_steps - 1 else None,
                    model_spec=routing.model_spec,
                )
            except LLMUnavailable as exc:
                reply_error = str(exc)
                final_text = guardrails.SAFE_FALLBACK
                self._record_llm_failure(db, lead, trace, str(exc), conversation)
                break

            if not result.tool_calls:
                final_text = (result.content or "").strip()
                break

            messages.append(self._assistant_tool_message(result.content, result.tool_calls))
            for call in result.tool_calls:
                envelope = tools.execute_tool(ctx, call.name, call.arguments)
                evidence.append(envelope)
                used_tools.append(
                    {
                        "name": call.name,
                        "args": call.arguments,
                        "ok": envelope["ok"],
                        "error": (envelope.get("error") or {}).get("code"),
                    }
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps(envelope, default=str)[:6000],
                    }
                )
                if call.name in {"escalate_to_human", "record_opt_out"} and envelope["ok"]:
                    self._mark_escalated(db, lead)

            if time.perf_counter() - started > budget * 0.8:
                messages.append(
                    {
                        "role": "system",
                        "content": "Time budget almost exhausted. Reply now with what you have; do not call more tools.",
                    }
                )

        if not final_text and not reply_error:
            final_text = self._closing_call(client, messages, routing.model_spec, db, lead, trace)

        # --- 6. guardrails ---------------------------------------------------
        verification = guardrails.verify_reply(
            final_text, evidence, extra_allowed=guardrails.business_static_numbers()
        )
        regenerated = False
        if not verification.ok:
            self._flag(db, lead, trace, verification, action="regenerated")
            try:
                retry = client.complete(
                    [
                        *messages,
                        {"role": "assistant", "content": final_text},
                        prompts.regeneration_message(
                            "; ".join(
                                [f"{v.claim} ({v.reason})" for v in verification.violations]
                                + verification.blocked_phrases
                            )
                        ),
                    ],
                    purpose="chat",
                    temperature=0.1,
                    model_spec=routing.model_spec,
                )
                regenerated = True
                candidate = (retry.content or "").strip()
                second = guardrails.verify_reply(
                    candidate, evidence, extra_allowed=guardrails.business_static_numbers()
                )
                if second.ok and candidate:
                    final_text, verification = candidate, second
                else:
                    verification = second
            except LLMUnavailable:
                pass

        if not verification.ok:
            self._flag(db, lead, trace, verification, action="blocked")
            final_text = guardrails.SAFE_FALLBACK
            self._escalate_quietly(
                db, lead, trace, "repeated_failure", "Reply blocked by the numeric verifier twice"
            )
            verification.ok = False

        reply = final_text.strip() or guardrails.SAFE_FALLBACK
        # Deterministic promise-guards run last, on whatever we are about to send.
        from app.agent import reply_guard

        guarded = reply_guard.apply(db, lead, text, reply, trace=trace)
        reply = guarded.reply
        self._persist_outbound(
            db, lead, conversation, reply, channel, trace, transactional=lead.do_not_contact
        )
        if lead.status == "new":
            lead.status = "contacted"
            db.commit()

        turn = self._finish(
            db, lead, conversation, trace, reply, started,
            tool_calls=used_tools,
            guardrail={**verification.as_dict(), "regenerated": regenerated},
            routing=routing.as_dict(),
            llm_steps=steps,
            error=reply_error,
        )  # fmt: skip

        if self.post_process is not None:
            try:
                self.post_process(db, lead, conversation, trace)
            except Exception:  # post-processing must never break a reply
                log.exception("post_process_failed")
        return turn

    # ------------------------------------------------------------------ #
    def _closing_call(self, client, messages, model_spec, db, lead, trace) -> str:
        try:
            result = client.complete(
                [
                    *messages,
                    {
                        "role": "system",
                        "content": "Tool budget exhausted. Answer now using only what the tools returned.",
                    },
                ],
                purpose="chat",
                model_spec=model_spec,
                temperature=0.2,
            )
            return (result.content or "").strip()
        except LLMUnavailable:
            self._record_llm_failure(db, lead, trace, "tool budget exhausted and no provider", None)
            return guardrails.SAFE_FALLBACK

    @staticmethod
    def _assistant_tool_message(content: str, calls: list[ToolCallRequest]) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": content or "",
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                }
                for call in calls
            ],
        }

    def _conversation(self, db: Session, lead: Lead, channel: str) -> Conversation:
        convo = (
            db.execute(
                select(Conversation)
                .where(
                    Conversation.lead_id == lead.id,
                    Conversation.channel == channel,
                    Conversation.status == "active",
                )
                .order_by(Conversation.id.desc())
            )
            .scalars()
            .first()
        )
        if convo is None:
            convo = Conversation(lead_id=lead.id, channel=channel, status="active")
            db.add(convo)
            db.commit()
            db.refresh(convo)
        return convo

    def _persist_outbound(
        self,
        db: Session,
        lead: Lead,
        conversation: Conversation,
        text: str,
        channel: str,
        trace: str,
        *,
        transactional: bool = False,
    ) -> None:
        """Store the reply and record delivery.

        `transactional=True` is used only for messages that *implement* an opt-out:
        do_not_contact is already set, so the normal gate would block them by design.
        """
        if not text:
            return
        db.add(
            Message(
                conversation_id=conversation.id,
                lead_id=lead.id,
                channel=channel,
                direction="outbound",
                text=text,
                trace_id=trace,
            )
        )
        db.commit()
        row = outbox.queue(
            db, lead, channel, text, idempotency_key=f"chat-{conversation.id}-{trace}"
        )
        if transactional:
            row.status = "sent"
            row.provider_message_id = "transactional"
            db.commit()
        else:
            outbox.deliver(db, row)

    def _finish(
        self,
        db: Session,
        lead: Lead,
        conversation: Conversation,
        trace: str,
        reply: str,
        started: float,
        *,
        tool_calls: list[dict[str, Any]] | None = None,
        guardrail: dict[str, Any] | None = None,
        routing: dict[str, Any] | None = None,
        opt_out: bool = False,
        blocked: bool = False,
        llm_steps: int = 0,
        error: str | None = None,
    ) -> AgentTurn:
        latency = int((time.perf_counter() - started) * 1000)
        log_event(
            "turn_completed",
            trace=trace,
            lead_id=lead.id,
            latency_ms=latency,
            opt_out=opt_out,
            blocked=blocked,
            tools=len(tool_calls or []),
        )
        return AgentTurn(
            reply=reply,
            trace_id=trace,
            conversation_id=conversation.id,
            tool_calls=tool_calls or [],
            guardrail=guardrail or {},
            routing=routing or {},
            opt_out=opt_out,
            blocked=blocked,
            llm_steps=llm_steps,
            latency_ms=latency,
            error=error,
        )

    # ------------------------------------------------------------------ #
    def _flag(self, db: Session, lead: Lead, trace: str, verification, *, action: str) -> None:
        for violation in verification.violations:
            db.add(
                HallucinationFlag(
                    trace_id=trace,
                    lead_id=lead.id,
                    claim=violation.claim[:300],
                    reason=violation.reason,
                    action=action,
                )
            )
        for phrase in verification.blocked_phrases:
            db.add(
                HallucinationFlag(
                    trace_id=trace,
                    lead_id=lead.id,
                    claim=phrase,
                    reason="prohibited content",
                    action=action,
                )
            )
        db.commit()

    def _record_llm_failure(
        self, db: Session, lead: Lead, trace: str, error: str, conversation: Conversation | None
    ) -> None:
        db.add(
            HallucinationFlag(
                trace_id=trace,
                lead_id=lead.id,
                claim="(no model response)",
                reason=f"LLM unavailable: {error}"[:300],
                action="escalated",
            )
        )
        db.commit()
        self._escalate_quietly(
            db, lead, trace, "repeated_failure", f"Model unavailable: {error}"[:400]
        )

    def _escalate_quietly(
        self, db: Session, lead: Lead, trace: str, reason: str, summary: str
    ) -> None:
        db.add(
            Escalation(
                lead_id=lead.id,
                reason=reason,
                severity="high",
                status="open",
                summary=summary,
            )
        )
        audit(
            db,
            actor="system",
            action="auto_escalation",
            entity="lead",
            entity_id=lead.id,
            diff={"reason": reason, "summary": summary, "trace": trace},
        )
        db.commit()

    @staticmethod
    def _mark_escalated(db: Session, lead: Lead) -> None:
        lead.stage = "escalated"
        db.commit()

    @staticmethod
    def _ambiguous_optout(text: str) -> bool:
        lowered = (text or "").lower()
        if len(lowered) > 80:
            return False
        return any(
            w in lowered
            for w in ("stop", "band", "bhej", "call", "message", "unsubscribe", "contact")
        )

    def _classifier_says_optout(self, client: LLMClient, text: str) -> bool:
        """Cheap backstop for phrasings the regex misses. Fails closed on error."""
        try:
            result = client.complete_json(
                [
                    {
                        "role": "system",
                        "content": (
                            "You classify whether a customer is asking to stop all contact. "
                            'Reply {"opt_out": true} or {"opt_out": false}. Negations like '
                            '"do not stop" mean false.'
                        ),
                    },
                    {"role": "user", "content": text},
                ],
                purpose="analysis",
                max_tokens=40,
            )
            return bool(result.get("opt_out") is True)
        except Exception:
            return False

    @staticmethod
    def _optout_reply(scope: str) -> str:
        what = "all channels" if scope == "all" else scope
        return (
            f"Understood. I've recorded your request and you won't receive any further messages from us "
            f"on {what}. Nothing else is pending on your file. If you ever want to talk to us again, "
            "you can start a chat any time."
        )


def default_agent() -> SalesAgent:
    return SalesAgent()


def agent_with_postprocess(post_process: PostProcessor) -> SalesAgent:
    return SalesAgent(post_process=post_process)


__all__ = ["SalesAgent", "AgentTurn", "default_agent", "agent_with_postprocess"]
