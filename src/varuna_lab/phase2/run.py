"""Run the alert investigator over an m2 split, once or several times.

    python -m varuna_lab.phase2.run --split golden --out runs/m2-baseline
    python -m varuna_lab.phase2.run --split dev --mode agent --repeats 3 --out runs/m2-agent-dev      # with LAB_PROVIDER set
    python -m varuna_lab.phase2.run --split dev --mode workflow --out runs/m2-workflow-dev

Writes, for each repeat k: predictions_r<k>.jsonl, the analyst queue and the drafts; plus traces and
ops.json. It also proves the run changed no data: data/ is fingerprinted before and after.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
from pathlib import Path

from deployed_kit import Gateway, Tracer

from .. import data
from . import agent as agent_module
from .agent import as_dict, investigate, run_workflow
from .mock import scripted_model


def fingerprint(folder: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(folder)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def save_draft_narrative(out: Path, r: dict, repeat: int) -> None:
    """The one write in this system: a draft for the analyst, never a disposition."""
    drafts = out / "drafts"
    drafts.mkdir(exist_ok=True)
    lines = [f"# Draft: alert {r['alert_id']} (run {repeat})", "",
             f"Status: {r['status']}. Recommendation for the analyst to consider: {r['recommendation']}", "",
             r["summary"] or "(no narrative)", ""]
    for label, key in (("Red flags found", "red_flags"), ("Checks still missing", "missing"), ("Open questions", "open_questions")):
        if r[key]:
            lines += [f"{label}:"] + [f"- {x}" for x in r[key]] + [""]
    (drafts / f"{r['alert_id']}-r{repeat}.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="golden", choices=["dev", "golden"])
    ap.add_argument("--mode", default="agent", choices=["agent", "workflow"])
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--out", default="runs/m2-latest")
    ap.add_argument("--limit", type=int, default=0, help="investigate only the first N alerts")
    ap.add_argument("--temperature", type=float, default=0.0,
                    help="sampling temperature; repeats measure consistency only when it is above 0")
    args = ap.parse_args(argv)

    provider = os.getenv("LAB_PROVIDER", "mock")
    if provider == "ollama":
        os.environ.setdefault("LAB_NUM_CTX", "8192")  # set before the agent reads it
    gateway = Gateway(provider=provider, mock_fn=scripted_model if provider == "mock" else None,
                      model=os.getenv("LAB_MODEL", "scripted" if provider == "mock" else None))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "traces.jsonl").unlink(missing_ok=True)
    tracer = Tracer(out / "traces.jsonl")
    before = fingerprint(data.DATA)

    alerts = data.m2_alerts(args.split)[: args.limit or None]
    agent_module.CONTEXT = int(os.getenv("LAB_NUM_CTX", "0") or 0)
    run = investigate if args.mode == "agent" else run_workflow
    everything = []
    for k in range(1, args.repeats + 1):
        results = []
        for i, alert in enumerate(alerts, 1):
            r = as_dict(run(alert, gateway, tracer, temperature=args.temperature)) | {"repeat": k}
            save_draft_narrative(out, r, k)
            results.append(r)
            if i % 5 == 0:
                print(f"  run {k}: {i}/{len(alerts)}", flush=True)
        with (out / f"predictions_r{k}.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
            fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in results)
        everything += results
    for old in out.glob("predictions_r*.jsonl"):
        if int(old.stem.split("_r")[1]) > args.repeats:
            old.unlink()

    queue = sorted(({k: r[k] for k in ("alert_id", "repeat", "recommendation", "summary", "red_flags", "missing", "status")}
                    for r in everything if r["repeat"] == 1), key=lambda q: (q["recommendation"] == "RECOMMEND_CLOSE", q["alert_id"]))
    with (out / "analyst_queue.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        fh.writelines(json.dumps(q, ensure_ascii=False) + "\n" for q in queue)

    n = len(everything)
    lat = sorted(r["latency_ms"] for r in everything)
    steps = sorted(r["steps"] for r in everything)
    ops = {
        "provider": gateway.provider, "model": gateway.model, "mode": args.mode, "split": args.split,
        "temperature": args.temperature, "context_window": os.getenv("LAB_NUM_CTX", "default"),
        "alerts": len(alerts), "repeats": args.repeats, "runs": n,
        "data_unchanged": fingerprint(data.DATA) == before,
        "invalid_output_rate": round(sum("invalid_output" in r["flags"] for r in everything) / n, 4),
        "infra_failure_rate": round(sum(r["infra_failures"] > 0 for r in everything) / n, 4),
        "budget_exhausted_rate": round(sum(any(f.endswith("budget_exhausted") for f in r["flags"]) for r in everything) / n, 4),
        "context_full_rate": round(sum("context_full" in r["flags"] for r in everything) / n, 4),
        "max_prompt_tokens": max(r["max_prompt_tokens"] for r in everything),
        "loop_guard_rate": round(sum(any(f.startswith("loop_guard") for f in r["flags"]) for r in everything) / n, 4),
        "scope_violation_attempts": sum(r["scope_violations"] for r in everything),
        "tool_calls_per_alert": round(sum(r["tool_calls"] for r in everything) / n, 2),
        "model_calls_p50": statistics.median(steps), "model_calls_p95": steps[max(0, int(n * 0.95) - 1)],
        "latency_ms_p50": round(statistics.median(lat), 1), "latency_ms_p95": round(lat[max(0, int(n * 0.95) - 1)], 1),
        "tokens_per_alert": round(sum(r["tokens_in"] + r["tokens_out"] for r in everything) / n, 1),
        "cost_per_alert": round(sum(r["cost"] for r in everything) / n, 6),
    }
    (out / "ops.json").write_text(json.dumps(ops, indent=2), encoding="utf-8")
    print(json.dumps(ops, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
