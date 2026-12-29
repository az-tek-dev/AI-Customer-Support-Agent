const state = {
  sessionId: localStorage.getItem("demo.sessionId"),
  busy: false,
};

const messagesEl = document.getElementById("messages");
const formEl = document.getElementById("chatForm");
const inputEl = document.getElementById("messageInput");
const sessionListEl = document.getElementById("sessionList");
const statusCardEl = document.getElementById("statusCard");
const modeBadgeEl = document.getElementById("modeBadge");
const customerIdEl = document.getElementById("customerId");
const chatTitleEl = document.getElementById("chatTitle");
const chatMetaEl = document.getElementById("chatMeta");

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderMarkdownLite(text) {
  return escapeHtml(text).replaceAll(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

function appendBubble(role, content, metaHtml = "") {
  const article = document.createElement("article");
  article.className = `bubble ${role}`;
  article.innerHTML = `<p>${renderMarkdownLite(content)}</p>${metaHtml}`;
  messagesEl.appendChild(article);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function citationHtml(citations, tools) {
  const bits = [];
  if (citations?.length) {
    bits.push(
      "Sources: " +
        citations
          .slice(0, 3)
          .map((item) => escapeHtml(item.title))
          .join(" · ")
    );
  }
  if (tools?.length) {
    bits.push("Tools: " + tools.map((item) => escapeHtml(item.name)).join(", "));
  }
  return bits.length ? `<div class="meta">${bits.join("<br>")}</div>` : "";
}

async function refreshHealth() {
  const response = await fetch("/api/health");
  const data = await response.json();
  modeBadgeEl.textContent = data.llm_enabled ? "llm" : "demo";
  statusCardEl.innerHTML = `
    Status: ${escapeHtml(data.status)}<br>
    Knowledge chunks: ${data.knowledge_chunks}<br>
    CRM: ${escapeHtml(data.integrations.crm)} · Orders: ${escapeHtml(data.integrations.orders)} · Tickets: ${escapeHtml(data.integrations.tickets)}
  `;
}

async function refreshSessions() {
  const response = await fetch("/api/sessions");
  const sessions = await response.json();
  sessionListEl.innerHTML = "";
  sessions.forEach((session) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.textContent = session.title;
    if (session.session_id === state.sessionId) {
      button.classList.add("active");
    }
    button.addEventListener("click", () => loadSession(session.session_id));
    item.appendChild(button);
    sessionListEl.appendChild(item);
  });
}

async function loadSession(sessionId) {
  const response = await fetch(`/api/sessions/${sessionId}`);
  if (!response.ok) {
    return;
  }
  const session = await response.json();
  state.sessionId = session.session_id;
  localStorage.setItem("demo.sessionId", session.session_id);
  chatTitleEl.textContent = session.title;
  chatMetaEl.textContent = session.customer_id
    ? `Customer ${session.customer_id}`
    : "Conversation memory is on for this session.";
  messagesEl.innerHTML = "";
  session.messages.forEach((message) => {
    const meta =
      message.role === "assistant"
        ? citationHtml(message.metadata?.citations, message.metadata?.tools_used)
        : "";
    appendBubble(message.role, message.content, meta);
  });
  refreshSessions();
}

async function sendMessage(text) {
  if (state.busy) {
    return;
  }
  state.busy = true;
  appendBubble("user", text);
  inputEl.value = "";
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        session_id: state.sessionId,
        customer_id: customerIdEl.value.trim() || null,
      }),
    });
    const data = await response.json();
    if (!response.ok) {
      appendBubble("assistant", data.detail || "The agent could not answer that request.");
      return;
    }
    state.sessionId = data.session_id;
    localStorage.setItem("demo.sessionId", data.session_id);
    modeBadgeEl.textContent = data.mode;
    appendBubble("assistant", data.answer, citationHtml(data.citations, data.tools_used));
    await refreshSessions();
  } catch (error) {
    appendBubble("assistant", "Network error while contacting the support agent.");
  } finally {
    state.busy = false;
    inputEl.focus();
  }
}

formEl.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = inputEl.value.trim();
  if (text) {
    sendMessage(text);
  }
});

document.getElementById("newChatBtn").addEventListener("click", () => {
  state.sessionId = null;
  localStorage.removeItem("demo.sessionId");
  messagesEl.innerHTML = `
    <article class="welcome">
      <h3>New conversation started</h3>
      <p>Ask a product question or include an order ID, ticket ID, or customer email.</p>
    </article>
  `;
  chatTitleEl.textContent = "How can we help?";
  chatMetaEl.textContent = "Ask about billing, orders, account access, or the API.";
  refreshSessions();
});

document.querySelectorAll("[data-prompt]").forEach((button) => {
  button.addEventListener("click", () => sendMessage(button.dataset.prompt));
});

refreshHealth();
refreshSessions();
if (state.sessionId) {
  loadSession(state.sessionId);
}
