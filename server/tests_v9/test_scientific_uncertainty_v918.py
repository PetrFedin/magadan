"""V9.18: numerical oracles, paired dependence and no-leakage regressions."""
import math
import pytest

from hydro_api.scientific_uncertainty_v918 import (
    BLOCK_LENGTHS, COMPONENTS, REPLICATES, audit, bootstrap_columns,
    choose_weights, complete_year_cases, draw_indices, interval, mixture, weight_grid,
)
from hydro_api.scientific_backtest_v917 import series_from_archive


@pytest.fixture(scope="module")
def result():
    return audit()


def test_v918_complete_calendar_panel(result):
    assert result["complete_year_period"]==[1973,1999]
    assert result["complete_year_count"]==27
    assert result["common_scored_cases"]==324
    assert result["excluded_partial_year_observed_cases"]==9
    assert result["excluded_partial_year_missing_slots"]==3
    assert all(v["n"]==324 for v in result["fixed_model_scores"].values())


def test_v918_fixed_point_scores_match_independent_oracle(result):
    expected={"seasonal_naive":405.102870,"monthly_naive":494.309383,
              "climatology":244.504310,"arima_110":718.356465,
              "sarima_100_010_12":356.328306,"equal_weight_mixture":297.149786}
    for model,crps in expected.items():
        assert result["fixed_model_scores"][model]["crps"]==pytest.approx(crps,abs=0.00002,rel=0)


def test_v918_three_year_paired_contrasts_match_independent_oracle(result):
    expected={
        "seasonal_naive":(160.598560,78.605191,254.424279),
        "monthly_naive":(249.805072,156.996870,360.206370),
        "arima_110":(473.852154,243.454584,776.987230),
        "sarima_100_010_12":(111.823996,41.622860,199.345996),
        "equal_weight_mixture":(52.645476,34.356305,81.264344)}
    contrasts=result["bootstrap"]["results"]["3"]["paired_crps_contrasts"]
    for model,values in expected.items():
        c=contrasts[model]
        assert [c["mean_crps_difference"],*c["percentile_95"]]==pytest.approx(values,abs=0.00002,rel=0)


def test_v918_block_sensitivity_and_family_adjusted_intervals(result):
    assert result["bootstrap"]["replicates_per_block_length_per_experiment"]==4000
    assert result["bootstrap"]["primary_block_years"]==3
    for block in BLOCK_LENGTHS:
        for c in result["bootstrap"]["results"][str(block)]["paired_crps_contrasts"].values():
            assert c["percentile_99_bonferroni_nominal_five_comparisons"][0]>0
            assert c["interval_95_excludes_zero"] is True
            assert c["interval_99_excludes_zero"] is True
            assert c["percentile_99_bonferroni_nominal_five_comparisons"][0]<=c["percentile_95"][0]
    c=result["bootstrap"]["results"]["5"]["paired_crps_contrasts"]["sarima_100_010_12"]
    assert c["percentile_99_bonferroni_nominal_five_comparisons"]==pytest.approx([3.124618,242.822207],abs=0.00002,rel=0)


def test_v918_coverage_uncertainty_and_width_tradeoff(result):
    block=result["bootstrap"]["results"]["3"]["coverage_uncertainty"]
    assert block["climatology"]["coverage80"]["percentile_95"]==pytest.approx([.456790,.564815],abs=0.000002)
    assert block["equal_weight_mixture"]["coverage80"]["percentile_95"]==pytest.approx([.836420,.941358],abs=0.000002)
    assert block["sarima_100_010_12"]["coverage80"]["percentile_95"]==pytest.approx([.632716,.848765],abs=0.000002)
    assert result["fixed_model_scores"]["climatology"]["width80"]==pytest.approx(864.370864,abs=.00002)
    assert result["fixed_model_scores"]["equal_weight_mixture"]["width80"]==pytest.approx(2614.026607,abs=.00002)


def test_v918_block_draws_contiguous_truncated_and_deterministic():
    a=list(draw_indices(7,3,5))
    assert a==list(draw_indices(7,3,5))
    for sample in a:
        assert len(sample)==7 and all(0<=i<7 for i in sample)
        for start in range(0,7,3):
            block=sample[start:start+3]
            assert block==list(range(block[0],block[0]+len(block)))


def test_v918_invalid_bootstrap_configuration_rejected():
    for args in ((1,1,1),(3,0,1),(3,4,1),(3,1,0),(3,1.5,2)):
        with pytest.raises(ValueError,match="BAD_BOOTSTRAP_CONFIGURATION"):
            list(draw_indices(*args))


def test_v918_unaligned_or_nonfinite_columns_refused():
    with pytest.raises(ValueError,match="UNALIGNED_OR_NONFINITE_COLUMNS"):
        bootstrap_columns({"a":[1,2],"b":[1]},1)
    with pytest.raises(ValueError,match="UNALIGNED_OR_NONFINITE_COLUMNS"):
        bootstrap_columns({"a":[1,float("nan")]},1)
    with pytest.raises(ValueError,match="EMPTY_BOOTSTRAP_COLUMNS"):
        bootstrap_columns({},1)


def test_v918_same_draws_preserve_paired_difference():
    result=bootstrap_columns({"a":[1,9,5,20],"b":[4,12,8,23],"delta":[3]*4},2,100)
    assert all(b-a==pytest.approx(3) for a,b in zip(result["a"],result["b"]))
    assert interval(result["delta"])==[3,3]


def test_v918_gap_in_complete_calendar_refused(monkeypatch):
    # Fail on the first evaluation month before calling the forecast engine.
    series=series_from_archive()
    series[480]=None
    with pytest.raises(ValueError,match="INCOMPLETE_EVALUATION_YEAR"):
        complete_year_cases(series)


def test_v918_grid_has_15_distinct_weight_vectors_and_equal_mass():
    grid=weight_grid()
    assert len(grid)==len(set(grid))==15
    assert grid[0]==(4,0,0)
    assert all(sum(w)==4 and min(w)>=0 for w in grid)
    ens={m:[float(i)]*20 for i,m in enumerate(COMPONENTS)}
    mixed=mixture(ens,(3,1,0))
    assert len(mixed)==80 and mixed.count(0.0)==60 and mixed.count(1.0)==20


def test_v918_mixture_rejects_bad_weights_or_component():
    ens={m:[0.0]*20 for m in COMPONENTS}
    for weights in ((1,1,1),(-1,5,0),(2.0,2,0),(4,0)):
        with pytest.raises(ValueError,match="BAD_WEIGHT_VECTOR"):
            mixture(ens,weights)
    ens[COMPONENTS[0]]=[0.0]*19
    with pytest.raises(ValueError,match="COMPONENT_ENSEMBLE_CONTRACT"):
        mixture(ens,(4,0,0))


def test_v918_weight_choice_uses_only_exact_prior_ten_years():
    grid=weight_grid()
    past={y:[1.0]*len(grid) for y in range(1973,1983)}
    assert choose_weights(past,1983)==grid[0]
    past[1973][2]=0
    assert choose_weights(past,1983)==grid[2]
    with pytest.raises(ValueError,match="TUNING_YEAR_BOUNDARY"):
        choose_weights({**past,1983:[0.0]*len(grid)},1983)
    del past[1973]
    with pytest.raises(ValueError,match="TUNING_YEAR_BOUNDARY"):
        choose_weights(past,1983)


def test_v918_adaptive_outer_sample_and_scores_match_oracle(result):
    a=result["adaptive_mixture"]
    assert a["outer_years"]==[1983,1999]
    assert a["common_scored_cases"]==204
    assert a["selection_counts"]=={"3,1,0":5,"4,0,0":4,"3,0,1":5,"2,0,2":3}
    assert a["selections_by_year"]["1983"]==[3,1,0]
    assert a["selections_by_year"]["1999"]==[2,0,2]
    assert a["scores"]["adaptive_grid_mixture"]["crps"]==pytest.approx(228.625201,abs=.00002,rel=0)
    assert a["scores"]["climatology"]["crps"]==pytest.approx(234.120328,abs=.00002,rel=0)
    assert a["scores"]["equal_weight_mixture"]["crps"]==pytest.approx(293.177503,abs=.00002,rel=0)
    assert a["scores"]["adaptive_grid_mixture"]["coverage80"]==pytest.approx(.745098,abs=.000002)


def test_v918_adaptive_difference_is_not_confirmed(result):
    r=result["adaptive_mixture"]["paired_bootstrap_exploratory"]
    c=r["3"]["adaptive_grid_mixture"]
    assert c["mean_crps_difference"]==pytest.approx(-5.495126,abs=.00002)
    assert c["percentile_95"]==pytest.approx([-23.973176,12.118762],abs=.00002)
    for block in BLOCK_LENGTHS:
        lo,hi=r[str(block)]["adaptive_grid_mixture"]["percentile_95"]
        assert lo<0<hi
    assert result["confirmatory_statistical_superiority_established"] is False


def test_v918_period_sensitivity_keeps_disjoint_samples(result):
    p=result["descriptive_period_sensitivity"]
    assert [r["period"] for r in p]==[[1973,1985],[1986,1999]]
    assert [r["n"] for r in p]==[156,168]
    assert p[0]["crps_climatology"]==pytest.approx(250.776435,abs=.00002)
    assert p[1]["crps_climatology"]==pytest.approx(238.680195,abs=.00002)


def test_v918_research_limits_and_omitted_models_are_explicit(result):
    for k in ("source_homogeneity_verified","historical_availability_vintages_verified",
              "independent_external_holdout","original_primary_measurements_recovered",
              "confirmatory_statistical_superiority_established","operational_forecast_admitted",
              "model_selected_for_operation","production_ready"):
        assert result[k] is False
    assert result["bootstrap"]["resamples_model_fits"] is False
    assert result["bootstrap"]["stationarity_or_weak_dependence_verified"] is False
    assert result["exogenous_regression_status"].startswith("NOT_RUN")
    assert result["arima_sarima_order_optimization_status"].startswith("NOT_RUN")
    assert result["formal_predictive_interval_recalibration_status"].startswith("NOT_RUN")
    assert result["investment_decision"]=="HOLD"
