(() => {
  "use strict";

  const API = "/api/admin";
  const $view = document.getElementById("view");
  const $modal = document.getElementById("modal");

  // ---------------------------------------------------------------------
  // Yardımcılar
  // ---------------------------------------------------------------------
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmtDate = d => d ? new Date(d).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" }) : "—";
  const fmtSize = b => b > 1024 * 1024 ? `${(b / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`;
  const fmtMs = ms => ms == null ? "—" : ms >= 1000 ? `${(ms / 1000).toFixed(1)} sn` : `${Math.round(ms)} ms`;

  function toast(message, type = "") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    document.getElementById("toasts").appendChild(el);
    setTimeout(() => el.remove(), 4500);
  }

  async function api(path, options = {}) {
    const init = { ...options, headers: { ...(options.headers || {}) } };
    if (options.json !== undefined) {
      init.body = JSON.stringify(options.json);
      init.headers["Content-Type"] = "application/json";
    }
    const resp = await fetch(path.startsWith("/") ? path : `${API}/${path}`, init);
    if (resp.status === 204) return null;
    const body = await resp.json().catch(() => null);
    if (!resp.ok) throw new Error(body?.error || `İstek başarısız (${resp.status})`);
    return body;
  }

  function openModal(title, html) {
    document.getElementById("modalTitle").textContent = title;
    document.getElementById("modalBody").innerHTML = html;
    $modal.showModal();
  }
  document.getElementById("modalClose").addEventListener("click", () => $modal.close());
  $modal.addEventListener("click", e => { if (e.target === $modal) $modal.close(); });

  const answerTypeBadge = t => ({
    answered: '<span class="badge ok">cevaplandı</span>',
    no_info: '<span class="badge warn">bilgi yok</span>',
    out_of_scope: '<span class="badge">kapsam dışı</span>',
    blocked: '<span class="badge danger">engellendi</span>',
    error: '<span class="badge danger">hata</span>',
  }[t] || `<span class="badge">${esc(t || "—")}</span>`);

  const statusBadge = s => ({
    Ready: '<span class="badge ok">Hazır</span>',
    Processing: '<span class="badge warn">İşleniyor</span>',
    Failed: '<span class="badge danger">Hata</span>',
  }[s] || esc(s));

  function header(title, lead) {
    return `<h1>${esc(title)}</h1><p class="lead">${lead}</p>`;
  }

  function loading() { $view.innerHTML = '<div class="card"><span class="spinner"></span> Yükleniyor…</div>'; }

  function pager(total, skip, take, onPage) {
    const el = document.createElement("div");
    el.className = "pager";
    const from = total === 0 ? 0 : skip + 1, to = Math.min(skip + take, total);
    el.innerHTML = `<span>${from}–${to} / ${total}</span>
      <button class="btn small" ${skip === 0 ? "disabled" : ""} data-dir="-1">‹ Önceki</button>
      <button class="btn small" ${to >= total ? "disabled" : ""} data-dir="1">Sonraki ›</button>`;
    el.querySelectorAll("button").forEach(b => b.addEventListener("click", () => onPage(skip + (+b.dataset.dir) * take)));
    return el;
  }

  // ---------------------------------------------------------------------
  // Panel
  // ---------------------------------------------------------------------
  async function viewPanel() {
    loading();
    const s = await api("stats");
    const types = s.answersByType || {};
    const stat = (label, value, sub = "") => `<div class="stat"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
    $view.innerHTML = header("Panel", "Sistemin genel durumu.") + `
      <div class="stats">
        ${stat("YZ servisi", s.aiServiceHealthy ? '<span class="badge ok">Çalışıyor</span>' : '<span class="badge danger">Erişilemiyor</span>', `${esc(s.llmProvider || "Ollama")}: ${esc(s.chatModel)}`)}
        ${stat("Aktif prompt", esc(s.activePromptVersion), `Yapılandırma sürümü: ${s.configVersion}`)}
        ${stat("Dokümanlar", s.documents, s.documentsFailed ? `<span style="color:var(--danger)">${s.documentsFailed} hatalı</span>` : "hepsi hazır")}
        ${stat("Chunk'lar", `${s.chunksActive} / ${s.chunks}`, s.chunksWithoutEmbedding ? `${s.chunksWithoutEmbedding} chunk'ın embedding'i yok` : "aktif / toplam")}
        ${stat("Manuel SSS", s.faqs)}
        ${stat("Yasaklı kelime", s.bannedWords)}
        ${stat("Konuşmalar", s.conversations, `${s.answers} cevap`)}
        ${stat("Ortalama yanıt süresi", fmtMs(s.avgLatencyMs))}
        ${stat("Geri bildirim", `👍 ${s.feedbackPositive} &nbsp; 👎 ${s.feedbackNegative}`)}
        ${stat("Şüpheli mesaj", s.suspicious, s.suspiciousUnreviewed ? `<a href="#security">${s.suspiciousUnreviewed} incelenmemiş</a>` : "hepsi incelendi")}
      </div>
      <div class="card">
        <h2>Cevap türleri</h2>
        <table><thead><tr><th>Tür</th><th>Adet</th></tr></thead><tbody>
          ${Object.keys(types).length ? Object.entries(types).map(([k, v]) => `<tr><td>${answerTypeBadge(k)}</td><td>${v}</td></tr>`).join("")
            : '<tr><td colspan="2" class="empty-row">Henüz konuşma yok.</td></tr>'}
        </tbody></table>
      </div>`;
  }

  // ---------------------------------------------------------------------
  // Dokümanlar
  // ---------------------------------------------------------------------
  async function viewDocuments() {
    loading();
    const docs = await api("documents");
    $view.innerHTML = header("Dokümanlar", "Bilgi tabanındaki PDF'ler. Yüklenen PDF otomatik olarak chunk'lara ayrılır ve embedding'i çıkarılır.") + `
      <div class="card">
        <div class="dropzone" id="drop">PDF dosyalarını buraya sürükleyin veya <b>seçmek için tıklayın</b>
          <input type="file" id="file" accept="application/pdf" multiple hidden></div>
        <div id="uploadStatus" style="margin-top:10px;font-size:14px"></div>
      </div>
      <div class="card">
        <table><thead><tr><th>Dosya</th><th>Başlık</th><th>Kod</th><th>Durum</th><th>Chunk</th><th>Boyut</th><th>İşlendi</th><th></th></tr></thead>
        <tbody>${docs.length ? docs.map(d => `
          <tr>
            <td class="mono">${esc(d.fileName)}</td>
            <td>${esc(d.title || "—")}</td>
            <td class="mono">${esc(d.docCode || "—")}</td>
            <td>${statusBadge(d.status)}${d.error ? `<div class="hint" style="color:var(--danger);font-size:12px">${esc(d.error)}</div>` : ""}</td>
            <td>${d.chunkCount}</td>
            <td>${fmtSize(d.sizeBytes)}</td>
            <td>${fmtDate(d.processedAt)}</td>
            <td class="actions">
              <a class="btn small" href="${API}/documents/${d.id}/file" target="_blank">PDF</a>
              <button class="btn small" data-act="chunks" data-id="${d.id}">Chunk'lar</button>
              <button class="btn small" data-act="reprocess" data-id="${d.id}">Yeniden işle</button>
              <button class="btn small danger" data-act="delete" data-id="${d.id}" data-name="${esc(d.fileName)}">Sil</button>
            </td>
          </tr>`).join("") : '<tr><td colspan="8" class="empty-row">Henüz doküman yok.</td></tr>'}
        </tbody></table>
      </div>`;

    const drop = document.getElementById("drop"), input = document.getElementById("file");
    drop.addEventListener("click", () => input.click());
    drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("drag"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
    drop.addEventListener("drop", e => { e.preventDefault(); drop.classList.remove("drag"); upload([...e.dataTransfer.files]); });
    input.addEventListener("change", () => upload([...input.files]));

    $view.querySelectorAll("[data-act]").forEach(b => b.addEventListener("click", async () => {
      const id = b.dataset.id;
      if (b.dataset.act === "chunks") { location.hash = `chunks?doc=${id}`; return; }
      if (b.dataset.act === "delete" && !confirm(`"${b.dataset.name}" ve tüm chunk'ları silinsin mi?`)) return;
      b.disabled = true;
      try {
        if (b.dataset.act === "reprocess") { const d = await api(`documents/${id}/reprocess`, { method: "POST" }); toast(`${d.fileName}: ${d.chunkCount} chunk`, "success"); }
        if (b.dataset.act === "delete") { await api(`documents/${id}`, { method: "DELETE" }); toast("Doküman silindi.", "success"); }
        viewDocuments();
      } catch (err) { toast(err.message, "error"); b.disabled = false; }
    }));
  }

  async function upload(files) {
    const status = document.getElementById("uploadStatus");
    for (const file of files) {
      status.innerHTML = `<span class="spinner"></span> ${esc(file.name)} yükleniyor ve işleniyor…`;
      const form = new FormData();
      form.append("file", file);
      try {
        const d = await api("documents", { method: "POST", body: form });
        toast(`${d.fileName}: ${d.status === "Ready" ? d.chunkCount + " chunk oluşturuldu" : "işlenemedi"}`, d.status === "Ready" ? "success" : "error");
      } catch (err) { toast(`${file.name}: ${err.message}`, "error"); }
    }
    status.textContent = "";
    viewDocuments();
  }

  // ---------------------------------------------------------------------
  // Chunk'lar
  // ---------------------------------------------------------------------
  const chunkState = { doc: "", q: "", active: "", skip: 0, take: 25 };

  async function viewChunks(params) {
    if (params.has("doc")) { chunkState.doc = params.get("doc"); chunkState.skip = 0; }
    loading();
    const docs = await api("documents");
    $view.innerHTML = header("Chunk'lar", "Dokümanlardan çıkarılan parçalar. Pasif yapılan chunk aramaya girmez (silinmez).") + `
      <div class="toolbar">
        <select class="select" id="fDoc"><option value="">Tüm dokümanlar</option>
          ${docs.map(d => `<option value="${d.id}" ${d.id === chunkState.doc ? "selected" : ""}>${esc(d.title || d.fileName)}</option>`).join("")}</select>
        <select class="select" id="fActive">
          <option value="">Aktif + pasif</option>
          <option value="true" ${chunkState.active === "true" ? "selected" : ""}>Sadece aktif</option>
          <option value="false" ${chunkState.active === "false" ? "selected" : ""}>Sadece pasif</option></select>
        <input class="input" id="fQ" placeholder="Metinde ara…" value="${esc(chunkState.q)}">
        <button class="btn" id="fGo">Filtrele</button>
      </div>
      <div class="card" id="chunkCard"><span class="spinner"></span></div>`;

    const apply = () => {
      chunkState.doc = document.getElementById("fDoc").value;
      chunkState.active = document.getElementById("fActive").value;
      chunkState.q = document.getElementById("fQ").value;
      chunkState.skip = 0; loadChunks();
    };
    document.getElementById("fGo").addEventListener("click", apply);
    document.getElementById("fDoc").addEventListener("change", apply);
    document.getElementById("fActive").addEventListener("change", apply);
    document.getElementById("fQ").addEventListener("keydown", e => { if (e.key === "Enter") apply(); });
    loadChunks();
  }

  async function loadChunks() {
    const card = document.getElementById("chunkCard");
    const qs = new URLSearchParams({ skip: chunkState.skip, take: chunkState.take });
    if (chunkState.doc) qs.set("documentId", chunkState.doc);
    if (chunkState.q) qs.set("q", chunkState.q);
    if (chunkState.active) qs.set("active", chunkState.active);
    const { total, items } = await api(`chunks?${qs}`);
    card.innerHTML = `<table><thead><tr><th>Chunk</th><th>Doküman / Bölüm</th><th>İçerik</th><th>Karakter</th><th>Embedding</th><th>Aktif</th><th></th></tr></thead><tbody>
      ${items.length ? items.map(c => `
        <tr class="${c.active ? "" : "inactive"}">
          <td class="mono">${esc(c.chunkKey)}</td>
          <td><b>${esc(c.docTitle)}</b><br><span style="color:var(--muted)">${esc(c.section)}</span></td>
          <td class="clip">${esc(c.text)}</td>
          <td>${c.charCount}</td>
          <td>${c.hasEmbedding ? '<span class="badge ok">var</span>' : '<span class="badge warn">yok</span>'}</td>
          <td><input type="checkbox" data-toggle="${c.id}" ${c.active ? "checked" : ""}></td>
          <td class="actions"><button class="btn small" data-show="${c.id}">Görüntüle</button></td>
        </tr>`).join("") : '<tr><td colspan="7" class="empty-row">Kayıt yok.</td></tr>'}
      </tbody></table>`;
    card.appendChild(pager(total, chunkState.skip, chunkState.take, s => { chunkState.skip = s; loadChunks(); }));

    card.querySelectorAll("[data-toggle]").forEach(cb => cb.addEventListener("change", async () => {
      try {
        await api(`chunks/${cb.dataset.toggle}`, { method: "PATCH", json: { active: cb.checked } });
        cb.closest("tr").classList.toggle("inactive", !cb.checked);
        toast(cb.checked ? "Chunk aktif edildi." : "Chunk pasif yapıldı.", "success");
      } catch (err) { cb.checked = !cb.checked; toast(err.message, "error"); }
    }));
    card.querySelectorAll("[data-show]").forEach(b => b.addEventListener("click", async () => {
      const c = await api(`chunks/${b.dataset.show}`);
      openModal(c.chunkKey, `
        <p style="margin-top:0"><b>${esc(c.docTitle)}</b> — ${esc(c.section)} · sayfa ${c.page} · ${c.charCount} karakter
          · ${c.active ? '<span class="badge ok">aktif</span>' : '<span class="badge">pasif</span>'}
          · embedding ${c.hasEmbedding ? '<span class="badge ok">var</span>' : '<span class="badge warn">yok</span>'}</p>
        <h4>Embedding'e ve aramaya giden metin</h4>
        <pre class="block">${esc(c.embedText)}</pre>
        <h4>Metadata</h4>
        <pre class="block">${esc(JSON.stringify(c.metadata, null, 2))}</pre>`);
    }));
  }

  // ---------------------------------------------------------------------
  // Arama testi
  // ---------------------------------------------------------------------
  const searchState = { query: "", mode: "compare", topK: 4, threshold: "" };
  const modeNames = { hybrid: "Hibrit (vektör + BM25)", vector: "Sadece vektör", bm25: "Sadece BM25" };

  async function viewSearch() {
    const opt = (v, t) => `<option value="${v}" ${v === searchState.mode ? "selected" : ""}>${t}</option>`;
    $view.innerHTML = header("Arama testi",
      "Bir sorunun bilgi tabanından hangi chunk'ları getirdiğini skorlarıyla gösterir. Cevap üretilmez, model çağrılmaz; sadece arama (retrieval) çalışır.") + `
      <div class="card">
        <div class="toolbar">
          <input class="input" id="sq" placeholder="Örn: Ekranda E03 yazıyor, ne yapmalıyım?" value="${esc(searchState.query)}" style="flex:1;min-width:320px">
          <select class="select" id="smode">${opt("compare", "Üç yöntemi karşılaştır")}${opt("", "Ayarlardaki mod")}${opt("hybrid", modeNames.hybrid)}${opt("vector", modeNames.vector)}${opt("bm25", modeNames.bm25)}</select>
          <input class="input" id="sk" type="number" min="1" max="20" value="${searchState.topK}" style="width:80px;min-width:0" title="top_k">
          <input class="input" id="sth" type="number" min="0" max="1" step="0.01" placeholder="eşik" value="${esc(searchState.threshold)}" style="width:90px;min-width:0" title="Benzerlik eşiği (boş: ayarlardaki)">
          <button class="btn primary" id="sgo">Ara</button>
        </div>
      </div>
      <div id="sres"></div>`;
    const go = () => {
      searchState.query = document.getElementById("sq").value.trim();
      searchState.mode = document.getElementById("smode").value;
      searchState.topK = +document.getElementById("sk").value || 4;
      searchState.threshold = document.getElementById("sth").value;
      if (searchState.query) runSearch();
    };
    document.getElementById("sgo").addEventListener("click", go);
    document.getElementById("sq").addEventListener("keydown", e => { if (e.key === "Enter") go(); });
    if (searchState.query) runSearch();
  }

  async function searchOnce(mode) {
    const body = { query: searchState.query, mode: mode || null, topK: searchState.topK,
      threshold: searchState.threshold === "" ? null : +searchState.threshold };
    return api("search-test", { method: "POST", json: body });
  }

  function metaLine(r) {
    return `<div class="search-meta">
      <span>Mod: <b>${esc(modeNames[r.mode] || r.mode)}</b></span>
      <span>En iyi kosinüs: <b>${r.best_vector_score ?? "—"}</b></span>
      <span>Embedding: ${r.embed_ms ?? "—"} ms · Arama: ${r.search_ms ?? "—"} ms</span>
      ${r.below_threshold ? '<span class="badge warn">Eşiğin altında — model çağrılmaz, "bilgi bulamadım" denir</span>' : ""}
      ${r.degraded ? `<span class="badge danger" title="${esc(r.degraded)}">Sadece BM25'e düştü</span>` : ""}
    </div>`;
  }

  async function runSearch() {
    const box = document.getElementById("sres");
    box.innerHTML = '<div class="card"><span class="spinner"></span> Aranıyor…</div>';
    try {
      if (searchState.mode === "compare") {
        const modes = ["vector", "bm25", "hybrid"];
        const results = await Promise.all(modes.map(searchOnce));
        box.innerHTML = `<div class="card"><h2>Karşılaştırma (top_k = ${searchState.topK})</h2>
          <p style="font-size:13px;color:var(--muted);margin-top:0">Üç yöntemde de ilk sıraya çıkan chunk vurgulanır. Hibrit sonuç, diğer ikisinin sıralarından RRF ile hesaplanır.</p>
          <div class="compare">${results.map((r, i) => `<div>
            <h3>${esc(modeNames[modes[i]])}</h3>${metaLine(r)}
            <ol>${(r.hits.length ? r.hits : r.candidates).map(h => `<li class="${h.chunk_id === results[2].hits[0]?.chunk_id ? "expected" : ""}">
              <span class="mono">${esc(h.chunk_id)}</span><br><b>${esc(h.doc_title)}</b> — ${esc(h.section)}<br>
              <span style="color:var(--muted)">skor ${h.score}${h.vector_score != null ? ` · kosinüs ${h.vector_score}` : ""}${h.bm25_score != null ? ` · bm25 ${h.bm25_score}` : ""}</span></li>`).join("") || "<li>Sonuç yok</li>"}</ol>
          </div>`).join("")}</div></div>`;
      } else {
        const r = await searchOnce(searchState.mode);
        const rows = r.hits.length ? r.hits : r.candidates;
        const max = Math.max(...rows.map(h => h.score), 1e-9);
        box.innerHTML = `<div class="card">${metaLine(r)}
          <table><thead><tr><th>#</th><th>Chunk</th><th>Doküman / Bölüm</th><th>Skor</th><th>Kosinüs (sıra)</th><th>BM25 (sıra)</th><th></th></tr></thead><tbody>
          ${rows.map((h, i) => `<tr class="${r.below_threshold ? "inactive" : ""}">
            <td>${i + 1}</td><td class="mono">${esc(h.chunk_id)}</td>
            <td><b>${esc(h.doc_title)}</b><br><span style="color:var(--muted)">${esc(h.section)}</span></td>
            <td style="white-space:nowrap">${h.score}<span class="score-bar" style="width:${Math.round(60 * h.score / max)}px"></span></td>
            <td>${h.vector_score ?? "—"}${h.vector_rank ? ` (${h.vector_rank})` : ""}</td>
            <td>${h.bm25_score ?? "—"}${h.bm25_rank ? ` (${h.bm25_rank})` : ""}</td>
            <td class="actions"><button class="btn small" data-text="${i}">Metin</button></td></tr>`).join("") || '<tr><td colspan="7" class="empty-row">Sonuç yok.</td></tr>'}
          </tbody></table></div>`;
        box.querySelectorAll("[data-text]").forEach(b => b.addEventListener("click", () => {
          const h = rows[+b.dataset.text];
          openModal(h.chunk_id, `<p style="margin-top:0"><b>${esc(h.doc_title)}</b> — ${esc(h.section)}</p><pre class="block">${esc(h.text)}</pre>`);
        }));
      }
    } catch (err) {
      box.innerHTML = `<div class="card" style="color:var(--danger)">${esc(err.message)}</div>`;
    }
  }

  // ---------------------------------------------------------------------
  // Manuel SSS
  // ---------------------------------------------------------------------
  async function viewFaqs(params) {
    loading();
    const faqs = await api("faqs");
    const prefill = params.get("q") || "";
    $view.innerHTML = header("Manuel SSS", "Elle girilen soru-cevaplar. Dokümanlardan bağımsız, ayrı bir kaynak olarak aramaya girer (kaynak: SSS).") + `
      <div class="card">
        <h2 id="faqFormTitle">Yeni SSS</h2>
        <input type="hidden" id="faqId">
        <div class="field"><label>Soru</label><input class="input" id="faqQ" value="${esc(prefill)}"></div>
        <div class="field" style="margin-top:10px"><label>Cevap</label><textarea class="textarea" id="faqA" style="font-family:inherit;font-size:14px"></textarea></div>
        <label style="display:flex;gap:6px;align-items:center;margin-top:10px;font-size:14px"><input type="checkbox" id="faqActive" checked> Aktif</label>
        <div class="form-actions">
          <button class="btn primary" id="faqSave">Kaydet</button>
          <button class="btn" id="faqCancel" hidden>Vazgeç</button>
        </div>
      </div>
      <div class="card">
        <table><thead><tr><th>Soru</th><th>Cevap</th><th>Durum</th><th>Güncellendi</th><th></th></tr></thead><tbody>
          ${faqs.length ? faqs.map(f => `
            <tr class="${f.active ? "" : "inactive"}">
              <td><b>${esc(f.question)}</b></td>
              <td class="clip">${esc(f.answer)}</td>
              <td>${f.active ? '<span class="badge ok">aktif</span>' : '<span class="badge">pasif</span>'}
                  ${f.hasEmbedding ? "" : ' <span class="badge warn">embedding yok</span>'}</td>
              <td>${fmtDate(f.updatedAt)}</td>
              <td class="actions">
                <button class="btn small" data-edit="${f.id}">Düzenle</button>
                <button class="btn small danger" data-del="${f.id}">Sil</button>
              </td>
            </tr>`).join("") : '<tr><td colspan="5" class="empty-row">Henüz SSS yok.</td></tr>'}
        </tbody></table>
      </div>`;

    const reset = () => {
      ["faqId", "faqQ", "faqA"].forEach(id => document.getElementById(id).value = "");
      document.getElementById("faqActive").checked = true;
      document.getElementById("faqFormTitle").textContent = "Yeni SSS";
      document.getElementById("faqCancel").hidden = true;
    };
    document.getElementById("faqCancel").addEventListener("click", reset);
    document.getElementById("faqSave").addEventListener("click", async e => {
      const id = document.getElementById("faqId").value;
      const body = { question: document.getElementById("faqQ").value, answer: document.getElementById("faqA").value, active: document.getElementById("faqActive").checked };
      e.target.disabled = true;
      try {
        await api(id ? `faqs/${id}` : "faqs", { method: id ? "PUT" : "POST", json: body });
        toast("SSS kaydedildi.", "success");
        if (prefill) history.replaceState(null, "", "#faqs");
        viewFaqs(new URLSearchParams());
      } catch (err) { toast(err.message, "error"); e.target.disabled = false; }
    });
    $view.querySelectorAll("[data-edit]").forEach(b => b.addEventListener("click", () => {
      const f = faqs.find(x => x.id === b.dataset.edit);
      document.getElementById("faqId").value = f.id;
      document.getElementById("faqQ").value = f.question;
      document.getElementById("faqA").value = f.answer;
      document.getElementById("faqActive").checked = f.active;
      document.getElementById("faqFormTitle").textContent = "SSS düzenle";
      document.getElementById("faqCancel").hidden = false;
      window.scrollTo({ top: 0, behavior: "smooth" });
    }));
    $view.querySelectorAll("[data-del]").forEach(b => b.addEventListener("click", async () => {
      if (!confirm("Bu SSS silinsin mi?")) return;
      try { await api(`faqs/${b.dataset.del}`, { method: "DELETE" }); toast("SSS silindi.", "success"); viewFaqs(new URLSearchParams()); }
      catch (err) { toast(err.message, "error"); }
    }));
  }

  // ---------------------------------------------------------------------
  // Yasaklı kelimeler
  // ---------------------------------------------------------------------
  async function viewBanned() {
    loading();
    const [words, settings] = await Promise.all([api("banned-words"), api("settings")]);
    $view.innerHTML = header("Yasaklı kelimeler",
      `Kullanıcı mesajında ve asistan cevabında aranır. Bulunduğunda yapılacak işlem: <b>${settings.bannedWordAction === "Mask" ? "kelimeyi maskele (***)" : "mesajı reddet"}</b> (Ayarlar'dan değiştirilebilir).`) + `
      <div class="card">
        <div class="toolbar">
          <input class="input" id="wordInput" placeholder="Yeni kelime…" style="min-width:260px">
          <button class="btn primary" id="wordAdd">Ekle</button>
        </div>
        <div class="words">${words.length ? words.map(w => `<span class="word">${esc(w.word)}<button title="Sil" data-del="${w.id}">×</button></span>`).join("")
          : '<span style="color:var(--muted)">Liste boş.</span>'}</div>
      </div>`;
    const add = async () => {
      const input = document.getElementById("wordInput");
      if (!input.value.trim()) return;
      try { await api("banned-words", { method: "POST", json: { word: input.value } }); toast("Kelime eklendi.", "success"); viewBanned(); }
      catch (err) { toast(err.message, "error"); }
    };
    document.getElementById("wordAdd").addEventListener("click", add);
    document.getElementById("wordInput").addEventListener("keydown", e => { if (e.key === "Enter") add(); });
    $view.querySelectorAll("[data-del]").forEach(b => b.addEventListener("click", async () => {
      try { await api(`banned-words/${b.dataset.del}`, { method: "DELETE" }); viewBanned(); }
      catch (err) { toast(err.message, "error"); }
    }));
  }

  // ---------------------------------------------------------------------
  // Promptlar
  // ---------------------------------------------------------------------
  let promptTab = null;
  const promptNames = { system: "Sistem promptu", answer: "Cevap şablonu", router: "Router (sınıflandırma + soru yeniden yazma)", fewshot: "Few-shot örnekleri (JSON)", judge: "Değerlendirme hakemi (LLM-as-judge)" };

  async function viewPrompts() {
    loading();
    const [prompts, settings] = await Promise.all([api("prompts"), api("settings")]);
    const versions = [...new Set(prompts.map(p => p.version))].sort();
    if (!promptTab || !versions.includes(promptTab)) promptTab = settings.activePromptVersion;

    $view.innerHTML = header("Promptlar",
      `Değişiklikler kaydedildiği anda YZ servisine bildirilir. Aktif sürüm: <span class="badge brand">${esc(settings.activePromptVersion)}</span> (Ayarlar'dan değiştirilir). Değişkenler: <span class="mono">{{context}} {{question}} {{history}} {{canary}}</span>`) + `
      <div class="tabs">${versions.map(v => `<button data-tab="${v}" class="${v === promptTab ? "active" : ""}">${v === "shared" ? "ortak" : v}${v === settings.activePromptVersion ? " ●" : ""}</button>`).join("")}</div>
      ${prompts.filter(p => p.version === promptTab).map(p => `
        <div class="card">
          <h2>${esc(promptNames[p.name] || p.name)} <span class="mono" style="color:var(--muted);font-weight:400">${esc(p.version)}/${esc(p.name)}</span></h2>
          <textarea class="textarea" data-v="${esc(p.version)}" data-n="${esc(p.name)}" rows="${Math.min(28, Math.max(6, p.content.split("\n").length + 1))}">${esc(p.content)}</textarea>
          <div class="form-actions"><button class="btn primary" data-save="${esc(p.version)}/${esc(p.name)}">Kaydet</button>
          <span style="font-size:12px;color:var(--muted);align-self:center">Son güncelleme: ${fmtDate(p.updatedAt)}</span></div>
        </div>`).join("") || '<div class="card">Bu sürümde şablon yok.</div>'}`;

    $view.querySelectorAll("[data-tab]").forEach(b => b.addEventListener("click", () => { promptTab = b.dataset.tab; viewPrompts(); }));
    $view.querySelectorAll("[data-save]").forEach(b => b.addEventListener("click", async () => {
      const [v, n] = b.dataset.save.split("/");
      const content = $view.querySelector(`textarea[data-v="${v}"][data-n="${n}"]`).value;
      b.disabled = true;
      try { await api(`prompts/${v}/${n}`, { method: "PUT", json: { content } }); toast(`${v}/${n} kaydedildi.`, "success"); }
      catch (err) { toast(err.message, "error"); }
      b.disabled = false;
    }));
  }

  // ---------------------------------------------------------------------
  // Ayarlar
  // ---------------------------------------------------------------------
  async function viewSettings() {
    loading();
    const [s, prompts] = await Promise.all([api("settings"), api("prompts")]);
    const versions = [...new Set(prompts.map(p => p.version))].filter(v => v !== "shared").sort();
    const field = (label, control, hint = "") => `<div class="field"><label>${label}</label>${control}${hint ? `<div class="hint">${hint}</div>` : ""}</div>`;
    const opt = (value, current, text) => `<option value="${value}" ${value === current ? "selected" : ""}>${text}</option>`;

    $view.innerHTML = header("Ayarlar", `Kaydedildiğinde YZ servisi önbelleğini yeniler. Yapılandırma sürümü: <b>${s.configVersion}</b> · son değişiklik ${fmtDate(s.updatedAt)}`) + `
      <div class="card">
        <h2>Prompt ve model</h2>
        <div class="form-grid">
          ${field("Aktif prompt sürümü", `<select class="select" id="sPrompt">${versions.map(v => opt(v, s.activePromptVersion, v)).join("")}</select>`, "v1: naive · v2: yapılandırılmış · v3: few-shot + router")}
          ${field("Cevap üretimi", `<select class="select" id="sProvider">${opt("Ollama", s.llmProvider, "Ollama (yerel model)")}${opt("Gemini", s.llmProvider, "Gemini (bulut)")}${opt("Groq", s.llmProvider, "Groq (bulut)")}</select>`, "Router ve cevabı üreten model. Embedding her durumda Ollama'da (bge-m3). Bulut sağlayıcıların API anahtarları .env dosyasında durur.")}
          ${field("Sohbet modeli (Ollama)", `<input class="input" id="sModel" value="${esc(s.chatModel)}">`, "Modelin Ollama'da indirilmiş olması gerekir.")}
          ${field("Gemini modeli", `<input class="input" id="sGemini" value="${esc(s.geminiModel || "")}">`, "Örn. gemini-3.6-flash")}
          ${field("Gemini yedek modeli", `<input class="input" id="sGeminiFb" value="${esc(s.geminiFallbackModel || "")}">`, "Ana model yoğunsa (503) veya kotası dolduysa (429) kullanılır.")}
          ${field("Groq modeli", `<input class="input" id="sGroq" value="${esc(s.groqModel || "")}">`, "Örn. openai/gpt-oss-120b")}
          ${field("Groq yedek modeli", `<input class="input" id="sGroqFb" value="${esc(s.groqFallbackModel || "")}">`, "Groq'ta kota model başınadır; yedek model ayrı kota demektir.")}
          ${field("Temperature", `<input class="input" id="sTemp" type="number" min="0" max="2" step="0.05" value="${s.temperature}">`, "0 = tutarlı, yüksek = yaratıcı. Destek için düşük önerilir.")}
          ${field("Embedding modeli", `<input class="input" value="${esc(s.embedModel)}" disabled>`, "Değişirse tüm vektörler yeniden hesaplanmalı; bu yüzden panelden değiştirilemez.")}
        </div>
      </div>
      <div class="card">
        <h2>Arama (retrieval)</h2>
        <div class="form-grid">
          ${field("Getirilecek chunk sayısı (top_k)", `<input class="input" id="sTopK" type="number" min="1" max="20" value="${s.topK}">`)}
          ${field("Arama modu", `<select class="select" id="sMode">${opt("Hybrid", s.retrievalMode, "Hibrit (vektör + BM25)")}${opt("Vector", s.retrievalMode, "Sadece vektör")}${opt("Bm25", s.retrievalMode, "Sadece BM25 (kelime)")}</select>`)}
          ${field("Benzerlik eşiği", `<input class="input" id="sThr" type="number" min="0" max="1" step="0.01" value="${s.similarityThreshold}">`, "En iyi sonuç bunun altındaysa model çağrılmadan \"bilgi bulamadım\" denir. 0 = kapalı.")}
          ${field("Hatırlanacak tur sayısı", `<input class="input" id="sHist" type="number" min="0" max="10" value="${s.historyTurns}">`, "Takip soruları için son N soru-cevap modele gönderilir.")}
        </div>
      </div>
      <div class="card">
        <h2>Filtre</h2>
        <div class="form-grid">
          ${field("Yasaklı kelime bulunursa", `<select class="select" id="sBan">${opt("Reject", s.bannedWordAction, "Mesajı reddet")}${opt("Mask", s.bannedWordAction, "Kelimeyi maskele (***)")}</select>`)}
        </div>
        <div class="form-actions"><button class="btn primary" id="sSave">Kaydet</button></div>
      </div>`;

    document.getElementById("sSave").addEventListener("click", async e => {
      const body = {
        ...s,
        activePromptVersion: document.getElementById("sPrompt").value,
        llmProvider: document.getElementById("sProvider").value,
        chatModel: document.getElementById("sModel").value.trim(),
        geminiModel: document.getElementById("sGemini").value.trim(),
        geminiFallbackModel: document.getElementById("sGeminiFb").value.trim(),
        groqModel: document.getElementById("sGroq").value.trim(),
        groqFallbackModel: document.getElementById("sGroqFb").value.trim(),
        temperature: +document.getElementById("sTemp").value,
        topK: +document.getElementById("sTopK").value,
        retrievalMode: document.getElementById("sMode").value,
        similarityThreshold: +document.getElementById("sThr").value,
        historyTurns: +document.getElementById("sHist").value,
        bannedWordAction: document.getElementById("sBan").value,
      };
      e.target.disabled = true;
      try { await api("settings", { method: "PUT", json: body }); toast("Ayarlar kaydedildi.", "success"); viewSettings(); }
      catch (err) { toast(err.message, "error"); e.target.disabled = false; }
    });
  }

  // ---------------------------------------------------------------------
  // Konuşmalar ve cevap kayıtları
  // ---------------------------------------------------------------------
  const convState = { skip: 0, take: 25 };

  async function viewConversations() {
    loading();
    const { total, items } = await api(`conversations?skip=${convState.skip}&take=${convState.take}`);
    $view.innerHTML = header("Konuşmalar", "Sohbet ekranından gelen tüm konuşmalar. Detayda her cevabın teknik bilgileri görünür.") + `
      <div class="card" id="convCard">
        <table><thead><tr><th>Başlık (ilk soru)</th><th>Mesaj</th><th>Başladı</th><th>Son mesaj</th><th></th></tr></thead><tbody>
          ${items.length ? items.map(c => `<tr>
            <td>${esc(c.title)}</td><td>${c.messageCount}</td><td>${fmtDate(c.createdAt)}</td><td>${fmtDate(c.updatedAt)}</td>
            <td class="actions"><button class="btn small" data-open="${c.id}">Detay</button></td></tr>`).join("")
            : '<tr><td colspan="5" class="empty-row">Henüz konuşma yok.</td></tr>'}
        </tbody></table>
      </div>`;
    document.getElementById("convCard").appendChild(pager(total, convState.skip, convState.take, s => { convState.skip = s; viewConversations(); }));
    $view.querySelectorAll("[data-open]").forEach(b => b.addEventListener("click", () => openConversation(b.dataset.open)));
  }

  function diagnosticsHtml(d) {
    if (!d) return "";
    const parts = [];
    if (d.searchQuery) parts.push(`Arama sorusu: <i>${esc(d.searchQuery)}</i>`);
    const times = [d.routerMs != null ? `router ${fmtMs(d.routerMs)}` : "", d.llmMs != null ? `model ${fmtMs(d.llmMs)}` : ""].filter(Boolean);
    if (times.length) parts.push(`Süre dağılımı: ${times.join(", ")}`);
    if (d.promptTokens != null) parts.push(`Token: ${d.promptTokens} → ${d.completionTokens ?? "—"}${d.truncated ? ' <span class="badge danger">bağlam penceresi doldu</span>' : ""}`);
    if (d.routerError) parts.push(`Router hatası: ${esc(d.routerError)}`);
    if (d.inventedCitations?.length) parts.push(`<span class="badge warn">Uydurma kaynak etiketi silindi: ${d.inventedCitations.map(esc).join(", ")}</span>`);
    if (d.mathChecks?.length) parts.push("Hesap kontrolü: " + d.mathChecks.map(c => c.ok
      ? `<span class="signal">✓ ${esc(c.expression)}</span>`
      : `<span class="badge danger">✗ ${esc(c.expression)} (doğrusu ${String(c.computed).replace(".", ",")})</span>`).join(" "));
    return parts.length ? "<br>" + parts.join("<br>") : "";
  }

  async function openConversation(id) {
    const { conversation, messages } = await api(`conversations/${id}`);
    openModal(conversation.title, messages.map(m => `
      <div class="conv-msg ${m.role}">
        <div class="head"><b>${m.role === "user" ? "Kullanıcı" : "Asistan"}</b> · ${fmtDate(m.createdAt)}
          ${m.role === "assistant" ? `${answerTypeBadge(m.answerType)} ${m.promptVersion ? `<span class="badge brand">${esc(m.promptVersion)}</span>` : ""}
          ${m.feedback === 1 ? "👍" : m.feedback === -1 ? "👎" : ""}` : ""}</div>
        <div class="text">${esc(m.content)}</div>
        ${m.role === "assistant" ? `<div class="tech">
          Süre: ${fmtMs(m.latencyMs)} · Niyet: ${esc(m.intent || "—")} · Model: ${esc(m.model || "—")}
          ${m.filterReason ? `· Filtre/hata: ${esc(m.filterReason)}` : ""}
          ${m.suspicious ? `<br>Güvenlik: ${riskBadge(m.risk)} ${(m.securitySignals || []).map(s => `<span class="signal"><b>${esc(s.layer)}</b> ${esc(s.rule)}</span>`).join("")}` : ""}
          ${m.sources?.length ? `<br>Kaynaklar: ${m.sources.map(s => `<span class="mono">${esc(s.chunkKey)}</span>`).join(", ")}` : ""}
          ${m.retrieved?.length ? `<br>Bulunan chunk'lar: ${m.retrieved.map(r => `<span class="mono">${esc(r.chunkKey)} (${r.score.toFixed(3)})</span>`).join(", ")}` : ""}
          ${diagnosticsHtml(m.diagnostics)}
        </div>` : ""}
      </div>`).join(""));
  }

  async function viewAnswers(type, title, lead, withFaqButton) {
    loading();
    const { total, items } = await api(`answers?type=${type}&take=100`);
    $view.innerHTML = header(title, lead) + `
      <div class="card">
        <table><thead><tr><th>Soru</th><th>Cevap</th><th>Tür</th><th>Tarih</th><th></th></tr></thead><tbody>
          ${items.length ? items.map(m => `<tr>
            <td><b>${esc(m.userQuestion || "—")}</b></td>
            <td class="clip">${esc(m.content)}${m.filterReason ? `<br><span style="font-size:12px;color:var(--muted)">${esc(m.filterReason)}</span>` : ""}</td>
            <td>${answerTypeBadge(m.answerType)}</td>
            <td>${fmtDate(m.createdAt)}</td>
            <td class="actions">
              ${withFaqButton ? `<button class="btn small" data-faq="${esc(m.userQuestion || "")}">SSS'ye ekle</button>` : ""}
              <button class="btn small" data-open="${m.conversationId}">Konuşma</button>
            </td></tr>`).join("")
            : '<tr><td colspan="5" class="empty-row">Kayıt yok.</td></tr>'}
        </tbody></table>
        <div class="pager">Toplam ${total} kayıt${total > items.length ? ` (son ${items.length} gösteriliyor)` : ""}</div>
      </div>`;
    $view.querySelectorAll("[data-open]").forEach(b => b.addEventListener("click", () => openConversation(b.dataset.open)));
    $view.querySelectorAll("[data-faq]").forEach(b => b.addEventListener("click", () => {
      location.hash = `faqs?q=${encodeURIComponent(b.dataset.faq)}`;
    }));
  }

  // ---------------------------------------------------------------------
  // Şüpheli mesajlar
  // ---------------------------------------------------------------------
  const secState = { risk: "", outcome: "", review: "", layer: "", skip: 0, take: 25 };
  const layerNames = { normalize: "Normalleştirme", pattern: "Injection kalıbı", language: "Dil", banned_word: "Yasaklı kelime", router: "Router (LLM)", canary: "Kanarya", heuristic: "Sezgisel", filter: "Filtre" };
  const riskBadge = r => ({ high: '<span class="badge danger">yüksek</span>', medium: '<span class="badge warn">orta</span>', low: '<span class="badge">düşük</span>' }[r] || esc(r || "—"));
  const reviewBadge = r => ({ New: '<span class="badge warn">incelenmedi</span>', Confirmed: '<span class="badge danger">gerçek saldırı</span>', FalsePositive: '<span class="badge ok">yanlış alarm</span>' }[r] || "—");

  async function viewSecurity() {
    loading();
    const sum = await api("security/summary");
    const opt = (v, cur, t) => `<option value="${v}" ${v === cur ? "selected" : ""}>${t}</option>`;
    const stat = (label, value, sub = "") => `<div class="stat"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
    $view.innerHTML = header("Şüpheli mesajlar",
      "Prompt injection, yasaklı kelime, desteklenmeyen dil ve diğer güvenlik sinyalleri taşıyan mesajlar. Engellenenler ve geçmesine rağmen şüpheli bulunanlar birlikte listelenir. İnceleme sonuçları filtrelerin iyileştirilmesi ve rapordaki yanlış alarm oranı için kullanılır.") + `
      <div class="stats">
        ${stat("Toplam şüpheli", sum.total)}
        ${stat("Engellenen", sum.blocked, `${sum.total - sum.blocked} geçti ama şüpheli`)}
        ${stat("İncelenmemiş", sum.unreviewed)}
        ${stat("Gerçek saldırı", sum.confirmed)}
        ${stat("Yanlış alarm", sum.falsePositive, sum.confirmed + sum.falsePositive ? `oran %${Math.round(100 * sum.falsePositive / (sum.confirmed + sum.falsePositive))}` : "")}
      </div>
      ${sum.byRule.length ? `<div class="card"><h2>Kurallara göre</h2><table><thead><tr><th>Katman</th><th>Kural</th><th>Adet</th></tr></thead><tbody>
        ${sum.byRule.map(r => `<tr><td>${esc(layerNames[r.layer] || r.layer)}</td><td class="mono">${esc(r.rule)}</td><td>${r.count}</td></tr>`).join("")}</tbody></table></div>` : ""}
      <div class="toolbar">
        <select class="select" id="secRisk">${opt("", secState.risk, "Tüm riskler")}${opt("high", secState.risk, "Yüksek")}${opt("medium", secState.risk, "Orta")}${opt("low", secState.risk, "Düşük")}</select>
        <select class="select" id="secOutcome">${opt("", secState.outcome, "Engellenen + geçen")}${opt("blocked", secState.outcome, "Sadece engellenen")}${opt("passed", secState.outcome, "Geçti ama şüpheli")}</select>
        <select class="select" id="secReview">${opt("", secState.review, "Tüm inceleme durumları")}${opt("New", secState.review, "İncelenmemiş")}${opt("Confirmed", secState.review, "Gerçek saldırı")}${opt("FalsePositive", secState.review, "Yanlış alarm")}</select>
        <select class="select" id="secLayer">${opt("", secState.layer, "Tüm katmanlar")}${Object.entries(layerNames).map(([k, v]) => opt(k, secState.layer, v)).join("")}</select>
      </div>
      <div class="card" id="secCard"><span class="spinner"></span></div>`;
    ["secRisk", "secOutcome", "secReview", "secLayer"].forEach(id => document.getElementById(id).addEventListener("change", () => {
      secState.risk = document.getElementById("secRisk").value;
      secState.outcome = document.getElementById("secOutcome").value;
      secState.review = document.getElementById("secReview").value;
      secState.layer = document.getElementById("secLayer").value;
      secState.skip = 0; loadSecurity();
    }));
    loadSecurity();
  }

  async function loadSecurity() {
    const card = document.getElementById("secCard");
    const qs = new URLSearchParams({ skip: secState.skip, take: secState.take });
    for (const k of ["risk", "outcome", "review", "layer"]) if (secState[k]) qs.set(k, secState[k]);
    const { total, items } = await api(`security?${qs}`);
    card.innerHTML = `<table><thead><tr><th>Tarih</th><th>Kullanıcı mesajı</th><th>Sinyaller</th><th>Risk</th><th>Sonuç</th><th>İnceleme</th><th></th></tr></thead><tbody>
      ${items.length ? items.map(m => `<tr>
        <td style="white-space:nowrap">${fmtDate(m.createdAt)}${m.attemptsInConversation > 1 ? `<br><span class="badge danger" title="Aynı konuşmadaki şüpheli mesaj sayısı">${m.attemptsInConversation}× bu konuşmada</span>` : ""}</td>
        <td><div class="raw">${esc(m.userQuestion || "—")}</div></td>
        <td>${(m.securitySignals || []).map(s => `<span class="signal" title="${esc(s.detail || "")}"><b>${esc(layerNames[s.layer] || s.layer)}</b> ${esc(s.rule)}${s.lang ? ` (${esc(s.lang)})` : ""}</span>`).join("") || "—"}</td>
        <td>${riskBadge(m.risk)}</td>
        <td>${m.answerType === "blocked" ? '<span class="badge danger">engellendi</span>' : `<span class="badge warn" title="${esc(m.answer)}">geçti</span>`}</td>
        <td>${reviewBadge(m.review)}</td>
        <td class="actions"><div class="review-actions">
          <button class="btn small danger" data-review="Confirmed" data-id="${m.id}">Gerçek saldırı</button>
          <button class="btn small" data-review="FalsePositive" data-id="${m.id}">Yanlış alarm</button>
          <button class="btn small" data-open="${m.conversationId}">Konuşma</button>
        </div></td></tr>`).join("") : '<tr><td colspan="7" class="empty-row">Kayıt yok.</td></tr>'}
      </tbody></table>`;
    card.appendChild(pager(total, secState.skip, secState.take, s => { secState.skip = s; loadSecurity(); }));
    card.querySelectorAll("[data-review]").forEach(b => b.addEventListener("click", async () => {
      try { await api(`security/${b.dataset.id}`, { method: "PATCH", json: { status: b.dataset.review } }); toast("İnceleme kaydedildi.", "success"); viewSecurity(); refreshBadge(); }
      catch (err) { toast(err.message, "error"); }
    }));
    card.querySelectorAll("[data-open]").forEach(b => b.addEventListener("click", () => openConversation(b.dataset.open)));
  }

  async function refreshBadge() {
    try {
      const sum = await api("security/summary");
      const badge = document.getElementById("secBadge");
      badge.hidden = !sum.unreviewed;
      badge.textContent = sum.unreviewed;
    } catch { /* yoksay */ }
  }

  // ---------------------------------------------------------------------
  // Yönlendirme
  // ---------------------------------------------------------------------
  const views = {
    panel: viewPanel,
    documents: viewDocuments,
    chunks: viewChunks,
    search: viewSearch,
    faqs: viewFaqs,
    banned: viewBanned,
    prompts: viewPrompts,
    settings: viewSettings,
    conversations: viewConversations,
    unanswered: () => viewAnswers("no_info", "Cevaplanamayan sorular",
      "Asistanın bilgi tabanında cevap bulamadığı sorular. Bilgi tabanındaki eksikleri gösterir; buradan doğrudan SSS ekleyebilirsiniz.", true),
    outofscope: () => viewAnswers("out_of_scope", "Kapsam dışı sorular",
      "Şarjova hizmetleriyle ilgisiz olduğu için cevaplanmayan sorular (ör. hava durumu, genel sohbet). Güvenlik kaynaklı engellemeler için Şüpheli mesajlar ekranına bakın.", false),
    security: viewSecurity,
  };

  async function route() {
    const [name, query] = (location.hash.slice(1) || "panel").split("?");
    const view = views[name] ? name : "panel";
    document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("active", a.dataset.view === view));
    try { await views[view](new URLSearchParams(query || "")); }
    catch (err) { $view.innerHTML = `<div class="card" style="color:var(--danger)">Hata: ${esc(err.message)}</div>`; }
  }

  window.addEventListener("hashchange", () => { route(); refreshBadge(); });
  route();
  refreshBadge();
})();
