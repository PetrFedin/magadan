"""V9.14 regression and synthetic adversarial checks."""
from decimal import Decimal as D

import pytest

from hydro_api.source_admission_v914 import audit, profile, _flatten


def grid(*values):
    return {D(i)/10:D(value) for i,value in enumerate(values)}


@pytest.fixture(scope="module")
def result():
    return audit()


def test_v914_independent_coordinate_agreement_counts(result):
    assert result["total"]["coordinate_agreement"] == {
        "all_three_agree":819,"exactly_two_agree_no_conflict":982,
        "conflicting_publications":1,"no_additional_publisher":0}
    assert result["total"]["coordinates"] == 1802
    assert result["sites"]["kolyma"]["coordinate_agreement"]["all_three_agree"] == 819
    assert result["sites"]["ust_srednekan"]["coordinate_agreement"]["exactly_two_agree_no_conflict"] == 701


def test_v914_local_flags_cover_adjacent_intervals_and_plateaus(result):
    assert result["total"]["adjacent_intervals"] == 1800
    assert result["total"]["intervals_touching_disputed_coordinate"] == 2
    assert result["total"]["rounded_flat_intervals"] == 73
    assert result["total"]["distinct_rounded_plateau_groups"] == 28
    assert result["sites"]["ust_srednekan"]["longest_plateau_adjacent_intervals"] == 4
    assert result["total"]["intervals_with_at_least_one_local_quality_flag"] == 75


def test_v914_agreement_does_not_authorize_field_use(result):
    for key in ("publisher_independence_verified","official_original_authenticated",
                "operator_validation_signed","source_rights_review_completed",
                "field_model_admitted","production_ready"):
        assert result[key] is False
    assert result["firm_available_capacity_mw"] is None
    assert result["investment_decision"] == "HOLD"
    assert result["tailwater_and_dispatch_tables_quarantined"] == 4
    assert all(not site["all_intervals_operator_admitted"] for site in result["sites"].values())
    assert len(result["source_sha256"]) == 8
    assert all(len(value)==64 for value in result["source_sha256"].values())


def test_v914_majority_cannot_hide_third_source_conflict():
    ref = grid("0","1","2")
    third = grid("0","9","2")
    r = profile(ref,ref,third)
    assert r["coordinate_agreement"]["conflicting_publications"] == 1
    assert r["intervals_touching_disputed_coordinate"] == 2
    assert r["intervals_with_at_least_one_local_quality_flag"] == 2


def test_v914_overlap_counted_once_and_missing_sources_block():
    ref = grid("0","0","0","1")
    r = profile(ref,{D("0"):D("9")},{})
    assert r["rounded_flat_intervals"] == 2
    assert r["distinct_rounded_plateau_groups"] == 1
    assert r["longest_plateau_adjacent_intervals"] == 2
    assert r["intervals_touching_unconfirmed_coordinate"] == 3
    assert r["intervals_with_at_least_one_local_quality_flag"] == 3


def test_v914_missing_or_unexpected_coordinate_fails():
    with pytest.raises(ValueError,match="UNEXPECTED_SOURCE_COORDINATE"):
        profile(grid("0","1"),{D("0.3"):D("1")},{})
    with pytest.raises(ValueError,match="GRID_GAP"):
        profile({D("0"):D("0"),D("0.2"):D("1")},{},{})


def test_v914_decreasing_candidate_fails():
    with pytest.raises(ValueError,match="REFERENCE_VOLUME_DECREASE"):
        profile(grid("1","0"),{},{})


def test_v914_nonfinite_candidate_fails():
    with pytest.raises(ValueError,match="BAD_VOLUME"):
        profile(grid("NaN","1"),{},{})


def test_v914_duplicate_coordinate_fails():
    row={"stage_bs_base_m":"0.00","volume_km3_by_0p1m_offset":["0.000"]}
    with pytest.raises(ValueError,match="INVALID_OR_DUPLICATE_COORDINATE"):
        _flatten([row,row])


def test_v914_report_is_deterministic(result):
    assert audit() == result
