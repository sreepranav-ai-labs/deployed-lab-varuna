"""A rule baseline that stands in for a model (used in tests and CI).

It recommends closing any alert whose customer has a note on file, and
escalating the rest. It classifies notes by keywords, so it misses notes phrased differently. Its summaries are built from the computed facts, so they
are always grounded. Its weakness is judgement: it cannot tell whether a note
actually covers the activity.
"""

from __future__ import annotations

import json


KEYWORDS = [("SALARY", ("salary", "bonus", "pension")), ("INHERITANCE", ("inheritance", "probate")),
            ("PROPERTY", ("solicitor", "purchase of a new home")), ("BUSINESS_CASH", ("cash-intensive", "takings")),
            ("FAMILY_SUPPORT", ("family support",))]


def classify_note(note: str) -> str:
    lowered = note.lower()
    if not note:
        return "NONE"
    return next((t for t, words in KEYWORDS if any(w in lowered for w in words)), "OTHER")


def recommend(pack: dict) -> dict:
    facts = {f["id"]: f["value"] for f in pack["facts"]}
    note = pack["file_note"]["text"] if pack["file_note"]["text"] != "(no note on file)" else ""
    rec = "RECOMMEND_CLOSE" if note else "ESCALATE"
    alerted = [t["txn_id"] for t in pack["transactions"] if t["alerted"]][:3]
    summary = (f"{pack['alert']['rule'].replace('_', ' ').title()} alert: inflow {facts['F1']} [F1] and outflow "
               f"{facts['F2']} [F2] across {facts['F7']} counterparties [F7].")
    reasons = [{"claim": f"Alerted inflow is {facts['F4']} times declared monthly income.", "evidence": ["F4", "F9"]},
               {"claim": "Alerted transactions are listed.", "evidence": alerted or ["F1"]}]
    if note:
        reasons.append({"claim": "The customer's file has a note.", "evidence": ["N1"]})
    return {"note_type": classify_note(note), "note_purpose": note[:60], "recommendation": rec,
            "summary": summary, "reasons": reasons}


def mock_model(messages: list[dict]) -> str:
    text = messages[-1]["content"]
    pack = json.loads(text[text.index("Evidence pack:") + len("Evidence pack:"):])
    return json.dumps(recommend(pack))
