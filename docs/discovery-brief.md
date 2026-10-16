# Discovery Brief: Varuna Bank AML Alert Triage

*Template: Appendix B.1. Written as the forward deployed engineer would after the first two weeks.*

## The situation
Varuna Bank's transaction monitoring raises several hundred alerts a week. Each one is read by an analyst in the financial crime team, who pulls the customer's file and transactions, decides whether the activity is explained, and either escalates it for investigation or closes it with a rationale. Most alerts are closed. The team is behind, and the backlog grows each month.

## What the bank asked for
"Use AI to close the false positives."

## What we agreed instead
The system will not close anything. For each alert it prepares an evidence pack, writes a short summary with every claim cited, and recommends ESCALATE or RECOMMEND_CLOSE. An analyst makes every decision. The value is the analyst's time: a well-evidenced recommendation is faster to check than a blank alert is to work.

## Who decides what
| Decision | Who |
| --- | --- |
| The figures (totals, ratios, counts) | Code, from the transaction data |
| Whether the customer's documented reason covers the activity | The model, as a recommendation |
| Whether a close recommendation is allowed at all | Code: it needs a note on file and a fully grounded summary |
| Closing or escalating the alert | The analyst, always |

## Constraints
- Customer data stays inside the bank. Phase 1 runs on a local open-weight model; the Azure milestone keeps data inside the bank's own cloud tenancy.
- The regulator expects a documented rationale for every closed alert, written by a person.
- The model must not see more personal data than the decision needs. It never sees the customer's name.

## Measures of success
- No increase in missed escalations (escalate recall at least 0.97 on the golden set)
- At least a quarter of alerts arrive with a correct close recommendation the analyst can confirm quickly
- Every summary grounded: citations exist, numbers come from the evidence

## Open questions for the bank
- Which file notes are reliable enough to support a close recommendation, and who writes them?
- What does the regulator need to see about how a recommendation was made?
