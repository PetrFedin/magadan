"""Frozen-archive one-month hindcast; comparative research, not a live forecast.

Fixed specifications chosen before the scripted evaluation. Conditional OLS
on log1p-transformed differences, no automatic order/weight selection.
The experiment assumes prior archived months are available; historical
publication vintages and measurement homogeneity have not been verified.
"""
from __future__ import annotations

import hashlib
import json
import math
from statistics import median
from .historical_dataset_v916 import DATA, SINGLE, PINNED, pinned_bytes, parse_tsv

WINDOW = 240
CALIBRATION = 20
START_YEAR = 1933
FIRST_TEST = 480
LAST_YEAR = 2000
STATION = "5858"
MODELS = (
    "seasonal_naive", "monthly_naive", "climatology",
    "arima_110", "sarima_100_010_12", "equal_weight_mixture",
)
PROBABILISTIC = MODELS[2:]


def mean(xs):
    if not xs:
        raise ValueError("V917_EMPTY_SAMPLE")
    return sum(xs) / len(xs)


def quantile(xs, p):
    if not xs or not 0 <= p <= 1:
        raise ValueError("V917_BAD_QUANTILE")
    values = sorted(xs)
    k = p * (len(values)-1)
    lo = math.floor(k)
    hi = min(lo+1, len(values)-1)
    return values[lo] + (values[hi]-values[lo])*(k-lo)


def crps(xs, y):
    """Empirical-distribution CRPS; independent O(m log m) formulation."""
    if not xs or not math.isfinite(y) or any(not math.isfinite(x) for x in xs):
        raise ValueError("V917_BAD_SCORE_INPUT")
    values = sorted(xs)
    n = len(values)
    spread = sum((2*i-n+1)*v for i,v in enumerate(values))/(n*n)
    return mean([abs(x-y) for x in values])-spread


def series_from_archive():
    raw = pinned_bytes(SINGLE, (DATA/SINGLE).read_bytes())
    rows = parse_tsv(raw)
    if {r.point_id for r in rows} != {STATION}:
        raise ValueError("V917_STATION_CONTRACT")
    by_year = {r.year:r for r in rows}
    return [
        float(by_year[y].months[m]) if y in by_year and by_year[y].months[m] is not None else None
        for y in range(START_YEAR,LAST_YEAR+1) for m in range(12)
    ]


def _validate_history(history):
    if len(history) != WINDOW or any(x is None or not math.isfinite(x) or x < 0 for x in history):
        raise ValueError("V917_INCOMPLETE_OR_INVALID_TRAINING_WINDOW")


def ar_difference_forecast(history, difference_lag):
    """One-step AR(1) with intercept on log1p(Q) differences.

    difference_lag=1: conditional least squares ARIMA(1,1,0).
    difference_lag=12: SARIMA(1,0,0)(0,1,0)[12].
    No likelihood fitting, MA terms, automatic order selection or stationarity constraint.
    """
    _validate_history(history)
    if difference_lag not in (1,12):
        raise ValueError("V917_UNSUPPORTED_SPECIFICATION")
    z = [math.log1p(q) for q in history]
    d = [z[i]-z[i-difference_lag] for i in range(difference_lag,len(z))]
    x,y = d[:-1],d[1:]
    mx,my = mean(x),mean(y)
    denominator = sum((v-mx)**2 for v in x)
    if denominator <= 0:
        raise ValueError("V917_DEGENERATE_AR_FIT")
    phi = sum((a-mx)*(b-my) for a,b in zip(x,y))/denominator
    result = z[-difference_lag] + my + phi*(d[-1]-mx)
    if not math.isfinite(result):
        raise ValueError("V917_NONFINITE_FORECAST")
    return result


def _inverse(z):
    value = math.expm1(z)
    if not math.isfinite(value):
        raise ValueError("V917_NONFINITE_FORECAST")
    return max(0.0,value), value < 0


def forecast_at(past):
    """Only receives a prefix ending immediately before the target month.

    Earlier calibration forecasts are rebuilt from their own prefixes;
    calibration outcomes have indices strictly before the target.
    No forward fill, interpolated months, or future values.
    """
    t = len(past)
    if t < FIRST_TEST:
        raise ValueError("V917_INSUFFICIENT_CALIBRATION_HISTORY")
    h = past[-WINDOW:]
    _validate_history(h)
    calibration_indices = [t-12*(i+1) for i in range(CALIBRATION)]
    clim = [past[k] for k in calibration_indices]
    if any(v is None or not math.isfinite(v) or v < 0 for v in clim):
        raise ValueError("V917_INCOMPLETE_SEASONAL_CALIBRATION")
    ensembles = {
        "seasonal_naive":[past[t-12]],
        "monthly_naive":[past[t-1]],
        "climatology":clim,
    }
    clipped = {}
    for model,lag in (("arima_110",1),("sarima_100_010_12",12)):
        center = ar_difference_forecast(h,lag)
        values = []
        clip_count = 0
        for k in calibration_indices:
            historical_center = ar_difference_forecast(past[k-WINDOW:k],lag)
            residual = math.log1p(past[k])-historical_center
            value,clip = _inverse(center+residual)
            values.append(value)
            clip_count += int(clip)
        ensembles[model] = values
        clipped[model] = clip_count
    ensembles["equal_weight_mixture"] = [
        v for model in ("climatology","arima_110","sarima_100_010_12")
        for v in ensembles[model]
    ]
    return ensembles, clipped


def score(cases, model):
    if not cases:
        raise ValueError("V917_NO_SCORE_CASES")
    preds = [c["ensembles"][model] for c in cases]
    ys = [c["observed"] for c in cases]
    errors = [median(p)-y for p,y in zip(preds,ys)]
    out = {
        "n":len(cases),
        "mae":mean([abs(e) for e in errors]),
        "rmse":math.sqrt(mean([e*e for e in errors])),
        "crps":mean([crps(p,y) for p,y in zip(preds,ys)]),
        "bias":mean(errors),
    }
    for level,alpha in ((80,.2),(95,.05)):
        if model not in PROBABILISTIC:
            out[f"coverage{level}"]=None
            out[f"width{level}"]=None
            continue
        limits=[(quantile(p,alpha/2),quantile(p,1-alpha/2)) for p in preds]
        out[f"coverage{level}"]=mean([int(lo<=y<=hi) for (lo,hi),y in zip(limits,ys)])
        out[f"width{level}"]=mean([hi-lo for lo,hi in limits])
    return out


def _rounded(x):
    if isinstance(x,float):
        if not math.isfinite(x):
            raise ValueError("V917_NONFINITE_RESULT")
        return round(x,6)
    if isinstance(x,dict):
        return {k:_rounded(v) for k,v in x.items()}
    if isinstance(x,list):
        return [_rounded(v) for v in x]
    return x


def audit():
    series = series_from_archive()
    cases=[]
    missing_targets=0
    clipped={"arima_110":0,"sarima_100_010_12":0}
    for t in range(FIRST_TEST,len(series)):
        obs=series[t]
        if obs is None:
            missing_targets+=1
            continue
        ensembles,clip = forecast_at(series[:t])
        for model in clipped:
            clipped[model]+=clip[model]
        lower,upper=quantile(ensembles["climatology"],.1),quantile(ensembles["climatology"],.9)
        tail="low" if obs<lower else "high" if obs>upper else "middle"
        cases.append({"target_index":t,"observed":obs,"ensembles":ensembles,"tail":tail})
    if not cases:
        raise ValueError("V917_NO_EVALUATION_CASES")
    groups={k:[c for c in cases if c["tail"]==k] for k in ("low","middle","high")}
    report={
        "schema":"MAGADAN-V917-COMPARATIVE-ARCHIVE-HINDCAST-1",
        "source_sha256":PINNED[SINGLE],
        "source_file":SINGLE,
        "archive_station_id":STATION,
        "archive_monthly_slots":len(series),
        "target_period":[1973,2000],
        "forecast_horizon_months":1,
        "training_window_months":WINDOW,
        "same_month_calibration_origins":CALIBRATION,
        "candidate_target_slots":len(series)-FIRST_TEST,
        "missing_target_slots":missing_targets,
        "common_scored_cases":len(cases),
        "common_target_indices_sha256":hashlib.sha256(
            json.dumps([c["target_index"] for c in cases],separators=(",",":")).encode()
        ).hexdigest(),
        "point_forecast":"ensemble median",
        "score_units":"m3/s",
        "crps_definition":"empirical distribution; deterministic baseline is singleton",
        "interval_definition":"central type-7 interpolated ensemble percentiles; descriptive coverage",
        "fixed_model_specs":{
            "arima_110":"log1p(Q), ordinary difference 1, AR(1) with intercept, conditional OLS",
            "sarima_100_010_12":"log1p(Q), seasonal difference 12, AR(1) with intercept, conditional OLS",
            "equal_weight_mixture":"three equally weighted 20-member distributions pooled; no fitted weights",
        },
        "negative_inverse_members_clipped_to_zero":clipped,
        "scores":{model:score(cases,model) for model in MODELS},
        "tail_definition":"observed value strictly below/above prior same-month climatology type-7 p10/p90",
        "tail_case_counts":{k:len(v) for k,v in groups.items()},
        "conditional_tail_scores_descriptive_only":{
            k:{m:score(groups[k],m) for m in MODELS} for k in ("low","high") if groups[k]
        },
        "exogenous_regression_status":"NOT_RUN_NO_VERIFIED_TIME_ALIGNED_COVARIATES",
        "prior_trend_emos_comparisons_status":"PRESERVED_NOT_REESTIMATED",
        "historical_availability_vintages_verified":False,
        "station_homogeneity_verified":False,
        "cell_level_imputation_flags_available":False,
        "source_rights_review_completed":False,
        "real_time_forecast_validation":False,
        "independent_external_holdout":False,
        "statistical_superiority_established":False,
        "model_selected_for_operation":False,
        "operational_forecast_admitted":False,
        "production_ready":False,
        "investment_decision":"HOLD",
    }
    return _rounded(report)


if __name__=="__main__":
    print(json.dumps(audit(),ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False))
