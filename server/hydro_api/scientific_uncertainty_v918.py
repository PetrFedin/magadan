"""V9.18: exploratory paired block-bootstrap and prequential mixture research.

Frozen archive only; fixed V9.17 forecasts, no real-time validation.
Resampling scores does not refit models or establish source homogeneity.
No operational forecasts, dispatch guidance or model admission.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math

from .scientific_backtest_v917 import (
    FIRST_TEST, START_YEAR, MODELS, PROBABILISTIC, series_from_archive,
    forecast_at, score, crps, quantile, mean, _rounded,
)
from .historical_dataset_v916 import SINGLE, PINNED

FIRST_YEAR = 1973
LAST_COMPLETE_YEAR = 1999
YEARS = tuple(range(FIRST_YEAR, LAST_COMPLETE_YEAR+1))
BLOCK_LENGTHS = (1, 3, 5)
PRIMARY_BLOCK = 3
REPLICATES = 4000
SEED = 91718
MODULUS = 2147483647
MULTIPLIER = 48271
BASELINE = "climatology"
COMPONENTS = ("climatology", "arima_110", "sarima_100_010_12")
OTHERS = tuple(m for m in MODELS if m != BASELINE)
TUNING_YEARS = 10
WEIGHT_UNITS = 4
OUTER_MODELS = (BASELINE, "equal_weight_mixture", "adaptive_grid_mixture")


def complete_year_cases(series):
    """Fixed 27-year complete-calendar panel, no gap filling or partial years."""
    if len(series) != 816 or FIRST_TEST != (FIRST_YEAR-START_YEAR)*12:
        raise ValueError("V918_ARCHIVE_CALENDAR_CONTRACT")
    groups = {}
    for year in YEARS:
        start = (year-START_YEAR)*12
        if any(v is None or not math.isfinite(v) or v < 0 for v in series[start:start+12]):
            raise ValueError("V918_INCOMPLETE_EVALUATION_YEAR")
        cases = []
        for t in range(start,start+12):
            ensembles, _ = forecast_at(series[:t])
            cases.append({"target_index":t,"observed":series[t],"ensembles":ensembles})
        groups[year] = cases
    return groups


def draw_indices(n, block, replicates=REPLICATES, seed=SEED):
    """Non-circular moving blocks of whole years, truncated to original n.

    Explicit minimal-standard LCG for exact cross-language replay.
    One index sequence is shared by every model and metric.
    """
    if any(type(x) is not int for x in (n,block,replicates,seed)):
        raise ValueError("V918_BAD_BOOTSTRAP_CONFIGURATION")
    if n < 2 or not 1 <= block <= n or replicates < 1 or not 0 < seed+block < MODULUS:
        raise ValueError("V918_BAD_BOOTSTRAP_CONFIGURATION")
    state = seed + block
    for _ in range(replicates):
        indices = []
        while len(indices) < n:
            state = (state*MULTIPLIER) % MODULUS
            start = state*(n-block+1)//MODULUS
            count = min(block,n-len(indices))
            indices.extend(range(start,start+count))
        yield indices


def bootstrap_columns(columns, block, replicates=REPLICATES, seed=SEED):
    """Resample aligned annual means of scores/differences; all years have 12 cases."""
    if not columns:
        raise ValueError("V918_EMPTY_BOOTSTRAP_COLUMNS")
    lengths = {len(x) for x in columns.values()}
    if len(lengths) != 1 or any(not math.isfinite(v) for x in columns.values() for v in x):
        raise ValueError("V918_UNALIGNED_OR_NONFINITE_COLUMNS")
    n = next(iter(lengths))
    out = {key:[] for key in columns}
    for indices in draw_indices(n,block,replicates,seed):
        for key, values in columns.items():
            out[key].append(sum(values[i] for i in indices)/n)
    return out


def interval(samples, level=95):
    if level not in (95,99):
        raise ValueError("V918_UNSUPPORTED_INTERVAL")
    lo, hi = (.025,.975) if level == 95 else (.005,.995)
    return [quantile(samples,lo),quantile(samples,hi)]


def annual_profiles(groups):
    return {year:{model:score(cases,model) for model in MODELS}
            for year,cases in groups.items()}


def full_scores(profiles):
    result = {}
    for model in MODELS:
        by_year = [profiles[y][model] for y in sorted(profiles)]
        row = {
            "n":sum(p["n"] for p in by_year),
            "crps":mean([p["crps"] for p in by_year]),
            "mae":mean([p["mae"] for p in by_year]),
            "rmse":math.sqrt(mean([p["rmse"]**2 for p in by_year])),
        }
        for field in ("coverage80","coverage95","width80","width95"):
            row[field] = mean([p[field] for p in by_year]) if model in PROBABILISTIC else None
        result[model] = row
    return result


def compare_fixed(profiles):
    years = sorted(profiles)
    if years != list(range(years[0],years[-1]+1)) or any(
        p["n"] != 12 for per_year in profiles.values() for p in per_year.values()
    ):
        raise ValueError("V918_NONCONTIGUOUS_OR_UNBALANCED_YEARS")
    columns = {}
    for model in OTHERS:
        columns["delta:"+model] = [
            profiles[y][model]["crps"]-profiles[y][BASELINE]["crps"] for y in years]
    for model in PROBABILISTIC:
        for metric in ("coverage80","coverage95"):
            columns[metric+":"+model] = [profiles[y][model][metric] for y in years]
    result = {}
    for block in BLOCK_LENGTHS:
        draws = bootstrap_columns(columns,block)
        contrasts = {}
        for model in OTHERS:
            key = "delta:"+model
            ci95, ci99 = interval(draws[key]), interval(draws[key],99)
            contrasts[model] = {
                "mean_crps_difference":mean(columns[key]),
                "percentile_95":ci95,
                "percentile_99_bonferroni_nominal_five_comparisons":ci99,
                "interval_95_excludes_zero":ci95[0]>0 or ci95[1]<0,
                "interval_99_excludes_zero":ci99[0]>0 or ci99[1]<0,
            }
        result[str(block)] = {
            "paired_crps_contrasts":contrasts,
            "coverage_uncertainty":{
                model:{metric:{"observed":mean(columns[metric+":"+model]),
                               "percentile_95":interval(draws[metric+":"+model])}
                       for metric in ("coverage80","coverage95")} for model in PROBABILISTIC},
        }
    return result


def weight_grid():
    """Quarter-step simplex; stable tie order prefers climatology, then ARIMA."""
    return tuple((c,a,WEIGHT_UNITS-c-a)
                 for c in range(WEIGHT_UNITS,-1,-1)
                 for a in range(WEIGHT_UNITS-c,-1,-1))


def mixture(ensembles, weights):
    if (len(weights)!=3 or any(type(w) is not int or w<0 for w in weights)
            or sum(weights)!=WEIGHT_UNITS):
        raise ValueError("V918_BAD_WEIGHT_VECTOR")
    members = []
    for model, w in zip(COMPONENTS,weights):
        e = ensembles[model]
        if len(e)!=20 or any(not math.isfinite(v) or v<0 for v in e):
            raise ValueError("V918_COMPONENT_ENSEMBLE_CONTRACT")
        members.extend(list(e)*w)
    return members


def choose_weights(past_losses, target_year):
    """Require exactly 10 prior full years; refuse current/future score rows."""
    years = list(range(target_year-TUNING_YEARS,target_year))
    if sorted(past_losses) != years:
        raise ValueError("V918_TUNING_YEAR_BOUNDARY")
    grid = weight_grid()
    if any(len(past_losses[y])!=len(grid) or
           any(not math.isfinite(v) or v<0 for v in past_losses[y]) for y in years):
        raise ValueError("V918_BAD_TUNING_LOSSES")
    scores = [mean([past_losses[y][j] for y in years]) for j in range(len(grid))]
    best = min(range(len(grid)),key=lambda j:(scores[j],j))
    return grid[best]


def ensemble_stats(pairs):
    return {
        "n":len(pairs),
        "crps":mean([crps(e,y) for e,y in pairs]),
        "mae":mean([abs(quantile(e,.5)-y) for e,y in pairs]),
        "coverage80":mean([int(quantile(e,.1)<=y<=quantile(e,.9)) for e,y in pairs]),
        "coverage95":mean([int(quantile(e,.025)<=y<=quantile(e,.975)) for e,y in pairs]),
        "width80":mean([quantile(e,.9)-quantile(e,.1) for e,y in pairs]),
    }


def adaptive_experiment(groups):
    """Outer annual rolling-origin weights with strictly prior inner scored folds.

    No optimization of the component AR orders. Weights frozen within year.
    The same archived cases are used by all three outer competitors.
    """
    years = sorted(groups)
    if years != list(YEARS) or any(len(groups[y])!=12 for y in years):
        raise ValueError("V918_OUTER_PANEL_CONTRACT")
    losses = {}
    selections = {}
    outer = {}
    grid = weight_grid()
    for year in years:
        cases = groups[year]
        if year >= years[0]+TUNING_YEARS:
            past = {y:losses[y] for y in range(year-TUNING_YEARS,year)}
            weights = choose_weights(past,year)
            selections[year] = list(weights)
            profiles = {}
            for model in OUTER_MODELS:
                pairs = [(mixture(c["ensembles"],weights) if model=="adaptive_grid_mixture"
                          else c["ensembles"][model],c["observed"]) for c in cases]
                profiles[model] = ensemble_stats(pairs)
            outer[year] = profiles
        # Only after the target year's forecasts have been scored do its
        # candidate losses become available for a subsequent annual choice.
        losses[year] = [
            mean([crps(mixture(c["ensembles"],w),c["observed"]) for c in cases]) for w in grid]
    outer_years = sorted(outer)
    scores = {
        m:{"n":sum(outer[y][m]["n"] for y in outer_years),
           **{metric:mean([outer[y][m][metric] for y in outer_years])
              for metric in ("crps","mae","coverage80","coverage95","width80")}}
        for m in OUTER_MODELS}
    contrasts = {
        m:[outer[y][m]["crps"]-outer[y][BASELINE]["crps"] for y in outer_years]
        for m in OUTER_MODELS if m!=BASELINE}
    block_results = {}
    for block in BLOCK_LENGTHS:
        draws = bootstrap_columns(contrasts,block)
        block_results[str(block)] = {
            m:{"mean_crps_difference":mean(contrasts[m]),"percentile_95":interval(draws[m])}
            for m in contrasts}
    return {
        "candidate_weight_vectors":len(grid),
        "weight_components":list(COMPONENTS),
        "integer_weight_denominator":WEIGHT_UNITS,
        "tuning_window_complete_years":TUNING_YEARS,
        "outer_years":[outer_years[0],outer_years[-1]],
        "common_scored_cases":len(outer_years)*12,
        "selections_by_year":{str(y):w for y,w in selections.items()},
        "selection_counts":dict(Counter(",".join(str(x) for x in w) for w in selections.values())),
        "scores":scores,
        "paired_bootstrap_exploratory":block_results,
        "relative_crps_change_vs_climatology":scores["adaptive_grid_mixture"]["crps"]/scores[BASELINE]["crps"]-1,
        "external_holdout":False,
        "interval_calibration_guaranteed":False,
    }


def audit():
    series = series_from_archive()
    groups = complete_year_cases(series)
    profiles = annual_profiles(groups)
    complete_targets = [c["target_index"] for year in YEARS for c in groups[year]]
    partial = series[(LAST_COMPLETE_YEAR+1-START_YEAR)*12:]
    fixed = compare_fixed(profiles)
    periods = []
    for start,end in ((1973,1985),(1986,1999)):
        subset={y:profiles[y] for y in range(start,end+1)}
        metrics=full_scores(subset)
        periods.append({"period":[start,end],"n":metrics[BASELINE]["n"],
                        "crps_climatology":metrics[BASELINE]["crps"],
                        "crps_equal_weight_mixture":metrics["equal_weight_mixture"]["crps"]})
    return _rounded({
        "schema":"MAGADAN-V918-SCIENTIFIC-UNCERTAINTY-1",
        "source_file":SINGLE,"source_sha256":PINNED[SINGLE],
        "upstream_v917_sha":"86f9ded0eb21d4fc1910eb4cb20303fd92d53ca0",
        "complete_year_period":[FIRST_YEAR,LAST_COMPLETE_YEAR],
        "complete_year_count":len(YEARS),
        "common_scored_cases":len(complete_targets),
        "excluded_partial_year_observed_cases":sum(x is not None for x in partial),
        "excluded_partial_year_missing_slots":sum(x is None for x in partial),
        "target_indices_sha256":hashlib.sha256(json.dumps(complete_targets,separators=(",",":")).encode()).hexdigest(),
        "score_units":"m3/s",
        "bootstrap":{
            "method":"paired non-circular moving blocks of aligned annual mean scores",
            "primary_block_years":PRIMARY_BLOCK,"sensitivity_block_years":list(BLOCK_LENGTHS),
            "replicates_per_block_length_per_experiment":REPLICATES,"seed":SEED,
            "rng":"LCG 48271 mod 2147483647; initial seed+block; integer floor",
            "intervals":"percentile type-7; exploratory only",
            "family_adjustment":"five fixed contrasts vs climatology; 99% marginal intervals, nominal Bonferroni 95% family coverage if valid",
            "resamples_model_fits":False,
            "stationarity_or_weak_dependence_verified":False,
            "block_length_optimized":False,
            "results":fixed,
        },
        "fixed_model_scores":full_scores(profiles),
        "descriptive_period_sensitivity":periods,
        "adaptive_mixture":adaptive_experiment(groups),
        "source_homogeneity_verified":False,"historical_availability_vintages_verified":False,
        "independent_external_holdout":False,"original_primary_measurements_recovered":False,
        "exogenous_regression_status":"NOT_RUN_NO_VERIFIED_TIME_ALIGNED_COVARIATES",
        "arima_sarima_order_optimization_status":"NOT_RUN_FIXED_V917_ORDERS",
        "formal_predictive_interval_recalibration_status":"NOT_RUN_COVERAGE_DIAGNOSTICS_ONLY",
        "confirmatory_statistical_superiority_established":False,
        "operational_forecast_admitted":False,"model_selected_for_operation":False,
        "production_ready":False,"investment_decision":"HOLD",
    })


if __name__=="__main__":
    print(json.dumps(audit(),ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False))
