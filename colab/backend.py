# Legal Document Assistant - model backend that runs on Google Colab (GPU).
# The UI runs on the laptop (ui/index.html) and calls this API through a Cloudflare quick tunnel.
#
# One model does all three jobs:
#   * ClauseQwen LoRA ON  -> clause extraction        (AaronTekle/ClauseQwen on Qwen/Qwen3-1.7B)
#   * LoRA OFF (plain Qwen3-1.7B) -> document type + plain-language explanations
#
# In Colab:   import backend; backend.start()      (load model, API, tunnel; prints BACKEND_URL)
#             backend.monitor()                    (live request table; runs until POST /monitor/stop)
import datetime, html, io, json, re, subprocess, threading, time, os

import torch
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

BASE_ID = "Qwen/Qwen3-1.7B"
ADAPTER_ID, ADAPTER_SUB = "AaronTekle/ClauseQwen", "legal-qwen3-1.7b-qlora"
PORT = 8008
CHUNK_CHARS = 6000      # ~1.5k tokens per chunk, close to the contract excerpts ClauseQwen was evaluated on
MAX_CHUNKS = 5          # longer documents: only the first 30k characters are analysed
BATCH = 8               # prompts generated together on the GPU

DOC_TYPES = ["Rent / Lease Agreement", "Non-Disclosure Agreement (NDA)", "Employment Agreement",
             "Service Agreement", "Sale / Purchase Agreement", "Loan Agreement",
             "Partnership Agreement", "License Agreement", "Other"]

CUAD_TYPES = ["Document Name", "Parties", "Agreement Date", "Effective Date", "Expiration Date",
    "Renewal Term", "Notice Period to Terminate Renewal", "Governing Law", "Most Favored Nation",
    "Non-Compete", "Exclusivity", "No-Solicit of Customers", "Competitive Restriction Exception",
    "No-Solicit of Employees", "Non-Disparagement", "Termination for Convenience", "Rofr/Rofo/Rofn",
    "Change of Control", "Anti-Assignment", "Revenue/Profit Sharing", "Price", "Minimum Commitment",
    "Volume Restriction", "IP Ownership Assignment", "Joint IP Ownership", "License Grant",
    "Non-Transferable License", "Affiliate License-Licensor", "Affiliate License-Licensee",
    "Unlimited/All-You-Can-Eat-License", "Irrevocable or Perpetual License", "Source Code Escrow",
    "Post-Termination Services", "Audit Rights", "Uncapped Liability", "Cap on Liability",
    "Liquidated Damages", "Warranty Duration", "Insurance", "Covenant Not to Sue",
    "Third Party Beneficiary"]
DEFAULT_CLAUSES = ["Parties", "Agreement Date", "Expiration Date", "Renewal Term",
    "Termination for Convenience", "Governing Law", "Anti-Assignment", "Non-Compete",
    "No-Solicit of Employees", "Cap on Liability"]

tok = model = None
gpu_lock = threading.Lock()
LOG = []                     # recent requests, shown live in the Colab cell
_dash = None
TUNNEL_URL = None


# ---------------------------------------------------------------- model
def load():
    global tok, model
    if model is not None:
        return
    tok = AutoTokenizer.from_pretrained(ADAPTER_ID, subfolder=ADAPTER_SUB)
    tok.padding_side = "left"
    base = AutoModelForCausalLM.from_pretrained(BASE_ID, dtype=torch.float16, device_map="cuda")
    model = PeftModel.from_pretrained(base, ADAPTER_ID, subfolder=ADAPTER_SUB).eval()


def generate(prompts, system, adapter=True, max_new=400, **gen):
    texts = [tok.apply_chat_template([{"role": "system", "content": system},
                                      {"role": "user", "content": p}],
                                     add_generation_prompt=True, enable_thinking=False, tokenize=False)
             for p in prompts]
    outs = []
    with gpu_lock:
        for i in range(0, len(texts), BATCH):
            enc = tok(texts[i:i + BATCH], return_tensors="pt", padding=True).to("cuda")
            kw = dict(max_new_tokens=max_new, do_sample=False, pad_token_id=tok.pad_token_id, **gen)
            with torch.inference_mode():
                if adapter:
                    g = model.generate(**enc, **kw)
                else:
                    with model.disable_adapter():
                        g = model.generate(**enc, **kw)
            outs += tok.batch_decode(g[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
    return outs


def parse_json(t):
    t = (t or "").strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        a, b = t.find("{"), t.rfind("}")
        try:
            return json.loads(t[a:b + 1]) if 0 <= a < b else None
        except json.JSONDecodeError:
            return None


def norm(s):
    return " ".join(str(s).split()).lower()


# ---------------------------------------------------------------- tasks
CLAUSE_SYS = "You are a legal contract analysis assistant. Reply with JSON only."

def extract_prompt(clause_type, contract):
    # ClauseQwen's author did not publish the training prompt; this one matches the model's output format.
    return ("Task: cuad_clause_extraction\n"
            f"Clause type: {clause_type}\n"
            "Decide whether this clause type is present in the contract and extract the relevant language verbatim.\n"
            'Return JSON with keys "task", "clause_type", "present", "extracted_language".\n\n'
            f"CONTRACT:\n{contract}")


def chunks_of(text):
    text = text.strip()
    parts, i = [], 0
    while i < len(text) and len(parts) < MAX_CHUNKS:
        j = min(len(text), i + CHUNK_CHARS)
        if j < len(text):                        # cut at a paragraph or sentence end when possible
            k = max(text.rfind("\n", i + CHUNK_CHARS // 2, j), text.rfind(". ", i + CHUNK_CHARS // 2, j))
            j = k + 1 if k > i else j
        parts.append(text[i:j])
        i = j
    return parts, i < len(text)


def extract(text, clause_types):
    parts, truncated = chunks_of(text)
    jobs = [(ct, p) for p in parts for ct in clause_types]
    raw = generate([extract_prompt(ct, p) for ct, p in jobs], CLAUSE_SYS, adapter=True, max_new=350)
    res = {ct: {"clause_type": ct, "present": False, "quotes": []} for ct in clause_types}
    whole = norm(text)
    for (ct, _), r in zip(jobs, raw):
        pred = parse_json(r) or {}
        present = pred.get("present") is True or str(pred.get("present")).lower() == "true"
        q = pred.get("extracted_language") or []
        q = [q] if isinstance(q, str) else list(q)
        if present:
            res[ct]["present"] = True
            for s in q:
                s = str(s).strip()
                if s and all(norm(s) != norm(x["text"]) for x in res[ct]["quotes"]):
                    res[ct]["quotes"].append({"text": s, "verified": norm(s) in whole})
    return {"clauses": list(res.values()), "chunks": len(parts), "truncated": truncated}


def classify(text):
    opts = "\n".join(f"- {t}" for t in DOC_TYPES)
    p = ("Classify this legal document into exactly one of these types:\n" + opts +
         '\n\nReturn JSON: {"document_type": "<one type from the list>", "reason": "<one short sentence>"}'
         f"\n\nDOCUMENT:\n{text.strip()[:4000]}")
    pred = parse_json(generate([p], "You are a legal document classifier. Reply with JSON only.",
                               adapter=False, max_new=120)[0]) or {}
    got = norm(pred.get("document_type", ""))
    match = next((t for t in DOC_TYPES if norm(t) == got), None) or \
        next((t for t in DOC_TYPES if got and (got in norm(t) or norm(t).split(" (")[0] in got)), "Other")
    return {"document_type": match, "reason": pred.get("reason", "")}


EXPLAIN_SYS = ("You explain legal language to ordinary people in India. You are not a lawyer and you "
               "do not give legal advice. Only explain what the text says.")
# Hinglish was tried and the 1.7B model produced broken, wrong text, so AI explanations are English only.
# Hinglish meanings in the UI come from a hand-written glossary (ui/glossary.js).
LANG = {"english": "simple English"}

def explain(text, language):
    p = (f"Explain the following legal text in {LANG.get(language, LANG['english'])} for someone with no "
         "legal background. Use 3 to 5 short sentences, then give one everyday example. "
         "Do not add facts that are not in the text.\n\nTEXT:\n" + text.strip()[:3000])
    out = generate([p], EXPLAIN_SYS, adapter=False, max_new=320, repetition_penalty=1.1)[0]
    return {"explanation": out.strip()}


ASK_SYS = ("You answer questions about a legal document using only that document. If the answer is "
           "not in the document, say that the document does not say. You do not give legal advice. "
           "Reply with JSON only.")
ASK_CHARS = 8000

def relevant_part(text, question):
    """Short documents go in whole. Long ones: keep the lines that share the most words with the question."""
    text = text.strip()
    if len(text) <= ASK_CHARS:
        return text
    words = {w for w in re.findall(r"[a-z]{4,}", question.lower())}
    lines = [l for l in text.splitlines() if l.strip()]
    ranked = sorted(range(len(lines)), key=lambda i: -len(words & set(re.findall(r"[a-z]{4,}", lines[i].lower()))))
    keep, size = set(), 0
    for i in ranked:
        if size + len(lines[i]) > ASK_CHARS:
            break
        keep.add(i); size += len(lines[i]) + 1
    return "\n".join(lines[i] for i in sorted(keep))


def ask(text, question):
    p = ('Return JSON: {"answer": "<short answer in simple English>", "evidence": "<the exact sentence from '
         'the document that supports the answer, copied word for word, or an empty string if the document '
         'does not say>"}\n\n'
         f"DOCUMENT:\n{relevant_part(text, question)}\n\nQUESTION: {question.strip()[:500]}")
    raw = generate([p], ASK_SYS, adapter=False, max_new=250)[0]
    pred = parse_json(raw) or {"answer": raw.strip(), "evidence": ""}
    ev = str(pred.get("evidence") or "").strip()
    return {"answer": str(pred.get("answer") or "").strip(), "evidence": ev,
            "verified": bool(ev) and norm(ev) in norm(text)}


# ---------------------------------------------------------------- file reading
def read_upload(name, data):
    n = (name or "").lower()
    if n.endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(data)).pages)
    if n.endswith(".docx"):
        import docx
        return "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    return data.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- API
app = FastAPI(title="Legal Document Assistant backend")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class TextIn(BaseModel):
    text: str

class ExtractIn(BaseModel):
    text: str
    clause_types: list[str] = DEFAULT_CLAUSES

class ExplainIn(BaseModel):
    text: str
    language: str = "english"

class AskIn(BaseModel):
    text: str
    question: str


@app.middleware("http")
async def live_log(request: Request, call_next):
    t0 = time.time()
    resp = await call_next(request)
    if request.method != "OPTIONS":
        LOG.insert(0, (datetime.datetime.now().strftime("%H:%M:%S"), request.method, request.url.path,
                       resp.status_code, time.time() - t0))
        del LOG[30:]
    return resp


@app.get("/health")
def health():
    return {"status": "ok", "gpu": torch.cuda.get_device_name(0), "model": f"{ADAPTER_ID} on {BASE_ID}",
            "doc_types": DOC_TYPES, "clause_types": CUAD_TYPES, "default_clauses": DEFAULT_CLAUSES}

@app.post("/parse")
async def parse_file(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 15_000_000:
        raise HTTPException(413, "File too large (max 15 MB)")
    try:
        text = read_upload(file.filename, data)
    except Exception as e:
        raise HTTPException(400, f"Could not read the file: {e}")
    if not text.strip():
        raise HTTPException(400, "No text found. Scanned PDFs (images) are not supported.")
    return {"text": text, "chars": len(text)}

def _need_text(t):
    if not t.strip():
        raise HTTPException(400, "Text is empty")

@app.post("/classify")
def classify_ep(body: TextIn):
    _need_text(body.text)
    t0 = time.time(); r = classify(body.text); r["seconds"] = round(time.time() - t0, 1); return r

@app.post("/extract")
def extract_ep(body: ExtractIn):
    _need_text(body.text)
    types = [c for c in body.clause_types if c in CUAD_TYPES] or DEFAULT_CLAUSES
    t0 = time.time(); r = extract(body.text, types); r["seconds"] = round(time.time() - t0, 1); return r

@app.post("/explain")
def explain_ep(body: ExplainIn):
    _need_text(body.text)
    t0 = time.time(); r = explain(body.text, body.language); r["seconds"] = round(time.time() - t0, 1); return r

@app.post("/ask")
def ask_ep(body: AskIn):
    _need_text(body.text)
    if not body.question.strip():
        raise HTTPException(400, "Question is empty")
    t0 = time.time(); r = ask(body.text, body.question); r["seconds"] = round(time.time() - t0, 1); return r


# ---------------------------------------------------------------- live dashboard in the Colab cell
def _refresh():
    if _dash is None:
        return
    from IPython.display import HTML
    rows = "".join(f"<tr><td>{t}</td><td>{m}</td><td><b>{html.escape(p)}</b></td>"
                   f"<td style='color:{'#16a34a' if s < 400 else '#dc2626'}'>{s}</td><td>{d:.1f}s</td></tr>"
                   for t, m, p, s, d in LOG)
    _dash.update(HTML(
        f"<div style='font-family:system-ui;font-size:14px'>"
        f"<h3 style='margin:4px 0'>⚖️ Legal Document Assistant backend: <span style='color:#16a34a'>LIVE</span></h3>"
        f"<div>API URL: <code>{TUNNEL_URL}</code> &nbsp;|&nbsp; GPU: {torch.cuda.get_device_name(0)} "
        f"&nbsp;|&nbsp; VRAM {torch.cuda.memory_allocated()/1e9:.1f} GB</div>"
        f"<table style='margin-top:8px;border-collapse:collapse' cellpadding='4'>"
        f"<tr style='text-align:left;border-bottom:1px solid #ccc'><th>Time</th><th>Method</th><th>Endpoint</th>"
        f"<th>Status</th><th>Took</th></tr>{rows or '<tr><td colspan=5>Waiting for requests from the laptop UI…</td></tr>'}"
        f"</table></div>"))


def _start_tunnel():
    exe = "/content/cloudflared"
    if not os.path.exists(exe):
        subprocess.run(["wget", "-q", "-O", exe,
                        "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"],
                       check=True)
        os.chmod(exe, 0o755)
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    url, t0 = None, time.time()
    for line in proc.stdout:
        m = re.search(r"https://[a-z0-9]+(?:-[a-z0-9]+)+\.trycloudflare\.com", line)
        if m:
            url = m.group(0)
            break
        if time.time() - t0 > 60:
            break
    threading.Thread(target=lambda: [None for _ in proc.stdout], daemon=True).start()   # keep draining
    return url


_server_started = False
MONITOR = False

@app.post("/monitor/stop")
def monitor_stop():
    """Ends the live monitor cell so other notebook cells can run again (the API keeps running)."""
    global MONITOR
    MONITOR = False
    return {"monitor": "stopped"}


def start():
    """Load the model, start the API and the tunnel. Returns the public URL."""
    global TUNNEL_URL, _server_started
    import uvicorn
    load()
    if not _server_started:
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        _server_started = True
        time.sleep(2)
        TUNNEL_URL = _start_tunnel()
    print("BACKEND_URL =", TUNNEL_URL)
    return TUNNEL_URL


def monitor():
    """Live request table in the Colab cell. Display updates only reach Colab from the cell that is
    running, so this loops in the foreground until POST /monitor/stop is called."""
    global _dash, MONITOR
    from IPython.display import display, HTML
    MONITOR = True
    _dash = display(HTML("starting…"), display_id=True)
    seen = None
    while MONITOR:
        if seen != (len(LOG), LOG[0] if LOG else None):
            seen = (len(LOG), LOG[0] if LOG else None)
            _refresh()
        time.sleep(1)
    _dash = None
    print("Monitor stopped. The API is still running at", TUNNEL_URL)
