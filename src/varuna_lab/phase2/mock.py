"""A scripted stand-in for the model (used in tests and CI).

As an agent it makes exactly the calls the harness lists as still required, in order,
then answers; it escalates at once when the file has no note. It reads the file note by
keywords, like the m1 baseline, and recommends closing whenever there is a note:
deliberately naive, so the decision code has to catch every red flag and every
unexplained alert.
"""

from __future__ import annotations

import json
import re

from ..baseline import classify_note

NOTE = re.compile(r'"file_note": "((?:[^"\\]|\\.)*)"')


def scripted_model(messages: list[dict]) -> str:
    last = messages[-1]["content"]
    text = "\n".join(m["content"] for m in messages)  # the whole conversation, as the harness sends it
    if '"file_note": "(no note on file)"' in text:
        return json.dumps({"final": {"note_type": "NONE", "recommendation": "ESCALATE",
                                     "summary": "No documented reason on file [R2].",
                                     "reasons": [{"claim": "The file has no note.", "evidence": ["R2"]}]}})
    required = re.search(r"Still required before a close: (.*)", last)
    if required and required.group(1).strip() != "none" and "Give your final answer now" not in last:
        first = required.group(1).split("; ")[0]
        return first
    found = NOTE.search(text)
    note = json.loads(f'"{found.group(1)}"') if found else ""
    note = "" if note == "(no note on file)" else note
    return json.dumps({"final": {
        "note_type": classify_note(note),
        "recommendation": "RECOMMEND_CLOSE" if note else "ESCALATE",
        "summary": "Alert and customer file reviewed [R1] [R2].",
        "reasons": [{"claim": "The alert and the file note were read.", "evidence": ["R1", "R2"]}],
        "open_questions": []}})
