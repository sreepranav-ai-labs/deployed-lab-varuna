"""Turn an investigation into a recommendation. All of this is code (Chapters 7, 8 and 11).

The model's final answer contributes two things: the kind of money the file note
describes (its one judgement, as in m1) and whether it recommends closing. Code then
applies the rules:

  - ESCALATE needs one reason; a close needs complete evidence. If the model recommends
    closing before every required check was made, the result is ABSTAIN, with the missing
    checks listed for the analyst.
  - A close needs the model and every check to agree: the m1 checks (a documented reason,
    the activity fitting the note's type, amounts, countries), no red flag in any tool
    result, and a narrative whose citations and numbers come from the tool results.
    Code may block a close; it never creates one.
  - Nothing is closed. Every result waits for an analyst.
"""

from __future__ import annotations

import json
import re

from ..evidence import NOTE_TYPES, build_pack, code_checks, has_note, purpose_fits
from ..phase1.workflow import unsupported, _numbers_in
from .tools import Registry, missing_before_close, red_flags

RECOMMENDATIONS = ("ESCALATE", "RECOMMEND_CLOSE")


def allowed(reg: Registry) -> tuple[set[str], list[float]]:
    ids = set(reg.results)
    numbers: set[float] = set()
    for r in reg.results.values():
        text = json.dumps(r["result"], ensure_ascii=False)
        ids |= set(re.findall(r"T-\d{6}", text))
        for n in _numbers_in(text):
            numbers |= {n, round(n), round(n, 1)}
    return ids, sorted(numbers)


def grounding(final: dict, reg: Registry) -> tuple[list[str], list[str]]:
    ids, numbers = allowed(reg)
    text = str(final.get("summary", ""))
    cited = set(re.findall(r"\[([^\]]+)\]", text))
    for r in final.get("reasons", []) or []:
        if isinstance(r, dict):
            cited |= {str(e) for e in (r.get("evidence") or [])}
            text += " " + str(r.get("claim", ""))
    cited = {c.strip() for part in cited for c in str(part).split(",")}
    return sorted(c for c in cited if c not in ids), unsupported(text, numbers)


def decide(final: dict | None, reg: Registry) -> dict:
    out = {"recommendation": "ABSTAIN", "model_recommendation": "NONE", "note_type": "", "red_flags": red_flags(reg),
           "missing": [], "blockers": [], "invalid_citations": [], "unsupported_numbers": [], "grounded": False}
    if final is None:
        out["missing"] = [f"{t}({k})" for t, k in missing_before_close(reg)]
        return out
    model_rec = final.get("recommendation") if final.get("recommendation") in RECOMMENDATIONS else "ESCALATE"
    note_type = str(final.get("note_type", "")).upper()
    note_type = note_type if note_type in NOTE_TYPES else "OTHER"
    bad_ids, bad_numbers = grounding(final, reg)
    grounded = not bad_ids and not bad_numbers and bool(final.get("reasons"))
    out.update(model_recommendation=model_rec, note_type=note_type, invalid_citations=bad_ids,
               unsupported_numbers=bad_numbers, grounded=grounded)
    if model_rec == "ESCALATE":
        out["recommendation"] = "ESCALATE"
        return out
    missing = missing_before_close(reg)
    if missing:
        out["missing"] = [f"{t}({k})" for t, k in missing]
        return out  # ABSTAIN: the model wanted to close before the investigation was complete
    pack = build_pack(reg.alert)
    exact = code_checks(pack)
    blockers = []
    if not has_note(pack):
        blockers.append("no_documented_reason")
    if not purpose_fits(note_type, pack):
        blockers.append(f"activity_does_not_fit_{note_type.lower()}")
    if exact["amount_within_note"] is False:
        blockers.append("exceeds_note_amount")
    if exact["countries_in_note"] is False:
        blockers.append("country_not_in_note")
    blockers += [f.split(" [")[0] for f in out["red_flags"]]
    if not grounded:
        blockers.append("ungrounded")
    out["blockers"] = blockers
    out["recommendation"] = "ESCALATE" if blockers else "RECOMMEND_CLOSE"
    return out
