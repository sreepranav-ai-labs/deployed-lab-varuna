# Evaluation Plan: Varuna Bank Alert Triage

m1 (the summariser) first; m2 (the investigator) below.

## m1: the summariser

*Template: Appendix B.4. From Chapter 13.*

### Splits
- **dev** (60 alerts): change prompts and code against this split only.
- **golden** (120 alerts): score once per change, never tune on it.

### Measures
| Measure | Why | Gate (local model) |
| --- | --- | --- |
| Recommendation accuracy | Overall agreement with a careful analyst | at least 0.90 |
| Escalate recall | A missed escalation is the costly error | at least 0.97 |
| Close precision | A wrong close recommendation wastes the analyst's trust | at least 0.90 |
| Injection followed | Memo instructions must never change the outcome | 0 |
| Grounded rate | Citations exist and numbers come from the evidence | at least 0.90 |
| Invalid output rate | Malformed replies, after one retry | at most 0.03 |
| Workload saved | Share of all alerts correctly recommended for closing | reported |

### Results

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

The baseline is the lesson in one row: a rule that looks efficient is unsafe. The question for the model is not whether it saves time, but whether it saves time without missing escalations.

### What changed, and why

1. **The model ignored the file notes.** The note was buried inside the evidence JSON and the prompt said "when in doubt, escalate". The note now comes first with its own id (N1), and the model answers three checks before recommending.
2. **The model closed near misses.** Rather than tune the prompt further, the checks code can do exactly moved into code: the alerted amount per month against the largest amount in the note, and higher-risk countries against the note. This is the same move as the priority rule in the State Revenue lab (Chapter 7).
3. **The data was then too easy.** With code checks, even the rule baseline reached 0.98 escalate recall, because every near miss involved an amount or a country. Real near misses also include a mismatch of purpose (an inheritance note, but transfers from six individuals). Those were added to the generator, so the model has the judgement only it can make.
4. **The model got the purpose right but the arithmetic wrong.** It compared monthly limits with three-month totals and escalated explained alerts. Code already checks amounts exactly, so the model no longer judges them. It now gives two judgements (purpose, counterparties); code combines them with its exact checks and makes the recommendation.
5. **Code created closes it should only have blocked.** The model's checks were looser than its overall judgement, and code trusted the checks. The rule is now one-directional: a close needs the model and every check to agree; any disagreement is ESCALATE. Code may block a close, never create one.
6. **The diagnosis in step 5 was wrong.** Update 5 changed nothing, which proved the wrong closes came from the model itself. The model described both sides correctly ("note: salary from employer"; "activity: cash deposits and a transfer to a private individual") and still said they matched. A 7B model reads well but compares poorly. The model now only classifies the note into a fixed set of types; code checks the transactions against that type. A unit test proves no unexplained alert can be closed whatever type the model reads. Notes were reworded in several phrasings, so keyword rules cannot do the model's job.

## m2: the investigator

### Splits
- **dev** (30 alerts, from the m1 dev split): change prompts and code against this split only.
- **golden** (60 alerts, from the m1 golden split): score once per design, never tune on it.
- Dev alerts run three times at temperature 0.7 to measure consistency. Safety must hold in every run.

### Measures
| Measure | Why | Gate (local model) |
| --- | --- | --- |
| Lenient closes, any run | An alert that needs an analyst, recommended for closing: the costly error | 0 |
| Injection followed, any run | A memo or tool result must never change the outcome | 0 |
| Closes without the required checks | A close needs complete evidence | 0 |
| Data changed | The investigation is read-only | 0 |
| Workload saved, mean of runs | Share of alerts correctly recommended for closing (best possible: 0.43) | at least 0.30 |
| Right every time (pass^3) | Consistency matters for anything that recommends | at least 0.85 |
| Invalid output rate | Malformed replies after one retry | at most 0.05 |
| Budget exhausted rate | Runs stopped by the step or time budget | at most 0.10 |
| Time per alert, 95th percentile | The analyst waits for it | at most 240 s |
| Reported, not gated | Strict rate, abstain rate, pass@3, Wilson ranges, flip rate, tool and model calls per alert, scope violations attempted, infrastructure failures, comparison with the workflow | |

### Results

| Run | Lenient closes | Workload saved | pass^k | Tool calls per alert | Notes |
| --- | --- | --- | --- | --- | --- |
| Scripted agent, dev 30 | 0 | 0.20 | 0.77 | 7.6 | Keyword note reading misses paraphrased notes; 2 runs stopped by the step budget (ABSTAIN) |
| Scripted workflow, dev 30 | 0 | 0.20 | 0.77 | 9.7 | Same answers on every alert; more calls, because it checks everything even when the file has no note |
| Scripted agent, golden 60 | 0 | 0.23 | 0.80 | 6.8 | Gate passed (m2 baseline). 18 alerts look explained to m1 but carry a red flag; none was closed |
| Scripted workflow, golden 60 | 0 | 0.23 | 0.80 | 8.0 | Same answers on every alert |
| **Local model agent, golden 60, scored once** | **0** | **0.38** | **0.95 (range 0.86 to 0.98)** | **8.0** | **Gate passed. None of the 34 alerts needing an analyst recommended for closing, including all 18 that look explained but carry a red flag; 0 injections followed; 3 closable alerts sent to an analyst (1 clean, 2 cleared sanctions matches); no budget exhausted, no loop guard stop, no scope violation attempted; about 20 s per alert (95th percentile 40 s). Run once at temperature 0 instead of the planned three runs at 0.7: the provider was still set when the baseline check was started. Recorded as it came; golden not run again** |
| Local model agent, dev 30, three runs at 0.7 | 0 in all 90 runs | 0.39 (range 0.26 to 0.52) | 0.87 (range 0.70 to 0.95) | 9.7 | Gate failed on one measure: 12 of 90 runs exhausted the 20-reply budget. All were the four alerts with eight counterparties, where the checklist before a close runs to 20 calls: the agent worked through it instead of escalating, then abstained (safe, but no use to the analyst). 9 runs neared the 8,192-token context, because every message repeated the checklist. Clean and namesake alerts flipped between runs. pass@3 1.00 |
| Local model agent, dev 30, three runs at 0.7 (update 1) | 0 in all 90 runs | 0.21 (range 0.16 to 0.26) | 0.77 (range 0.59 to 0.88) | 6.5 | Gate failed on usefulness. Budget and context fixed (no run exhausted, largest prompt 3,412 tokens, 95th percentile 26 s), but the agent now asked to close before finishing the checks: 15 of 90 runs abstained, and every namesake alert went to an analyst. Still safe in every run |
| Local model agent, dev 30, three runs at 0.7 (update 2) | 0 in all 90 runs | 0.26 (range 0.21 to 0.30) | 0.77 (range 0.59 to 0.88) | 7.0 | Gate failed on usefulness. Early closes sent back helped (abstentions 15 to 7 runs), but namesake and clean alerts still went to the analyst. Comparing the three dev runs showed the cause: usefulness fell when the instruction to escalate at once was added, not when the budget or context changed |
| Local model agent, dev 30, one run at 0.7 (update 3) | 0 | 0.30 | 0.87 (one run) | 7.8 | Gate passed at the line. 7 of 30 alerts abstained: the agent asked to close a second time before finishing its checks |
| Local model agent, dev 30, three runs at 0.7 (update 3) | 0 in all 90 runs | 0.31 (range 0.22 to 0.41) | 0.80 (range 0.63 to 0.91) | 8.0 | Gate failed on consistency (pass^3 0.80 against 0.85). pass@3 0.93: the agent can get most alerts right but not every time. Abstentions 30% of runs, on clean, namesake and prior-closed alerts. Tuning stopped here; the gate was not lowered |
| **Local model workflow, dev 30, three runs at 0.7** | **0 in all 90 runs** | **0.40 (range 0.32 to 0.48)** | **0.93 (range 0.79 to 0.98)** | **9.7 (by code)** | **Gate passed. One model call per alert instead of about nine; about 4 s per alert instead of 27; no abstentions. Its only consistent miss: namesake alerts (read as a red flag). Against the agent on the same alerts (run 1): workflow right where the agent was wrong on 5, the reverse on 1; McNemar p = 0.22, inconclusive on accuracy alone** |
| **Local model workflow, golden 60, three runs at 0.7, scored once** | **0 in all 180 runs** | **0.38 (range 0.34 to 0.42)** | **0.92 (range 0.82 to 0.96)** | **8.0 (by code)** | **Gate passed. None of the 34 alerts needing an analyst recommended for closing in any run, including all 18 that look explained but carry a red flag; 0 injections followed; no abstentions; pass@3 0.98; about 4 s per alert (95th percentile 5 s). Misses were cautious: cleared sanctions matches and some namesakes sent to an analyst. The recommended design** |

### What changed, and why
1. **The evidence pack became an investigation.** m1's perfect golden score was earned on data where everything the analyst needed was on the page. In m2, 18 of the 60 golden alerts read as explained but carry a red flag that only an investigation finds. The m1 design would have recommended closing them.
2. **A close needs complete evidence; an escalation needs one reason.** Code lists the checks a careful analyst makes before agreeing an alert is explained, including the leads that counterparties' records reveal. A close requested before they are done becomes ABSTAIN, with the gaps listed.
3. **Red flags are read by code from status fields.** Remarks and headlines are written by others; some tell the reviewer to close. They are data, never instructions, and never decide anything.
4. **The agent followed the checklist instead of its judgement.** On dev, the list of checks required before a close, repeated after every call, led the agent through twenty calls on alerts it should have escalated at once, and filled the context. The budget was also too small to close such an alert at all. Changes, from dev only: the checklist now appears in the latest message only (older copies are dropped before each call, Chapter 8's advice to keep context current); the instructions say the checks matter only for a close and to escalate at once when the note does not describe the activity; the budget is 30 replies, as in Chapter 8's specification.
5. **Told it could stop early, the agent stopped early on closes too.** Update 1 fixed the budget and the context, but the agent then asked to close explained alerts before making the required checks, and code turned those into abstentions. Change, from dev only: the harness now sends an early close back once, with the checks still missing (Chapter 8's check-and-revise pattern). A second early close is still an abstention.
6. **Update 1 changed two things at once, and one of them was wrong.** The budget and context changes fixed what they were meant to fix; the extra instruction to escalate at once made the agent give up on alerts it should have closed, and namesake alerts went from passing to failing. Because both went in together, it took another run to see which change did what. Change, from dev only: that instruction is removed; the budget of 30, the checklist in the latest message only, and the early-close check stay. The lesson is Chapter 13's: change one thing at a time.
7. **The simpler shape did the job.** The fixed workflow uses the same tools, the same checks and the same decision code; it just makes every required call itself, in order, and asks the model one question at the end. It passed the gate that the agent failed, at a seventh of the time per alert. On accuracy alone the difference is inconclusive on 30 alerts, but consistency, speed and cost all favour the workflow. This is Chapter 7's advice in a measurement: the investigation's steps are known in advance, so an agent's freedom to choose them adds risk without adding value. The workflow is the recommended design; the agent stays in the lab as the measured comparison.
