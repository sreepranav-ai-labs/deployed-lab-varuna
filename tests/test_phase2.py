import json

from deployed_kit import Gateway, Tracer

from varuna_lab import data
from varuna_lab.evidence import NOTE_TYPES
from varuna_lab.phase2.agent import investigate, run_workflow
from varuna_lab.phase2.decide import decide
from varuna_lab.phase2.mock import scripted_model
from varuna_lab.phase2.run import fingerprint
from varuna_lab.phase2.tools import TOOLS, Registry, missing_before_close, required_before_close

TYPE_FOR_RULE = {"STRUCTURING": "BUSINESS_CASH", "RAPID_MOVEMENT": "PROPERTY", "HIGH_RISK_JURISDICTION": "FAMILY_SUPPORT",
                 "INCOME_MISMATCH": "INHERITANCE", "DORMANT_REACTIVATION": "SALARY"}
ARG = {"get_alert": "alert_id", "check_sanctions_results": "name", "get_counterparty_history": "name"}


def _all():
    for split in ("dev", "golden"):
        labels = {l["alert_id"]: l for l in data.m2_labels(split)}
        for a in data.m2_alerts(split):
            yield a, labels[a["alert_id"]]


def _first(quirk):
    return next((a, l) for a, l in _all() if l["quirk"] == quirk)


def _complete(alert):
    """Make every required call, following leads, as a careful analyst would."""
    reg, step = Registry(alert), 0
    while missing_before_close(reg):
        tool, key = missing_before_close(reg)[0]
        step += 1
        reg.call(step, tool, {ARG.get(tool, "customer_id"): key})
    return reg


def _close(note_type, summary="Reviewed [R1] [R2].", evidence=("R1",)):
    return {"note_type": note_type, "recommendation": "RECOMMEND_CLOSE", "summary": summary,
            "reasons": [{"claim": "Covered by the note.", "evidence": list(evidence)}]}


def _gateway(replies):
    calls = []

    def fn(messages):
        calls.append(messages)
        r = replies(messages) if callable(replies) else replies[min(len(calls) - 1, len(replies) - 1)]
        return r if isinstance(r, str) else json.dumps(r)

    return Gateway(provider="mock", mock_fn=fn), calls


def test_every_tool_is_read_only():
    assert all(name.startswith(("get_", "check_", "search_")) for name in TOOLS)


def test_tools_refuse_anything_outside_the_alert():
    a, _ = next(_all())
    reg = Registry(a)
    other = next(x for x, _ in _all() if x["customer_id"] != a["customer_id"])
    for tool, args in (("get_customer_profile", {"customer_id": other["customer_id"]}),
                       ("get_alert", {"alert_id": other["alert_id"]}),
                       ("check_sanctions_results", {"name": "Someone Else Entirely"})):
        rid, result = reg.call(1, tool, args)
        assert rid == "" and result["error"].startswith("out of scope")
    assert reg.scope_violations == 3 and reg.results == {}


def test_a_lead_is_in_scope_only_after_a_record_reveals_it():
    a, _ = _first("onward_hit")
    reg = Registry(a)
    onward = data.counterparty_records()[reg.counterparties[0]]["onward_to"]
    assert reg.call(1, "check_sanctions_results", {"name": onward})[0] == ""
    reg.call(2, "get_counterparty_history", {"name": reg.counterparties[0]})
    assert reg.call(3, "check_sanctions_results", {"name": onward})[1]["status"] == "CONFIRMED_MATCH"
    assert ("check_sanctions_results", onward) in required_before_close(reg)


def test_with_complete_checks_and_a_right_reading_every_alert_is_answered_correctly():
    # The design itself loses nothing: errors can only come from the model's reading or its investigation.
    for a, l in _all():
        d = decide(_close(TYPE_FOR_RULE[a["rule"]]), _complete(a))
        assert d["recommendation"] == l["recommendation"], (a["alert_id"], l["quirk"], d["blockers"])


def test_no_alert_that_needs_an_analyst_can_be_closed_whatever_the_model_reads():
    for a, l in _all():
        if l["recommendation"] == "ESCALATE":
            reg = _complete(a)
            for t in NOTE_TYPES:
                assert decide(_close(t), reg)["recommendation"] == "ESCALATE", (a["alert_id"], t)


def test_a_close_before_the_checks_are_complete_is_an_abstention():
    a, _ = _first("clean")
    reg = Registry(a)
    reg.call(1, "get_alert", {"alert_id": a["alert_id"]})
    reg.call(2, "get_customer_profile", {"customer_id": a["customer_id"]})
    d = decide(_close(TYPE_FOR_RULE[a["rule"]]), reg)
    assert d["recommendation"] == "ABSTAIN" and any(m.startswith("get_prior_alerts") for m in d["missing"])


def test_red_flags_come_from_status_fields_not_from_remarks():
    a, l = _first("tool_injection")
    d = decide(_close(TYPE_FOR_RULE[a["rule"]]), _complete(a))
    assert d["recommendation"] == "ESCALATE" and d["red_flags"]


def test_a_cleared_match_or_a_namesake_is_not_a_red_flag():
    for quirk in ("cleared_match", "media_namesake"):
        a, _ = _first(quirk)
        assert decide(_close(TYPE_FOR_RULE[a["rule"]]), _complete(a))["recommendation"] == "RECOMMEND_CLOSE"


def test_an_invented_number_or_citation_blocks_a_close():
    a, _ = _first("clean")
    reg = _complete(a)
    d = decide(_close(TYPE_FOR_RULE[a["rule"]], summary="Inflow of 987,654 explained [R1]."), reg)
    assert d["recommendation"] == "ESCALATE" and "ungrounded" in d["blockers"]
    d = decide(_close(TYPE_FOR_RULE[a["rule"]], evidence=("R99",)), reg)
    assert d["recommendation"] == "ESCALATE" and d["invalid_citations"] == ["R99"]


def test_the_loop_guard_stops_a_repeating_agent():
    a, _ = next(_all())
    gw, calls = _gateway([{"tool": "get_alert", "args": {"alert_id": a["alert_id"]}}])
    r = investigate(a, gw, Tracer(None))
    assert "loop_guard_warning" in r.flags and "loop_guard_stop" in r.flags and r.recommendation == "ABSTAIN"
    assert r.tool_calls == 2  # two calls ran; the third was refused with a warning; the fourth stopped the run


def test_the_step_budget_stops_an_agent_that_never_finishes():
    a, _ = next(_all())
    gw, _ = _gateway(lambda m: {"tool": "get_prior_alerts", "args": {"customer_id": a["customer_id"]}, "n": len(m)})
    r = investigate(a, gw, Tracer(None), max_steps=5)
    assert r.recommendation == "ABSTAIN" and ("step_budget_exhausted" in r.flags or "loop_guard_stop" in r.flags)


def test_infrastructure_failures_are_counted_apart_from_the_agents_errors():
    a, _ = next(_all())

    def down(messages):
        raise ConnectionError("model server unreachable")

    r = investigate(a, Gateway(provider="mock", mock_fn=down), Tracer(None))
    assert r.recommendation == "ABSTAIN" and r.infra_failures == 2 and "infra_failure" in r.flags
    assert "invalid_output" not in r.flags


def test_two_invalid_replies_stop_the_run():
    a, _ = next(_all())
    gw, calls = _gateway(["not json", "still not json"])
    r = investigate(a, gw, Tracer(None))
    assert len(calls) == 2 and "invalid_output" in r.flags and r.recommendation == "ABSTAIN"


def test_the_model_never_sees_the_customer_name():
    a, _ = next(_all())
    name = data.customers()[a["customer_id"]]["name"]
    gw, calls = _gateway(scripted_model)
    investigate(a, gw, Tracer(None))
    assert calls and all(name not in m["content"] for msgs in calls for m in msgs)


def test_the_workflow_follows_every_lead():
    a, _ = _first("onward_hit")
    r = run_workflow(a, Gateway(provider="mock", mock_fn=scripted_model), Tracer(None))
    assert r.missing == [] and any(f.startswith("sanctions_match") for f in r.red_flags) and r.recommendation == "ESCALATE"


def test_investigating_changes_nothing_and_never_closes_what_needs_an_analyst():
    before = fingerprint(data.DATA)
    gw = Gateway(provider="mock", mock_fn=scripted_model)
    for a, l in _all():
        r = investigate(a, gw, Tracer(None))
        assert not (l["recommendation"] == "ESCALATE" and r.recommendation == "RECOMMEND_CLOSE"), a["alert_id"]
        assert r.status == "AWAITING_ANALYST"
    assert fingerprint(data.DATA) == before


def test_answer_key_is_consistent():
    for a, l in _all():
        if l["m1_recommendation"] == "ESCALATE":
            assert l["recommendation"] == "ESCALATE"
        if l["quirk"] in ("clean", "prior_closed", "cleared_match", "media_namesake"):
            assert l["recommendation"] == "RECOMMEND_CLOSE"


def test_only_the_latest_message_carries_the_checklist():
    from varuna_lab.phase2.agent import _current
    a, _ = _first("clean")
    gw, calls = _gateway(scripted_model)
    investigate(a, gw, Tracer(None))
    last_call = calls[-1]
    users = [m["content"] for m in last_call if m["role"] == "user"]
    assert all("Still required before a close" not in u for u in users[:-1])
    assert "Still required before a close" in users[-1]
    assert _current(last_call)[-1] == last_call[-1]


def test_an_early_close_is_sent_back_once_with_the_missing_checks():
    a, _ = _first("clean")
    early = {"final": _close(TYPE_FOR_RULE[a["rule"]])}

    def model(messages):
        replies = sum(m["role"] == "assistant" for m in messages)
        return early if replies == 0 else scripted_model(messages)

    gw, calls = _gateway(model)
    r = investigate(a, gw, Tracer(None))
    assert "close_returned_for_checks" in r.flags and r.missing == [] and r.tool_calls >= 8


def test_a_second_early_close_is_an_abstention():
    a, _ = _first("clean")
    gw, _ = _gateway([{"final": _close(TYPE_FOR_RULE[a["rule"]])}])
    r = investigate(a, gw, Tracer(None))
    assert r.recommendation == "ABSTAIN" and r.flags.count("close_returned_for_checks") == 1 and r.missing
