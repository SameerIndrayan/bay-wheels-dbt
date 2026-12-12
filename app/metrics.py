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
    "station_hour_net_flow": """
        with span as (
            -- days the station hour table covers, a day with no trip at a station still counts as 0
            select date_diff('day', min(flow_date), max(flow_date)) + 1 as days from marts.fct_station_hour
        ),
        picked as (
            -- busiest stations by clean starts plus the stations with the most shortage hours
            select station_code from marts.mart_station_demand where demand_rank <= $top_demand
            union
            select station_code from marts.mart_station_shortage where shortage_rank <= $top_shortage and shortage_hours > 0
        ),
        flows as (
            select station_code, hour_of_day, sum(trips_out) as trips_out, sum(trips_in) as trips_in, sum(net_flow) as net_flow
            from marts.fct_station_hour
            where station_code in (select station_code from picked)
            group by station_code, hour_of_day
        )
        select
            p.station_code,
            coalesce(st.station_name, p.station_code) as station_name,
            d.demand_rank,
            s.shortage_rank,
            s.shortage_hours,
            s.typical_shortage_hour,
            t.hour as hour_of_day,
            coalesce(f.trips_out, 0)::int as trips_out,
            coalesce(f.trips_in, 0)::int  as trips_in,
            coalesce(f.net_flow, 0)::int  as net_flow,
            span.days,
            coalesce(f.net_flow, 0) / span.days as avg_net_flow_per_day
        from picked p
        cross join marts.dim_time_of_day t
        cross join span
        left join flows f on f.station_code = p.station_code and f.hour_of_day = t.hour
        left join marts.dim_station st on st.station_code = p.station_code
        left join marts.mart_station_demand d on d.station_code = p.station_code
        left join marts.mart_station_shortage s on s.station_code = p.station_code
        order by d.demand_rank nulls last, s.shortage_rank, p.station_code, t.hour""",
    "cohort_triangle": """
        -- one row per cohort and month since its first month, months after the last month in the data have no row
        select
            strftime(cohort_month, '%Y-%m')    as cohort,
            months_since_first,
            strftime(activity_month, '%Y-%m') as activity_month,
            cohort_stations,
            active_stations,
            share_active,
            rides,
            member_rides,
            casual_rides,
            member_share,                       -- null when no station of the cohort had a ride that month
            first_month_member_share
        from marts.mart_station_cohort_retention
        order by cohort_month, months_since_first""",
    "daily_trips": """
        -- every calendar day from the first to the last clean trip, a day with no trip is a row with 0
        select
            date_day,
            day_type,
            trips,
            member_trips,
            trips_ma28,                         -- null until the window holds 28 days
            precipitation_mm,
            weather_type,
            weather_type = 'rain' as is_rain_day  -- over 2 mm in dim_weather_day
        from marts.mart_daily_trips
        order by date_day""",
    "loaded_files": """
        select source_file, row_count, loaded_at from raw.load_log where kind = 'trips' order by source_file""",
}


def run(db_path: str, name: str, params: dict | None = None) -> Metric:
    con = duckdb.connect(db_path, read_only=True)
    try:
        sql = QUERIES[name]
        return Metric(name, sql.strip(), con.execute(sql, params).df() if params else con.execute(sql).df())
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
