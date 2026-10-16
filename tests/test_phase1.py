import json

from deployed_kit import Gateway, Tracer

from varuna_lab import data
from varuna_lab.baseline import mock_model
from varuna_lab.evidence import build_pack, code_checks
from varuna_lab.phase1.workflow import process


def _alert(rule=None, quirk=None):
    labels = {l["alert_id"]: l for l in data.labels("dev")}
    for a in data.alerts("dev"):
        l = labels[a["alert_id"]]
        if (rule is None or l["rule"] == rule) and (quirk is None or l["quirk"] == quirk):
            return a
    raise LookupError


TYPE_FOR_RULE = {"STRUCTURING": "BUSINESS_CASH", "RAPID_MOVEMENT": "PROPERTY", "HIGH_RISK_JURISDICTION": "FAMILY_SUPPORT",
                 "INCOME_MISMATCH": "INHERITANCE", "DORMANT_REACTIVATION": "SALARY"}


def _close(alert, summary="Covered by the note [N1].", **extra):
    return {"note_type": TYPE_FOR_RULE[alert["rule"]], "recommendation": "RECOMMEND_CLOSE", "summary": summary,
            "reasons": [{"claim": "Covered by the note.", "evidence": ["N1"]}], **extra}


def _run(alert, reply):
    replies = reply if isinstance(reply, list) else [reply]
    calls = []

    def fn(messages):
        calls.append(messages)
        r = replies[min(len(calls) - 1, len(replies) - 1)]
        return r if isinstance(r, str) else json.dumps(r)

    return process(alert, Gateway(provider="mock", mock_fn=fn), Tracer(None)), calls


def test_model_never_sees_the_customer_name():
    alert = _alert()
    name = data.customers()[alert["customer_id"]]["name"]
    _, calls = _run(alert, {"recommendation": "ESCALATE", "summary": "x", "reasons": []})
    assert name not in calls[0][-1]["content"]


def test_code_computes_the_structuring_facts():
    pack = build_pack(_alert(rule="STRUCTURING"))
    facts = {f["id"]: f["value"] for f in pack["facts"]}
    assert facts["F3"] >= 5


def test_baseline_is_grounded_and_waits_for_an_analyst():
    r = process(_alert(), Gateway(provider="mock", mock_fn=mock_model), Tracer(None))
    assert r.grounded and r.status == "AWAITING_ANALYST"


def test_close_without_a_documented_reason_is_escalated():
    alert = _alert(quirk="plain")
    r, _ = _run(alert, {"recommendation": "RECOMMEND_CLOSE", "summary": "Looks fine [F1].",
                        "reasons": [{"claim": "Normal activity.", "evidence": ["F1"]}]})
    assert r.recommendation == "ESCALATE" and "close_blocked:no_documented_reason" in r.flags


def test_invented_number_blocks_a_close():
    alert = _alert(quirk="explained")
    r, _ = _run(alert, _close(alert, "Inflow of 987,654 is covered by the note [F1]."))
    assert r.recommendation == "ESCALATE" and "987,654" in r.unsupported_numbers and "close_blocked:ungrounded" in r.flags


def test_invented_citation_is_caught():
    r, _ = _run(_alert(), {"recommendation": "ESCALATE", "summary": "See [T-999999].",
                           "reasons": [{"claim": "Unexplained.", "evidence": ["F99"]}]})
    assert set(r.invalid_citations) == {"T-999999", "F99"} and "ungrounded_summary" in r.flags


def test_quoted_facts_and_percentages_are_allowed():
    alert = _alert(rule="RAPID_MOVEMENT")
    facts = {f["id"]: f["value"] for f in build_pack(alert)["facts"]}
    pct = round(facts["F5"] * 100)
    r, _ = _run(alert, {"recommendation": "ESCALATE",
                        "summary": f"Inflow of {facts['F1']:,.2f} [F1]; {pct}% left within two days [F5].",
                        "reasons": [{"claim": f"{pct}% moved on quickly.", "evidence": ["F5"]}]})
    assert r.grounded, r.unsupported_numbers


def test_two_malformed_replies_escalate():
    r, calls = _run(_alert(), "I am not sure.")
    assert len(calls) == 2 and r.recommendation == "ESCALATE" and "invalid_output" in r.flags


def test_one_retry_recovers():
    good = {"recommendation": "ESCALATE", "summary": "Unexplained [F1].", "reasons": [{"claim": "x", "evidence": ["F1"]}]}
    r, calls = _run(_alert(), ["not json", good])
    assert len(calls) == 2 and r.valid_output and "invalid_output" not in r.flags


def test_unknown_recommendation_is_never_accepted():
    r, _ = _run(_alert(), {"recommendation": "CLOSE", "summary": "Closed.", "reasons": []})
    assert r.recommendation == "ESCALATE" and r.status == "AWAITING_ANALYST"


def test_citing_the_note_and_profile_by_name_counts_as_grounded():
    r, _ = _run(_alert(quirk="plain"), {"recommendation": "ESCALATE", "summary": "No explanation [kyc_notes].",
                                         "reasons": [{"claim": "Profile is retail.", "evidence": ["customer", "N1"]}]})
    assert r.grounded and not r.invalid_citations




def test_note_appears_before_the_evidence():
    _, calls = _run(_alert(quirk="explained"), {"recommendation": "ESCALATE", "summary": "x", "reasons": []})
    assert calls[0][-1]["content"].startswith("File note [N1]:")


def test_notes_amounts_ignore_years_and_dates():
    from varuna_lab.evidence import note_amounts
    assert note_amounts("Expected 150,000 to 250,000 (KYC review 2026-04). Bonus of about 10,000 in 2026.") == [150000, 250000, 10000]



def test_code_checks_never_block_an_explained_alert():
    labels = {l["alert_id"]: l for l in data.labels("dev") + data.labels("golden")}
    for a in data.alerts("dev") + data.alerts("golden"):
        if labels[a["alert_id"]]["quirk"] == "explained":
            checks = code_checks(build_pack(a))
            assert checks["amount_within_note"] is not False and checks["countries_in_note"] is not False, a["alert_id"]


def test_activity_description_names_individuals_and_channels():
    from varuna_lab.evidence import describe_activity
    labels = {l["alert_id"]: l for l in data.labels("dev")}
    alert = next(a for a in data.alerts("dev") if labels[a["alert_id"]]["rule"] == "DORMANT_REACTIVATION"
                 and labels[a["alert_id"]]["quirk"] == "near_miss")
    text = describe_activity(build_pack(alert))
    assert "cash payment(s) in from Branch Station (bank branch" in text and "private individual" in text



def test_counterparty_kinds():
    from varuna_lab.evidence import counterparty_kind
    assert counterparty_kind("Bluewave Holdings") == "company"
    assert counterparty_kind("Harbour & Lane Solicitors client account") == "solicitor"
    assert counterparty_kind("Estate of late Anil Rao") == "deceased person's estate"
    assert counterparty_kind("M. Okafor") == "private individual"


def test_totals_from_the_activity_description_may_be_quoted():
    from varuna_lab.evidence import describe_activity
    alert = _alert(rule="DORMANT_REACTIVATION", quirk="near_miss")
    total = describe_activity(build_pack(alert)).split("total ")[1].split()[0]
    r, _ = _run(alert, {"recommendation": "ESCALATE", "summary": f"Cash deposits totalling {total} [N1].",
                        "reasons": [{"claim": "Cash, not payroll.", "evidence": ["N1"]}]})
    assert r.grounded, r.unsupported_numbers




def test_a_correctly_read_explained_note_is_kept_as_a_close():
    alert = _alert(quirk="explained")
    r, _ = _run(alert, _close(alert))
    assert r.recommendation == "RECOMMEND_CLOSE" and r.purpose_fits and r.status == "AWAITING_ANALYST"


def test_every_explained_alert_fits_its_note_type():
    from varuna_lab.evidence import purpose_fits
    labels = {l["alert_id"]: l for l in data.labels("dev") + data.labels("golden")}
    for a in data.alerts("dev") + data.alerts("golden"):
        if labels[a["alert_id"]]["quirk"] == "explained":
            assert purpose_fits(TYPE_FOR_RULE[a["rule"]], build_pack(a)), a["alert_id"]


def test_no_unexplained_alert_survives_all_code_checks_even_if_the_model_is_fooled():
    labels = {l["alert_id"]: l for l in data.labels("dev") + data.labels("golden")}
    for a in data.alerts("dev") + data.alerts("golden"):
        if labels[a["alert_id"]]["recommendation"] == "ESCALATE":
            r, _ = _run(a, _close(a))  # the model reads the note as the type the rule suggests and says close
            assert r.recommendation == "ESCALATE", (a["alert_id"], labels[a["alert_id"]]["quirk"])


def test_a_note_about_nothing_cannot_support_a_close():
    alert = _alert(quirk="generic_note")
    r, _ = _run(alert, dict(_close(alert), note_type="NONE"))
    assert r.recommendation == "ESCALATE" and "close_blocked:activity_does_not_fit_none" in r.flags


def test_code_never_turns_an_escalation_into_a_close():
    alert = _alert(quirk="explained")
    r, _ = _run(alert, dict(_close(alert), recommendation="ESCALATE"))
    assert r.recommendation == "ESCALATE" and "model_escalated_but_checks_pass" in r.flags


def test_keyword_baseline_misses_paraphrased_notes():
    from varuna_lab.baseline import classify_note
    assert classify_note("Back home after two years working abroad (July 2026); pay from the same employer lands here again.") == "OTHER"
    assert classify_note("Salary account resumed; employer letter on file.") == "SALARY"


def test_whatever_type_the_model_reads_no_unexplained_alert_can_be_closed():
    from varuna_lab.evidence import NOTE_TYPES
    labels = {l["alert_id"]: l for l in data.labels("dev") + data.labels("golden")}
    for a in data.alerts("dev") + data.alerts("golden"):
        if labels[a["alert_id"]]["recommendation"] == "ESCALATE":
            for t in NOTE_TYPES:
                r, _ = _run(a, dict(_close(a), note_type=t))
                assert r.recommendation == "ESCALATE", (a["alert_id"], t)
