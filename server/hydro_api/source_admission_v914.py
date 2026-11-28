"""V9.14: candidate-source agreement and dependency audit; never dispatch."""
from __future__ import annotations

from collections import Counter
from decimal import Decimal
import hashlib
import json

from .public_curves_quality_v913 import (
    DIR, STEP, load_candidate, validate_second_publisher_partial_crosscheck,
    validate_third_publisher_kolyma, review_quarantined_public_tables,
)

INPUTS = (
    "order174_v913_kolyma_volume_grid_candidate.json",
    "order174_v913_ust_srednekan_volume_grid_candidate.json",
    "order174_v913_two_publisher_partial_crosscheck.json",
    "order174_v913_third_publisher_kolyma_crosscheck.json",
    "order174_v913_kolyma_tailwater_candidate.json",
    "order174_v913_ust_tailwater_candidate.json",
    "order174_v913_kolyma_dispatch_candidate.json",
    "order174_v913_ust_dispatch_candidate.json",
)
CATEGORIES = ("all_three_agree", "exactly_two_agree_no_conflict",
              "conflicting_publications", "no_additional_publisher")


def _flatten(rows):
    points = {}
    for row in rows:
        stage = Decimal(row["stage_bs_base_m"])
        for j, raw in enumerate(row["volume_km3_by_0p1m_offset"]):
            z, v = stage + STEP * j, Decimal(raw)
            if not z.is_finite() or not v.is_finite() or z in points:
                raise ValueError("V914_INVALID_OR_DUPLICATE_COORDINATE")
            points[z] = v
    return points


def profile(reference, second, third):
    """Report only aggregate agreement and quality flags, not hydraulic outputs."""
    if not reference or not set(second) <= set(reference) or not set(third) <= set(reference):
        raise ValueError("V914_UNEXPECTED_SOURCE_COORDINATE")
    stages = sorted(reference)
    if any(not isinstance(z, Decimal) or not z.is_finite() for z in stages):
        raise ValueError("V914_BAD_COORDINATE")
    if any(not isinstance(v, Decimal) or not v.is_finite() or v < 0
           for source in (reference, second, third) for v in source.values()):
        raise ValueError("V914_BAD_VOLUME")
    if any(b-a != STEP for a,b in zip(stages,stages[1:])):
        raise ValueError("V914_GRID_GAP")
    counts = Counter(dict.fromkeys(CATEGORIES, 0))
    flag = {}
    for z in stages:
        alternatives = [source[z] for source in (second, third) if z in source]
        if any(v != reference[z] for v in alternatives):
            category = "conflicting_publications"
        elif len(alternatives) == 2:
            category = "all_three_agree"
        elif len(alternatives) == 1:
            category = "exactly_two_agree_no_conflict"
        else:
            category = "no_additional_publisher"
        counts[category] += 1
        flag[z] = category
    conflicts = missing = flat = flat_groups = max_run = run = 0
    blocked_union = 0
    for a,b in zip(stages,stages[1:]):
        if reference[b] < reference[a]:
            raise ValueError("V914_REFERENCE_VOLUME_DECREASE")
        disputed = "conflicting_publications" in (flag[a],flag[b])
        unsupported = "no_additional_publisher" in (flag[a],flag[b])
        plateau = reference[a] == reference[b]
        conflicts += int(disputed)
        missing += int(unsupported)
        blocked_union += int(disputed or unsupported or plateau)
        if plateau:
            flat += 1
            run += 1
            flat_groups += int(run == 1)
            max_run = max(max_run,run)
        else:
            run = 0
    return {
        "coordinates": len(stages), "coordinate_agreement": dict(counts),
        "adjacent_intervals": len(stages)-1,
        "intervals_touching_disputed_coordinate": conflicts,
        "intervals_touching_unconfirmed_coordinate": missing,
        "rounded_flat_intervals": flat,
        "distinct_rounded_plateau_groups": flat_groups,
        "longest_plateau_adjacent_intervals": max_run,
        "intervals_with_at_least_one_local_quality_flag": blocked_union,
        "all_intervals_operator_admitted": False,
    }


def audit():
    # Keep upstream integrity and quarantine checks: no promotion by agreement.
    validate_second_publisher_partial_crosscheck()
    validate_third_publisher_kolyma()
    review_quarantined_public_tables()
    sources = {name: (DIR/name).read_bytes() for name in INPUTS}
    two = json.loads(sources[INPUTS[2]])["consultant_accessible_rows"]
    three = json.loads(sources[INPUTS[3]])["source_rows"]
    sites = {}
    for site, third in (("kolyma",three),("ust_srednekan",[])):
        sites[site] = profile(
            _flatten(load_candidate(site)["rows"]), _flatten(two[site]), _flatten(third))
    total = {
        key: sum(site[key] for site in sites.values())
        for key in ("coordinates", "adjacent_intervals",
                    "intervals_touching_disputed_coordinate",
                    "intervals_touching_unconfirmed_coordinate",
                    "rounded_flat_intervals", "distinct_rounded_plateau_groups",
                    "intervals_with_at_least_one_local_quality_flag")
    }
    total["coordinate_agreement"] = {
        key: sum(site["coordinate_agreement"][key] for site in sites.values())
        for key in CATEGORIES
    }
    return {
        "schema": "MAGADAN-V914-SOURCE-ADMISSION-AUDIT-1",
        "source_sha256": {name:hashlib.sha256(raw).hexdigest() for name,raw in sources.items()},
        "sites": sites, "total": total,
        "comparison_is_between_secondary_publications": True,
        "publisher_independence_verified": False,
        "official_original_authenticated": False,
        "operator_validation_signed": False,
        "source_rights_review_completed": False,
        "tailwater_and_dispatch_tables_quarantined": 4,
        "field_model_admitted": False,
        "firm_available_capacity_mw": None,
        "production_ready": False,
        "investment_decision": "HOLD",
    }


if __name__ == "__main__":
    print(json.dumps(audit(),sort_keys=True,ensure_ascii=False,indent=2))
