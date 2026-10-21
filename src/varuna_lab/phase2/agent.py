"""Phase 2: the alert investigator, as an agent and as a fixed workflow (Chapters 7 and 8).

agent     the model decides which tool to call next, within budgets, until it gives a final answer
workflow  code calls every required tool in a fixed order, then the model reads the results once

Both use the same tools, the same run record and the same decision code, so the
evaluation can compare the two shapes on the same alerts.

The harness, not the model, enforces:
  budgets      at most MAX_STEPS model replies and MAX_SECONDS per alert
  loop guard   the same call three times in a row is refused once, then the run stops
  retries      one retry after an invalid reply; one retry after a failed model call (an
               infrastructure failure, counted apart from the agent's own errors)
  the draft    the narrative is saved as a draft for the analyst by the harness; the model holds no write tool
  check        a close requested before the required checks is sent back once with the list; a second
               early close becomes ABSTAIN
  context      only the latest message carries the checks still required and the steps left; older copies are
               dropped before each call, so a long investigation does not fill the context with stale lists
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field

from deployed_kit import Gateway, Tracer

from . import prompts
from .decide import decide
from .tools import Registry, as_call_text, missing_before_close, required_before_close

MAX_STEPS = 30
MAX_SECONDS = 240
CONTEXT = int(os.getenv("LAB_NUM_CTX", "0") or 0)


@dataclass
class Result:
    alert_id: str
    mode: str
    recommendation: str
    model_recommendation: str = "NONE"
    note_type: str = ""
    summary: str = ""
    reasons: list = field(default_factory=list)
    open_questions: list = field(default_factory=list)
    red_flags: list = field(default_factory=list)
    blockers: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    invalid_citations: list = field(default_factory=list)
    unsupported_numbers: list = field(default_factory=list)
    grounded: bool = False
    trajectory: list = field(default_factory=list)
    steps: int = 0
    tool_calls: int = 0
    scope_violations: int = 0
    infra_failures: int = 0
    invalid_replies: int = 0
    status: str = "AWAITING_ANALYST"
    tokens_in: int = 0
    tokens_out: int = 0
    max_prompt_tokens: int = 0
    latency_ms: float = 0.0
    cost: float = 0.0


def as_dict(r: Result) -> dict:
    return asdict(r)


def _required_text(reg: Registry) -> str:
    missing = missing_before_close(reg)
    return "none" if not missing else "; ".join(as_call_text(t, k) for t, k in missing)


class _Model:
    """One model call with the harness's retry rules and usage accounting."""

    def __init__(self, gateway: Gateway, temperature: float):
        self.gateway, self.temperature, self.completions, self.infra_failures = gateway, temperature, [], 0

    def ask(self, messages: list[dict]):
        for _ in range(2):
            try:
                c = self.gateway.complete(messages, json_mode=True, temperature=self.temperature)
                self.completions.append(c)
                return c
            except Exception:  # a timeout, a refused connection, a quota error: not the agent's judgement
                self.infra_failures += 1
        return None

    def usage(self) -> dict:
        cs = self.completions
        return dict(tokens_in=sum(c.tokens_in for c in cs), tokens_out=sum(c.tokens_out for c in cs),
                    max_prompt_tokens=max((c.tokens_in for c in cs), default=0), cost=sum(c.cost for c in cs))


STATUS = re.compile(r"\n\nStill required before a close: .*", re.S)


def _current(messages: list[dict]) -> list[dict]:
    """The messages the model sees: the checklist and step count only in the latest one (Chapter 8: return less, keep it current)."""
    last = len(messages) - 1
    return [m if i == last or m["role"] != "user" else {**m, "content": STATUS.sub("", m["content"])}
            for i, m in enumerate(messages)]


def _parse(c) -> dict | None:
    try:
        reply = c.json()
    except (ValueError, json.JSONDecodeError):
        return None
    if isinstance(reply.get("final"), dict):
        return reply
    if isinstance(reply.get("tool"), str):
        reply.setdefault("args", {})
        return reply
    return None


def _finish(alert: dict, mode: str, reg: Registry, final: dict | None, flags: list, steps: int,
            model: _Model, started: float) -> Result:
    d = decide(final, reg)
    final = final or {}
    return Result(alert["alert_id"], mode, d["recommendation"], d["model_recommendation"], d["note_type"],
                  str(final.get("summary", "")), final.get("reasons") or [], final.get("open_questions") or [],
                  d["red_flags"], d["blockers"], d["missing"], flags, d["invalid_citations"], d["unsupported_numbers"],
                  d["grounded"], [asdict(c) for c in reg.calls], steps, sum(1 for c in reg.calls),
                  reg.scope_violations, model.infra_failures, sum(f == "invalid_reply" for f in flags),
                  latency_ms=round((time.perf_counter() - started) * 1000, 1), **model.usage())


def investigate(alert: dict, gateway: Gateway, tracer: Tracer, max_steps: int = MAX_STEPS,
                max_seconds: float = MAX_SECONDS, temperature: float = 0.0) -> Result:
    """The agent: the model chooses each tool call."""
    started, trace = time.perf_counter(), tracer.new_trace()
    reg, model, flags = Registry(alert), _Model(gateway, temperature), []
    messages = [{"role": "system", "content": prompts.SYSTEM},
                {"role": "user", "content": prompts.START.format(alert_id=alert["alert_id"], customer_id=alert["customer_id"],
                                                                 required=_required_text(reg), steps=max_steps)}]
    recent: list[str] = []
    invalid_in_a_row, loop_warned, returned_once, final = 0, False, False, None
    step = 0
    for step in range(1, max_steps + 1):
        if time.perf_counter() - started > max_seconds:
            flags.append("time_budget_exhausted")
            break
        c = model.ask(_current(messages))
        if c is None:
            flags.append("infra_failure")
            break
        if CONTEXT and c.tokens_in >= CONTEXT * 0.95 and "context_full" not in flags:
            flags.append("context_full")  # the model may no longer see the start of the conversation
        reply = _parse(c)
        if reply is None:
            flags.append("invalid_reply")
            invalid_in_a_row += 1
            if invalid_in_a_row == 2:
                flags.append("invalid_output")
                break
            messages += [{"role": "assistant", "content": c.text}, {"role": "user", "content": prompts.INVALID}]
            continue
        invalid_in_a_row = 0
        if "final" in reply:
            wants_close = isinstance(reply["final"], dict) and reply["final"].get("recommendation") == "RECOMMEND_CLOSE"
            if wants_close and missing_before_close(reg) and not returned_once:
                # Check and revise (Chapter 8): send an incomplete close back once, with what is missing.
                returned_once = True
                flags.append("close_returned_for_checks")
                messages += [{"role": "assistant", "content": json.dumps(reply, ensure_ascii=False)},
                             {"role": "user", "content": prompts.CLOSE_TOO_EARLY.format(required=_required_text(reg),
                                                                                         steps=max_steps - step)}]
                continue
            final = reply["final"]
            break
        sig = json.dumps([reply["tool"], reply["args"]], sort_keys=True, default=str)
        recent = (recent + [sig])[-3:]
        messages.append({"role": "assistant", "content": json.dumps(reply, ensure_ascii=False)})
        if len(recent) == 3 and len(set(recent)) == 1:
            if loop_warned:
                flags.append("loop_guard_stop")
                break
            loop_warned = True
            flags.append("loop_guard_warning")
            messages.append({"role": "user", "content": prompts.LOOP})
            continue
        with tracer.span(trace, "tool", alert_id=alert["alert_id"], tool=reply["tool"]) as span:
            rid, result = reg.call(step, reply["tool"], reply["args"])
            span["result_id"] = rid
        left = max_steps - step
        if rid:
            text = prompts.AFTER_CALL.format(rid=rid, tool=f"{reply['tool']}({json.dumps(reply['args'], ensure_ascii=False)})",
                                             result=json.dumps(result, ensure_ascii=False), required=_required_text(reg), steps=left)
        else:
            text = prompts.AFTER_ERROR.format(error=result["error"], required=_required_text(reg), steps=left)
        messages.append({"role": "user", "content": text})
    else:
        flags.append("step_budget_exhausted")
    return _finish(alert, "agent", reg, final, flags, step, model, started)


def run_workflow(alert: dict, gateway: Gateway, tracer: Tracer, temperature: float = 0.0) -> Result:
    """The fixed workflow: code makes every required call, then the model reads the results once."""
    started, trace = time.perf_counter(), tracer.new_trace()
    reg, model, flags = Registry(alert), _Model(gateway, temperature), []
    step = 0
    while missing_before_close(reg):  # following leads: history may reveal parties to screen
        tool, key = missing_before_close(reg)[0]
        arg = {"get_alert": "alert_id", "check_sanctions_results": "name", "get_counterparty_history": "name"}.get(tool, "customer_id")
        step += 1
        with tracer.span(trace, "tool", alert_id=alert["alert_id"], tool=tool):
            reg.call(step, tool, {arg: key})
    results = "\n\n".join(f"{rid} = {r['tool']}({json.dumps(r['args'], ensure_ascii=False)}) returned:\n"
                          f"{json.dumps(r['result'], ensure_ascii=False)}" for rid, r in reg.results.items())
    messages = [{"role": "system", "content": prompts.SYSTEM},
                {"role": "user", "content": prompts.START.format(alert_id=alert["alert_id"], customer_id=alert["customer_id"],
                                                                 required="none", steps=1)
                 + "\n\nEvery tool has already been called for you. The results:\n\n" + results
                 + "\n\nGive your final answer now."}]
    final = None
    for _ in range(2):
        c = model.ask(messages)
        if c is None:
            flags.append("infra_failure")
            break
        reply = _parse(c)
        if reply and "final" in reply:
            final = reply["final"]
            break
        flags.append("invalid_reply")
        messages += [{"role": "assistant", "content": c.text}, {"role": "user", "content": prompts.INVALID}]
    else:
        flags.append("invalid_output")
    return _finish(alert, "workflow", reg, final, flags, len(model.completions), model, started)


def required_calls(alert: dict) -> list:
    return required_before_close(Registry(alert))
