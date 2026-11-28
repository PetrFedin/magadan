"""V9.15 bibliographic provenance audit; metadata only, not legal certification."""
from __future__ import annotations

from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "data/reference/order174_v915_bibliographic_evidence.json"
EXPECTED = {
    "consultant_text": ("consultant", "secondary_text", "html_observed",
        "https://www.consultant.ru/document/cons_doc_LAW_511518/"),
    "consultant_registry_index": ("consultant", "registry_index_lead", "indexed_snippet_only",
        "https://minjust.consultant.ru/documents/search?items=100&page=55"),
    "sudact_text": ("sudact", "secondary_text", "indexed_snippet_only",
        "https://sudact.ru/law/prikaz-rosvodresursov-ot-07072025-n-174-ob/prikaz/"),
    "normacs_catalog": ("normacs", "secondary_catalog", "indexed_snippet_only",
        "https://ww.w.normacs.ru/Doclist/doc/27N3D.html"),
}
IDENTITY_KEYS = {"issuer", "number", "issued_on", "registration_number",
                 "registered_on", "title"}
ORIGINAL = {"obtained": False, "bytes_sha256": None,
            "official_publication_identifier": None, "signature_verified": False,
            "revision_verified": False, "rights_review_completed": False,
            "appendices_verified": False}


def _day(value):
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError
        return date.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise ValueError("V915_INVALID_DATE") from exc


def _identity(d):
    if not isinstance(d, dict) or set(d) != IDENTITY_KEYS:
        raise ValueError("V915_BAD_DOCUMENT_IDENTITY")
    if any(not isinstance(v,str) or not v.strip() for v in d.values()):
        raise ValueError("V915_BAD_DOCUMENT_IDENTITY")
    if _day(d["registered_on"]) < _day(d["issued_on"]):
        raise ValueError("V915_INVALID_REGISTRATION_CHRONOLOGY")
    return d


def assess(ledger):
    if ledger.get("schema") != "MAGADAN-V915-BIBLIOGRAPHIC-EVIDENCE-1":
        raise ValueError("V915_UNSUPPORTED_SCHEMA")
    if (ledger.get("scientific_scope") != "bibliographic_metadata_only"
            or ledger.get("field_model_admitted") is not False
            or ledger.get("production_ready") is not False):
        raise ValueError("V915_SCOPE_ESCALATION")
    original = ledger.get("original")
    if (not isinstance(original,dict) or set(original) != set(ORIGINAL)
            or any(original[key] is not expected for key,expected in ORIGINAL.items())):
        raise ValueError("V915_UNSUPPORTED_ORIGINAL_ATTESTATION")
    observed = _day(ledger["observed_on"])
    identity = _identity(ledger["document"])
    if observed < _day(identity["registered_on"]):
        raise ValueError("V915_INVALID_OBSERVATION_CHRONOLOGY")
    rows = ledger["observations"]
    if not isinstance(rows,list) or len(rows) != len(EXPECTED):
        raise ValueError("V915_INCOMPLETE_SOURCE_LEDGER")
    seen = set()
    publishers = set()
    matches = 0
    disagreements = []
    end_labels = []
    access = Counter()
    for row in rows:
        key = row["id"]
        if key in seen or key not in EXPECTED:
            raise ValueError("V915_DUPLICATE_OR_UNKNOWN_SOURCE")
        seen.add(key)
        record = (row["publisher_group"],row["kind"],row["access"],row["url"])
        if record != EXPECTED[key]:
            raise ValueError("V915_SOURCE_ROLE_OR_URL_CHANGED")
        if not isinstance(row.get("notes"),str) or not row["notes"].strip():
            raise ValueError("V915_SOURCE_LIMITATIONS_REQUIRED")
        publishers.add(row["publisher_group"])
        access[row["access"]] += 1
        found = _identity(row["identity"])
        differences = sorted(k for k in IDENTITY_KEYS if found[k] != identity[k])
        if differences:
            disagreements.append({"source_id":key,"fields":differences})
        else:
            matches += 1
        meta = row["metadata"]
        if not isinstance(meta,dict) or not set(meta) <= {
                "duration_years","published_limit_label","date_label_value","reported_status"}:
            raise ValueError("V915_INVALID_METADATA")
        if "duration_years" in meta and (type(meta["duration_years"]) is not int
                                        or meta["duration_years"] <= 0):
            raise ValueError("V915_INVALID_DURATION")
        if ("published_limit_label" in meta) != ("date_label_value" in meta):
            raise ValueError("V915_INCOMPLETE_DATE_LABEL")
        if "date_label_value" in meta:
            if not isinstance(meta["published_limit_label"],str) or not meta["published_limit_label"].strip():
                raise ValueError("V915_INCOMPLETE_DATE_LABEL")
            _day(meta["date_label_value"])
            end_labels.append({"source_id":key,"raw_label":meta["published_limit_label"],
                               "date_as_printed":meta["date_label_value"]})
    checks = ledger.get("discovery_checks")
    if (not isinstance(checks,list) or len(checks)!=3
            or {x.get("result") for x in checks} != {
                "no_verified_exact_primary_hit_in_returned_results",
                "registry_index_lead_only_direct_fetch_failed"}
            or len({x.get("query") for x in checks}) != 3):
        raise ValueError("V915_SEARCH_LIMITATIONS_MISSING")
    return {
        "schema":"MAGADAN-V915-BIBLIOGRAPHIC-RECEIPT-1",
        "observed_on":ledger["observed_on"],
        "document":identity,
        "source_records":len(rows),
        "publisher_groups":len(publishers),
        "publisher_independence_verified":False,
        "matching_identity_records":matches,
        "identity_disagreements":disagreements,
        "access_counts":dict(sorted(access.items())),
        "registered_document_index_leads":sum(x["kind"]=="registry_index_lead" for x in rows),
        "date_labels":sorted(end_labels,key=lambda x:x["source_id"]),
        "date_wording_requires_legal_review":len({x["date_as_printed"] for x in end_labels}) > 1,
        "legally_verified_effective_interval":None,
        "official_original_authenticated":False,
        "official_original_sha256":None,
        "revision_verified":False,
        "rights_review_completed":False,
        "appendices_verified":False,
        "source_search_is_not_proof_of_absence":True,
        "status":"BIBLIOGRAPHIC_CONFLICT" if disagreements else "SECONDARY_METADATA_CORROBORATED",
        "field_model_admitted":False,
        "production_ready":False,
        "investment_decision":"HOLD",
    }


def audit():
    raw = LEDGER.read_bytes()
    result = assess(json.loads(raw))
    result["curated_ledger_sha256"] = hashlib.sha256(raw).hexdigest()
    result["curated_ledger_hash_is_not_original_document_hash"] = True
    return result


if __name__ == "__main__":
    print(json.dumps(audit(),ensure_ascii=False,sort_keys=True,indent=2))
