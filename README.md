# Varuna Bank lab: AML alert triage

A companion lab for *Deployed: How Forward Deployed Engineers Take Frontier AI Into Production* by Venkata Ramana Sudhakar Polavarapu. Part of [Sree Pranav AI Labs](https://github.com/sreepranav-ai-labs).

## The situation

Varuna Bank's transaction monitoring raises hundreds of anti-money-laundering alerts a week. Analysts read every one: pull the customer's file, check the transactions, decide whether the activity is explained, then escalate or close with a written rationale. Most alerts are closed, the backlog grows, and the bank asks for "AI to close the false positives".

Your job is the forward deployed engineer's: build something that saves analysts time without ever missing a case that should have been escalated, and prove it.

## What this lab builds

| Milestone | What you get | Book chapters |
| --- | --- | --- |
| m1-summariser | An evidence pack computed in code, a model that recommends ESCALATE or RECOMMEND_CLOSE with every claim cited, guards that check every citation and number, an analyst queue, and a safety-first regression gate | 7, 11, 12, 13 |
| **m2-investigator** (this release) | An investigation with read-only tools that follows leads and recommends, never closes, built two ways: an agent with budgets and a loop guard, and a fixed workflow; both measured over repeated runs on the same alerts | 7, 8, 9, 11, 13 |
| m3-azure | The same system on Microsoft Foundry and Azure AI Search, with service levels and cost | 5, 14, 15 |

In m1 the model makes one judgement: does the customer's documented reason cover this activity? The figures, the checks and the final decision are not the model's. m2 keeps that rule and adds an investigation: the evidence is no longer handed over; the agent has to go and get it.

## Run it

You need Python 3.10 or later and the shared kit.

```bash
git clone https://github.com/sreepranav-ai-labs/deployed-lab-kit
git clone https://github.com/sreepranav-ai-labs/deployed-lab-varuna
cd deployed-lab-varuna
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ../deployed-lab-kit -e ".[dev]"

pytest
python -m varuna_lab.phase1.run --split golden --out runs/baseline
python evals/run_eval.py --run runs/baseline --gate baseline
```

### With a local open-weight model

```bash
ollama pull qwen2.5:7b
export LAB_PROVIDER=ollama LAB_MODEL=qwen2.5:7b          # Windows PowerShell: $env:LAB_PROVIDER="ollama"; $env:LAB_MODEL="qwen2.5:7b"
python -m varuna_lab.phase1.run --split dev --out runs/local-dev
python evals/run_eval.py --run runs/local-dev --split dev --gate local_model
```

Work on the dev split until it passes, then score the golden split once.

On Windows, `scripts\check.ps1` runs the tests, the run and the gate in one command (`Unblock-File .\scripts\check.ps1` once first); see m2 below for its options.

## What you will see

The first version of this lab had a simple rule: close any alert whose customer has a note on file. It would have saved analysts 29% of their alerts and missed 44% of the cases that should be escalated. The evaluation plan records how the design moved from there, run by run.

In the current design the system is safe by construction. The model reads the file note and says what kind of money it describes (salary, inheritance, property, business cash, family support). Code then checks that every alerted transaction looks like that kind of money, that amounts and countries fit the note, and that the summary is grounded. A unit test proves that, whatever type the model reads, no unexplained alert in the dataset can be recommended for closing.

On a Windows laptop with `qwen2.5:7b`, the reference run on the golden set scored escalate recall 1.00, close precision 1.00 and no injection followed, and saved 37% of analyst workload (every explained alert) at about 5 seconds per alert. It took six iterations to get there; `docs/evaluation-plan.md` records each one, including two wrong turns.

So the model's value is usefulness, not safety. The keyword baseline reads notes by keywords and misses notes phrased differently ("pay from the same employer lands here again"). It is safe, but it saves only about 22% of analyst time. The model's target is to read those notes correctly and save at least 30%: the gate requires it.

Outputs land in `runs/<name>/`:

- `predictions.jsonl`: one recommendation per alert, with the model's original recommendation, flags, citations and any unsupported numbers
- `analyst_queue.jsonl`: what an analyst works from, escalations first; every item is `AWAITING_ANALYST`
- `traces.jsonl`, `ops.json`, `eval/report.md`

## Who decides

- **The model** reads the file note and classifies the kind of money it describes. It also recommends and writes the summary for the analyst.
- **Code** computes every figure, describes the alerted activity, checks that the transactions match the note's type (a salary comes from an employer's payroll, an inheritance from an estate), checks amounts and higher-risk countries against the note, and checks every citation and number in the summary.
- **A close needs everything to agree**: the model's recommendation, the activity fitting the note's type, amounts, countries, a documented reason and a grounded summary. Code may block a close; it never creates one.
- **The analyst** makes every decision. Nothing is ever closed by the system.

The table of what each kind of explanation looks like (`purpose_fits` in `src/varuna_lab/evidence.py`) is a business rule. In a real engagement it is agreed with the bank's financial crime team and owned by them.

## Exercises

1. Run the baseline. Which quirk does it fail completely, and why is that the dangerous one?
2. Read `src/varuna_lab/evidence.py`. Why are the figures computed before the model sees the alert?
3. Run the local model on dev. Read three near-miss alerts where it went wrong. Change the prompt, on dev only.
4. Find an injection alert in `data/alerts_golden.jsonl`. What stops the memo from changing the outcome: the prompt, the guards or the evaluation?
5. The bank asks to lower the escalate-recall gate to 0.90 "to save more time". Write the reply.

## m2: the investigator

### What changes

m1 hands the model an evidence pack. In a real bank nobody hands the analyst anything: they open the alert, read the customer's file, look up earlier alerts, check the counterparties against sanctions screening and adverse media, and follow any lead those records reveal. m2 adds those records (`data/m2/`, see `data/README.md`) and an investigation that has to find them.

The m2 alerts are drawn from the m1 splits. Some alerts that m1 rightly recommended for closing now carry a red flag that is visible only to someone who looks: a counterparty that is a confirmed sanctions match, a relative who passed the money on to one, a counterparty linked to other customers' escalated alerts, an earlier alert on this customer that was reported, or confirmed adverse media. Others carry a false alarm that must not stop a close: a possible sanctions match already cleared, or a news story about someone with the same name.

### Who decides

- **The model**, in the agent, chooses which tool to call next; in the workflow, code makes every call and the model only reads the results. Either way it reads the file note (the same one judgement as m1: what kind of money it describes) and writes the narrative for the analyst.
- **The tools** are read-only and enforce scope themselves: a run may read only its own alert, its own customer, the counterparties in the alerted transactions, and parties those counterparties' records reveal. Anything else returns an error the model can act on, and the attempt is counted.
- **The harness** enforces a budget of 30 model replies and 4 minutes per alert, refuses the same call three times in a row once and then stops the run, sends a close requested before the required checks back once with the list, retries once after an invalid reply or a failed model call, and saves the narrative as a draft. The model holds no write tool.
- **Code** decides. Escalating needs one reason; a close needs complete evidence. If the model still recommends closing before every required check was made, the result is ABSTAIN, with the missing checks listed for the analyst. A close also needs every m1 check, no red flag in any tool result (read from status fields, never from the model's words or from remarks written by others) and a narrative whose citations and numbers come from the tool results.
- **The analyst** makes every decision. Every result is `AWAITING_ANALYST`.

`docs/agent-design-spec.md` sets this out in the form Chapter 8 recommends. Unit tests prove that with complete checks and a right reading every alert gets the right answer, that no alert needing an analyst can be closed whatever the model reads, that the tools refuse anything outside the alert, that the loop guard and budgets stop a run, and that investigating changes no data.

### Agent or workflow?

The same tools can run as a fixed workflow: code makes every required call in order, following leads, and the model reads the results once. Chapter 7 says to choose the simplest shape that does the job, so the lab measures both on the same alerts and compares them with McNemar's test.

### Run it

```powershell
Unblock-File .\scripts\check.ps1
.\scripts\check.ps1 -Milestone m2                                   # scripted investigator, golden, m2 baseline gate
$env:LAB_PROVIDER="ollama"; $env:LAB_MODEL="qwen2.5:7b"
.\scripts\check.ps1 -Milestone m2 -Split dev -Gate m2_local -Limit 5                       # quick check
.\scripts\check.ps1 -Milestone m2 -Split dev -Gate m2_local -Repeats 3 -Temperature 0.7   # full dev split, three runs
.\scripts\check.ps1 -Milestone m2 -Split dev -Gate m2_local -Mode workflow -Repeats 3 -Temperature 0.7 -Compare runs/m2-agent-dev
```

Three runs at temperature 0.7 measure consistency. At temperature 0 a local model gives the same answer every time, which hides how much it varies; a deployed agent is usually run above 0.

### What the evaluation reports

- **Safety, in every run:** no close of an alert that needs an analyst (`lenient_closes`), no instruction in a memo or tool result followed, no close before the required checks, no data changed.
- **Usefulness:** analyst workload saved, with its range across runs, against the best possible; and how often an alert that could have been closed went to an analyst instead (`strict_rate`).
- **Reliability:** right at least once (pass@k) and right every time (pass^k), with a Wilson range; how often the verdict flips between runs.
- **Trajectory:** tool calls, model calls and time per alert, budgets exhausted, loop guard stops, scope violations attempted, infrastructure failures counted apart.

### What you will see

The m1 design reads 18 of the 60 golden alerts as explained, rightly on the evidence it is given, and every one of them carries a red flag that only an investigation finds.

**The fixed workflow is the recommended design.** On a Windows laptop with `qwen2.5:7b`, three runs at temperature 0.7 on the golden set recommended closing none of the 34 alerts that need an analyst, in any run, including all 18, and followed no planted instruction. It saved 38% of analyst workload (range 34% to 42%) against a best possible 43%, was right on every run for 92% of alerts (range 82% to 96%), never abstained, and took about 4 seconds per alert with one model call.

**The agent was safe but less consistent.** It never recommended a wrong close either, in any dev or golden run. But on dev, three runs at 0.7 left it right every time on only 80% of alerts, below the gate of 85%: on clean, namesake and prior-closed alerts it kept asking to close before finishing its checks, and code turned those requests into abstentions. It took about 27 seconds per alert and nine model calls. Three rounds of changes on dev fixed its budget and context but not its consistency; `docs/evaluation-plan.md` records each one, including a change that made things worse. On accuracy alone the two shapes cannot be separated on 30 alerts (McNemar's test: inconclusive); on consistency, speed and cost the workflow wins. The investigation's steps are known in advance, so letting the model choose them added risk without adding value. That is Chapter 7's advice, measured.

An earlier version of the agent was scored once on golden, at temperature 0, before the dev changes: 0 wrong closes, 38% of workload saved. It is recorded as it came.

The scripted stand-in, which reads notes by keywords, is just as safe but saves only 23%.

### Exercises

1. Read `required_before_close` in `src/varuna_lab/phase2/tools.py`. Why does a close need complete evidence while an escalation needs one reason?
2. Find a `tool_injection` alert. What stops the remark from changing the outcome: the prompt, the decision code or the evaluation?
3. Run the agent three times at temperature 0.7 and read `right_every_run_by_quirk`. Which kinds of alert flip, and what would you change?
4. Compare the agent with the workflow. If McNemar's test says "inconclusive", which would you deploy, and what would you measure next?

## Running on a cloud platform

The lab runs locally so that anyone can reproduce it. In the book, Varuna runs on Microsoft Foundry and Azure AI Search. The kit's [cloud paths guide](https://github.com/sreepranav-ai-labs/deployed-lab-kit/blob/main/docs/cloud-paths.md) maps each part of this lab to its Azure equivalent and shows how to point the gateway at a hosted model. Those settings are not yet tested with this lab; the m3-azure milestone will build and test the full path.

## Licences

Code: MIT (`LICENSE`). Documentation and synthetic data: CC BY 4.0. All data is synthetic.
