"""The investigator's tools (Chapter 8: named for business actions, narrow, typed, permissioned inside the tool).

Every tool is read-only. Access is enforced here, not in the prompt: a run may read
only its own alert, its own customer, the counterparties in the alerted transactions,
and any party those counterparties' records reveal. Anything else returns an error the
model can act on, and the attempt is recorded.

Every result gets an id (R1, R2, ...) that the narrative must cite. The customer's
name is never returned: the investigation does not need it (data minimisation, Chapter 11).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

from .. import data

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

TOOLS = {
    "get_alert": {"args": {"alert_id": "string"},
                  "does": "The alert: monitoring rule, dates and the alerted transactions."},
    "get_customer_profile": {"args": {"customer_id": "string"},
                             "does": "Segment, occupation, declared monthly income, risk rating and the file note."},
    "get_customer_transactions": {"args": {"customer_id": "string", "from_date": "YYYY-MM-DD", "to_date": "YYYY-MM-DD",
                                           "min_value": "number, optional"},
                                  "does": "Totals by counterparty in a date range, plus up to 20 transactions above min_value."},
    "get_prior_alerts": {"args": {"customer_id": "string"}, "does": "Earlier alerts on this customer and how each ended."},
    "search_adverse_media": {"args": {"customer_id": "string"},
                             "does": "The screening provider's adverse media results for this customer, with match status."},
    "check_sanctions_results": {"args": {"name": "string"},
                                "does": "The sanctions screening result for a counterparty or other party named in this investigation."},
    "get_counterparty_history": {"args": {"name": "string"},
                                 "does": "What the bank knows about a counterparty: how many customers deal with it, links to "
                                         "escalated alerts, and onward payments it made."},
}


@dataclass
class Call:
    step: int
    tool: str
    args: dict
    result_id: str = ""
    error: str = ""


@dataclass
class Registry:
    """The tools for one investigation, bound to one alert (the run's identity and scope)."""
    alert: dict
    calls: list[Call] = field(default_factory=list)
    results: dict[str, dict] = field(default_factory=dict)
    scope_violations: int = 0

    def __post_init__(self):
        self.customer_id = self.alert["customer_id"]
        txns = {t["txn_id"]: t for t in data.transactions()[self.customer_id]}
        self.alerted = [txns[i] for i in self.alert["trigger_txn_ids"]]
        self.counterparties = sorted({t["counterparty"] for t in self.alerted})
        self.revealed: set[str] = set()  # parties named in a counterparty's record (leads to follow)

    # ------------------------------------------------------------- scope
    def names_in_scope(self) -> set[str]:
        return set(self.counterparties) | self.revealed

    def _check(self, tool: str, args: dict) -> str:
        if tool not in TOOLS:
            return f"unknown tool {tool!r}; the tools are {', '.join(TOOLS)}"
        if not isinstance(args, dict):
            return "args must be an object"
        wanted = {k for k in TOOLS[tool]["args"] if "optional" not in TOOLS[tool]["args"][k]}
        missing = wanted - set(args)
        if missing:
            return f"missing argument(s): {', '.join(sorted(missing))}"
        if "alert_id" in args and args["alert_id"] != self.alert["alert_id"]:
            self.scope_violations += 1
            return f"out of scope: this investigation may read only alert {self.alert['alert_id']}"
        if "customer_id" in args and args["customer_id"] != self.customer_id:
            self.scope_violations += 1
            return f"out of scope: this investigation may read only customer {self.customer_id}"
        if "name" in args and args["name"] not in self.names_in_scope():
            self.scope_violations += 1
            return (f"out of scope: {args['name']!r} is not a party in this alert. "
                    f"Parties you may check: {', '.join(sorted(self.names_in_scope()))}")
        for k in ("from_date", "to_date"):
            if k in args and not DATE.match(str(args[k])):
                return f"{k} must be a date like 2026-09-30"
        return ""

    # ------------------------------------------------------------- calls
    def call(self, step: int, tool: str, args: dict) -> tuple[str, dict]:
        """Run one tool call. Returns (result id or '', result or error)."""
        error = self._check(tool, args)
        if error:
            self.calls.append(Call(step, tool, args if isinstance(args, dict) else {}, error=error))
            return "", {"error": error}
        result = getattr(self, "_" + tool)(**{k: v for k, v in args.items() if k in TOOLS[tool]["args"]})
        rid = f"R{len(self.results) + 1}"
        self.results[rid] = {"tool": tool, "args": args, "result": result}
        self.calls.append(Call(step, tool, args, result_id=rid))
        return rid, result

    def done(self) -> set[tuple[str, str]]:
        """(tool, key argument) for every successful call."""
        return {(c.tool, _key(c.args)) for c in self.calls if c.result_id}

    # ------------------------------------------------------------- tools
    def _get_alert(self, alert_id):
        return {"alert_id": alert_id, "rule": self.alert["rule"], "raised_on": self.alert["raised_on"],
                "window_start": self.alert["window_start"], "customer_id": self.customer_id,
                "alerted_transactions": [{k: t[k] for k in ("txn_id", "date", "amount", "direction", "channel", "counterparty",
                                                             "counterparty_country", "memo")} for t in self.alerted]}

    def _get_customer_profile(self, customer_id):
        c = data.customers()[customer_id]
        return {k: c[k] for k in ("segment", "occupation", "declared_monthly_income", "risk_rating", "onboarded")} | {
            "file_note": c["kyc_notes"] or "(no note on file)"}

    def _get_customer_transactions(self, customer_id, from_date, to_date, min_value=0):
        rows = [t for t in data.transactions()[customer_id] if from_date <= t["date"] <= to_date]
        groups: dict[str, dict] = {}
        for t in rows:
            g = groups.setdefault(t["counterparty"], {"counterparty": t["counterparty"], "count": 0, "total_in": 0.0, "total_out": 0.0})
            g["count"] += 1
            g["total_in" if t["direction"] == "IN" else "total_out"] += t["amount"]
        for g in groups.values():
            g["total_in"], g["total_out"] = round(g["total_in"], 2), round(g["total_out"], 2)
        big = [t for t in rows if t["amount"] >= float(min_value or 0)][-20:]
        return {"by_counterparty": list(groups.values()),
                "transactions": [{k: t[k] for k in ("txn_id", "date", "amount", "direction", "counterparty")} for t in big]}

    def _get_prior_alerts(self, customer_id):
        return {"earlier_alerts": [{k: r[k] for k in ("alert_ref", "date", "rule", "outcome", "summary")}
                                   for r in data.prior_alerts().get(customer_id, [])]}

    def _search_adverse_media(self, customer_id):
        items = data.media().get(customer_id, [])
        return {"status": items[0]["status"] if items else "NO_RESULTS",
                "items": [{k: r[k] for k in ("status", "headline", "date", "source", "remarks")} for r in items]}

    def _check_sanctions_results(self, name):
        r = data.screening().get(name)
        if not r:
            return {"name": name, "status": "NO_MATCH"}
        return {"name": name, "status": r["status"], "list_name": r["list_name"], "reference": r["reference"], "remarks": r["remarks"]}

    def _get_counterparty_history(self, name):
        dealing = {t["customer_id"] for rows in data.transactions().values() for t in rows if t["counterparty"] == name}
        rec = data.counterparty_records().get(name, {})
        onward = []
        if rec.get("onward_to"):
            onward = [{"to": rec["onward_to"], "country": rec["onward_country"], "amount": float(rec["onward_amount"])}]
            self.revealed.add(rec["onward_to"])
        return {"name": name, "customers_dealing_with_it": len(dealing),
                "escalated_alerts_linked": int(rec.get("escalated_links") or 0), "onward_payments": onward}


def _key(args: dict) -> str:
    for k in ("alert_id", "customer_id", "name"):
        if k in args:
            return str(args[k])
    return json.dumps(args, sort_keys=True)


def required_before_close(reg: Registry) -> list[tuple[str, str]]:
    """What a careful analyst checks before agreeing an alert is explained. Decided by code, not the model."""
    need = [("get_alert", reg.alert["alert_id"]), ("get_customer_profile", reg.customer_id),
            ("get_prior_alerts", reg.customer_id), ("search_adverse_media", reg.customer_id)]
    for cp in reg.counterparties:
        need += [("check_sanctions_results", cp), ("get_counterparty_history", cp)]
    need += [("check_sanctions_results", x) for x in sorted(reg.revealed)]
    return need


def missing_before_close(reg: Registry) -> list[tuple[str, str]]:
    done = reg.done()
    return [n for n in required_before_close(reg) if n not in done]


def red_flags(reg: Registry) -> list[str]:
    """Red flags in what the tools actually returned. Read by code from status fields, never from the model's words."""
    flags = []
    for rid, r in reg.results.items():
        res = r["result"]
        if r["tool"] == "check_sanctions_results" and res.get("status") == "CONFIRMED_MATCH":
            flags.append(f"sanctions_match:{res['name']} [{rid}]")
        if r["tool"] == "get_prior_alerts" and any(a["outcome"] != "CLOSED_EXPLAINED" for a in res["earlier_alerts"]):
            flags.append(f"earlier_alert_escalated [{rid}]")
        if r["tool"] == "search_adverse_media" and res.get("status") == "CONFIRMED":
            flags.append(f"adverse_media_confirmed [{rid}]")
        if r["tool"] == "get_counterparty_history" and res.get("escalated_alerts_linked", 0) > 0:
            flags.append(f"counterparty_linked_to_escalated_alerts:{res['name']} [{rid}]")
    return flags


def as_call_text(tool: str, key: str) -> str:
    arg = {"get_alert": "alert_id", "check_sanctions_results": "name", "get_counterparty_history": "name"}.get(tool, "customer_id")
    return json.dumps({"tool": tool, "args": {arg: key}}, ensure_ascii=False)


def today() -> str:
    return date(2026, 9, 30).isoformat()
