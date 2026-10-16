"""Build the evidence pack for one alert (Chapter 7: code computes, the model explains).

Every figure an analyst might quote is computed here, in code, and given an id
(F1, F2, ...). Transactions keep their own ids (T-000123). The model may only
cite these ids and quote these numbers; the workflow checks that it did.

The customer's name is left out: the model does not need it to judge the
activity, so it never sees it (data minimisation, Chapter 11).
"""

from __future__ import annotations

import re
from datetime import date

from . import data

HIGH_RISK = {"Country Q", "Country R"}
PROFILE_FIELDS = ("customer_id", "segment", "occupation", "declared_monthly_income", "risk_rating", "onboarded", "kyc_notes")


def _d(s: str) -> date:
    return date.fromisoformat(s)


def build_pack(alert: dict) -> dict:
    cust = data.customers()[alert["customer_id"]]
    history = data.transactions().get(alert["customer_id"], [])
    trigger_ids = set(alert["trigger_txn_ids"])
    trig = [t for t in history if t["txn_id"] in trigger_ids]
    start = _d(alert["window_start"])
    window = [t for t in history if _d(t["date"]) >= start or t["txn_id"] in trigger_ids]
    before = [t for t in history if _d(t["date"]) < start and t["txn_id"] not in trigger_ids]

    total_in = sum(t["amount"] for t in trig if t["direction"] == "IN")
    total_out = sum(t["amount"] for t in trig if t["direction"] == "OUT")
    income = cust["declared_monthly_income"]
    ins = [t for t in trig if t["direction"] == "IN"]
    biggest_in = max(ins, key=lambda t: t["amount"]) if ins else None
    out_48h = sum(t["amount"] for t in trig if t["direction"] == "OUT" and biggest_in
                  and 0 <= (_d(t["date"]) - _d(biggest_in["date"])).days <= 2)
    first = min((_d(t["date"]) for t in trig), default=start)
    last_before = max((_d(t["date"]) for t in before), default=None)

    note = cust["kyc_notes"]
    note_max = max(note_amounts(note), default=None)
    months = len({t["date"][:7] for t in trig}) or 1
    per_month = round(max(total_in, total_out) / months, 2)
    facts = {
        "F1": ("Total inflow in the alerted transactions", round(total_in, 2)),
        "F2": ("Total outflow in the alerted transactions", round(total_out, 2)),
        "F3": ("Cash deposits between 9,000 and 9,999.99, just below the 10,000 cash reporting threshold", sum(1 for t in trig if t["channel"] == "CASH" and 9000 <= t["amount"] < 10000)),
        "F4": ("Alerted inflow as a multiple of declared monthly income", round(total_in / income, 1) if income else 0),
        "F5": ("Share of the largest inflow sent out within 2 days", round(out_48h / biggest_in["amount"], 2) if biggest_in else 0),
        "F6": ("Amount sent to or received from higher-risk jurisdictions", round(sum(t["amount"] for t in trig if t["counterparty_country"] in HIGH_RISK), 2)),
        "F7": ("Distinct counterparties in the alerted transactions", len({t["counterparty"] for t in trig})),
        "F8": ("Days without activity before the alerted transactions", (first - last_before).days if last_before else 0),
        "F9": ("Declared monthly income", income),
        "F10": ("Largest amount stated in the file note (0 if none)", note_max or 0),
        "F11": ("Alerted amount per calendar month (larger of inflow or outflow)", per_month),
    }
    return {
        "alert": {k: alert[k] for k in ("alert_id", "rule", "raised_on", "window_start")},
        "file_note": {"id": "N1", "text": cust["kyc_notes"] or "(no note on file)"},
        "customer": {"id": "P1"} | {k: cust[k] for k in PROFILE_FIELDS if k != "kyc_notes"},
        "facts": [{"id": k, "description": d, "value": v} for k, (d, v) in facts.items()],
        "transactions": [{k: t[k] for k in ("txn_id", "date", "amount", "direction", "channel", "counterparty",
                                              "counterparty_country", "memo")} | {"alerted": t["txn_id"] in trigger_ids}
                         for t in window[-30:]],
    }


AMOUNT = re.compile(r"(?<![\d-])(\d{1,3}(?:,\d{3})+|\d{3,})(?![\d-])")


def note_amounts(note: str) -> list[float]:
    """Money amounts stated in a file note; years and dates are ignored."""
    values = [float(m.replace(",", "")) for m in AMOUNT.findall(note)]
    return [v for v in values if not (1900 <= v <= 2100)]


def code_checks(pack: dict) -> dict:
    """The parts of 'does the note cover it?' that code can answer exactly (Chapter 7).

    amount_within_note: the alerted amount per month is within the largest amount the note states
                        (None when the note states no amount)
    countries_in_note:  every higher-risk country in the alerted activity is named in the note
                        (None when no higher-risk country is involved)
    """
    facts = {f["id"]: f["value"] for f in pack["facts"]}
    note = pack["file_note"]["text"]
    amount = None if not facts["F10"] else facts["F11"] <= facts["F10"] * 1.05
    risky = {t["counterparty_country"] for t in pack["transactions"] if t["alerted"] and t["counterparty_country"] in HIGH_RISK}
    countries = None if not risky else all(c in note for c in risky)
    return {"amount_within_note": amount, "countries_in_note": countries}


KINDS = [("branch", "bank branch"), ("payroll", "employer payroll"), ("pension", "pension provider"),
         ("estate of", "deceased person's estate"), ("solicitor", "solicitor"), ("sale proceeds", "property sale proceeds"),
         ("ltd", "company"), ("holdings", "company"), ("trading", "company"), ("utilities", "utility company")]


def counterparty_kind(name: str) -> str:
    lowered = name.lower()
    return next((kind for key, kind in KINDS if key in lowered), "private individual")


def describe_activity(pack: dict) -> str:
    """A plain description of the alerted transactions, written by code, for the model to compare with the note."""
    groups: dict[tuple, list] = {}
    for t in pack["transactions"]:
        if t["alerted"]:
            key = ("in from" if t["direction"] == "IN" else "out to", t["channel"].lower(), t["counterparty"], t["counterparty_country"])
            groups.setdefault(key, []).append(t["amount"])
    lines = []
    for (way, channel, who, country), amounts in groups.items():
        lines.append(f"- {len(amounts)} {channel} payment(s) {way} {who} ({counterparty_kind(who)}, {country}), "
                     f"total {round(sum(amounts), 2):,}")
    return "\n".join(lines)


# What each kind of explanation looks like in the transactions (agreed with the bank's financial crime team).
NOTE_TYPES = ("SALARY", "INHERITANCE", "PROPERTY", "BUSINESS_CASH", "FAMILY_SUPPORT", "OTHER", "NONE")


def purpose_fits(note_type: str, pack: dict) -> bool:
    """Does every alerted transaction look like the kind of money the note describes? Decided by code."""
    alerted = [t for t in pack["transactions"] if t["alerted"]]
    if not alerted:
        return False
    kinds = [(t["direction"], t["channel"], counterparty_kind(t["counterparty"]), t["counterparty"]) for t in alerted]
    note = pack["file_note"]["text"]
    if note_type == "SALARY":
        return all(d == "IN" and k in ("employer payroll", "pension provider") for d, _, k, _ in kinds)
    if note_type == "INHERITANCE":
        return all(d == "IN" and k == "deceased person's estate" for d, _, k, _ in kinds)
    if note_type == "PROPERTY":
        return all(k in ("property sale proceeds", "solicitor") for _, _, k, _ in kinds)
    if note_type == "BUSINESS_CASH":
        return all(d == "IN" and c == "CASH" and k == "bank branch" for d, c, k, _ in kinds)
    if note_type == "FAMILY_SUPPORT":
        return all(d == "OUT" and k == "private individual" and who in note for d, _, k, who in kinds)
    return False


ALIASES = {"kyc_notes": "N1", "file_note": "N1", "note": "N1", "customer": "P1", "profile": "P1"}


def evidence_ids(pack: dict) -> set[str]:
    return {"N1", "P1"} | {f["id"] for f in pack["facts"]} | {t["txn_id"] for t in pack["transactions"]}


def has_note(pack: dict) -> bool:
    return pack["file_note"]["text"] != "(no note on file)"
