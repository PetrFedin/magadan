"""V9.20: provenance, sample separation, safe aggregate projection."""
from copy import deepcopy
import pytest
from hydro_api.scientific_laboratory_v920 import (
    RECEIPTS, COHORT_IDS, audit, aggregate_projection, rows_from, select_cohort,
    verify_receipt, render_html, canonical_bytes,
)


@pytest.fixture(scope="module")
def result():
    return audit()


def test_v920_four_immutable_receipts_and_prior_ci(result):
    assert [r["version"] for r in result["receipts"]]==list(RECEIPTS)
    assert [r["ci_passed_tests_at_recorded_run"] for r in result["receipts"]]==[470,484,501,518]
    for r in result["receipts"]:
        assert len(r["source_sha"])==40 and len(r["report_sha256"])==64


def test_v920_changed_receipt_is_rejected():
    with pytest.raises(ValueError,match="UPSTREAM_RECEIPT_CHANGED"):
        verify_receipt("V9.19",{"production_ready":False,"investment_decision":"HOLD"})
    with pytest.raises(ValueError,match="UNKNOWN_RECEIPT"):
        verify_receipt("unknown",{})


def test_v920_cohorts_are_separate_and_counts_reconcile(result):
    assert [c["id"] for c in result["cohorts"]]==list(COHORT_IDS)
    assert [c["n"] for c in result["cohorts"]]==[333,324,204,204,144]
    assert [len(c["rows"]) for c in result["cohorts"]]==[6,6,3,12,13]
    assert sum(len(c["rows"]) for c in result["cohorts"])==40
    for c in result["cohorts"]:
        assert all(r["n"]==c["n"] for r in c["rows"])
        assert len(set(r["config"] for r in c["rows"]))==len(c["rows"])


def test_v920_unknown_cohort_or_metric_rejected(result):
    for c,m in (("all","wis"),("v919_outer","money"),("v999","crps")):
        with pytest.raises(ValueError):
            select_cohort(result,c,m)


def test_v920_missing_scores_are_not_zero_or_ranked(result):
    assert select_cohort(result,"v917_common","wis")["rows"]==[]
    assert select_cohort(result,"v919_outer","crps")["rows"]==[]
    x=select_cohort(result,"v917_common","coverage80")
    assert len(x["rows"])==4
    assert x["direction"]=="near_nominal"


def test_v920_model_scores_keep_correct_units(result):
    x=select_cohort(result,"v919_outer","wis")
    assert x["unit"]=="m3/s" and x["n"]==144
    assert len(x["rows"])==13
    by={r["config"]:r["value"] for r in x["rows"]}
    assert by["climatology:raw"]==pytest.approx(151.500709)
    assert by["annual_selection"]==pytest.approx(163.434140)


def test_v920_reject_bad_metric_or_mismatched_sample():
    for value in (float("inf"),float("nan"),-1,True):
        with pytest.raises(ValueError,match="INVALID_METRIC"):
            rows_from({"climatology":{"n":12,"wis":value}},12)
    with pytest.raises(ValueError,match="INVALID_COVERAGE"):
        rows_from({"climatology":{"n":12,"coverage80":1.1}},12)
    with pytest.raises(ValueError,match="COUNT_MISMATCH"):
        rows_from({"climatology":{"n":11}},12)
    with pytest.raises(ValueError,match="UNKNOWN_MODEL"):
        rows_from({"unknown":{"n":12}},12)


def test_v920_evidence_links_and_hypotheses_stay_open(result):
    evidence={e["id"]:e for e in result["evidence"]}
    assert len(evidence)==5
    assert all(e["source_version"] in RECEIPTS for e in evidence.values())
    assert all(e["cohort"] is None or e["cohort"] in COHORT_IDS for e in evidence.values())
    assert all(h["status"] in ("open","not_tested") and set(h["evidence_ids"])<=set(evidence) for h in result["hypotheses"])
    for key in ("E3","E5"):
        lo,hi=evidence[key]["interval"]
        assert lo<0<hi


def test_v920_editorial_projection_normalizes_without_economic_claim(result):
    p=aggregate_projection(result)
    assert p==result["editorial_candidate"]
    assert p["period"]==[1988,1999] and p["n"]==144
    assert p["rows"][0]["wis_index"]==100
    assert p["rows"][1]["wis_index"]==pytest.approx(127.2)
    assert p["rows"][2]["wis_index"]==pytest.approx(129.4)
    assert p["rows"][0]["coverage80_pct"]==52.8
    assert p["rows"][1]["coverage80_pct"]==86.8
    assert p["rows"][2]["coverage80_pct"]==88.9
    for key in ("economic_effect_measured","peer_reviewed","public_release_approved","raw_observations_included"):
        assert p[key] is False


def test_v920_no_raw_observations_or_operating_fields_in_export(result):
    s=canonical_bytes(result).decode()
    for forbidden in ('"observed":','"ensembles":','"stations":','"archive_station_id":','"source_file":','"selections_by_year":'):
        assert forbidden not in s
    for key in ("new_model_fit_executed","new_measurements_acquired","operational_forecast_admitted",
                "production_ready","economic_effect_measured","peer_reviewed"):
        assert result[key] is False
    assert result["investment_decision"]=="HOLD"


def test_v920_read_only_html_has_five_cohorts_and_no_external_runtime(result):
    s=render_html(result)
    assert s.count("data-cohort=")==5
    assert 'id="cohort-filter"' in s and 'aria-live="polite"' in s
    assert "Production HOLD" in s and "Not peer-reviewed" in s
    assert "<table>" in s and "<details>" in s
    for forbidden in ("fetch(","XMLHttpRequest","<form","https://","<iframe"):
        assert forbidden not in s


def test_v920_canonical_encoding_is_stable_and_projection_refuses_zero_base(result):
    assert canonical_bytes(result)==canonical_bytes(deepcopy(result))
    bad=deepcopy(result)
    c=next(x for x in bad["cohorts"] if x["id"]=="v919_outer")
    next(r for r in c["rows"] if r["config"]=="climatology:raw")["metrics"]["wis"]=0
    with pytest.raises(ValueError,match="ZERO_WIS_BASELINE"):
        aggregate_projection(bad)
