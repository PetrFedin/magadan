"""V9.19: frozen-archive calibration and annual prequential model selection.

Research-only aggregate hindcast. No live forecast or operational admission.
Conformal-inspired nonnegative log-scale expansion; no exchangeability claim.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math

from .scientific_backtest_v917 import PROBABILISTIC, START_YEAR, series_from_archive, quantile, mean, _rounded
from .scientific_uncertainty_v918 import (
    YEARS, BLOCK_LENGTHS, complete_year_cases, bootstrap_columns, interval,
)
from .historical_dataset_v916 import SINGLE, PINNED

MODELS = tuple(PROBABILISTIC)
METHODS = ("raw", "pooled_log_expansion", "seasonal_log_expansion")
CONFIGS = tuple(f"{model}:{method}" for model in MODELS for method in METHODS)
CAL_YEARS = 10
SELECT_YEARS = 5
LEVELS = (80,95)
BASELINE = "climatology:raw"
BOOTSTRAP_CONTRASTS = {
    "pooled": "climatology:pooled_log_expansion",
    "seasonal": "climatology:seasonal_log_expansion",
}
METRICS = ("coverage80","coverage95","width80","width95","interval_score80",
           "interval_score95","mae","wis","nesting_repair_rate")


@dataclass(frozen=True)
class Bounds:
    median: float
    i80: tuple[float,float]
    i95: tuple[float,float]

    def at(self, level):
        if level == 80:
            return self.i80
        if level == 95:
            return self.i95
        raise ValueError("V919_UNSUPPORTED_LEVEL")

    def validate(self):
        values = (self.i95[0],self.i80[0],self.median,self.i80[1],self.i95[1])
        if any(not math.isfinite(x) or x<0 for x in values) or list(values)!=sorted(values):
            raise ValueError("V919_INVALID_OR_NON_NESTED_INTERVALS")
        return self


@dataclass(frozen=True)
class RawCase:
    year: int
    month: int
    observed: float
    bounds: Bounds


def raw_bounds(ensemble):
    if not ensemble or any(not math.isfinite(v) or v<0 for v in ensemble):
        raise ValueError("V919_INVALID_ENSEMBLE")
    return Bounds(quantile(ensemble,.5),
                  (quantile(ensemble,.1),quantile(ensemble,.9)),
                  (quantile(ensemble,.025),quantile(ensemble,.975))).validate()


def quarter(month):
    if type(month) is not int or not 1<=month<=12:
        raise ValueError("V919_INVALID_MONTH")
    return (month-1)//3


def nonconformity(bounds, observed):
    lo,hi = bounds
    if not all(math.isfinite(x) and x>=0 for x in (lo,hi,observed)) or lo>hi:
        raise ValueError("V919_INVALID_NONCONFORMITY_INPUT")
    y = math.log1p(observed)
    return max(0.0,math.log1p(lo)-y,y-math.log1p(hi))


def conformal_rank(scores, level):
    """Finite-sample order statistic, not interpolated quantile.

    Refuse when ceil((n+1)*level/100)>n; never silently use max instead.
    Rank arithmetic is exact integer arithmetic.
    """
    if level not in LEVELS or not scores or any(not math.isfinite(s) or s<0 for s in scores):
        raise ValueError("V919_INVALID_CALIBRATION_SCORES")
    n = len(scores)
    k = ((n+1)*level+99)//100
    if k>n:
        raise ValueError("V919_INSUFFICIENT_FINITE_SAMPLE_RANK")
    return sorted(scores)[k-1]


def fit_calibrator(history, target_year, method):
    """Exactly ten full prior years, 120 pooled or 30 per calendar quarter.

    No current/future observations, no missing months, no imputation.
    """
    if method not in METHODS:
        raise ValueError("V919_UNKNOWN_CALIBRATOR")
    expected = list(range(target_year-CAL_YEARS,target_year))
    if sorted(history)!=expected:
        raise ValueError("V919_CALIBRATION_YEAR_BOUNDARY")
    records=[]
    for year in expected:
        block=history[year]
        if len(block)!=12 or sorted(c.month for c in block)!=list(range(1,13)):
            raise ValueError("V919_INCOMPLETE_CALIBRATION_YEAR")
        for c in block:
            if c.year!=year:
                raise ValueError("V919_CALIBRATION_CASE_YEAR_MISMATCH")
            c.bounds.validate()
            if not math.isfinite(c.observed) or c.observed<0:
                raise ValueError("V919_INVALID_OBSERVATION")
            records.append(c)
    if method=="raw":
        return {0:{80:0.0,95:0.0}}
    groups={0:records} if method=="pooled_log_expansion" else {
        k:[c for c in records if quarter(c.month)==k] for k in range(4)}
    return {k:{level:conformal_rank(
        [nonconformity(c.bounds.at(level),c.observed) for c in rows],level)
        for level in LEVELS} for k,rows in groups.items()}


def expand(bounds, corrections):
    """Never shrink; preserve raw values exactly for a zero correction.

    Enforce the 95% interval containing 80% by widening its hull only.
    """
    bounds.validate()
    if set(corrections)!=set(LEVELS) or any(
        not math.isfinite(v) or v<0 for v in corrections.values()
    ):
        raise ValueError("V919_INVALID_CORRECTION")
    intervals={}
    for level in LEVELS:
        lo,hi=bounds.at(level)
        c=corrections[level]
        intervals[level]=(lo,hi) if c==0 else (
            max(0.0,math.expm1(math.log1p(lo)-c)),
            math.expm1(math.log1p(hi)+c),
        )
    a,b=intervals[80],intervals[95]
    repaired=b[0]>a[0] or b[1]<a[1]
    result=Bounds(bounds.median,a,(min(a[0],b[0]),max(a[1],b[1]))).validate()
    return result,repaired


def interval_score(bounds, observed, level):
    if level not in LEVELS:
        raise ValueError("V919_UNSUPPORTED_LEVEL")
    lo,hi=bounds
    if not all(math.isfinite(x) and x>=0 for x in (lo,hi,observed)) or lo>hi:
        raise ValueError("V919_INVALID_INTERVAL_SCORE_INPUT")
    alpha=(100-level)/100
    return hi-lo+2/alpha*(max(0.0,lo-observed)+max(0.0,observed-hi))


def score_case(bounds, observed, repaired=False):
    bounds.validate()
    if not math.isfinite(observed) or observed<0:
        raise ValueError("V919_INVALID_OBSERVATION")
    out={}
    for level in LEVELS:
        lo,hi=bounds.at(level)
        out[f"coverage{level}"]=int(lo<=observed<=hi)
        out[f"width{level}"]=hi-lo
        out[f"interval_score{level}"]=interval_score((lo,hi),observed,level)
    out["mae"]=abs(bounds.median-observed)
    out["wis"]=(.5*out["mae"]+.1*out["interval_score80"]+.025*out["interval_score95"])/2.5
    out["nesting_repair_rate"]=int(repaired)
    return out


def summarize(rows):
    if not rows:
        raise ValueError("V919_EMPTY_SCORE_SAMPLE")
    return {"n":len(rows),**{metric:mean([r[metric] for r in rows]) for metric in METRICS}}


def choose_config(history,target_year):
    """Selection sees only five prior years of already-scored hindcasts."""
    years=list(range(target_year-SELECT_YEARS,target_year))
    if sorted(history)!=years:
        raise ValueError("V919_SELECTION_YEAR_BOUNDARY")
    for year in years:
        if set(history[year])!=set(CONFIGS) or any(
            not math.isfinite(v) or v<0 for v in history[year].values()
        ):
            raise ValueError("V919_SELECTION_SCORE_CONTRACT")
    scores=[mean([history[y][c] for y in years]) for c in CONFIGS]
    return CONFIGS[min(range(len(CONFIGS)),key=lambda i:(scores[i],i))]


def raw_archive(groups):
    if sorted(groups)!=list(YEARS) or any(len(groups[y])!=12 for y in YEARS):
        raise ValueError("V919_ARCHIVE_PANEL_CONTRACT")
    result={model:{} for model in MODELS}
    for model in MODELS:
        for year in YEARS:
            rows=[]
            for month,case in enumerate(groups[year],1):
                if case["target_index"]!=(year-START_YEAR)*12+month-1:
                    raise ValueError("V919_ARCHIVE_MONTH_ALIGNMENT")
                rows.append(RawCase(year,month,case["observed"],
                                    raw_bounds(case["ensembles"][model])))
            result[model][year]=rows
    return result


def annual_calibration(archive):
    """Freeze calibrators and selected configuration at the start of each year.

    Each month's original hindcast is itself based on its preceding prefix.
    Only aggregate case metrics are retained in the public report.
    """
    results={}
    selections={}
    scored_years={}
    for year in YEARS[CAL_YEARS:]:
        if year>=YEARS[0]+CAL_YEARS+SELECT_YEARS:
            past={y:scored_years[y] for y in range(year-SELECT_YEARS,year)}
            selections[year]=choose_config(past,year)
        per_config={}
        for model in MODELS:
            history={y:archive[model][y] for y in range(year-CAL_YEARS,year)}
            for method in METHODS:
                corrections=fit_calibrator(history,year,method)
                scored=[]
                for c in archive[model][year]:
                    if c.year!=year:
                        raise ValueError("V919_TARGET_CASE_YEAR_MISMATCH")
                    k=quarter(c.month) if method=="seasonal_log_expansion" else 0
                    bounds,repaired=expand(c.bounds,corrections[k])
                    scored.append(score_case(bounds,c.observed,repaired))
                per_config[f"{model}:{method}"]=scored
        results[year]=per_config
        scored_years[year]={config:summarize(rows)["wis"] for config,rows in per_config.items()}
    return results,selections


def audit():
    groups=complete_year_cases(series_from_archive())
    archive=raw_archive(groups)
    results,selections=annual_calibration(archive)
    calibrated_years=sorted(results)
    outer=sorted(selections)
    if len(calibrated_years)!=17 or len(outer)!=12:
        raise ValueError("V919_COMPARISON_PANEL_CONTRACT")
    def collect(years,config):
        return [r for y in years for r in results[y][config]]
    comparison={config:summarize(collect(outer,config)) for config in CONFIGS}
    adaptive=summarize([r for y in outer for r in results[y][selections[y]]])
    columns={}
    for key,config in BOOTSTRAP_CONTRASTS.items():
        columns[key]=[summarize(results[y][config])["wis"]-
                      summarize(results[y][BASELINE])["wis"] for y in outer]
    columns["selected"]=[summarize(results[y][selections[y]])["wis"]-
                         summarize(results[y][BASELINE])["wis"] for y in outer]
    boot={}
    for block in BLOCK_LENGTHS:
        draws=bootstrap_columns(columns,block)
        boot[str(block)]={key:{"mean_wis_difference":mean(columns[key]),
                              "percentile_95":interval(draws[key])} for key in columns}
    seasons={}
    for config in (BASELINE,*BOOTSTRAP_CONTRASTS.values()):
        seasons[config]={str(k+1):summarize([
            r for y in outer for r in results[y][config][k*3:k*3+3]
        ]) for k in range(4)}
    targets=[case["target_index"] for y in outer for case in groups[y]]
    return _rounded({
        "schema":"MAGADAN-V919-SCIENTIFIC-CALIBRATION-1",
        "source_file":SINGLE,"source_sha256":PINNED[SINGLE],
        "upstream_v918_sha":"3251f7dab3e187ed5924510d2036714ac5417638",
        "calibration_case_years":CAL_YEARS,"selection_case_years":SELECT_YEARS,
        "calibration_sample_counts":{"pooled":120,"per_calendar_quarter":30},
        "finite_sample_ranks":{"pooled":{"80":97,"95":115},"per_calendar_quarter":{"80":25,"95":30}},
        "models":list(MODELS),"methods":list(METHODS),"config_count":len(CONFIGS),
        "calibrated_period":[calibrated_years[0],calibrated_years[-1]],
        "calibrated_common_cases":len(calibrated_years)*12,
        "calibrated_period_scores":{c:summarize(collect(calibrated_years,c)) for c in CONFIGS},
        "outer_period":[outer[0],outer[-1]],"outer_common_cases":len(targets),
        "outer_target_indices_sha256":hashlib.sha256(json.dumps(targets,separators=(",",":")).encode()).hexdigest(),
        "score_units":"m3/s",
        "wis_definition":"median AE and two interval scores, alpha 0.20 and 0.05; lower is better; not full-distribution CRPS",
        "outer_scores":comparison,
        "adaptive_selection":{"scores":adaptive,
                              "selections_by_year":{str(y):c for y,c in selections.items()},
                              "selection_counts":dict(Counter(selections.values())),
                              "criterion":"mean WIS of previous five already-scored complete years",
                              "tie_break":"fixed config order",
                              "relative_wis_change_vs_raw_climatology":adaptive["wis"]/comparison[BASELINE]["wis"]-1},
        "quarter_diagnostics":{"groups":"calendar quarters, not physical hydrological seasons",
                               "scores":seasons},
        "paired_bootstrap":{"results":boot,"primary_block_years":3,
                            "replicates_per_length":4000,"exploratory_only":True,
                            "resamples_model_fits":False},
        "calibration_method":"nonnegative log1p interval expansion with finite rank; widening only; 95% hull contains 80%",
        "full_distribution_recalibrated":False,"exchangeability_verified":False,
        "conformal_coverage_guaranteed":False,"station_homogeneity_verified":False,
        "historical_availability_vintages_verified":False,"independent_external_holdout":False,
        "primary_measurements_recovered":False,"source_rights_review_completed":False,
        "arima_sarima_order_optimization_status":"NOT_RUN_FIXED_V917_ORDERS",
        "emos_head_to_head_status":"NOT_RUN_SEPARATE_PRIOR_RESEARCH",
        "exogenous_regression_status":"NOT_RUN_NO_VERIFIED_TIME_ALIGNED_COVARIATES",
        "spatial_validation_status":"NOT_RUN_NO_INDEPENDENT_HOLDOUT",
        "confirmatory_superiority_established":False,"operational_forecast_admitted":False,
        "model_selected_for_operation":False,"production_ready":False,"investment_decision":"HOLD",
    })


if __name__=="__main__":
    print(json.dumps(audit(),ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False))
