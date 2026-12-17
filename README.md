# Legal Document Assistant

College project: classify legal documents, extract clauses and explain legal terms in plain language.
Uses only synthetic sample documents and shows a "not legal advice" disclaimer.

## How it is built

```
Laptop (browser)                         Google Colab (T4 GPU)
ui/index.html  ── HTTPS (Cloudflare ──▶  colab/backend.py  (FastAPI)
                  quick tunnel)            ├─ /classify  document type   Qwen3-1.7B (LoRA off)
                                           ├─ /extract   clauses         ClauseQwen (LoRA on)
                                           ├─ /explain   plain English   Qwen3-1.7B (LoRA off)
                                           ├─ /ask       Q&A on the doc  Qwen3-1.7B (LoRA off)
                                           └─ /parse     PDF/DOCX/TXT -> text
```

- One model on the GPU: `Qwen/Qwen3-1.7B` with the `AaronTekle/ClauseQwen` LoRA adapter.
  The adapter is switched on for clause extraction and off for the other two jobs.
- Clause answers are batched on the GPU (10 clause types in about 11-17 s).
- Each quote is checked against the document; the UI marks quotes that are not word-for-word.
- Hinglish meanings come from the hand-written glossary in `ui/glossary.js`. The 1.7B model's own
  Hinglish was tried and was wrong, so AI explanations are English only.
- The Colab notebook shows a live table of every request (`backend.monitor()`).
- Questions about the document (`/ask`) return a short answer plus the line it came from; the line is
  checked against the document. Questions can be in English or Hinglish; answers are in English.
- UI: chat-style layout. The upload/paste box starts in the centre, slides to the bottom once a
  document is added and becomes the question box; the document and clause choices sit in the sidebar.

## Run it

1. Colab: upload `colab/backend.py`, attach a T4 GPU, then run
   `!pip -q install peft pypdf python-docx python-multipart`, `import backend; backend.start()`
   and `backend.monitor()`.
2. Copy the printed `BACKEND_URL` into `ui/config.js` (or paste it in the app: click the status button).
3. Double-click `Open App.bat`.

The tunnel address changes every time the backend restarts. The free Colab runtime stops after
idle time or a few hours, and Colab's free tier disallows using a runtime mainly as a web service,
so it can be shut down without warning.

## Files

- `ui/` laptop app (HTML, CSS, JS; no install needed)
- `colab/backend.py` model API for Colab
- `test_model.py`, `test_results.md` model test and results (ClauseQwen vs base model)
