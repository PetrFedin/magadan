"""V9.16: reproducible quality audit of frozen historical discharge tables.

No current-flow forecasts, inferred reservoir inflows, operational decisions,
or independent-source verification. Published numeric cells are not assumed
to be unprocessed station measurements or available at historical forecast time.
"""
from __future__ import annotations

import calendar
import csv
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data/r-arcticnet"
MULTI = "kolyma_basin_multistation_v4.tsv"
SINGLE = "kolyma_ust_srednekan_5858_monthly_m3s.tsv"
PINNED = {
    MULTI: "6df1416267dc17e67e9e2550738a21cafb2ddbf7ba81e7de11ca8547fff1c2b1",
    SINGLE: "d514cf2eec647db759fd55f256ce004ef5a965204f222272d2cacfaccd64194c",
}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
HEADER = ["PointID", "Code", "Year", *MONTHS, "Annual"]
TOLERANCE = Decimal("0.001")  # two rounded quantities, in m3/s
SOURCE_YEAR_LIMIT = 2000


@dataclass(frozen=True)
class StationYear:
    point_id: str
    code: str
    year: int
    months: tuple[Decimal | None, ...]
    annual: Decimal | None


def _value(text: str):
    if text.strip() == "":
        return None
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        raise ValueError("V916_INVALID_VALUE")
    value = Decimal(text)
    if not value.is_finite() or value < 0:
        raise ValueError("V916_INVALID_VALUE")
    return value


def parse_tsv(raw: bytes) -> list[StationYear]:
    table = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), delimiter="\t")
    if next(table, None) != HEADER:
        raise ValueError("V916_HEADER_CONTRACT")
    rows = []
    keys = set()
    codes = {}
    code_owners = {}
    for fields in table:
        if len(fields) != len(HEADER):
            raise ValueError("V916_ROW_WIDTH")
        point, code, year = fields[:3]
        if not (re.fullmatch(r"[0-9]+", point) and re.fullmatch(r"[0-9]+", code)
                and re.fullmatch(r"[0-9]{4}", year) and 1 <= int(year) <= SOURCE_YEAR_LIMIT):
            raise ValueError("V916_BAD_ID_OR_YEAR")
        y = int(year)
        if (point, y) in keys:
            raise ValueError("V916_DUPLICATE_STATION_YEAR")
        keys.add((point, y))
        if (codes.setdefault(point, code) != code
                or code_owners.setdefault(code, point) != point):
            raise ValueError("V916_STATION_CODE_CONFLICT")
        values = tuple(_value(v) for v in fields[3:])
        rows.append(StationYear(point, code, y, values[:12], values[12]))
    if not rows:
        raise ValueError("V916_EMPTY_DATASET")
    return rows


def pinned_bytes(filename: str, raw: bytes) -> bytes:
    if filename not in PINNED or hashlib.sha256(raw).hexdigest() != PINNED[filename]:
        raise ValueError("V916_SOURCE_HASH_MISMATCH")
    return raw


def _consecutive_runs(years):
    runs = []
    for year in sorted(set(years)):
        if runs and runs[-1][1] == year-1:
            runs[-1][1] = year
        else:
            runs.append([year, year])
    return runs


def profile(rows: list[StationYear]) -> dict:
    by_station = defaultdict(list)
    for row in rows:
        by_station[row.point_id].append(row)
    if not by_station:
        raise ValueError("V916_EMPTY_DATASET")
    sites = {}
    counts = (
        "rows", "represented_month_slots", "reported_numeric_months",
        "blank_month_cells", "zero_month_cells", "complete_year_rows",
        "incomplete_year_rows", "annual_fields_present",
        "annual_fields_with_incomplete_months",
        "annual_comparable_complete_rows",
        "annual_matches_equal_month_mean_within_0p001",
        "annual_matches_day_weighted_mean_within_0p001",
        "missing_year_rows_within_station_span",
        "missing_month_slots_from_absent_years",
        "calendar_month_slots_within_station_span",
    )
    for point, records in sorted(by_station.items()):
        years = {r.year for r in records}
        start, end = min(years), max(years)
        absent = sorted(set(range(start, end+1))-years)
        complete = set()
        blank = zero = annual_present = annual_partial = comparable = equal = weighted = 0
        blank_by_month = [0]*12
        for row in records:
            for i, value in enumerate(row.months):
                blank += int(value is None)
                blank_by_month[i] += int(value is None)
                zero += int(value == 0)
            full = all(v is not None for v in row.months)
            if full:
                complete.add(row.year)
            if row.annual is None:
                continue
            annual_present += 1
            if not full:
                annual_partial += 1
                continue
            comparable += 1
            # Multiply by denominator to avoid any division/rounding ambiguity.
            equal += int(abs(sum(row.months) - 12*row.annual) <= 12*TOLERANCE)
            days = [calendar.monthrange(row.year, i)[1] for i in range(1,13)]
            weighted_sum = sum(v*d for v,d in zip(row.months,days))
            weighted += int(abs(weighted_sum-row.annual*sum(days)) <= TOLERANCE*sum(days))
        span = 12*(end-start+1)
        sites[point] = {
            "code": records[0].code, "first_year":start,"last_year":end,
            "rows":len(records), "represented_month_slots":12*len(records),
            "reported_numeric_months":12*len(records)-blank,
            "blank_month_cells":blank,"zero_month_cells":zero,
            "blank_cells_by_calendar_month":blank_by_month,
            "complete_year_rows":len(complete),"incomplete_year_rows":len(records)-len(complete),
            "annual_fields_present":annual_present,
            "annual_fields_with_incomplete_months":annual_partial,
            "annual_comparable_complete_rows":comparable,
            "annual_matches_equal_month_mean_within_0p001":equal,
            "annual_matches_day_weighted_mean_within_0p001":weighted,
            "missing_year_rows_within_station_span":len(absent),
            "missing_years":absent,
            "missing_month_slots_from_absent_years":12*len(absent),
            "calendar_month_slots_within_station_span":span,
            "complete_years":sorted(complete),
            "complete_year_runs":_consecutive_runs(complete),
        }
    totals = {key:sum(s[key] for s in sites.values()) for key in counts}
    totals["stations"] = len(sites)
    totals["all_missing_month_slots_within_station_spans"] = (
        totals["blank_month_cells"]+totals["missing_month_slots_from_absent_years"])
    if totals["reported_numeric_months"]+totals["all_missing_month_slots_within_station_spans"] != totals["calendar_month_slots_within_station_span"]:
        raise ValueError("V916_CALENDAR_ACCOUNTING")
    common_start = max(x["first_year"] for x in sites.values())
    common_end = min(x["last_year"] for x in sites.values())
    common_years = set.intersection(*(set(x["complete_years"]) for x in sites.values()))
    return {
        "totals":totals, "stations":sites,
        "common_calendar_span": [common_start,common_end] if common_start <= common_end else None,
        "common_complete_years":sorted(common_years),
        "common_complete_year_runs":_consecutive_runs(common_years),
    }


def compare_same_source_subset(multi, single, point_id="5858"):
    a = {r.year:r for r in multi if r.point_id==point_id}
    b = {r.year:r for r in single if r.point_id==point_id}
    if not a or any(r.point_id!=point_id for r in single) or a.keys()!=b.keys():
        raise ValueError("V916_SUBSET_COVERAGE_CONFLICT")
    checked = differences = annual_differences = 0
    for y in sorted(a):
        if a[y].code!=b[y].code:
            raise ValueError("V916_SUBSET_CODE_CONFLICT")
        for x,z in zip(a[y].months,b[y].months):
            checked += 1
            differences += int(x!=z)
        annual_differences += int(a[y].annual!=b[y].annual)
    if differences or annual_differences:
        raise ValueError("V916_SUBSET_VALUE_CONFLICT")
    return {"station_year_rows_compared":len(a),"monthly_slots_compared":checked,
            "monthly_slot_disagreements":differences,"annual_field_disagreements":annual_differences,
            "independent_observation_source":False,"additive_to_multistation_sample":False}


def audit():
    multi_raw = pinned_bytes(MULTI,(DATA/MULTI).read_bytes())
    single_raw = pinned_bytes(SINGLE,(DATA/SINGLE).read_bytes())
    multi,single = parse_tsv(multi_raw),parse_tsv(single_raw)
    return {
        "schema":"MAGADAN-V916-HISTORICAL-DATASET-QA-1",
        "input_sha256":{MULTI:hashlib.sha256(multi_raw).hexdigest(),
                        SINGLE:hashlib.sha256(single_raw).hexdigest()},
        "source_dataset":"R-ArcticNET v4.0, frozen repository subsets",
        "publisher_catalog":"https://www.r-arcticnet.sr.unh.edu/v4.0/AllData/index.html",
        "source_field_definitions":"https://www.r-arcticnet.sr.unh.edu/v4.0/AllData/FieldDefinitions.html",
        "source_background":"https://www.r-arcticnet.sr.unh.edu/v4.0/AllData/Background.html",
        "methodology_doi":"10.1029/2000JD900444",
        "grain":"station-calendar-month; annual is separate supplied field",
        "monthly_unit":"m3/s",
        "annual_comparison_tolerance_m3_s":str(TOLERANCE),
        "multistation":profile(multi),
        "single_station_same_source_subset":profile(single),
        "subset_consistency":compare_same_source_subset(multi,single),
        "blank_is_missing_not_zero":True,
        "imputed_or_original_measurement_cell_flags_available":False,
        "original_full_download_reverified_in_this_audit":False,
        "historical_availability_vintages_verified":False,
        "station_homogeneity_and_regime_review_completed":False,
        "source_rights_review_completed":False,
        "new_forecast_backtest_executed":False,
        "research_scope":"frozen_archive_quality_audit_only",
        "operational_forecast_admitted":False,
        "production_ready":False,
        "investment_decision":"HOLD",
    }


if __name__=="__main__":
    print(json.dumps(audit(),ensure_ascii=False,sort_keys=True,indent=2))
