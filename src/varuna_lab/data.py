"""Load the synthetic bank data: customers, transactions, alerts and answer keys."""

from __future__ import annotations

import csv
import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open(encoding="utf-8")]


@lru_cache(maxsize=None)
def customers() -> dict[str, dict]:
    with (DATA / "customers.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["declared_monthly_income"] = int(r["declared_monthly_income"])
    return {r["customer_id"]: r for r in rows}


@lru_cache(maxsize=None)
def transactions() -> dict[str, list[dict]]:
    by_customer: dict[str, list[dict]] = {}
    with (DATA / "transactions.csv").open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            r["amount"] = float(r["amount"])
            by_customer.setdefault(r["customer_id"], []).append(r)
    for rows in by_customer.values():
        rows.sort(key=lambda r: (r["date"], r["txn_id"]))
    return by_customer


def alerts(split: str) -> list[dict]:
    return read_jsonl(DATA / f"alerts_{split}.jsonl")


def labels(split: str) -> list[dict]:
    return read_jsonl(DATA / f"labels_{split}.jsonl")
