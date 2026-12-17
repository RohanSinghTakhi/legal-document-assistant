# Model test results (13 Dec 2026, Google Colab, Tesla T4, float16)

Test data: 2 synthetic contracts written for this test (an Indian rent agreement and an NDA), in `test_model.py`.
Each contract was checked for 7 clause types that are present and 3 that are absent
(Source Code Escrow, Most Favored Nation, Insurance). 10 single clauses were also classified.

## ClauseQwen vs its own base model

ClauseQwen = `AaronTekle/ClauseQwen` (LoRA adapter on `Qwen/Qwen3-1.7B`). The author did not publish
the training prompt, so the prompt below was written to match the model's output format.

| Metric | ClauseQwen (fine-tuned) | Qwen3-1.7B base |
|---|---|---|
| Clause present / absent correct | 19/20 | 13/20 |
| Clause type of a single clause | 9/10 | 1/10 * |
| Quotes found word-for-word in the contract | 13/13 | 7/7 |
| Valid JSON | 30/30 | 30/30 |
| Average time per question | 4.1 s | 2.2 s |

\* The base model often named the right idea in its own words (`governing_law`, `termination`),
which does not match the CUAD label exactly, so it is scored wrong.

ClauseQwen errors: in the NDA it said Expiration Date was absent ("two (2) years from the Effective Date"),
and it labelled the rent agreement's Term clause as Post-Termination Services.

## Qwen3-4B CUAD Extractor on the same two contracts

`Ihteshamstar/qwen3-4b-cuad-extractor` answers all 41 clause types in one call.

| Contract | Expected clauses found | Wrong "present" | Verbatim quotes | Time |
|---|---|---|---|---|
| Rent agreement | 7/7 | 0 | 100% | 30.3 s |
| NDA | 7/7 | 0 | 100% | 27.5 s |

## Limits of this test

Only 2 short synthetic contracts and 30 questions per model. This shows the models work and roughly
how they compare. It does not replace the authors' larger evaluations.

## Prompts used for ClauseQwen

System: `You are a legal contract analysis assistant. Reply with JSON only.` (thinking disabled)

Extraction:
```
Task: cuad_clause_extraction
Clause type: <clause type>
Decide whether this clause type is present in the contract and extract the relevant language verbatim.
Return JSON with keys "task", "clause_type", "present", "extracted_language".

CONTRACT:
<contract text>
```

Classification:
```
Task: cuad_clause_classification
Identify the CUAD clause type of the following contract clause.
Return JSON with keys "task", "clause_type", "present", "extracted_language".

CLAUSE:
<clause text>
```
