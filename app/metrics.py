"""queries behind every number on the page, kept apart from streamlit so they can be tested"""

import json
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd


@dataclass
class Metric:
    # a result plus the sql that made it, so the page can show where a number comes from
    name: str
    sql: str
    frame: pd.DataFrame


QUERIES = {
    "row_reconciliation": """
        select
            (select coalesce(sum(row_count), 0) from raw.load_log where kind = 'trips') as raw_rows,
            (select count(*) from marts.fct_trips)    as fct_rows,
            (select count(*) from marts.trip_rejects) as rejected_rows""",
    "rejects_by_reason": """
        select reject_reason, count(*) as rows,
               100.0 * count(*) / (select sum(row_count) from raw.load_log where kind = 'trips') as pct_of_raw
        from marts.trip_rejects group by reject_reason order by rows desc""",
    "station_demand_top": """
        select demand_rank, station_code, station_name, trips_started, trips_ended,
               100 * share_of_starts as share_pct, 100 * cumulative_share as cumulative_pct
        from marts.mart_station_demand order by demand_rank, station_code limit 15""",
    "loaded_files": """
        select source_file, row_count, loaded_at from raw.load_log where kind = 'trips' order by source_file""",
}


def run(db_path: str, name: str) -> Metric:
    con = duckdb.connect(db_path, read_only=True)
    try:
        sql = QUERIES[name]
        return Metric(name, sql.strip(), con.execute(sql).df())
    finally:
        con.close()


def source_kind(files: list[str]) -> str:
    # .gz files come from the committed 1 in 50 extract, .zip files are the full monthly downloads
    if files and all(f.endswith(".gz") for f in files):
        return "committed 1-in-50 sample"
    if files and all(f.endswith(".zip") for f in files):
        return "full monthly files"
    return "mixed or unknown input"


def download_problems(*manifest_paths: Path) -> list[dict]:
    """files the download script could not fetch, so the page can say they are missing"""
    out = []
    for p in manifest_paths:
        if not p.exists():
            continue
        doc = json.loads(p.read_text())
        entries = doc.get("files") or doc.get("sources") or []
        out += [e for e in entries if e.get("status") != "ok"]
    return out


def dbt_test_results(target: Path) -> dict | None:
    # counts from the last dbt build, none if dbt has not been run
    p = target / "run_results.json"
    if not p.exists():
        return None
    res = [r for r in json.loads(p.read_text())["results"] if r["unique_id"].startswith("test.")]
    return {"total": len(res), "passed": sum(r["status"] == "pass" for r in res)}
