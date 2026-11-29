"""V9.16: archive QA and adversarial parsing tests."""
from dataclasses import replace
from decimal import Decimal as D

import pytest

from hydro_api.historical_dataset_v916 import (
    HEADER, MULTI, audit, parse_tsv, pinned_bytes, profile, compare_same_source_subset,
)


@pytest.fixture(scope="module")
def result():
    return audit()


def raw(*rows):
    return ("\t".join(HEADER)+"\n"+"\n".join("\t".join(r) for r in rows)+"\n").encode()


def row(point="1",code="10",year="1999",months=None,annual="1.000"):
    return [point,code,year,*(months if months is not None else ["1.000"]*12),annual]


def test_v916_multistation_calendar_accounting(result):
    t=result["multistation"]["totals"]
    assert t["stations"]==11
    assert t["rows"]==564
    assert t["represented_month_slots"]==6768
    assert t["reported_numeric_months"]==6672
    assert t["blank_month_cells"]==96
    assert t["missing_year_rows_within_station_span"]==20
    assert t["missing_month_slots_from_absent_years"]==240
    assert t["calendar_month_slots_within_station_span"]==7008
    assert t["all_missing_month_slots_within_station_spans"]==336


def test_v916_zero_is_not_missing_and_complete_years(result):
    t=result["multistation"]["totals"]
    assert t["zero_month_cells"]==1
    assert t["complete_year_rows"]==546
    assert t["incomplete_year_rows"]==18


def test_v916_common_complete_calendar_overlap(result):
    p=result["multistation"]
    assert p["common_calendar_span"]==[1957,1988]
    assert p["common_complete_years"]==[*range(1968,1979),*range(1982,1989)]
    assert p["common_complete_year_runs"]==[[1968,1978],[1982,1988]]


def test_v916_annual_field_not_day_weighted_aggregation(result):
    t=result["multistation"]["totals"]
    assert t["annual_fields_present"]==546
    assert t["annual_comparable_complete_rows"]==546
    assert t["annual_fields_with_incomplete_months"]==0
    assert t["annual_matches_equal_month_mean_within_0p001"]==546
    assert t["annual_matches_day_weighted_mean_within_0p001"]==0


def test_v916_subset_comparison_is_not_independent_or_additive(result):
    p=result["subset_consistency"]
    assert p["station_year_rows_compared"]==68
    assert p["monthly_slots_compared"]==816
    assert p["monthly_slot_disagreements"]==0
    assert p["annual_field_disagreements"]==0
    assert p["independent_observation_source"] is False
    assert p["additive_to_multistation_sample"] is False
    t=result["single_station_same_source_subset"]["totals"]
    assert t["reported_numeric_months"]==813
    assert t["complete_year_rows"]==67


def test_v916_rejects_duplicate_station_year():
    with pytest.raises(ValueError,match="DUPLICATE_STATION_YEAR"):
        parse_tsv(raw(row(),row()))


def test_v916_rejects_station_code_conflict():
    with pytest.raises(ValueError,match="STATION_CODE_CONFLICT"):
        parse_tsv(raw(row(),row(code="11",year="2000")))
    with pytest.raises(ValueError,match="STATION_CODE_CONFLICT"):
        parse_tsv(raw(row(),row(point="2")))


def test_v916_rejects_negative_nonfinite_or_sentinel_tokens():
    for value in ("-9999","NaN","inf","unknown","1,5"):
        with pytest.raises(ValueError,match="INVALID_VALUE"):
            parse_tsv(raw(row(months=[value]+["1"]*11)))


def test_v916_rejects_bad_schema_future_year_or_ragged_row():
    with pytest.raises(ValueError,match="HEADER_CONTRACT"):
        parse_tsv(b"wrong\n")
    with pytest.raises(ValueError,match="ROW_WIDTH"):
        parse_tsv(raw(row()[:-1]))
    with pytest.raises(ValueError,match="BAD_ID_OR_YEAR"):
        parse_tsv(raw(row(year="2001")))


def test_v916_absent_year_and_blank_cell_are_separate():
    p=profile(parse_tsv(raw(row(year="1998"),row(year="2000",months=[""]+["0"]+["1"]*10,annual=""))))
    t=p["totals"]
    assert t["blank_month_cells"]==1
    assert t["zero_month_cells"]==1
    assert t["missing_year_rows_within_station_span"]==1
    assert t["all_missing_month_slots_within_station_spans"]==13
    assert t["reported_numeric_months"]==23
    assert t["calendar_month_slots_within_station_span"]==36


def test_v916_day_weights_include_leap_year():
    # Feb=29, other months=0, mean weighted by 366 days.
    a=D(29)*D(29)/D(366)
    p=profile(parse_tsv(raw(row(year="2000",months=["0","29"]+["0"]*10,annual=str(a)))))
    t=p["totals"]
    assert t["annual_matches_day_weighted_mean_within_0p001"]==1
    assert t["annual_matches_equal_month_mean_within_0p001"]==0


def test_v916_subset_drift_fails_closed():
    a=parse_tsv(raw(row(point="5858")))
    with pytest.raises(ValueError,match="SUBSET_VALUE_CONFLICT"):
        compare_same_source_subset(a,[replace(a[0],months=(D("2"),)+a[0].months[1:])])
    with pytest.raises(ValueError,match="SUBSET_COVERAGE_CONFLICT"):
        compare_same_source_subset(a,[])


def test_v916_modified_source_bytes_refused():
    with pytest.raises(ValueError,match="SOURCE_HASH_MISMATCH"):
        pinned_bytes(MULTI,b"modified")


def test_v916_reproducibility_and_research_boundaries(result):
    assert audit()==result
    for key in ("imputed_or_original_measurement_cell_flags_available",
                "original_full_download_reverified_in_this_audit",
                "historical_availability_vintages_verified",
                "station_homogeneity_and_regime_review_completed",
                "source_rights_review_completed","new_forecast_backtest_executed",
                "operational_forecast_admitted","production_ready"):
        assert result[key] is False
    assert result["investment_decision"]=="HOLD"
