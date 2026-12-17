# Test of Ihteshamstar/qwen3-4b-cuad-extractor (Apache-2.0) on a Colab GPU.
# Run in Colab:  !pip -q install -U transformers accelerate   then exec this file.
# Prompts are copied byte-for-byte from the author's demo (they must match training).
import json, time, torch
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL_ID = "Ihteshamstar/qwen3-4b-cuad-extractor"
SYSTEM = ("You are a contract review system. Extract the requested clause types from the "
          "contract excerpt. Quote the contract text verbatim. A clause type not present "
          "in this excerpt gets an empty list. Reply with JSON only.")
USER = ("Extract all 41 CUAD clause types from this contract excerpt as JSON "
        "(keys: clause types, values: lists of verbatim quotes).\n\nCONTRACT EXCERPT:\n")

# Synthetic contracts written for this test (no real people or documents).
SYNTHETIC = [
    {"name": "Rent agreement (synthetic, India)", "expect": ["Parties", "Agreement Date", "Expiration Date", "Renewal Term", "Termination for Convenience", "Anti-Assignment", "Governing Law"], "text": """RENT AGREEMENT
This Rent Agreement is made on 1st January 2026 at Pune between Mr. A. Sharma (the "Landlord") and Ms. B. Verma (the "Tenant").
1. Term. The tenancy shall commence on 1st January 2026 and shall continue for a period of eleven (11) months, expiring on 30th November 2026.
2. Rent. The Tenant shall pay a monthly rent of Rs. 18,000 on or before the 5th day of each month.
3. Security Deposit. The Tenant has paid a refundable security deposit of Rs. 54,000, which shall be returned within 30 days of vacating the premises.
4. Termination. Either party may terminate this Agreement by giving one (1) month's written notice to the other party.
5. Renewal. This Agreement may be renewed for a further period of eleven months by mutual written consent, with a rent increase of 5%.
6. Sub-letting. The Tenant shall not sub-let or assign the premises to any third party without the prior written consent of the Landlord.
7. Governing Law. This Agreement shall be governed by the laws of India and the courts at Pune shall have exclusive jurisdiction."""},
    {"name": "NDA (synthetic)", "expect": ["Parties", "Agreement Date", "Expiration Date", "No-Solicit of Employees", "Non-Compete", "Cap on Liability", "Governing Law"], "text": """MUTUAL NON-DISCLOSURE AGREEMENT
This Agreement is entered into as of March 3, 2026 by and between Alpha Tech Pvt. Ltd. ("Alpha") and Beta Systems LLP ("Beta").
1. Confidential Information. Each party shall keep the other party's Confidential Information strictly confidential and use it solely for evaluating a potential business relationship.
2. Term. This Agreement shall remain in effect for two (2) years from the Effective Date. The confidentiality obligations shall survive for three (3) years after termination.
3. Non-Solicitation. During the term and for twelve (12) months thereafter, neither party shall solicit or hire any employee of the other party.
4. Non-Compete. Beta shall not develop or market any product that competes with Alpha's payroll software in India during the term of this Agreement.
5. Liability. In no event shall either party be liable for any indirect or consequential damages, and each party's total liability shall not exceed Rs. 10,00,000.
6. Governing Law. This Agreement shall be governed by the laws of the State of Maharashtra, India."""},
]

def load():
    tok = AutoTokenizer.from_pretrained(MODEL_ID)
    # T4 has no fast bfloat16, so float16; ~8 GB of VRAM.
    model = AutoModelForCausalLM.from_pretrained(MODEL_ID, dtype=torch.float16, device_map="cuda").eval()
    return tok, model

def parse(t):
    t = t.strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        a, b = t.find("{"), t.rfind("}")
        try:
            return json.loads(t[a:b + 1]) if 0 <= a < b else None
        except json.JSONDecodeError:
            return None

def extract(tok, model, text, max_new=3072):
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": USER + text}]
    ids = tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt", return_dict=True).to("cuda")
    t0 = time.time()
    with torch.inference_mode():
        out = model.generate(**ids, max_new_tokens=max_new, do_sample=False, pad_token_id=tok.eos_token_id)
    new = out[0, ids["input_ids"].shape[1]:]
    return parse(tok.decode(new, skip_special_tokens=True)), time.time() - t0, len(new)

def found(pred):
    return {k: v for k, v in (pred or {}).items() if v}

def verbatim_rate(pred, text):
    norm = lambda s: " ".join(s.split()).lower()
    quotes = [q for v in found(pred).values() for q in v]
    return sum(norm(q) in norm(text) for q in quotes) / len(quotes) if quotes else None

def run_all(tok, model, cuad_examples):
    rows = []
    for e in cuad_examples:   # author's own precomputed outputs: checks we reproduce them
        pred, sec, n = extract(tok, model, e["text"])
        mine, ref = set(found(pred)), set(found(e["output"]))
        rows.append({"doc": e["name"], "json_ok": pred is not None, "sec": round(sec, 1), "tokens": n,
                     "types_found": len(mine), "match_author": f"{len(mine & ref)}/{len(ref)}",
                     "extra": sorted(mine - ref), "missed": sorted(ref - mine),
                     "verbatim": verbatim_rate(pred, e["text"])})
    for e in SYNTHETIC:       # unseen, Indian-style drafting
        pred, sec, n = extract(tok, model, e["text"])
        got = found(pred)
        rows.append({"doc": e["name"], "json_ok": pred is not None, "sec": round(sec, 1), "tokens": n,
                     "types_found": len(got), "expected_hit": [k for k in e["expect"] if k in got],
                     "expected_miss": [k for k in e["expect"] if k not in got],
                     "verbatim": verbatim_rate(pred, e["text"]), "clauses": got})
    return rows
