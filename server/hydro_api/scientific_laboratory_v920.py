"""V9.20: read-only catalogue of verified historical research receipts.

No new forecasts, infrastructure parameters, live observations or operating advice.
Every aggregate is bound to an immutable upstream receipt and comparison cohort.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
from pathlib import Path

from . import historical_dataset_v916 as v916
from . import scientific_backtest_v917 as v917
from . import scientific_uncertainty_v918 as v918
from . import scientific_calibration_v919 as v919

RECEIPTS = {
    "V9.16": ("6c647722c1a203407692dd1847a7d2b5ad284142",
              "d46181b3de8f5c48a0ab6575752a2055aac65f905d2c10e72a7a4879ee4d5e41",
              46209659395, 470, v916.audit),
    "V9.17": ("86f9ded0eb21d4fc1910eb4cb20303fd92d53ca0",
              "56bc3e216361687be406fb6656beec478ca51bfdedb32d5aee09207c4aa988c1",
              46265483774, 484, v917.audit),
    "V9.18": ("3251f7dab3e187ed5924510d2036714ac5417638",
              "8f65ee91b39c42318c89053ec762c824c45c69f1232d7c4a13aada0f4efcd6aa",
              46266170233, 501, v918.audit),
    "V9.19": ("d2bf8a8d168e0c4662b48236aa09871c561b7a21",
              "011770e6b76b8e561537fd0b150e7333440b067986196ab9632a64d88c5454c5",
              46270320122, 518, v919.audit),
}
METRICS = {
    "mae": ("MAE", "m3/s", "lower"),
    "rmse": ("RMSE", "m3/s", "lower"),
    "crps": ("CRPS", "m3/s", "lower"),
    "wis": ("WIS", "m3/s", "lower"),
    "coverage80": ("Coverage 80%", "fraction", "near_nominal"),
    "coverage95": ("Coverage 95%", "fraction", "near_nominal"),
    "width80": ("Width 80%", "m3/s", "descriptive"),
    "width95": ("Width 95%", "m3/s", "descriptive"),
}
MODELS = {
    "seasonal_naive": "Seasonal naive",
    "monthly_naive": "Monthly naive",
    "climatology": "Climatology",
    "arima_110": "ARIMA (fixed specification)",
    "sarima_100_010_12": "SARIMA (fixed specification)",
    "equal_weight_mixture": "Equal-weight mixture",
    "adaptive_grid_mixture": "Adaptive weight mixture",
    "annual_selection": "Annual configuration selection",
}
METHODS = {"raw":"Raw", "pooled_log_expansion":"Pooled expansion",
           "seasonal_log_expansion":"Quarter expansion"}
COHORT_IDS = ("v917_common","v918_complete","v918_outer",
              "v919_calibration","v919_outer")


def canonical_bytes(report):
    return (json.dumps(report,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n").encode()


def verify_receipt(version, report):
    if version not in RECEIPTS:
        raise ValueError("V920_UNKNOWN_RECEIPT")
    sha,expected,run,tests,_=RECEIPTS[version]
    if hashlib.sha256(canonical_bytes(report)).hexdigest()!=expected:
        raise ValueError("V920_UPSTREAM_RECEIPT_CHANGED:"+version)
    if report.get("production_ready") is not False or report.get("investment_decision")!="HOLD":
        raise ValueError("V920_SCOPE_ESCALATION")
    return {"version":version,"source_sha":sha,"report_sha256":expected,
            "ci_run_id":run,"ci_passed_tests_at_recorded_run":tests,
            "scope":"historical_research_only"}


def rows_from(scores, n):
    if not scores:
        raise ValueError("V920_EMPTY_SCORES")
    rows=[]
    for config,values in scores.items():
        parts=config.split(":")
        if len(parts)>2 or parts[0] not in MODELS or (len(parts)==2 and parts[1] not in METHODS):
            raise ValueError("V920_UNKNOWN_MODEL_OR_METHOD")
        if values["n"]!=n:
            raise ValueError("V920_COHORT_COUNT_MISMATCH")
        m={}
        for key in METRICS:
            v=values.get(key)
            if v is not None:
                if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0:
                    raise ValueError("V920_INVALID_METRIC")
                if key.startswith("coverage") and v>1:
                    raise ValueError("V920_INVALID_COVERAGE")
            m[key]=v
        rows.append({"config":config,"model":parts[0],
                     "method":parts[1] if len(parts)==2 else None,
                     "n":n,"metrics":m})
    return rows


def cohort(id, version, period, n, scores, target_hash=None):
    if id not in COHORT_IDS or version not in RECEIPTS or n<=0:
        raise ValueError("V920_COHORT_CONTRACT")
    return {"id":id,"version":version,"period":period,"n":n,
            "grain":"monthly_historical_case","target_indices_sha256":target_hash,
            "rows":rows_from(scores,n),"comparison_scope":"within_this_cohort_only"}


def select_cohort(registry, cohort_id, metric):
    """No cross-cohort ranking, no conversion of missing to zero."""
    if metric not in METRICS:
        raise ValueError("V920_UNKNOWN_METRIC")
    found=[c for c in registry["cohorts"] if c["id"]==cohort_id]
    if len(found)!=1:
        raise ValueError("V920_UNKNOWN_OR_AMBIGUOUS_COHORT")
    c=found[0]
    return {"cohort_id":c["id"],"metric":metric,"unit":METRICS[metric][1],
            "direction":METRICS[metric][2],"n":c["n"],
            "rows":[{"config":r["config"],"value":r["metrics"][metric]}
                    for r in c["rows"] if r["metrics"][metric] is not None]}


def aggregate_projection(registry):
    """Minimal editorial candidate: normalized scores, no raw rows or site details."""
    c=next(x for x in registry["cohorts"] if x["id"]=="v919_outer")
    configs=("climatology:raw","climatology:pooled_log_expansion",
             "climatology:seasonal_log_expansion","sarima_100_010_12:raw",
             "equal_weight_mixture:raw","annual_selection")
    by={r["config"]:r["metrics"] for r in c["rows"]}
    baseline=by[configs[0]]["wis"]
    if not baseline:
        raise ValueError("V920_ZERO_WIS_BASELINE")
    return {
        "schema":"LAB-ECONOMY-FORECAST-RISK-EDITORIAL-CANDIDATE-1",
        "status":"editorial_candidate_not_published",
        "evidence_version":"V9.19","period":c["period"],"n":c["n"],
        "wis_index_definition":"100 * WIS / raw climatology WIS; lower is better",
        "rows":[{"config":x,"coverage80_pct":round(100*by[x]["coverage80"],1),
                 "coverage95_pct":round(100*by[x]["coverage95"],1),
                 "wis_index":round(100*by[x]["wis"]/baseline,1)} for x in configs],
        "economic_effect_measured":False,"peer_reviewed":False,
        "public_release_approved":False,"raw_observations_included":False,
        "independent_external_holdout":False,
        "note":"Archived methodological experiment only; not an economic return estimate or guarantee.",
    }


def audit():
    reports={version:row[4]() for version,row in RECEIPTS.items()}
    lineage=[verify_receipt(v,reports[v]) for v in RECEIPTS]
    a,b,c,d=(reports[v] for v in RECEIPTS)
    aq=a["multistation"]["totals"]
    adaptive=c["adaptive_mixture"]
    outer={**d["outer_scores"],"annual_selection":d["adaptive_selection"]["scores"]}
    cohorts=[
        cohort("v917_common","V9.17",b["target_period"],b["common_scored_cases"],
               b["scores"],b["common_target_indices_sha256"]),
        cohort("v918_complete","V9.18",c["complete_year_period"],c["common_scored_cases"],
               c["fixed_model_scores"],c["target_indices_sha256"]),
        cohort("v918_outer","V9.18",adaptive["outer_years"],adaptive["common_scored_cases"],
               adaptive["scores"]),
        cohort("v919_calibration","V9.19",d["calibrated_period"],d["calibrated_common_cases"],
               d["calibrated_period_scores"]),
        cohort("v919_outer","V9.19",d["outer_period"],d["outer_common_cases"],
               outer,d["outer_target_indices_sha256"]),
    ]
    if [x["n"] for x in cohorts] != [333,324,204,204,144]:
        raise ValueError("V920_SAMPLE_ACCOUNTING")
    evidence=[
        {"id":"E1","source_version":"V9.16","cohort":None,"status":"archive_quality_checked",
         "claim":"Calendar completeness differs from populated-row completeness.",
         "numeric":{"numeric_months":aq["reported_numeric_months"],
                    "represented_slots":aq["represented_month_slots"],
                    "calendar_slots":aq["calendar_month_slots_within_station_span"]}},
        {"id":"E2","source_version":"V9.17","cohort":"v917_common","status":"descriptive",
         "claim":"Fixed climatology has lower CRPS than the tested fixed alternatives.",
         "metric":"crps"},
        {"id":"E3","source_version":"V9.18","cohort":"v918_outer","status":"exploratory_not_confirmed",
         "claim":"Adaptive mixture improvement is not established by the exploratory interval.",
         "metric":"crps_difference","interval":adaptive["paired_bootstrap_exploratory"]["3"]["adaptive_grid_mixture"]["percentile_95"]},
        {"id":"E4","source_version":"V9.19","cohort":"v919_outer","status":"descriptive",
         "claim":"Interval expansion raises coverage but also WIS in this archive.",
         "metric":"wis"},
        {"id":"E5","source_version":"V9.19","cohort":"v919_outer","status":"exploratory_not_confirmed",
         "claim":"Adaptive selection superiority is not established.",
         "metric":"wis_difference","interval":d["paired_bootstrap"]["results"]["3"]["selected"]["percentile_95"]},
    ]
    hypotheses=[
        {"id":"H1","question":"Do calibration benefits transfer to independent historical samples?",
         "status":"open","evidence_ids":["E4"],"required":"Independent holdout, homogeneous series and time-availability evidence."},
        {"id":"H2","question":"Does better interval calibration improve economic decisions under a defined loss?",
         "status":"not_tested","evidence_ids":["E4","E5"],"required":"Authorized economic data, an explicit economic loss function, decision costs and external evaluation."},
        {"id":"H3","question":"Can alternative calibration improve coverage without losing interval sharpness?",
         "status":"open","evidence_ids":["E3","E4"],"required":"Pre-specified alternative methods and an independent comparison sample."},
    ]
    result={"schema":"MAGADAN-V920-SCIENTIFIC-LAB-1","receipts":lineage,
            "models":MODELS,"metric_definitions":{k:{"label":v[0],"unit":v[1],"direction":v[2]} for k,v in METRICS.items()},
            "cohorts":cohorts,"evidence":evidence,"hypotheses":hypotheses,
            "source_homogeneity_verified":False,"primary_source_authenticated":False,
            "historical_availability_vintages_verified":False,"source_rights_review_completed":False,
            "independent_external_holdout":False,"peer_reviewed":False,
            "economic_effect_measured":False,"new_model_fit_executed":False,
            "new_measurements_acquired":False,"operational_forecast_admitted":False,
            "production_ready":False,"investment_decision":"HOLD"}
    result["editorial_candidate"]=aggregate_projection(result)
    return result


def render_html(registry):
    """Self-contained, read-only research report. No API, file access or live inputs."""
    e=lambda x:html.escape(str(x),quote=True)
    titles={"v917_common":"V9.17 · common archive cases",
            "v918_complete":"V9.18 · complete years",
            "v918_outer":"V9.18 · adaptive-weight outer sample",
            "v919_calibration":"V9.19 · calibration evaluation",
            "v919_outer":"V9.19 · outer selection sample"}
    sections=[]
    for c in registry["cohorts"]:
        keys=[key for key in METRICS if any(r["metrics"][key] is not None for r in c["rows"])]
        headers="".join("<th scope='col'>"+e(METRICS[k][0])+"</th>" for k in keys)
        body=[]
        for r in c["rows"]:
            values=[]
            for key in keys:
                v=r["metrics"][key]
                s="—" if v is None else (f"{100*v:.1f}%" if key.startswith("coverage") else f"{v:,.2f}")
                values.append("<td>"+e(s)+"</td>")
            label=MODELS[r["model"]]+(" / "+METHODS[r["method"]] if r["method"] else "")
            body.append("<tr><th scope='row'>"+e(label)+"</th><td>"+str(r["n"])+"</td>"+"".join(values)+"</tr>")
        period=f"{c['period'][0]}–{c['period'][1]}"
        sections.append(f"<section class='cohort' data-cohort='{e(c['id'])}'><h2>{e(titles[c['id']])}</h2><p>{e(period)} · {c['n']} common cases. Compare within this cohort only. Scores and widths: m³/s; coverage: percent. Missing is not zero.</p><div class='table-scroll' tabindex='0' role='region' aria-label='Scrollable model comparison'><table><thead><tr><th scope='col'>Configuration</th><th scope='col'>N</th>{headers}</tr></thead><tbody>{''.join(body)}</tbody></table></div></section>")
    options="".join(f"<option value='{e(c['id'])}'>{e(titles[c['id']])}</option>" for c in registry["cohorts"])
    evidence="".join(f"<li><strong>{e(r['id'])} · {e(r['source_version'])}</strong>: {e(r['claim'])} <em>({e(r['status'])})</em></li>" for r in registry["evidence"])
    hypotheses="".join(f"<li><strong>{e(r['id'])}</strong>: {e(r['question'])}<br>{e(r['status'])} — {e(r['required'])}</li>" for r in registry["hypotheses"])
    lineage="".join(f"<li>{e(r['version'])} · {r['ci_passed_tests_at_recorded_run']} recorded passing tests · report SHA-256 <code>{e(r['report_sha256'])}</code></li>" for r in registry["receipts"])
    return """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Scientific Research Laboratory — V9.20</title><style>
:root{color-scheme:light;--bg:#f4f2ee;--ink:#202326;--sub:#515d65;--line:#d6dbe0;--accent:#245d77}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 system-ui,sans-serif}main{max-width:1180px;margin:auto;padding:28px 20px}h1{font-size:clamp(28px,5vw,44px);line-height:1.15}h2{font-size:21px}p,li{overflow-wrap:anywhere}select{font:inherit;max-width:100%;min-height:44px;padding:8px}section,details{margin:20px 0;padding:16px;background:white;border:1px solid var(--line);border-radius:8px}summary{cursor:pointer;font-weight:600;min-height:44px;display:list-item;padding:8px 0}.table-scroll{overflow:auto;max-width:100%}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{padding:10px 12px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}th:first-child{text-align:left;white-space:normal;min-width:170px}code{overflow-wrap:anywhere}label{display:block;font-weight:600}:focus-visible{outline:2px solid var(--accent);outline-offset:3px}[hidden]{display:none!important}.notice{border-left:3px solid var(--accent);padding-left:12px;color:var(--sub)}
</style></head><body><main><p>RESEARCH / V9.20</p><h1>Scientific Research Laboratory</h1><p class="notice">Historical archive only. Not peer-reviewed. No real-time forecast, operational admission or investment conclusion. Production HOLD.</p><label for="cohort-filter">Comparison cohort</label><select id="cohort-filter"><option value="all">All cohorts (separate tables)</option>"""+options+"""</select><p id="filter-status" role="status" aria-live="polite">Five separate comparison cohorts.</p>"""+''.join(sections)+"""<details><summary>Evidence ledger</summary><ul>"""+evidence+"""</ul></details><details><summary>Open hypotheses and required evidence</summary><ul>"""+hypotheses+"""</ul></details><details><summary>Receipt provenance</summary><ul>"""+lineage+"""</ul></details><p>Editorial candidate only; the scientific publication gate is separate. No raw observations are exported.</p></main><script>
(function(){const s=document.getElementById('cohort-filter'),status=document.getElementById('filter-status'),panels=Array.from(document.querySelectorAll('[data-cohort]'));function update(){let n=0;for(const p of panels){p.hidden=s.value!=='all'&&p.dataset.cohort!==s.value;if(!p.hidden)n++;}status.textContent=n===1?'One comparison cohort.':'Five separate comparison cohorts.';}s.addEventListener('change',update);update();})();
</script></body></html>"""


def export_bundle(out):
    registry=audit()
    out=Path(out)
    out.mkdir(parents=True,exist_ok=True)
    (out/"registry.json").write_bytes(canonical_bytes(registry))
    (out/"editorial-candidate.json").write_bytes(canonical_bytes(registry["editorial_candidate"]))
    (out/"index.html").write_text(render_html(registry),encoding="utf-8")
    return registry


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out-dir",required=True)
    args=parser.parse_args()
    export_bundle(args.out_dir)
