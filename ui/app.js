// Legal Document Assistant - laptop UI. All model work runs on the Colab backend.
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const COLORS = ["#4285f4", "#9b72cb", "#d96570", "#0f9d58", "#f29900", "#12b5cb", "#e8710a", "#7e57c2", "#c2185b", "#00897b"];
const SPARK = `<svg viewBox="0 0 24 24"><path d="M12 2c.6 4.9 4.1 9.4 10 10-5.9.6-9.4 5.1-10 10-.6-4.9-4.1-9.4-10-10 5.9-.6 9.4-5.1 10-10z"/></svg>`;
const CHEV = `<svg viewBox="0 0 24 24" class="chev"><path d="M6 9l6 6 6-6"/></svg>`;
const BULB = `<svg viewBox="0 0 24 24"><path d="M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/></svg>`;

document.body.insertAdjacentHTML("afterbegin", `<svg width="0" height="0" style="position:absolute"><defs>
  <linearGradient id="sparkGrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4285f4"/><stop offset=".55" stop-color="#9b72cb"/><stop offset="1" stop-color="#d96570"/></linearGradient></defs></svg>`);

const DEFAULTS = ["Parties", "Agreement Date", "Expiration Date", "Renewal Term", "Termination for Convenience",
  "Governing Law", "Anti-Assignment", "Non-Compete", "No-Solicit of Employees", "Cap on Liability"];
const EXTRA = ["Effective Date", "Exclusivity", "Liquidated Damages", "Insurance", "Audit Rights",
  "No-Solicit of Customers", "Uncapped Liability", "IP Ownership Assignment"];
const SUGGESTED = ["What is the notice period?", "When does it end?", "Who are the parties?",
  "Is there a limit on liability?", "Deposit kab wapas milega?"];

const S = { text: "", name: "", analysis: null, busy: false, allTypes: [...DEFAULTS, ...EXTRA], showAll: false,
  selected: new Set(DEFAULTS), lang: localStorage.getItem("lang") || "en" };

// ------------------------------------------------------------ backend
function backendUrl() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem("backendOverride") || "null"); } catch {}
  const url = saved && saved.cfg === window.BACKEND_URL ? saved.url : window.BACKEND_URL;
  return (url || "").trim().replace(/\/+$/, "");
}
async function api(path, opts = {}, timeoutMs = 240000) {
  const url = backendUrl();
  if (!url) throw new Error("No backend address set. Click the status at the bottom left and paste the Colab BACKEND_URL.");
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const r = await fetch(url + path, { ...opts, signal: ctrl.signal });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || `Backend error ${r.status}`);
    return body;
  } catch (e) {
    if (e.name === "AbortError") throw new Error("The backend took too long to answer.");
    if (e instanceof TypeError) throw new Error("Cannot reach the Colab backend. Is the notebook still running?");
    throw e;
  } finally { clearTimeout(t); }
}
const post = (path, data) => api(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(data) });

async function checkHealth() {
  const st = $("#status"), tx = $("#statusText");
  try {
    const h = await api("/health", {}, 15000);
    st.className = "status ok"; tx.textContent = `Colab GPU live · ${h.gpu}`;
    if (Array.isArray(h.clause_types)) { S.allTypes = [...new Set([...DEFAULTS, ...EXTRA, ...h.clause_types])]; renderPicks(); }
  } catch {
    st.className = "status down"; tx.textContent = "Backend offline · click to set";
  }
}

// ------------------------------------------------------------ layout: home <-> chat (FLIP animation)
function setHome(home) {
  const comp = $("#composer");
  const before = comp.getBoundingClientRect();
  document.body.classList.toggle("home", home);
  const after = comp.getBoundingClientRect();
  const dy = before.top - after.top;
  if (Math.abs(dy) > 4) {
    comp.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }], { duration: 650, easing: "cubic-bezier(.2,.8,.2,1)" });
  }
  const input = $("#input");
  input.placeholder = home ? "Paste contract text here, or attach a PDF / DOCX / TXT" : "Ask anything about this document…";
  $("#hint").textContent = home ? "Enter to analyze · Shift+Enter for a new line" : "Answers come only from your document";
  autoGrow();
}

// ------------------------------------------------------------ sidebar
function renderPicks() {
  const list = S.showAll ? S.allTypes : [...DEFAULTS, ...EXTRA];
  $("#clausePick").innerHTML = list.map((c) => `<span class="pick ${S.selected.has(c) ? "on" : ""}" data-c="${esc(c)}">${esc(c)}</span>`).join("");
  $("#moreBtn").textContent = S.showAll ? "Show fewer" : `Show all ${S.allTypes.length} clause types`;
  $("#clauseCount").textContent = `(${S.selected.size})`;
}
$("#clausePick").addEventListener("click", (e) => {
  const c = e.target.closest(".pick")?.dataset.c; if (!c) return;
  S.selected.has(c) ? S.selected.delete(c) : S.selected.add(c);
  renderPicks();
  $("#reBtn").hidden = !S.text;
});
$("#moreBtn").addEventListener("click", () => { S.showAll = !S.showAll; renderPicks(); });
$("#clauseToggle").addEventListener("click", () => {
  $("#clauseToggle").classList.toggle("closed"); $("#clausePick").classList.toggle("closed");
});
$("#reBtn").addEventListener("click", () => { $("#reBtn").hidden = true; analyze(); });
$("#menuBtn").addEventListener("click", () => document.body.classList.toggle("sb-collapsed"));
$("#menuBtn2").addEventListener("click", () => document.body.classList.toggle("sb-open"));
$("#main").addEventListener("click", (e) => { if (!e.target.closest("#menuBtn2")) document.body.classList.remove("sb-open"); });

$$("#langSeg button").forEach((b) => b.addEventListener("click", () => setLang(b.dataset.lang)));
function setLang(l) {
  S.lang = l; localStorage.setItem("lang", l);
  $$("#langSeg button").forEach((b) => b.classList.toggle("on", b.dataset.lang === l));
  $$(".clause").forEach((el) => { const m = $(".mean", el); if (m) m.textContent = meaning(el.dataset.ct); });
  const tb = $(".term-box"); if (tb && tb.dataset.i) showTerm(+tb.dataset.i, tb);
}
const meaning = (ct) => { const i = window.CLAUSE_INFO[ct]; return i ? (S.lang === "hi" ? i.hi : i.en) : ""; };

$("#newBtn").addEventListener("click", () => {
  S.text = ""; S.name = ""; S.analysis = null;
  $("#thread").innerHTML = ""; $("#docSection").hidden = true; $("#reBtn").hidden = true;
  $("#input").value = ""; setHome(true); updateSend(); $("#input").focus();
});

// ------------------------------------------------------------ composer
const input = $("#input");
function autoGrow() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 220) + "px"; }
function updateSend() { $("#sendBtn").disabled = S.busy || !input.value.trim(); }
input.addEventListener("input", () => { autoGrow(); updateSend(); });
input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
$("#sendBtn").addEventListener("click", send);

function send() {
  const v = input.value.trim();
  if (!v || S.busy) return;
  input.value = ""; autoGrow(); updateSend();
  if (document.body.classList.contains("home")) startDoc(v, "Pasted text");
  else ask(v);
}

$("#samples").innerHTML = Object.keys(window.SAMPLES).map((k, i) =>
  `<button class="sample" style="animation-delay:${.2 + i * .08}s" data-k="${esc(k)}">📄 ${esc(k)}</button>`).join("");
$("#samples").addEventListener("click", (e) => { const k = e.target.closest(".sample")?.dataset.k; if (k) startDoc(window.SAMPLES[k], `${k} (sample)`); });

$("#askChips").innerHTML = SUGGESTED.map((q) => `<button class="ask-chip" data-q="${esc(q)}">${esc(q)}</button>`).join("");
$("#askChips").addEventListener("click", (e) => { const q = e.target.closest(".ask-chip")?.dataset.q; if (q && !S.busy) ask(q); });

// files: attach button + drag and drop anywhere
$("#attachBtn").addEventListener("click", () => $("#file").click());
$("#file").addEventListener("change", (e) => { readFile(e.target.files[0]); e.target.value = ""; });
let dragDepth = 0;
window.addEventListener("dragenter", (e) => { if ([...e.dataTransfer.types].includes("Files")) { dragDepth++; $("#dropOverlay").classList.add("show"); } });
window.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("#dropOverlay").classList.remove("show"); } });
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault(); dragDepth = 0; $("#dropOverlay").classList.remove("show");
  if (e.dataTransfer.files[0]) readFile(e.dataTransfer.files[0]);
});

async function readFile(file) {
  if (!file || S.busy) return;
  setBusy(true);
  const wasHome = document.body.classList.contains("home");
  if (wasHome) setHome(false);
  $("#thread").innerHTML = "";
  userFile(file.name, `${(file.size / 1024).toFixed(0)} KB · reading…`);
  const m = aiMsg(`<div class="status-line">Reading <b>${esc(file.name)}</b> on the Colab backend…</div><div class="skeleton"><i></i><i></i><i></i></div>`, true);
  try {
    const fd = new FormData(); fd.append("file", file);
    const r = await api("/parse", { method: "POST", body: fd }, 120000);
    $("#thread").innerHTML = "";
    setBusy(false);
    startDoc(r.text, file.name, true);
  } catch (err) {
    done(m, `<div class="err">${esc(err.message)}</div>`);
    setBusy(false);
    if (wasHome) setTimeout(() => { $("#thread").innerHTML = ""; setHome(true); }, 2600);
  }
}

// ------------------------------------------------------------ messages
function scrollDown() { const t = $("#thread"); requestAnimationFrame(() => t.scrollTo({ top: t.scrollHeight, behavior: "smooth" })); }
function userMsg(html) { $("#thread").insertAdjacentHTML("beforeend", `<div class="msg user">${html}</div>`); scrollDown(); }
function userFile(name, sub) {
  userMsg(`<div class="file-chip"><div class="fi">📄</div><div><b>${esc(name)}</b><small>${esc(sub)}</small></div></div>`);
}
function aiMsg(html, thinking = false) {
  const el = document.createElement("div");
  el.className = "msg ai" + (thinking ? " thinking" : "");
  el.innerHTML = `<div class="avatar">${SPARK}</div><div class="ai-body">${html}</div>`;
  $("#thread").appendChild(el); scrollDown();
  return el;
}
function done(el, html) { el.classList.remove("thinking"); $(".ai-body", el).innerHTML = html; }
function setBusy(b) { S.busy = b; $("#composer").classList.toggle("busy", b); updateSend(); }

// ------------------------------------------------------------ document flow
function startDoc(text, name, fromFile = false) {
  S.text = text; S.name = name; S.analysis = null;
  $("#docSection").hidden = false;
  $("#docName").textContent = name;
  $("#docSub").textContent = `${text.length.toLocaleString()} characters`;
  $("#docBadge").hidden = true; $("#reBtn").hidden = true;
  if (document.body.classList.contains("home")) setHome(false);
  if (!fromFile) $("#thread").innerHTML = "";
  userFile(name, `${text.length.toLocaleString()} characters`);
  analyze();
}

async function analyze() {
  if (!S.text || S.busy) return;
  if (!S.selected.size) { aiMsg(`<div class="err">Select at least one clause type in the sidebar.</div>`); return; }
  setBusy(true);
  const m = aiMsg(`<div class="ai-title">Reading your document</div>
    <div class="status-line" data-s>Finding the document type…</div><div class="skeleton"><i></i><i></i><i></i></div>`, true);
  const t0 = performance.now();
  try {
    const cls = await post("/classify", { text: S.text });
    $("#docBadge").textContent = "🏷️ " + cls.document_type; $("#docBadge").hidden = false;
    $("[data-s]", m).textContent = `It looks like a ${cls.document_type}. Extracting clauses with ClauseQwen…`;
    const ext = await post("/extract", { text: S.text, clause_types: [...S.selected] });
    S.analysis = { cls, ext, wall: (performance.now() - t0) / 1000 };
    done(m, renderAnalysis());
    scrollDown();
  } catch (err) {
    done(m, `<div class="err">${esc(err.message)}</div>`);
  } finally { setBusy(false); input.focus(); }
}

function renderAnalysis() {
  const { cls, ext } = S.analysis;
  const found = ext.clauses.filter((c) => c.present), absent = ext.clauses.filter((c) => !c.present);
  const terms = window.GLOSSARY.map((g, i) => ({ ...g, i })).filter((g) => g.re.test(S.text));
  const clauses = found.map((c, k) => {
    const col = COLORS[k % COLORS.length];
    const quotes = c.quotes.map((q) => `<div class="quote">“${esc(q.text)}”<br>${q.verified
      ? '<span class="badge ok">✓ Found word-for-word in the document</span>'
      : '<span class="badge warn">⚠ Not an exact quote, check the document</span>'}</div>`).join("");
    return `<div class="clause ${k === 0 ? "open" : ""}" data-ct="${esc(c.clause_type)}" style="--c:${col};animation-delay:${k * 60}ms">
      <div class="clause-head"><span class="bar"></span><div><div class="name">${esc(c.clause_type)}</div><div class="mean">${esc(meaning(c.clause_type))}</div></div>${CHEV}</div>
      <div class="clause-body"><div>${quotes}
        ${c.quotes.length ? `<button class="pill-btn" data-explain="${esc(c.quotes.map((q) => q.text).join(" "))}">${BULB}Explain in simple words</button><div class="explain" hidden></div>` : ""}
      </div></div></div>`;
  }).join("");
  return `
    <div class="type-card">
      <div><div class="lbl">Document type</div><div class="val">${esc(cls.document_type)}</div></div>
      <div class="stats">
        <div class="stat"><b>${found.length}/${ext.clauses.length}</b><span>clauses found</span></div>
        <div class="stat"><b>${(cls.seconds + ext.seconds).toFixed(1)}s</b><span>on Colab GPU</span></div>
      </div>
      ${cls.reason ? `<div class="why">${esc(cls.reason)}</div>` : ""}
    </div>
    <div class="sec-title">Key clauses <span class="n">${found.length}</span></div>
    ${clauses || '<div class="note">None of the selected clause types were found.</div>'}
    ${absent.length ? `<div class="sec-title">Not found in this document <span class="n">${absent.length}</span></div>
      <div class="chips">${absent.map((c) => `<span class="chip dim">${esc(c.clause_type)}</span>`).join("")}</div>` : ""}
    ${ext.truncated ? '<div class="note">This document is long, so only the first ~30,000 characters were analysed.</div>' : ""}
    ${terms.length ? `<div class="sec-title">Legal terms in this document <span class="n">${terms.length}</span></div>
      <div class="chips terms">${terms.map((g) => `<span class="chip click" data-term="${g.i}">${esc(g.term)}</span>`).join("")}</div>` : ""}
    <div class="note">Ask a question below, or open <a href="#" data-viewdoc>the highlighted document</a>.</div>`;
}

function showTerm(i, box) {
  const g = window.GLOSSARY[i];
  box.dataset.i = i;
  box.innerHTML = `<b>${esc(g.term)}</b>${esc(S.lang === "hi" ? g.hi : g.en)}
    <div><button class="pill-btn" data-explain="${esc(g.term)}">${BULB}Ask the AI about “${esc(g.term)}”</button><div class="explain" hidden></div></div>`;
}

// delegated clicks inside the thread
$("#thread").addEventListener("click", async (e) => {
  const head = e.target.closest(".clause-head");
  if (head) { head.parentElement.classList.toggle("open"); return; }
  const term = e.target.closest("[data-term]");
  if (term) {
    const wrap = term.parentElement;
    $$(".chip", wrap).forEach((c) => c.classList.toggle("on", c === term));
    let box = wrap.nextElementSibling;
    if (!box || !box.classList.contains("term-box")) { box = document.createElement("div"); box.className = "term-box"; wrap.after(box); }
    showTerm(+term.dataset.term, box);
    return;
  }
  if (e.target.closest("[data-viewdoc]")) { e.preventDefault(); openDoc(); return; }
  const ex = e.target.closest("[data-explain]");
  if (ex) {
    const out = ex.nextElementSibling;
    out.hidden = false; out.innerHTML = `<span class="dots"><span></span><span></span><span></span></span>`;
    ex.disabled = true;
    try {
      const r = await post("/explain", { text: ex.dataset.explain, language: "english" });
      out.innerHTML = esc(r.explanation) + `<span class="src">AI explanation in simple English · Qwen3-1.7B · ${r.seconds}s · can be wrong, read the original too</span>`;
    } catch (err) { out.innerHTML = `<span class="err">${esc(err.message)}</span>`; }
    finally { ex.disabled = false; }
  }
});

// ------------------------------------------------------------ Q&A
async function ask(q) {
  if (!S.text) return;
  userMsg(`<div class="bubble-user">${esc(q)}</div>`);
  setBusy(true);
  const m = aiMsg(`<span class="dots"><span></span><span></span><span></span></span>`, true);
  try {
    const r = await post("/ask", { text: S.text, question: q });
    done(m, `<div class="answer">${esc(r.answer || "No answer.")}</div>
      ${r.evidence ? `<div class="quote">“${esc(r.evidence)}”<br>${r.verified
          ? '<span class="badge ok">✓ This line is in the document</span>'
          : '<span class="badge warn">⚠ Not found word-for-word, check the document</span>'}</div>`
        : '<span class="badge warn">No supporting line in the document</span>'}
      <span class="src">Answered from your document · Qwen3-1.7B · ${r.seconds}s · can be wrong</span>`);
  } catch (err) { done(m, `<div class="err">${esc(err.message)}</div>`); }
  finally { setBusy(false); scrollDown(); input.focus(); }
}

// ------------------------------------------------------------ highlighted document
function openDoc() {
  const text = S.text, marks = [];
  (S.analysis?.ext.clauses.filter((c) => c.present) || []).forEach((c, k) => c.quotes.forEach((q) => {
    const at = text.indexOf(q.text);
    if (at >= 0) marks.push({ at, end: at + q.text.length, c: COLORS[k % COLORS.length], label: c.clause_type });
  }));
  marks.sort((a, b) => a.at - b.at);
  let html = "", pos = 0;
  for (const m of marks) {
    if (m.at < pos) continue;
    html += esc(text.slice(pos, m.at)) + `<mark style="--c:${m.c}" title="${esc(m.label)}">${esc(text.slice(m.at, m.end))}</mark>`;
    pos = m.end;
  }
  $("#docView").innerHTML = html + esc(text.slice(pos));
  $("#docDialog").showModal();
}
$("#viewDocBtn").addEventListener("click", openDoc);
$$("[data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

// ------------------------------------------------------------ settings
$("#status").addEventListener("click", () => { $("#urlIn").value = backendUrl(); $("#settings").showModal(); });
$("#saveUrl").addEventListener("click", () => {
  const v = $("#urlIn").value.trim();
  if (v) localStorage.setItem("backendOverride", JSON.stringify({ url: v, cfg: window.BACKEND_URL }));
  else localStorage.removeItem("backendOverride");
  setTimeout(checkHealth, 50);
});

renderPicks(); setLang(S.lang); updateSend(); checkHealth(); input.focus();
setInterval(checkHealth, 60000);
