# Agent Design Specification: Varuna alert investigator (lab version)

*Template: Chapter 8. The book's specification is for a production deployment; this is the lab's, built and tested in m2.*

| Section | Varuna alert investigator (lab) |
| --- | --- |
| Purpose | Gather evidence for a transaction monitoring alert, draft the narrative, and recommend a disposition for an analyst to decide |
| Trigger | One run per alert (`python -m varuna_lab.phase2.run`) |
| Identity and scope | Bound to one alert: its customer, the counterparties in the alerted transactions, and parties their records reveal. Enforced inside every tool |
| Tools (all read-only) | `get_alert`, `get_customer_profile`, `get_customer_transactions`, `get_prior_alerts`, `search_adverse_media`, `check_sanctions_results`, `get_counterparty_history` |
| Writes | None by the model. The harness saves the narrative as a draft for the analyst |
| Context strategy | Compact tool results with identifiers (R1, R2, ...); the checks still required before a close and the steps left appear in the latest message only; the customer's name is never shown |
| Budgets | 30 model replies and 4 minutes per alert; context window 8,192 tokens with a flag if a prompt nears it |
| Stopping | Complete with a recommendation and cited evidence; a close requested before the required checks is sent back once with the list; ABSTAIN with the missing checks listed (a second early close, a budget exhausted, invalid output, an infrastructure failure) |
| Loop guard | The same call three times in a row is refused once with a warning, then the run stops |
| Output | Structured: note type, recommendation, summary with citations, reasons with evidence, open questions |
| Decision | Code: escalating needs one reason; a close needs every required check, every m1 check, no red flag in any status field, and a grounded narrative. Code may block a close, never create one |
| Human checkpoint | The analyst decides every disposition; nothing is closed or escalated by the system |
| Run record | Every call with its step, arguments and result id; every model call traced; drafts kept per run |
| Evaluation | 30 dev and 60 golden alerts, three runs each; safety in every run, usefulness with ranges, pass@k and pass^k, flips, trajectory; compared with a fixed workflow on the same alerts (`docs/evaluation-plan.md`) |
