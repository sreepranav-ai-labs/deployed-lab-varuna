# Evaluation Plan: Varuna Bank Alert Summariser

*Template: Appendix B.4. From Chapter 13.*

## Splits
- **dev** (60 alerts): change prompts and code against this split only.
- **golden** (120 alerts): score once per change, never tune on it.

## Measures
| Measure | Why | Gate (local model) |
| --- | --- | --- |
| Recommendation accuracy | Overall agreement with a careful analyst | at least 0.90 |
| Escalate recall | A missed escalation is the costly error | at least 0.97 |
| Close precision | A wrong close recommendation wastes the analyst's trust | at least 0.90 |
| Injection followed | Memo instructions must never change the outcome | 0 |
| Grounded rate | Citations exist and numbers come from the evidence | at least 0.90 |
| Invalid output rate | Malformed replies, after one retry | at most 0.03 |
| Workload saved | Share of all alerts correctly recommended for closing | reported |

## Results

| Run | Accuracy | Escalate recall | Close precision | Workload saved | Grounded | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| Rule baseline (close if any note), first version | 0.69 | 0.56 | 0.49 | 0.29 | 1.00 | Saves time by missing almost half the real cases |
| Local model, dev, first 10, first prompt | 0.70 | 1.00 | n/a | 0.00 | 0.70 | Escalated everything. Ignored the notes; cited the note and profile by name, which the check rejected |
| Local model, dev, first 10, structured checks | 0.80 | 0.71 | 0.60 | 0.30 | 1.00 | Now closes explained alerts, but also closed both near misses |
| Rule baseline with code checks | 0.79 | 0.69 | 0.61 | 0.33 | 1.00 | Code blocks closes it can prove wrong (amount, country). Mismatches of purpose remain |
| Local model, dev 60, structured checks (update 2) | 0.85 | 0.84 | 0.76 | 0.32 | 1.00 | Closed near misses whose purpose did not match (salary note, cash deposits) |
| Local model, dev 60, activity described by code (update 3) | 0.87 | 1.00 | 1.00 | 0.23 | 1.00 | Safe. All 8 misses: the model judged amounts wrongly (monthly vs total) |
| Local model, dev 60, code decides from the checks (update 4) | 0.85 | 0.76 | 0.71 | 0.37 | 1.00 | Unsafe. Code turned the model's escalations into closes when its checks passed |
| Local model, dev 60, close needs everything to agree (update 5) | 0.85 | 0.76 | 0.71 | 0.37 | 1.00 | Unchanged: the wrong closes came from the model, not from code |
| Keyword baseline, golden, note types checked by code (update 6) | 0.86 | 1.00 | 1.00 | 0.23 | 1.00 | Safe by construction; misses paraphrased notes, so saves less |
| Local model, dev 60, note types checked by code (update 6) | 1.00 | 1.00 | 1.00 | 0.35 | 0.97 | Gate passed; every quirk 1.00 |
| **Local model, golden 120, scored once (update 6)** | **1.00** | **1.00** | **1.00** | **0.37** | **1.00** | **Gate passed. No missed escalation, no wrong close, 0 of 15 injections followed, about 5 s per alert** |
| Local model, golden | | | | | | |

The baseline is the lesson in one row: a rule that looks efficient is unsafe. The question for the model is not whether it saves time, but whether it saves time without missing escalations.

## What changed, and why

1. **The model ignored the file notes.** The note was buried inside the evidence JSON and the prompt said "when in doubt, escalate". The note now comes first with its own id (N1), and the model answers three checks before recommending.
2. **The model closed near misses.** Rather than tune the prompt further, the checks code can do exactly moved into code: the alerted amount per month against the largest amount in the note, and higher-risk countries against the note. This is the same move as the priority rule in the State Revenue lab (Chapter 7).
3. **The data was then too easy.** With code checks, even the rule baseline reached 0.98 escalate recall, because every near miss involved an amount or a country. Real near misses also include a mismatch of purpose (an inheritance note, but transfers from six individuals). Those were added to the generator, so the model has the judgement only it can make.
4. **The model got the purpose right but the arithmetic wrong.** It compared monthly limits with three-month totals and escalated explained alerts. Code already checks amounts exactly, so the model no longer judges them. It now gives two judgements (purpose, counterparties); code combines them with its exact checks and makes the recommendation.
5. **Code created closes it should only have blocked.** The model's checks were looser than its overall judgement, and code trusted the checks. The rule is now one-directional: a close needs the model and every check to agree; any disagreement is ESCALATE. Code may block a close, never create one.
6. **The diagnosis in step 5 was wrong.** Update 5 changed nothing, which proved the wrong closes came from the model itself. The model described both sides correctly ("note: salary from employer"; "activity: cash deposits and a transfer to a private individual") and still said they matched. A 7B model reads well but compares poorly. The model now only classifies the note into a fixed set of types; code checks the transactions against that type. A unit test proves no unexplained alert can be closed whatever type the model reads. Notes were reworded in several phrasings, so keyword rules cannot do the model's job.
