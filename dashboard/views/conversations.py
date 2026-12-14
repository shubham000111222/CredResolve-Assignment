"""Conversation browser: what was said, which tools ran, and whether they failed."""

from __future__ import annotations

import json

import streamlit as st
from common import db_session, header
from sqlalchemy import select

from app.db.models import Conversation, Lead, Message, ToolCall


def render() -> None:
    header("Conversations", "Transcripts with the tool calls behind each reply")
    with db_session() as db:
        conversations = list(
            db.execute(select(Conversation).order_by(Conversation.id.desc()).limit(300)).scalars()
        )
        leads = {lead.id: lead.name for lead in db.execute(select(Lead)).scalars()}

    if not conversations:
        st.info("No conversations yet — open the chat UI at `/` and send a message.")
        return

    channel_counts: dict[str, int] = {}
    for conversation in conversations:
        channel_counts[conversation.channel] = channel_counts.get(conversation.channel, 0) + 1

    cols = st.columns(4)
    cols[0].metric("Conversations", len(conversations))
    for index, (channel, count) in enumerate(
        sorted(channel_counts.items(), key=lambda x: -x[1])[:3]
    ):
        cols[index + 1].metric(channel, count)

    channel_filter = st.multiselect("Channel", sorted(channel_counts), default=[])
    selected = [c for c in conversations if not channel_filter or c.channel in channel_filter]

    labels = {f"#{c.id} · {leads.get(c.lead_id, c.lead_id)} · {c.channel}": c for c in selected}
    if not labels:
        st.info("No conversations match the filter.")
        return
    chosen = st.selectbox("Open conversation", list(labels))
    conversation = labels[chosen]

    with db_session() as db:
        messages = list(
            db.execute(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.id)
            ).scalars()
        )
        tool_calls = list(
            db.execute(
                select(ToolCall)
                .where(ToolCall.lead_id == conversation.lead_id)
                .order_by(ToolCall.id.desc())
                .limit(12)
            ).scalars()
        )

    for message in messages:
        role = "user" if message.direction == "inbound" else "assistant"
        with st.chat_message(role):
            st.write(message.text)
            meta = [f"{message.channel}", f"{message.created_at:%d %b %H:%M}"]
            if message.intent:
                meta.append(f"intent: {message.intent}")
            if message.sentiment:
                meta.append(f"sentiment: {message.sentiment}")
            st.caption(" · ".join(meta))

    st.subheader("Tool calls")
    if tool_calls:
        st.dataframe(
            [
                {
                    "tool": call.name,
                    "ok": call.success,
                    "ms": call.latency_ms,
                    "result": json.dumps(call.result_json or {})[:100],
                }
                for call in tool_calls
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No tool calls for this lead yet.")
