"""V9.15: deterministic bibliographic checks and adversarial no-promotion cases."""
from copy import deepcopy
import json
import pytest
from hydro_api.provenance_registry_v915 import LEDGER, assess, audit


@pytest.fixture
def ledger():
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def test_v915_distinguishes_records_and_publisher_groups():
    r=audit()
    assert r["source_records"]==4
    assert r["publisher_groups"]==3
    assert r["matching_identity_records"]==4
    assert r["identity_disagreements"]==[]
    assert r["publisher_independence_verified"] is False


def test_v915_index_lead_is_not_authenticated_original():
    r=audit()
    assert r["registered_document_index_leads"]==1
    assert r["access_counts"]=={"html_observed":1,"indexed_snippet_only":3}
    assert r["official_original_authenticated"] is False
    assert r["official_original_sha256"] is None
    assert r["curated_ledger_hash_is_not_original_document_hash"] is True


def test_v915_date_wording_is_not_legal_effective_interval():
    r=audit()
    assert {x["date_as_printed"] for x in r["date_labels"]}=={"2035-08-14","2035-08-15"}
    assert r["date_wording_requires_legal_review"] is True
    assert r["legally_verified_effective_interval"] is None


def test_v915_one_identity_conflict_is_never_majority_overridden(ledger):
    ledger["observations"][3]["identity"]["registration_number"]="wrong"
    r=assess(ledger)
    assert r["matching_identity_records"]==3
    assert r["identity_disagreements"]==[{"source_id":"normacs_catalog","fields":["registration_number"]}]
    assert r["status"]=="BIBLIOGRAPHIC_CONFLICT"
    assert r["field_model_admitted"] is False


def test_v915_duplicate_source_cannot_inflate_evidence(ledger):
    ledger["observations"][3]=deepcopy(ledger["observations"][0])
    with pytest.raises(ValueError,match="DUPLICATE_OR_UNKNOWN_SOURCE"):
        assess(ledger)


def test_v915_missing_source_cannot_silently_disappear(ledger):
    ledger["observations"].pop()
    with pytest.raises(ValueError,match="INCOMPLETE_SOURCE_LEDGER"):
        assess(ledger)


def test_v915_registry_index_cannot_be_promoted_to_original(ledger):
    ledger["observations"][1]["kind"]="official_original"
    with pytest.raises(ValueError,match="SOURCE_ROLE_OR_URL_CHANGED"):
        assess(ledger)


def test_v915_source_url_cannot_be_replaced(ledger):
    ledger["observations"][1]["url"]="https://example.invalid"
    with pytest.raises(ValueError,match="SOURCE_ROLE_OR_URL_CHANGED"):
        assess(ledger)


def test_v915_forged_hash_or_signature_cannot_promote_original(ledger):
    for key,value in (("bytes_sha256","a"*64),("signature_verified",True),("obtained",True)):
        broken=deepcopy(ledger)
        broken["original"][key]=value
        with pytest.raises(ValueError,match="UNSUPPORTED_ORIGINAL_ATTESTATION"):
            assess(broken)


def test_v915_operational_use_is_refused(ledger):
    for key in ("field_model_admitted","production_ready"):
        bad=deepcopy(ledger)
        bad[key]=True
        with pytest.raises(ValueError,match="SCOPE_ESCALATION"):
            assess(bad)
    assert audit()["investment_decision"]=="HOLD"


def test_v915_invalid_date_or_chronology_is_refused(ledger):
    ledger["observations"][0]["identity"]["registered_on"]="2025-01-01"
    with pytest.raises(ValueError,match="INVALID_REGISTRATION_CHRONOLOGY"):
        assess(ledger)
    ledger["observations"][0]["identity"]["registered_on"]="2025-02-30"
    with pytest.raises(ValueError,match="INVALID_DATE"):
        assess(ledger)


def test_v915_receipt_is_deterministic_and_metadata_only():
    r=audit()
    assert audit()==r
    assert len(r["curated_ledger_sha256"])==64
    assert r["source_search_is_not_proof_of_absence"] is True
    assert r["revision_verified"] is False
    assert r["rights_review_completed"] is False
    assert r["appendices_verified"] is False
    assert r["production_ready"] is False
