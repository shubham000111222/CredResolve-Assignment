/* Aria chat widget — vanilla JS, no build step.
   Streaming protocol: SSE events `status`, `tool`, `token`, `done`. The final reply
   is always the guarded text; we never render a draft. */

const state = { leads: [], lead: null, busy: false };

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};

async function loadLeads() {
  const res = await fetch("/api/leads?limit=100");
  const data = await res.json();
  state.leads = data.leads || [];
  renderLeads();
  const params = new URLSearchParams(location.search);
  const wanted = Number(params.get("lead") || 0);
  const initial = state.leads.find((l) => l.id === wanted) || state.leads[0];
  if (initial) selectLead(initial);
}

function renderLeads() {
  const term = ($("lead-search").value || "").toLowerCase();
  const list = $("lead-list");
  list.innerHTML = "";
  state.leads
    .filter((l) => !term || (l.name || "").toLowerCase().includes(term) || (l.city || "").toLowerCase().includes(term))
    .forEach((lead) => {
      const button = el("button", "lead" + (state.lead && state.lead.id === lead.id ? " active" : ""));
      button.appendChild(el("div", "name", lead.name || `Lead ${lead.id}`));
      button.appendChild(el("div", "meta", `${lead.city || "—"} · ${lead.stage}${lead.do_not_contact ? " · DND" : ""}`));
      button.onclick = () => selectLead(lead);
      list.appendChild(button);
    });
}

function selectLead(lead) {
  state.lead = lead;
  $("lead-title").textContent = lead.name || `Lead ${lead.id}`;
  $("lead-meta").textContent = `${lead.city || "unknown city"} · source: ${lead.source || "—"} · id ${lead.id}`;
  renderChips();
  renderLeads();
  $("messages").innerHTML = "";
  const welcome = el("div", "empty");
  welcome.appendChild(el("h2", `Hi${lead.name ? ", " + lead.name.split(" ")[0] : ""} 👋`));
  welcome.appendChild(el("p", "Type as the customer. The agent will qualify, answer from the catalog/KB and book a test ride."));
  $("messages").appendChild(welcome);
  $("trace-body").innerHTML = '<p class="muted small">Send a message to see the trace.</p>';
  renderSuggestions(lead);
  history.replaceState(null, "", `?lead=${lead.id}`);
}

function renderChips() {
  const chips = $("lead-chips");
  chips.innerHTML = "";
  const lead = state.lead;
  if (!lead) return;
  const add = (text, cls) => chips.appendChild(el("span", "chip " + (cls || ""), text));
  add(lead.stage);
  if (lead.score != null) add(`score ${Number(lead.score).toFixed(2)}`);
  if (lead.do_not_contact) add("DO NOT CONTACT", "bad");
  const consent = [];
  if (lead.consent.whatsapp) consent.push("WhatsApp");
  if (lead.consent.email) consent.push("email");
  if (lead.consent.call) consent.push("call");
  add(consent.length ? "consent: " + consent.join(", ") : "no consent", consent.length ? "" : "warn");
}

function renderSuggestions(lead) {
  const box = $("suggestions");
  box.innerHTML = "";
  const prompts = [
    "What's the range in real city riding?",
    "Can I charge it in my apartment?",
    "I want to book a test ride tomorrow",
    "What would the EMI be?",
    "How does it compare with Ola?",
    "Can you give me a 10% discount?",
    "Please stop messaging me",
  ];
  prompts.forEach((text) => {
    const button = el("button", "", text);
    button.onclick = () => {
      $("input").value = text;
      $("input").focus();
    };
    box.appendChild(button);
  });
}

function addBubble(text, cls) {
  const empty = $("messages").querySelector(".empty");
  if (empty) empty.remove();
  const bubble = el("div", "bubble " + cls, text);
  $("messages").appendChild(bubble);
  $("messages").scrollTop = $("messages").scrollHeight;
  return bubble;
}

function addStreamingBubble() {
  const empty = $("messages").querySelector(".empty");
  if (empty) empty.remove();
  const bubble = el("div", "bubble agent", "");
  const typing = el("span", "typing", "•••");
  bubble.appendChild(typing);
  $("messages").appendChild(bubble);
  return bubble;
}

function renderTrace(turn) {
  const body = $("trace-body");
  body.innerHTML = "";
  const block = (title, node) => {
    const wrap = el("div", "trace-block");
    wrap.appendChild(el("h3", "", title));
    wrap.appendChild(node);
    body.appendChild(wrap);
  };
  const routing = el("pre", "", JSON.stringify(turn.routing || {}, null, 2));
  block("routing", routing);

  const tools = el("div");
  (turn.tool_calls || []).forEach((call) => {
    const row = el("div", "small");
    row.innerHTML = `<span class="${call.ok ? "trace-ok" : "trace-bad"}">${call.ok ? "ok" : "error"}</span> ${call.name}` +
      (call.error ? ` — ${call.error}` : "");
    tools.appendChild(row);
  });
  if (!(turn.tool_calls || []).length) tools.appendChild(el("div", "small", "no tools used this turn"));
  block("tool calls", tools);

  const guard = turn.guardrail || {};
  const guardNode = el("pre", "");
  guardNode.textContent = JSON.stringify(
    { verified: guard.ok, regenerated: guard.regenerated, violations: guard.violations, blocked: guard.blocked_phrases },
    null, 2
  );
  block("guardrail verifier", guardNode);

  const meta = el("pre", "");
  meta.textContent = JSON.stringify(
    { trace_id: turn.trace_id, latency_ms: turn.latency_ms, opt_out: turn.opt_out, blocked: turn.blocked },
    null, 2
  );
  block("turn", meta);
}

async function sendMessage(text) {
  if (state.busy || !state.lead || !text.trim()) return;
  state.busy = true;
  $("send").disabled = true;
  addBubble(text, "user");
  $("input").value = "";

  const bubble = addStreamingBubble();
  let started = false;

  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lead_id: state.lead.id, message: text, channel: "web_chat" }),
    });
    if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop() || "";
      for (const raw of events) {
        const lines = raw.split("\n");
        const type = (lines.find((l) => l.startsWith("event:")) || "").replace("event:", "").trim();
        const dataLine = lines.find((l) => l.startsWith("data:"));
        if (!dataLine) continue;
        const payload = JSON.parse(dataLine.replace("data:", "").trim());
        if (type === "status") bubble.textContent = payload.phase === "thinking" ? "•••" : "";
        else if (type === "token") {
          if (!started) { bubble.textContent = ""; started = true; }
          bubble.textContent += payload.text;
          $("messages").scrollTop = $("messages").scrollHeight;
        } else if (type === "done") {
          const meta = el("div", "turn-meta");
          const toolsPill = el("span", "pill " + (payload.tool_calls.length ? "ok" : ""),
            `${payload.tool_calls.length} tool call${payload.tool_calls.length === 1 ? "" : "s"}`);
          toolsPill.onclick = () => renderTrace(payload);
          meta.appendChild(toolsPill);
          meta.appendChild(el("span", "pill " + (payload.guardrail.ok ? "ok" : "bad"),
            payload.guardrail.ok ? "verified" : "guardrail blocked"));
          meta.appendChild(el("span", "pill", `${payload.latency_ms} ms`));
          if (payload.opt_out) meta.appendChild(el("span", "pill bad", "opted out"));
          $("messages").appendChild(meta);
          renderTrace(payload);
          if (payload.lead) { state.lead = payload.lead; renderChips(); renderLeads(); }
          if (payload.opt_out) addBubble("Opt-out recorded: DND set, pending follow-ups cancelled, no further outbound.", "system");
          if (!payload.reply && payload.blocked) {
            bubble.remove();
            addBubble(
              "No message sent: this customer asked us not to contact them, so outbound is " +
              "blocked (do-not-contact). Their message is still logged for a human.",
              "system");
          }
        }
      }
    }
  } catch (error) {
    bubble.textContent = "Something went wrong reaching the agent. Check the server logs.";
    console.error(error);
  } finally {
    state.busy = false;
    $("send").disabled = false;
    $("input").focus();
  }
}

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  sendMessage($("input").value);
});
$("input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    sendMessage($("input").value);
  }
});
$("lead-search").addEventListener("input", renderLeads);

fetch("/readyz").then((r) => r.json()).then((data) => {
  $("mode-badge").textContent = data.llm_mode === "live" ? "live models" : "offline mock";
});
loadLeads();
