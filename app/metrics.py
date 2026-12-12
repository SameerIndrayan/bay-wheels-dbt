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
    "reconciliation_by_file": """
        -- one row per loaded trip file, raw lines from the load log, kept and rejected rows matched on the file name
        with f as (select source_file, count(*) as n from marts.fct_trips group by source_file),
             r as (select source_file, count(*) as n from marts.trip_rejects group by source_file)
        select
            left(l.source_file, 4) || '-' || substr(l.source_file, 5, 2) as month,
            l.source_file,
            l.row_count                                    as raw_rows,
            coalesce(f.n, 0)                               as fct_rows,
            coalesce(r.n, 0)                               as rejected_rows,
            l.row_count - coalesce(f.n, 0) - coalesce(r.n, 0) as unexplained_rows,  -- 0 when every line is accounted for
            100.0 * coalesce(r.n, 0) / nullif(l.row_count, 0) as pct_rejected
        from raw.load_log l
        left join f using (source_file)
        left join r using (source_file)
        where l.kind = 'trips'
        order by l.source_file""",
    "rejects_by_reason_month": """
        -- every reason crossed with every trip file so a month where a reason never hit is a 0 not a gap
        with cells as (
            select source_file, reject_reason, count(*) as n from marts.trip_rejects group by source_file, reject_reason
        ),
        reasons as (
            select reject_reason, count(*) as total from marts.trip_rejects group by reject_reason
        )
        select
            left(l.source_file, 4) || '-' || substr(l.source_file, 5, 2) as month,
            l.source_file,
            x.reject_reason,
            x.total                                        as reason_total,
            coalesce(c.n, 0)                               as rows,
            100.0 * coalesce(c.n, 0) / nullif(l.row_count, 0) as pct_of_file
        from raw.load_log l
        cross join reasons x
        left join cells c on c.source_file = l.source_file and c.reject_reason = x.reject_reason
        where l.kind = 'trips'
        order by x.total desc, x.reject_reason, l.source_file""",
    "rule_failures": """
        -- a rejected line is counted under every rule it breaks, not only the first one trip_rejects keeps
        select
            failed_rule,
            min(rule_order)                                as check_order,
            count(*)                                       as rows_breaking,
            count(*) filter (where is_first_reason)        as first_reason_rows,
            count(*) filter (where not is_first_reason)    as hidden_by_earlier_rule,
            100.0 * count(*) / (select sum(row_count) from raw.load_log where kind = 'trips') as pct_of_raw
        from marts.trip_rule_failures
        group by failed_rule
        order by check_order""",
    "multi_rule_rows": """
        -- rejected lines that break more than one rule, each counted once on its first reason row
        select count(*) as rows from marts.trip_rule_failures where is_first_reason and rules_failed > 1""",
    "tile_raw_rows": """
        -- the raw rows tile is the sum of these lines, the loader counts every line it copies in
        select source_file, row_count as rows
        from raw.load_log
        where kind = 'trips'
        order by source_file""",
    "tile_fct_rows": """
        -- the fct_trips tile is the sum of these rows, one per clean ride
        select source_file, count(*) as rows
        from marts.fct_trips
        group by source_file
        order by source_file""",
    "tile_rejected_rows": """
        -- the rejected tile is the sum of these rows, each rejected line has one first reason
        select source_file, reject_reason, count(*) as rows
        from marts.trip_rejects
        group by source_file, reject_reason
        order by source_file, rows desc, reject_reason""",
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
    by_status = {}
    for r in res:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1  # pass, fail, warn, error or skipped
    return {
        "total": len(res),
        "passed": by_status.get("pass", 0),
        "by_status": dict(sorted(by_status.items(), key=lambda kv: -kv[1])),  # most common first
        "not_passed": sorted(r["unique_id"] for r in res if r["status"] != "pass"),  # names so a failure can be found
    }


# what each tile on top of the page is made from, the sql that breaks it down and what to add up
TILES = {
    "Raw rows loaded": ("tile_raw_rows", "Sum of row_count over the trip files in raw.load_log. "
                        "The loader writes one load_log row per file with the lines it copied, nothing is cleaned yet."),
    "Rides in fct_trips": ("tile_fct_rows", "Count of rows in marts.fct_trips, one per clean ride, split by the file it came from."),
    "Rows rejected": ("tile_rejected_rows", "Count of rows in marts.trip_rejects, split by file and first failing rule. "
                      "A line breaking two rules is counted once, under the earlier rule."),
}
