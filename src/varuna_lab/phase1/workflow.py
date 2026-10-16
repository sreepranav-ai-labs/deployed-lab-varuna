"""Phase 1: summarise an AML alert with its evidence and recommend a next step.

The model makes one judgement: does the customer's documented reason cover the
activity? Everything else is code (Chapter 7):
  - the figures are computed before the model sees the alert
  - every citation and every number in the summary is checked against the evidence
  - the model reads the file note and classifies the kind of money it describes (salary, inheritance, ...)
  - code checks that every alerted transaction looks like that kind of money, and checks amounts and countries
  - a close needs the model's recommendation AND every check to agree (a documented reason, the activity
    fitting the note's type, amounts, countries, a grounded summary). Code may block a close; it never creates one.
  - nothing is ever closed: every alert waits for an analyst
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from deployed_kit import Gateway, Tracer

from ..evidence import ALIASES, NOTE_TYPES, build_pack, code_checks, describe_activity, evidence_ids, has_note, purpose_fits
from .prompts import SYSTEM, USER

RECOMMENDATIONS = ("ESCALATE", "RECOMMEND_CLOSE")
ID_OR_DATE = re.compile(r"\[[^\]]*\]|\b[TFAC]-?\d+\b|\b\d{4}-\d{2}(?:-\d{2})?\b")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


@dataclass
class Result:
    alert_id: str
    recommendation: str
    model_recommendation: str
    summary: str
    reasons: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    code_checks: dict = field(default_factory=dict)
    note_type: str = ""
    note_purpose: str = ""
    purpose_fits: bool = False
    invalid_citations: list = field(default_factory=list)
    unsupported_numbers: list = field(default_factory=list)
    grounded: bool = False
    valid_output: bool = False
    status: str = "AWAITING_ANALYST"
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: float = 0.0
    cost: float = 0.0


def as_dict(r: Result) -> dict:
    return asdict(r)


def _numbers_in(value) -> list[float]:
    return [float(n.replace(",", "")) for n in NUMBER.findall(str(value)) if n.replace(",", "").replace(".", "").isdigit()]


def allowed_numbers(pack: dict) -> list[float]:
    found = set()
    for n in _numbers_in(json.dumps(pack)) + _numbers_in(describe_activity(pack)):
        found |= {n, round(n), round(n, 1), round(n * 100, 1), round(n * 100)}
    return sorted(found)


def unsupported(text: str, allowed: list[float]) -> list[str]:
    bad = []
    for raw in NUMBER.findall(ID_OR_DATE.sub(" ", text)):
        x = float(raw.replace(",", ""))
        if x <= 100 and "." not in raw:
            continue  # small whole numbers (counts, days, hours, 100%) read naturally in prose
        if not any(abs(x - a) <= max(0.005 * abs(a), 0.5) for a in allowed):
            bad.append(raw)
    return bad


def check(output: dict, pack: dict) -> tuple[list[str], list[str]]:
    ids = evidence_ids(pack)
    allowed = allowed_numbers(pack)
    cited = set(re.findall(r"\[([^\]]+)\]", output.get("summary", "")))
    text = output.get("summary", "")
    for r in output.get("reasons", []) or []:
        cited |= set(r.get("evidence", []) or [])
        text += " " + str(r.get("claim", ""))
    cited = {ALIASES.get(c.strip(), c.strip()) for part in cited for c in str(part).split(",")}
    return sorted(c for c in cited if c not in ids), unsupported(text, allowed)


def _ask(gateway: Gateway, pack: dict, retry_note: str = ""):
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": USER.format(note=pack["file_note"]["text"], activity=describe_activity(pack),
                                                     pack=json.dumps(pack, ensure_ascii=False)) + retry_note}]
    return gateway.complete(messages, json_mode=True)


def process(alert: dict, gateway: Gateway, tracer: Tracer) -> Result:
    trace = tracer.new_trace()
    pack = build_pack(alert)
    flags: list[str] = []
    output, completions = None, []
    with tracer.span(trace, "summarise", alert_id=alert["alert_id"]) as span:
        for attempt in range(2):
            c = _ask(gateway, pack, "" if attempt == 0 else
                     "\n\nYour last reply was not valid. Reply with the JSON object only, recommendation ESCALATE or RECOMMEND_CLOSE.")
            completions.append(c)
            try:
                candidate = c.json()
                if candidate.get("recommendation") in RECOMMENDATIONS and isinstance(candidate.get("summary"), str):
                    output = candidate
                    break
            except (ValueError, json.JSONDecodeError):
                pass
            flags.append("malformed_output")
        span["attempts"] = len(completions)

    usage = dict(tokens_in=sum(c.tokens_in for c in completions), tokens_out=sum(c.tokens_out for c in completions),
                 latency_ms=sum(c.latency_ms for c in completions), cost=sum(c.cost for c in completions))
    if output is None:
        return Result(alert["alert_id"], "ESCALATE", "INVALID", "", flags=flags + ["invalid_output"], **usage)

    bad_ids, bad_numbers = check(output, pack)
    reasons = output.get("reasons") or []
    grounded = not bad_ids and not bad_numbers and bool(reasons)
    model_rec = output["recommendation"]
    note_type = str(output.get("note_type", "")).upper()
    note_type = note_type if note_type in NOTE_TYPES else "OTHER"
    fits = purpose_fits(note_type, pack)
    exact = code_checks(pack)
    with tracer.span(trace, "decide", alert_id=alert["alert_id"]) as span:
        # The model reads the note (its type); code checks the transactions against that type, the amounts and countries.
        blockers = []
        if not has_note(pack):
            blockers.append("no_documented_reason")
        if not fits:
            blockers.append(f"activity_does_not_fit_{note_type.lower()}")
        if exact["amount_within_note"] is False:
            blockers.append("exceeds_note_amount")
        if exact["countries_in_note"] is False:
            blockers.append("country_not_in_note")
        if not grounded:
            blockers.append("ungrounded")
        # Code may block a close, never create one: a close needs the model AND every check to agree.
        rec = "RECOMMEND_CLOSE" if model_rec == "RECOMMEND_CLOSE" and not blockers else "ESCALATE"
        if model_rec == "RECOMMEND_CLOSE" and rec == "ESCALATE":
            flags += [f"close_blocked:{b}" for b in blockers]
        if model_rec == "ESCALATE" and not blockers:
            flags.append("model_escalated_but_checks_pass")  # inconsistent: shown to the analyst, stays ESCALATE
        if not grounded:
            flags.append("ungrounded_summary")
        span["flags"] = flags
    return Result(alert["alert_id"], rec, model_rec, output["summary"], reasons, flags, exact, note_type,
                  str(output.get("note_purpose", "")), fits, bad_ids, bad_numbers, grounded, True, **usage)
