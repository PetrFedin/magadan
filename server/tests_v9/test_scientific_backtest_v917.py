"""Independent numeric oracles, causal-prefix and frozen-archive regressions."""
import math
import pytest

from hydro_api.scientific_backtest_v917 import (
    WINDOW, FIRST_TEST, MODELS, audit, ar_difference_forecast, crps,
    forecast_at, quantile, score, series_from_archive,
)


@pytest.fixture(scope="module")
def result():
    return audit()


def test_v917_shared_sample_accounting(result):
    assert result["archive_monthly_slots"]==816
    assert result["candidate_target_slots"]==336
    assert result["missing_target_slots"]==3
    assert result["common_scored_cases"]==333
    assert set(result["scores"])==set(MODELS)
    assert all(v["n"]==333 for v in result["scores"].values())


def test_v917_reference_scores_independent_recalculation(result):
    expected={
        "seasonal_naive":(403.637628,859.142577,403.637628),
        "monthly_naive":(502.391111,982.723708,502.391111),
        "climatology":(336.630676,603.395778,247.167297),
        "arima_110":(931.446282,3808.451436,720.263150),
        "sarima_100_010_12":(463.624693,1157.254633,353.262880),
        "equal_weight_mixture":(319.677216,681.349048,298.164954),
    }
    for model,values in expected.items():
        assert [result["scores"][model][k] for k in ("mae","rmse","crps")]==pytest.approx(values,abs=0.00002,rel=0)


def test_v917_intervals_and_deterministic_baselines(result):
    expected={
        "climatology":(0.510511,0.735736,871.260282),
        "arima_110":(0.699700,0.828829,4098.005038),
        "sarima_100_010_12":(0.747748,0.864865,1657.618797),
        "equal_weight_mixture":(0.891892,0.972973,2613.032455),
    }
    for model,values in expected.items():
        assert [result["scores"][model][k] for k in ("coverage80","coverage95","width80")]==pytest.approx(values,abs=0.00002,rel=0)
    for model in ("seasonal_naive","monthly_naive"):
        assert result["scores"][model]["coverage80"] is None
        assert result["scores"][model]["coverage95"] is None


def test_v917_crps_matches_independent_quadratic_definition():
    for ensemble,y in (([0,2],1),([1,1,3,7],2),([5],3),([0,0,0],0)):
        n=len(ensemble)
        reference=sum(abs(x-y) for x in ensemble)/n-sum(abs(a-b) for a in ensemble for b in ensemble)/(2*n*n)
        assert crps(ensemble,y)==pytest.approx(reference)
    assert crps([0,2],1)==pytest.approx(.5)
    assert crps([5],3)==2


def test_v917_quantiles_linear_and_order_invariant():
    assert quantile([3,1,2],.5)==2
    assert quantile([2,0],.25)==.5
    with pytest.raises(ValueError,match="BAD_QUANTILE"):
        quantile([],0.5)


def test_v917_future_target_mutation_cannot_change_forecast():
    a=series_from_archive()
    target=FIRST_TEST+17
    b=list(a)
    for i in range(target,len(b)):
        b[i]=1_000_000.0
    assert forecast_at(a[:target])==forecast_at(b[:target])
    assert forecast_at(a[:target+1])!=forecast_at(b[:target+1])


def test_v917_every_calibration_fit_is_strictly_prior(monkeypatch):
    import hydro_api.scientific_backtest_v917 as mod
    series=series_from_archive()
    target=FIRST_TEST+17
    seen=[]
    def record(history,lag):
        seen.append((history,lag))
        return 2.0
    monkeypatch.setattr(mod,"ar_difference_forecast",record)
    forecast_at(series[:target])
    assert len(seen)==42
    for j,lag in enumerate((1,12)):
        block=seen[j*21:(j+1)*21]
        assert block[0]==(series[target-WINDOW:target],lag)
        for i,(h,l) in enumerate(block[1:],1):
            k=target-12*i
            assert l==lag and h==series[k-WINDOW:k]
            assert k<target


def test_v917_no_interpolation_or_short_training():
    a=series_from_archive()[:FIRST_TEST]
    with pytest.raises(ValueError,match="INSUFFICIENT_CALIBRATION_HISTORY"):
        forecast_at(a[:-1])
    a[-5]=None
    with pytest.raises(ValueError,match="INCOMPLETE_OR_INVALID_TRAINING_WINDOW"):
        forecast_at(a)


def test_v917_calibration_past_gap_is_refused():
    a=series_from_archive()[:FIRST_TEST]
    a[0]=None
    with pytest.raises(ValueError,match="INCOMPLETE_OR_INVALID_TRAINING_WINDOW"):
        forecast_at(a)


def test_v917_degenerate_or_unsupported_ar_fit_is_refused():
    with pytest.raises(ValueError,match="DEGENERATE_AR_FIT"):
        ar_difference_forecast([1.0]*WINDOW,1)
    with pytest.raises(ValueError,match="UNSUPPORTED_SPECIFICATION"):
        ar_difference_forecast([1.0]*WINDOW,2)


def test_v917_mixture_equal_weights_and_nonnegative():
    ens,clipped=forecast_at(series_from_archive()[:FIRST_TEST])
    assert len(ens["equal_weight_mixture"])==60
    assert ens["equal_weight_mixture"]==ens["climatology"]+ens["arima_110"]+ens["sarima_100_010_12"]
    assert all(math.isfinite(x) and x>=0 for values in ens.values() for x in values)
    assert all(0<=x<=20 for x in clipped.values())


def test_v917_tail_groups_are_descriptive_not_forecast_events(result):
    assert result["tail_case_counts"]=={"low":34,"middle":170,"high":129}
    assert result["conditional_tail_scores_descriptive_only"]["high"]["equal_weight_mixture"]["crps"]==pytest.approx(225.791033,abs=0.00002)
    assert result["conditional_tail_scores_descriptive_only"]["low"]["climatology"]["coverage80"]==0


def test_v917_published_prior_benchmark_unchanged(result):
    import json
    from hydro_api.historical_dataset_v916 import ROOT
    p=ROOT/"artifacts_v9/rarcticnet_trend_backtest_v9.json"
    previous=json.loads(p.read_text(encoding="utf-8"))["report"]
    assert previous["n_cases"]==result["common_scored_cases"]
    assert result["scores"]["climatology"]["crps"]==pytest.approx(previous["raw_climatology"]["crps"],abs=1e-6)
    assert result["scores"]["seasonal_naive"]["crps"]==pytest.approx(previous["persistence_crps"],abs=1e-6)


def test_v917_no_false_operational_admission(result):
    for k in ("historical_availability_vintages_verified","station_homogeneity_verified",
              "cell_level_imputation_flags_available","source_rights_review_completed",
              "real_time_forecast_validation","independent_external_holdout",
              "statistical_superiority_established","model_selected_for_operation",
              "operational_forecast_admitted","production_ready"):
        assert result[k] is False
    assert result["exogenous_regression_status"]=="NOT_RUN_NO_VERIFIED_TIME_ALIGNED_COVARIATES"
    assert result["investment_decision"]=="HOLD"
