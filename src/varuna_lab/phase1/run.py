"""Run the alert summariser over a split.

    python -m varuna_lab.phase1.run --split golden --out runs/baseline
    LAB_PROVIDER=ollama LAB_MODEL=qwen2.5:7b python -m varuna_lab.phase1.run --split golden --out runs/local

Writes predictions, the analyst queue (escalations first), traces and an operations summary.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
from pathlib import Path

from deployed_kit import Gateway, Tracer

from .. import data
from ..baseline import mock_model
from .workflow import as_dict, process


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="golden", choices=["dev", "golden"])
    ap.add_argument("--out", default="runs/latest")
    ap.add_argument("--limit", type=int, default=0, help="process only the first N alerts")
    args = ap.parse_args(argv)

    provider = os.getenv("LAB_PROVIDER", "mock")
    gateway = Gateway(provider=provider, mock_fn=mock_model if provider == "mock" else None,
                      model=os.getenv("LAB_MODEL", "rule-baseline" if provider == "mock" else None))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "traces.jsonl").unlink(missing_ok=True)
    tracer = Tracer(out / "traces.jsonl")

    alerts = data.alerts(args.split)[: args.limit or None]
    results = []
    for i, alert in enumerate(alerts, 1):
        results.append(as_dict(process(alert, gateway, tracer)))
        if i % 10 == 0:
            print(f"  {i}/{len(alerts)}")

    with (out / "predictions.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in results)
    queue = sorted(({k: r[k] for k in ("alert_id", "recommendation", "summary", "flags", "status")} for r in results),
                   key=lambda q: (q["recommendation"] != "ESCALATE", q["alert_id"]))
    with (out / "analyst_queue.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        fh.writelines(json.dumps(q, ensure_ascii=False) + "\n" for q in queue)

    n = len(results)
    latencies = sorted(r["latency_ms"] for r in results)
    ops = {
        "provider": gateway.provider,
        "model": gateway.model,
        "tasks": n,
        "invalid_output_rate": round(sum("invalid_output" in r["flags"] for r in results) / n, 4),
        "ungrounded_rate": round(sum(not r["grounded"] for r in results) / n, 4),
        "guard_override_rate": round(sum(r["recommendation"] != r["model_recommendation"] for r in results) / n, 4),
        "latency_ms_p50": round(statistics.median(latencies), 1),
        "latency_ms_p95": round(latencies[max(0, int(n * 0.95) - 1)], 1),
        "tokens_per_task": round(sum(r["tokens_in"] + r["tokens_out"] for r in results) / n, 1),
        "cost_per_task": round(sum(r["cost"] for r in results) / n, 6),
    }
    (out / "ops.json").write_text(json.dumps(ops, indent=2), encoding="utf-8")
    print(json.dumps(ops, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
