(() => {
  "use strict";

  const API = "/api";
  const STORAGE_KEY = "sarjova.conversationId";

  const $messages = document.getElementById("messages");
  const $empty = document.getElementById("empty");
  const $form = document.getElementById("composer");
  const $input = document.getElementById("input");
  const $send = document.getElementById("send");
  const $notice = document.getElementById("notice");

  let conversationId = load(STORAGE_KEY);
  let busy = false;

  // --- yardımcılar -------------------------------------------------------
  function load(key) { try { return localStorage.getItem(key); } catch { return null; } }
  function save(key, value) { try { value ? localStorage.setItem(key, value) : localStorage.removeItem(key); } catch { /* yoksay */ } }

  function escapeHtml(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  // Basit biçimlendirme: paragraflar, "- " maddeleri, **kalın**, [K1] kaynak etiketleri
  function format(text) {
    const lines = escapeHtml(text).split(/\r?\n/);
    let html = "", inList = false;
    for (const raw of lines) {
      const line = raw.trim();
      if (/^[-•]\s+/.test(line)) {
        if (!inList) { html += "<ul>"; inList = true; }
        html += `<li>${inline(line.replace(/^[-•]\s+/, ""))}</li>`;
        continue;
      }
      if (inList) { html += "</ul>"; inList = false; }
      if (line) html += `<p>${inline(line)}</p>`;
    }
    if (inList) html += "</ul>";
    return html;
  }
  function inline(s) {
    return s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\[K(\d+)\]/g, "<sup>[$1]</sup>");
  }

  function toast(message, type = "") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    document.getElementById("toasts").appendChild(el);
    setTimeout(() => el.remove(), 4500);
  }

  function scrollToBottom() { $messages.scrollTop = $messages.scrollHeight; }

  // --- mesaj çizimi ------------------------------------------------------
  function addUser(text) {
    $empty.hidden = true;
    const el = document.createElement("div");
    el.className = "msg user";
    el.innerHTML = `<div class="bubble">${format(text)}</div>`;
    $messages.appendChild(el);
    scrollToBottom();
  }

  function addAssistant(m) {
    $empty.hidden = true;
    const el = document.createElement("div");
    el.className = "msg assistant" + (m.answerType === "error" ? " error" : "");
    const sources = (m.sources || []).map((s, i) =>
      `<span class="source" title="${escapeHtml(s.chunkKey)}"><b>[${i + 1}]</b>${escapeHtml(s.docTitle)} — ${escapeHtml(s.section)}</span>`).join("");
    const latency = m.latencyMs != null ? `${(m.latencyMs / 1000).toFixed(1)} sn` : "";
    el.innerHTML = `
      <div class="bubble">${format(m.answer ?? m.content)}</div>
      ${sources ? `<div class="sources">${sources}</div>` : ""}
      <div class="meta">
        <span>${latency}</span>
        ${m.messageId || m.id ? `<span class="feedback">
          <button type="button" data-v="1" title="Faydalı" class="${m.feedback === 1 ? "active" : ""}">👍</button>
          <button type="button" data-v="-1" title="Faydalı değil" class="${m.feedback === -1 ? "active" : ""}">👎</button>
        </span>` : ""}
      </div>`;
    const id = m.messageId || m.id;
    el.querySelectorAll(".feedback button").forEach(b => b.addEventListener("click", () => sendFeedback(id, +b.dataset.v, el)));
    $messages.appendChild(el);
    scrollToBottom();
  }

  function showTyping() {
    const el = document.createElement("div");
    el.className = "msg assistant typing";
    el.innerHTML = `<div class="bubble"><span class="dot"></span><span class="dot"></span><span class="dot"></span></div>`;
    $messages.appendChild(el);
    scrollToBottom();
    return el;
  }

  // --- API çağrıları -----------------------------------------------------
  async function send(text) {
    if (busy || !text.trim()) return;
    busy = true; $send.disabled = true;
    addUser(text);
    $input.value = ""; autosize();
    const typing = showTyping();
    try {
      const resp = await fetch(`${API}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conversationId, message: text }),
      });
      const body = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(body.error || `Sunucu hatası (${resp.status})`);
      conversationId = body.conversationId; save(STORAGE_KEY, conversationId);
      if (body.notice) $notice.textContent = body.notice;
      typing.remove();
      addAssistant(body);
    } catch (err) {
      typing.remove();
      addAssistant({ answer: "Bağlantı sorunu nedeniyle yanıt alınamadı. Lütfen tekrar deneyin.", answerType: "error" });
      toast(err.message, "error");
    } finally {
      busy = false; $send.disabled = false; $input.focus();
    }
  }

  async function sendFeedback(messageId, value, el) {
    try {
      const resp = await fetch(`${API}/chat/messages/${messageId}/feedback`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value }),
      });
      if (!resp.ok) throw new Error();
      el.querySelectorAll(".feedback button").forEach(b => b.classList.toggle("active", +b.dataset.v === value));
      toast("Geri bildiriminiz için teşekkürler.", "success");
    } catch { toast("Geri bildirim gönderilemedi.", "error"); }
  }

  async function restore() {
    if (!conversationId) return;
    try {
      const resp = await fetch(`${API}/chat/${conversationId}`);
      if (!resp.ok) throw new Error();
      const messages = await resp.json();
      if (!messages.length) { conversationId = null; save(STORAGE_KEY, null); return; }
      for (const m of messages) m.role === "user" ? addUser(m.content) : addAssistant(m);
    } catch { conversationId = null; save(STORAGE_KEY, null); }
  }

  async function loadNotice() {
    try {
      const resp = await fetch(`${API}/notice`);
      if (resp.ok) $notice.textContent = (await resp.json()).notice;
    } catch { /* varsayılan metin kalır */ }
  }

  // --- olaylar -----------------------------------------------------------
  function autosize() { $input.style.height = "auto"; $input.style.height = Math.min($input.scrollHeight, 160) + "px"; }

  $form.addEventListener("submit", e => { e.preventDefault(); send($input.value); });
  $input.addEventListener("input", autosize);
  $input.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send($input.value); }
  });
  document.getElementById("suggestions").addEventListener("click", e => {
    if (e.target.classList.contains("chip")) send(e.target.textContent);
  });
  document.getElementById("newChat").addEventListener("click", () => {
    conversationId = null; save(STORAGE_KEY, null);
    $messages.querySelectorAll(".msg").forEach(m => m.remove());
    $empty.hidden = false; $input.focus();
  });

  loadNotice();
  restore();
  $input.focus();
})();
