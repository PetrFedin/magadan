"""V9.19: finite ranks, time boundaries, numeric oracles, research-only output."""
import math
import pytest

from hydro_api.scientific_calibration_v919 import (
    BASELINE, CONFIGS, Bounds, RawCase, audit, choose_config, conformal_rank, expand,
    fit_calibrator, interval_score, nonconformity, quarter, raw_bounds, score_case,
)


@pytest.fixture(scope="module")
def result():
    return audit()


def test_v919_archive_sample_and_candidate_accounting(result):
    assert result["config_count"]==12
    assert result["calibrated_period"]==[1983,1999]
    assert result["calibrated_common_cases"]==204
    assert result["outer_period"]==[1988,1999]
    assert result["outer_common_cases"]==144
    assert all(v["n"]==204 for v in result["calibrated_period_scores"].values())
    assert all(v["n"]==144 for v in result["outer_scores"].values())
    assert result["adaptive_selection"]["scores"]["n"]==144


def test_v919_finite_sample_rank_is_order_statistic_not_interpolation():
    assert conformal_rank(list(range(120)),80)==96
    assert conformal_rank(list(range(120)),95)==114
    assert conformal_rank(list(range(30)),80)==24
    assert conformal_rank(list(range(30)),95)==29
    with pytest.raises(ValueError,match="INSUFFICIENT_FINITE_SAMPLE_RANK"):
        conformal_rank([1.0]*10,95)


def test_v919_rank_rejects_bad_scores_and_levels():
    for values,level in (([],80),([-1,0],80),([math.nan],80),([1,2],90)):
        with pytest.raises(ValueError,match="INVALID_CALIBRATION_SCORES"):
            conformal_rank(values,level)


def test_v919_nonconformity_is_nonnegative_and_log_scaled():
    assert nonconformity((1,3),2)==0
    assert nonconformity((1,3),0)==pytest.approx(math.log(2))
    assert nonconformity((1,3),7)==pytest.approx(math.log(2))
    with pytest.raises(ValueError,match="INVALID_NONCONFORMITY_INPUT"):
        nonconformity((3,1),2)


def test_v919_raw_zero_correction_is_bitwise_identity():
    b=raw_bounds([0.0,1.0,2.0,9.0,20.0])
    assert expand(b,{80:0.0,95:0.0})==(b,False)


def test_v919_hull_preserves_nesting_and_nonnegative_support():
    b=Bounds(2.,(1.,3.),(0.,5.))
    out,repaired=expand(b,{80:2.0,95:0.0})
    assert repaired
    assert out.i95[0]<=out.i80[0]<=out.median<=out.i80[1]<=out.i95[1]
    assert out.i80[0]==0
    assert out.i95[1]>5
    with pytest.raises(ValueError,match="INVALID_CORRECTION"):
        expand(b,{80:-1,95:0})


def test_v919_raw_bounds_refuse_negative_nonfinite_and_non_nested():
    for values in ([],[-1,0],[1,math.inf]):
        with pytest.raises(ValueError,match="INVALID_ENSEMBLE"):
            raw_bounds(values)
    with pytest.raises(ValueError,match="INVALID_OR_NON_NESTED_INTERVALS"):
        Bounds(2,(1,3),(2,5)).validate()


def test_v919_interval_score_and_wis_oracles():
    assert interval_score((1,3),2,80)==2
    assert interval_score((1,3),0,80)==12
    assert interval_score((1,3),4,95)==42
    b=Bounds(2.,(1.,3.),(0.,4.))
    assert score_case(b,2)["wis"]==pytest.approx(.12)
    assert score_case(b,5)["wis"]==pytest.approx((1.5+.1*22+.025*44)/2.5)
    assert score_case(b,3)["coverage80"]==1


def make_history():
    b=Bounds(2.,(1.,3.),(0.,5.))
    return {y:[RawCase(y,m,2.0 if m<=3 else 7.0,b) for m in range(1,13)]
            for y in range(1973,1983)}


def test_v919_calibration_uses_exact_prior_years_and_quarters():
    h=make_history()
    seasonal=fit_calibrator(h,1983,"seasonal_log_expansion")
    assert set(seasonal)==set(range(4))
    assert seasonal[0]=={80:0,95:0}
    assert seasonal[1][80]>0
    assert fit_calibrator(h,1983,"pooled_log_expansion")[0][80]>0
    assert [quarter(m) for m in range(1,13)]==[0]*3+[1]*3+[2]*3+[3]*3
    with pytest.raises(ValueError,match="CALIBRATION_YEAR_BOUNDARY"):
        fit_calibrator({**h,1983:h[1982]},1983,"pooled_log_expansion")


def test_v919_calibration_refuses_missing_or_wrong_dated_rows():
    h=make_history()
    h[1973]=h[1973][:-1]
    with pytest.raises(ValueError,match="INCOMPLETE_CALIBRATION_YEAR"):
        fit_calibrator(h,1983,"seasonal_log_expansion")
    h=make_history()
    h[1973]=h[1974]
    with pytest.raises(ValueError,match="CALIBRATION_CASE_YEAR_MISMATCH"):
        fit_calibrator(h,1983,"pooled_log_expansion")


def test_v919_selector_strict_boundary_and_stable_tie():
    h={y:{c:1.0 for c in CONFIGS} for y in range(1983,1988)}
    assert choose_config(h,1988)==BASELINE
    h[1983][CONFIGS[2]]=0.0
    assert choose_config(h,1988)==CONFIGS[2]
    with pytest.raises(ValueError,match="SELECTION_YEAR_BOUNDARY"):
        choose_config({**h,1988:h[1987]},1988)
    del h[1983][BASELINE]
    with pytest.raises(ValueError,match="SELECTION_SCORE_CONTRACT"):
        choose_config(h,1988)


def test_v919_independent_outer_numeric_oracle(result):
    expected={
        "climatology:raw":(.527777778,.6875,151.500709,996.720479),
        "climatology:pooled_log_expansion":(.868055556,.986111111,192.654445,2044.216811),
        "climatology:seasonal_log_expansion":(.888888889,.993055556,196.036639,1470.848728),
        "sarima_100_010_12:raw":(.895833333,.972222222,187.408209,1687.347417),
        "equal_weight_mixture:raw":(.965277778,1.0,281.895131,3708.527629),
    }
    for name,values in expected.items():
        assert [result["outer_scores"][name][k] for k in ("coverage80","coverage95","wis","width80")]==pytest.approx(values,abs=.00002,rel=0)


def test_v919_prequential_selector_does_not_improve_wis(result):
    a=result["adaptive_selection"]
    assert a["selection_counts"]=={"climatology:raw":8,"sarima_100_010_12:raw":4}
    assert a["selections_by_year"]["1994"]=="sarima_100_010_12:raw"
    assert a["scores"]["wis"]==pytest.approx(163.434140,abs=.00002)
    assert a["scores"]["coverage80"]==pytest.approx(.659722,abs=.000002)
    assert a["relative_wis_change_vs_raw_climatology"]>0


def test_v919_quarter_diagnostics_and_repairs(result):
    q=result["quarter_diagnostics"]["scores"]
    assert all(v["n"]==36 for config in q.values() for v in config.values())
    assert [q[BASELINE][str(k)]["coverage80"] for k in range(1,5)]==pytest.approx(
        [.305556,.611111,.833333,.361111],abs=.000002)
    assert [q["climatology:seasonal_log_expansion"][str(k)]["coverage80"] for k in range(1,5)]==pytest.approx(
        [.944444,.861111,.888889,.861111],abs=.000002)
    assert result["outer_scores"]["climatology:seasonal_log_expansion"]["nesting_repair_rate"]==pytest.approx(2/144,abs=.000002)
    assert all(v["coverage80"]<=v["coverage95"] for v in result["outer_scores"].values())


def test_v919_bootstrap_sensitivity_not_confirmatory(result):
    b=result["paired_bootstrap"]["results"]
    assert b["3"]["pooled"]["percentile_95"]==pytest.approx([27.241525,60.611268],abs=.00002)
    assert b["3"]["seasonal"]["percentile_95"]==pytest.approx([34.035940,59.657473],abs=.00002)
    assert b["3"]["selected"]["percentile_95"]==pytest.approx([-3.184986,37.864228],abs=.00002)
    for block in ("1","3","5"):
        lo,hi=b[block]["selected"]["percentile_95"]
        assert lo<0<hi
    assert result["paired_bootstrap"]["exploratory_only"] is True


def test_v919_expansion_does_not_shrink_or_change_median_mae(result):
    for model in result["models"]:
        raw=result["outer_scores"][model+":raw"]
        for method in ("pooled_log_expansion","seasonal_log_expansion"):
            cal=result["outer_scores"][model+":"+method]
            assert cal["mae"]==raw["mae"]
            for level in (80,95):
                assert cal[f"width{level}"]>=raw[f"width{level}"]
                assert cal[f"coverage{level}"]>=raw[f"coverage{level}"]


def test_v919_research_boundaries_and_omissions_are_explicit(result):
    for key in ("full_distribution_recalibrated","exchangeability_verified",
                "conformal_coverage_guaranteed","station_homogeneity_verified",
                "historical_availability_vintages_verified","independent_external_holdout",
                "primary_measurements_recovered","source_rights_review_completed",
                "confirmatory_superiority_established","operational_forecast_admitted",
                "model_selected_for_operation","production_ready"):
        assert result[key] is False
    for key in ("arima_sarima_order_optimization_status","emos_head_to_head_status",
                "exogenous_regression_status","spatial_validation_status"):
        assert result[key].startswith("NOT_RUN")
    assert result["investment_decision"]=="HOLD"
