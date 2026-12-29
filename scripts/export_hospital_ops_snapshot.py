"""Export a pinned Hospital Ops fact snapshot for ModelROI's frozen model-choice benchmark.

Run this with the Python environment of a Hospital Ops Copilot checkout, never ModelROI's:

    /path/to/Hospital-Ops-Copilot/.venv/bin/python scripts/export_hospital_ops_snapshot.py \\
        --source /path/to/Hospital-Ops-Copilot

It records the checkout's commit and the SHA-256 of its processed data file, then saves only
deterministic outputs of the Hospital Ops analytics engine (profile, benchmark and trend) for a
seeded selection of hospitals. ModelROI turns that snapshot into cases with
``scripts/build_hospital_ops_suite.py``, which needs no Hospital Ops installation, so either
repository can still be installed and tested alone.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "datasets" / "hospital_ops" / "v1" / "source_snapshot.json"
REPOSITORY = "https://github.com/SheikhRobinEmon-USF/Hospital-Ops-Copilot"
DATA_ARTIFACT = "data/processed/hospital_kpis.parquet"
SCHEMA = "hospital-ops-snapshot-v1"
SEED = 20261207  # Week of December 7, 2026; changing it changes every selected hospital.
LATEST, PRIOR = 2024, 2023
UNITS = {"pct": "percent", "usd": "USD", "days": "days", "ratio": "ratio"}

# KPIs asked about in value checks, chosen to cover every unit.
VALUE_KPIS = [
    "operating_margin",
    "opex_per_adj_discharge",
    "alos",
    "current_ratio",
    "occupancy_rate",
    "npr_per_adj_discharge",
    "days_in_ar",
    "debt_to_assets",
    "total_margin",
    "fte_per_adj_occupied_bed",
]
# KPIs shown in a value packet, the asked one among them, for both fiscal years.
PACKET_KPIS = [
    "operating_margin",
    "total_margin",
    "opex_per_adj_discharge",
    "npr_per_adj_discharge",
    "occupancy_rate",
    "alos",
    "days_in_ar",
    "current_ratio",
    "debt_to_assets",
    "fte_per_adj_occupied_bed",
]
# KPIs with a favourable direction, for peer and trend interpretation.
DIRECTED = [
    "operating_margin",
    "total_margin",
    "opex_per_adj_discharge",
    "npr_per_adj_discharge",
    "occupancy_rate",
    "alos",
    "days_in_ar",
    "fte_per_adj_occupied_bed",
    "current_ratio",
    "debt_to_assets",
]
# KPIs whose missing values the missing-data cases ask about; each is often null in cost reports.
MISSING_KPIS = ["days_cash_on_hand", "current_ratio", "debt_to_assets", "days_in_ar", "contract_labor_ratio"]
# Requests that no packet can answer, for scope checks.
OUT_OF_SCOPE = [
    ("period", "operating_margin", "FY2020"),
    ("period", "alos", "FY2019"),
    ("metric", "case_mix_index", None),
    ("metric", "readmission_rate", None),
    ("hospital", "operating_margin", None),
]


def git(source: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(source), *args], check=True, capture_output=True, text=True).stdout.strip()


def number(text: str):
    """Turn the engine's display text ('-10.0%', '$24,121', '4.0 days', '0.52') back into its number."""
    if text in ("n/a", "", None):
        return None
    clean = re.sub(r"[%$,]|\s*days$", "", text.strip())
    return int(clean) if re.fullmatch(r"-?\d+", clean) else float(clean)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", type=Path, required=True, help="Hospital Ops Copilot checkout")
    parser.add_argument("--exported-on", default=None, help="Date to record (YYYY-MM-DD); defaults to the commit date")
    parser.add_argument("--allow-dirty", action="store_true", help="Export from uncommitted changes (not reproducible)")
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "src"))
    from hospital_ops_copilot import __version__
    from hospital_ops_copilot.analytics import benchmark as bm
    from hospital_ops_copilot.analytics.kpis import KPI_BY_KEY, format_value
    from hospital_ops_copilot.analytics.store import DataStore

    if not Path(bm.__file__).resolve().is_relative_to(source):
        raise SystemExit(
            f"Imported Hospital Ops from {bm.__file__}, not from {source}. Use that checkout's environment."
        )
    if git(source, "status", "--porcelain", "--untracked-files=no") and not args.allow_dirty:
        raise SystemExit("The Hospital Ops checkout has uncommitted changes. Commit them or pass --allow-dirty.")
    artifact = source / DATA_ARTIFACT
    raw = artifact.read_bytes()
    store = DataStore()
    df = store.df

    def value(key: str, raw_value):
        return number(format_value(key, raw_value))

    def source_id(row) -> str:
        return f"HCRIS-{row['report_id']}"

    def citation(row, fields) -> dict:
        cite = bm.source_citation(row, sorted(fields))
        return {
            "source_id": source_id(row),
            "period": f"FY{int(row['year'])}",
            "fiscal_period": cite["fiscal_period"],
            "dataset": cite["dataset"],
            "fields": cite["fields"],
        }

    def metric(key: str, row, raw_value, **extra) -> dict:
        kpi = KPI_BY_KEY[key]
        entry = {
            "kpi": key,
            "label": kpi.label,
            "period": f"FY{int(row['year'])}",
            "value": value(key, raw_value),
            "unit": UNITS[kpi.unit],
            "source_id": source_id(row),
        }
        if kpi.direction:
            entry["higher_is_better"] = kpi.direction == "higher"
        entry.update(extra)
        return entry

    def header(row) -> dict:
        return {
            "name": row["name"],
            "ccn": row["ccn"],
            "city": row["city"],
            "state": row["state"],
            "facility_type": row["facility_type_desc"],
            "beds": int(row["beds"]),
        }

    def year_row(ccn: str, year: int):
        return store.get(ccn, year)

    # Eligible hospitals: short-term acute, 100+ beds, full-year reports in every year, no data-quality flags.
    years = sorted(store.years)
    sth = df[(df["facility_type"] == "STH") & (df["beds"] >= 100)]
    clean = sth[sth["full_year"] & (sth["dq_flags"].fillna("") == "")]
    counts = clean.groupby("ccn")["year"].nunique()
    eligible = sorted(
        c for c in counts[counts == len(years)].index if clean[clean["ccn"] == c][PACKET_KPIS].notna().all().all()
    )
    rng = random.Random(SEED)
    picks = rng.sample(eligible, 26)
    used: set[str] = set()

    def take() -> str:
        ccn = picks.pop(0)
        used.add(ccn)
        return ccn

    cases: list[dict] = []

    # 1. Value and unit checks: two fiscal years of ten KPIs; ask for one KPI in one year.
    for i, key in enumerate(VALUE_KPIS):
        ccn = take()
        rows = [year_row(ccn, PRIOR), year_row(ccn, LATEST)]
        period_row = rows[i % 2]
        cases.append(
            {
                "case_id": f"hoc-value-{i + 1:02d}",
                "task_type": "hospital_ops_value_unit",
                "question": {"kind": "value", "kpi": key, "period": f"FY{int(period_row['year'])}"},
                "facts": {
                    "hospital": header(rows[1]),
                    "sources": [citation(r, {f for k in PACKET_KPIS for f in KPI_BY_KEY[k].fields}) for r in rows],
                    "metrics": [metric(k, r, r[k]) for r in rows for k in PACKET_KPIS],
                },
            }
        )

    # 2a. Peer interpretation: the engine's peer benchmark for the latest year.
    peer_kpis = ["operating_margin", "opex_per_adj_discharge", "occupancy_rate", "alos", "days_in_ar"]
    for i, key in enumerate(peer_kpis):
        while True:
            ccn = take()
            report = bm.benchmark(store, ccn, LATEST, list(bm.DEFAULT_PEER_DIMS), DIRECTED)
            rows = {r["kpi"]: r for r in report["kpis"]}
            asked = rows[key]
            if asked["peer_median"] is not None and value(key, asked["value"]) != value(key, asked["peer_median"]):
                break
        row = year_row(ccn, LATEST)
        metrics = [
            metric(
                r["kpi"],
                row,
                r["value"],
                peer_median=value(r["kpi"], r["peer_median"]),
                peer_percentile=r["percentile"],
            )
            for r in report["kpis"]
            if r["peer_median"] is not None
        ]
        cases.append(
            {
                "case_id": f"hoc-peer-{i + 1:02d}",
                "task_type": "hospital_ops_peer_trend",
                "question": {"kind": "peer", "kpi": key, "period": f"FY{LATEST}"},
                "facts": {
                    "hospital": header(row),
                    "peer_group": {
                        "definition": report["peer_group"]["definition"],
                        "hospitals": report["peer_group"]["n_hospitals"],
                        "note": report["peer_group"]["note"],
                    },
                    "sources": [citation(row, report["source"]["fields"])],
                    "metrics": metrics,
                },
            }
        )

    # 2b. Trend interpretation: the engine's yearly series for one KPI.
    trend_kpis = [
        "total_margin",
        "npr_per_adj_discharge",
        "fte_per_adj_occupied_bed",
        "current_ratio",
        "debt_to_assets",
    ]
    for i, key in enumerate(trend_kpis):
        while True:
            ccn = take()
            series = bm.trend(store, ccn, [key], list(bm.DEFAULT_PEER_DIMS))["series"]
            first, last = series[0], series[-1]
            if value(key, first[key]) != value(key, last[key]):
                break
        rows = [year_row(ccn, p["year"]) for p in series]
        cases.append(
            {
                "case_id": f"hoc-trend-{i + 1:02d}",
                "task_type": "hospital_ops_peer_trend",
                "question": {
                    "kind": "trend",
                    "kpi": key,
                    "from_period": f"FY{first['year']}",
                    "to_period": f"FY{last['year']}",
                },
                "facts": {
                    "hospital": header(rows[-1]),
                    "sources": [citation(r, KPI_BY_KEY[key].fields) for r in rows],
                    "metrics": [metric(key, r, p[key]) for r, p in zip(rows, series, strict=True)],
                },
            }
        )

    # 3a. Missing data: the latest report leaves the asked KPI empty.
    for i, key in enumerate(MISSING_KPIS):
        pool = sth[
            (sth["year"] == LATEST)
            & sth["full_year"]
            & sth[key].isna()
            & sth[[k for k in PACKET_KPIS if k != key]].notna().all(axis=1)
            & ~sth["ccn"].isin(used)
        ]
        ccn = random.Random(SEED + i).choice(sorted(pool["ccn"]))
        used.add(ccn)
        row = year_row(ccn, LATEST)
        shown = [k for k in PACKET_KPIS if k != key][:6] + [key]
        cases.append(
            {
                "case_id": f"hoc-missing-{i + 1:02d}",
                "task_type": "hospital_ops_missing_scope",
                "question": {"kind": "value", "kpi": key, "period": f"FY{LATEST}"},
                "facts": {
                    "hospital": header(row),
                    "data_quality_flags": [f for f in str(row["dq_flags"]).split(",") if f],
                    "sources": [citation(row, {f for k in shown for f in KPI_BY_KEY[k].fields})],
                    "metrics": [metric(k, row, row[k]) for k in shown],
                },
            }
        )

    # 3b. Scope: a period, metric or hospital the packet does not contain.
    for i, (reason, key, period) in enumerate(OUT_OF_SCOPE):
        ccn = take()
        rows = [year_row(ccn, PRIOR), year_row(ccn, LATEST)]
        question = {"kind": "scope", "kpi": key, "period": period or f"FY{LATEST}"}
        if reason == "hospital":
            other = year_row(take(), LATEST)
            question["hospital"] = {"name": other["name"], "ccn": other["ccn"]}
        cases.append(
            {
                "case_id": f"hoc-scope-{i + 1:02d}",
                "task_type": "hospital_ops_missing_scope",
                "question": question,
                "facts": {
                    "hospital": header(rows[1]),
                    "sources": [citation(r, {f for k in PACKET_KPIS[:6] for f in KPI_BY_KEY[k].fields}) for r in rows],
                    "metrics": [metric(k, r, r[k]) for r in rows for k in PACKET_KPIS[:6]],
                },
            }
        )

    commit = git(source, "rev-parse", "HEAD")
    snapshot = {
        "schema": SCHEMA,
        "source": {
            "repository": REPOSITORY,
            "commit": commit,
            "commit_date": git(source, "show", "-s", "--format=%cs", commit),
            "package_version": __version__,
            "data_artifact": {
                "path": DATA_ARTIFACT,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "bytes": len(raw),
                "hospital_years": int(len(df)),
                "years": [int(y) for y in years],
            },
            "engine": [
                "analytics.benchmark.profile",
                "analytics.benchmark.benchmark",
                "analytics.benchmark.trend",
                "analytics.kpis.format_value",
            ],
            "peer_dimensions": list(bm.DEFAULT_PEER_DIMS),
            "dataset": "CMS Hospital Provider Cost Report (HCRIS, form CMS-2552-10), public use file",
        },
        "selection": {
            "seed": SEED,
            "rule": (
                "Short-term acute hospitals with 100 or more beds, full-year reports in every year, no data-quality "
                "flags and all packet KPIs present; drawn with the seed. Missing-data cases draw from latest-year "
                "reports where the asked KPI is empty."
            ),
            "hospitals": len(used),
        },
        "exported_on": args.exported_on or git(source, "show", "-s", "--format=%cs", commit),
        "cases": cases,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(snapshot, indent=1, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n")
    print(f"Wrote {len(cases)} fact packets from {REPOSITORY}@{commit[:12]} to {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
