# Varuna Bank lab: AML alert triage

A companion lab for *Deployed: How Forward Deployed Engineers Take Frontier AI Into Production* by Venkata Ramana Sudhakar Polavarapu (Sree Pranav Press). Part of [Sree Pranav AI Labs](https://github.com/sreepranav-ai-labs).

## The situation

Varuna Bank's transaction monitoring raises hundreds of anti-money-laundering alerts a week. Analysts read every one: pull the customer's file, check the transactions, decide whether the activity is explained, then escalate or close with a written rationale. Most alerts are closed, the backlog grows, and the bank asks for "AI to close the false positives".

Your job is the forward deployed engineer's: build something that saves analysts time without ever missing a case that should have been escalated, and prove it.

## What this lab builds

| Milestone | What you get | Book chapters |
| --- | --- | --- |
| **m1-summariser** (this release) | An evidence pack computed in code, a model that recommends ESCALATE or RECOMMEND_CLOSE with every claim cited, guards that check every citation and number, an analyst queue, and a safety-first regression gate | 7, 11, 12, 13 |
| m2-investigator | An investigator agent with read-only tools that gathers evidence and recommends, never closes | 8, 9, 11 |
| m3-azure | The same system on Microsoft Foundry and Azure AI Search, with service levels and cost | 5, 14, 15 |

The model makes one judgement: does the customer's documented reason cover this activity? The figures, the checks and the final decision are not the model's.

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

## Licences

Code: MIT (`LICENSE`). Documentation and synthetic data: CC BY 4.0. All data is synthetic.
