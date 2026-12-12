"""measure the pipeline: run times for full refresh, incremental and no-op runs, plus the data quality numbers"""

import argparse
import json
import platform
import tempfile
import time
from pathlib import Path

import duckdb

from extract.load_raw import TRIP_FILE, load_all, trip_files
from pipeline.run import run_dbt


def q(db, sql):
    con = duckdb.connect(str(db), read_only=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def timed(fn):
    t = time.perf_counter()
    out = fn()
    return out, round(time.perf_counter() - t, 3)


def test_counts(target: Path) -> dict:
    # dbt writes one result per node, tests have unique ids starting with test.
    res = json.loads((target / "run_results.json").read_text())["results"]
    tests = [r for r in res if r["unique_id"].startswith("test.")]
    return {"tests_total": len(tests), "tests_passed": sum(r["status"] == "pass" for r in tests)}


def model_seconds(target: Path, name: str) -> float:
    # time dbt spent on one model in the last run, from run_results.json
    res = json.loads((target / "run_results.json").read_text())["results"]
    return round(sum(r["execution_time"] for r in res if r["unique_id"].split(".")[-1] == name
                     and r["unique_id"].startswith("model.")), 3)


def split_seconds(target: Path) -> dict:
    # where the last dbt run spent its time, summed over models and over tests, the rest is dbt start-up and threads
    res = json.loads((target / "run_results.json").read_text())["results"]
    total = lambda kind: round(sum(r["execution_time"] for r in res if r["unique_id"].startswith(kind + ".")), 3)
    return {"models": total("model"), "tests": total("test")}


VALIDATED_COLS = "ride_id, source_file, started_at, ride_id_copy, reject_reason, rules_failed"


def rows_differ(a, b, table: str, cols: str) -> int:
    # rows in one warehouse but not the other, both ways, 0 means the two tables match row for row
    con = duckdb.connect()
    try:
        con.execute(f"attach '{a}' as a (read_only)")
        con.execute(f"attach '{b}' as b (read_only)")
        return con.execute(f"""select (select count(*) from (select {cols} from a.{table} except all select {cols} from b.{table}))
                                    + (select count(*) from (select {cols} from b.{table} except all select {cols} from a.{table}))""").fetchone()[0]
    finally:
        con.close()


def mart_doc_coverage(db, target: Path) -> dict:
    # documented columns from the dbt manifest vs real columns in the marts schema
    manifest = json.loads((target / "manifest.json").read_text())
    documented = {}
    for node in manifest["nodes"].values():
        if node["resource_type"] == "model" and node["schema"] == "marts":
            documented[node["name"]] = {c for c, v in node["columns"].items() if v.get("description")}
    real = q(db, "select table_name, column_name from information_schema.columns where table_schema = 'marts'")
    cols = [(t, c) for t, c in real if t in documented]
    covered = sum(c in documented[t] for t, c in cols)
    return {"mart_columns": len(cols), "mart_columns_described": covered}


def quality(db) -> dict:
    raw = q(db, "select coalesce(sum(row_count), 0) from raw.load_log where kind = 'trips'")[0][0]
    fct = q(db, "select count(*) from marts.fct_trips")[0][0]
    rej = q(db, "select count(*) from marts.trip_rejects")[0][0]
    reasons = q(db, "select reject_reason, count(*) from marts.trip_rejects group by 1 order by 2 desc")
    dockless = q(db, "select count(*) filter (where is_dockless_start) from marts.fct_trips")[0][0]
    return {
        "raw_rows": raw, "fct_rows": fct, "rejected_rows": rej, "unexplained_rows": raw - fct - rej,
        "rejected_pct": round(100 * rej / raw, 3) if raw else None,
        "rejects_by_reason": {r: {"rows": n, "pct_of_raw": round(100 * n / raw, 3)} for r, n in reasons},
        "dockless_start_rows_kept": dockless,
    }


def top_stations(db, n=10):
    rows = q(db, f"""select demand_rank, station_code, station_name, trips_started, round(100 * share_of_starts, 2)
                     from marts.mart_station_demand order by demand_rank, station_code limit {n}""")
    return [dict(zip(["rank", "code", "name", "trips_started", "share_pct"], r)) for r in rows]


STATION_HOUR = "select station_code, hour_start, trips_out, trips_in, source_months from marts.fct_station_hour order by 1, 2"


def station_hour(db) -> dict:
    # size of the station hour fact and how many hours sit on a month boundary
    rows, outs, ins, shared = q(db, """select count(*), sum(trips_out), sum(trips_in), count(*) filter (where len(source_months) > 1)
                                       from marts.fct_station_hour""")[0]
    return {"rows": rows, "trips_out": int(outs), "trips_in": int(ins), "rows_from_two_source_months": shared}


def shortage(db, n=10) -> dict:
    # hours where the drain since midnight beat capacity, and the stations with the most of them
    hours, stations, days = q(db, """select count(*) filter (where is_over_capacity),
                                            count(distinct station_code) filter (where is_over_capacity),
                                            count(distinct (station_code, flow_date)) filter (where is_over_capacity)
                                     from marts.mart_rebalancing_shortage""")[0]
    rated = q(db, "select count(*) from marts.mart_station_shortage where capacity is not null")[0][0]
    top = q(db, f"""select shortage_rank, station_code, station_name, capacity, shortage_hours, shortage_days,
                           typical_shortage_hour, worst_hour_start::varchar, worst_running_net_flow
                    from marts.mart_station_shortage where shortage_hours > 0
                    order by shortage_rank, station_code limit {n}""")
    keys = ["rank", "code", "name", "capacity", "shortage_hours", "shortage_days", "typical_shortage_hour",
            "worst_hour", "worst_running_net_flow"]
    return {"shortage_hours": hours, "stations_with_shortage": stations, "station_days_with_shortage": days,
            "stations_with_capacity": rated, "top_stations": [dict(zip(keys, r)) for r in top]}


def cohorts(db) -> dict:
    # the triangle as one row per cohort month with the share still active 1 2 and 3 months later
    rows = q(db, """select strftime(cohort_month, '%Y-%m'), any_value(cohort_stations),
                           max(round(share_active, 4)) filter (where months_since_first = 1),  -- null when that month is past the data
                           max(round(share_active, 4)) filter (where months_since_first = 2),
                           max(round(share_active, 4)) filter (where months_since_first = 3),
                           max(round(member_share, 4)) filter (where months_since_first = 0),
                           max(round(member_share, 4)) filter (where months_since_first = 3)
                    from marts.mart_station_cohort_retention group by cohort_month order by cohort_month""")
    keys = ["cohort", "stations", "active_m1", "active_m2", "active_m3", "member_share_m0", "member_share_m3"]
    gaps = q(db, """select count(*), count(*) filter (where months_since_previous_active > 1)  -- back after a quiet month
                    from marts.mart_station_month_activity""")[0]
    return {"station_months": gaps[0], "station_months_after_a_gap": gaps[1], "triangle": [dict(zip(keys, r)) for r in rows]}


def seasonality(db) -> dict:
    # month index, the 28 day average range and the rain lift raw and inside month and weekday type
    months = q(db, """select strftime(month_start, '%Y-%m'), count(*), round(any_value(month_avg_trips), 1), round(any_value(month_index), 4)
                      from marts.mart_daily_trips group by month_start order by month_start""")
    ends = [q(db, f"""select date_day::varchar || ' ' || round(trips_ma28, 1) from marts.mart_daily_trips
                       where trips_ma28 is not null order by trips_ma28 {o}, date_day limit 1""")  # a tie goes to the first day
            for o in ("asc", "desc")]
    lo, hi = [e[0][0] if e else None for e in ends]
    raw = q(db, """select count(*) filter (where weather_type = 'rain'), count(*) filter (where weather_type = 'dry'),
                          count(*) filter (where weather_type = 'light'),
                          avg(trips) filter (where weather_type = 'rain'), avg(trips) filter (where weather_type = 'dry')
                   from marts.mart_daily_trips""")[0]
    # each rain day is set against the dry days of its own cell, cells are weighted by their rain days
    cells = q(db, """select count(*), sum(rain_days), sum(rain_days * rain_avg_trips), sum(rain_days * dry_avg_trips),
                            count(*) filter (where rain_lift < 0)
                     from marts.mart_rain_lift where rain_lift is not null""")[0]
    by_type = q(db, """select day_type, sum(rain_days), round(sum(rain_days * rain_avg_trips) / sum(rain_days * dry_avg_trips) - 1, 4)
                       from marts.mart_rain_lift where rain_lift is not null group by 1 order by 1""")
    unmatched = q(db, "select coalesce(sum(rain_days), 0) from marts.mart_rain_lift where rain_days > 0 and dry_days = 0")[0][0]
    r4 = lambda x: None if x is None else round(x, 4)
    return {
        "days": sum(m[1] for m in months),
        "months": [dict(zip(["month", "days", "avg_daily_trips", "month_index"], m)) for m in months],
        "ma28_low": lo, "ma28_high": hi,
        "rain_days": raw[0], "dry_days": raw[1], "light_days": raw[2],
        "rain_avg_trips": r4(raw[3]), "dry_avg_trips": r4(raw[4]),
        "raw_rain_lift": r4(raw[3] / raw[4] - 1) if raw[3] is not None and raw[4] else None,
        "cells_with_lift": cells[0], "cells_with_negative_lift": cells[4],
        "rain_days_matched": cells[1] or 0, "rain_days_without_dry_match": int(unmatched),
        "within_month_and_day_type_rain_lift": r4(cells[2] / cells[3] - 1) if cells[3] else None,
        "within_month_rain_lift_by_day_type": {t: {"rain_days": int(n), "lift": x} for t, n, x in by_type},
    }


def median(xs: list[float]) -> float:
    # middle value, mean of the two middle ones when the count is even
    s = sorted(xs)
    m = len(s) // 2
    return round(s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2, 3)


def median_of_runs(runs: list[dict]) -> dict:
    # same keys as one run, each value the median over the runs, nested dicts too
    return {k: median_of_runs([r[k] for r in runs]) if isinstance(v, dict) else median([r[k] for r in runs])
            for k, v in runs[0].items()}


def timed_round(src: Path, workdir: Path, months: list[str]) -> dict:
    # one full refresh, one incremental month and one no-op run, each round starts from empty warehouses
    target = workdir / "target"

    # 1 full refresh of every month
    full = workdir / "full.duckdb"
    _, load_s = timed(lambda: load_all(src, str(full), replace=True))
    _, full_s = timed(lambda: run_dbt(["build", "--full-refresh"], str(full), target))
    tests, docs = test_counts(target), mart_doc_coverage(full, target)
    validate_full_s = model_seconds(target, "int_trips_validated")
    full_split = split_seconds(target)

    # 2 incremental: build all but the last month, then add the last month
    inc = workdir / "inc.duckdb"
    load_all(src, str(inc), replace=True, months=months[:-1])
    run_dbt(["build", "--full-refresh"], str(inc), target)
    before = q(inc, "select count(*) from marts.fct_trips")[0][0]
    hours_before = q(inc, "select count(*) from marts.fct_station_hour")[0][0]
    _, inc_load_s = timed(lambda: load_all(src, str(inc), months=months))
    _, inc_s = timed(lambda: run_dbt(["build"], str(inc), target))
    validate_inc_s = model_seconds(target, "int_trips_validated")
    inc_split = split_seconds(target)
    after = q(inc, "select count(*) from marts.fct_trips")[0][0]
    hours_after = q(inc, "select count(*) from marts.fct_station_hour")[0][0]
    # station hours the new month touched, these were rebuilt from every month
    new_month = f"{months[-1][:4]}-{months[-1][4:]}-01"
    hours_rebuilt = q(inc, f"select count(*) from marts.fct_station_hour where list_contains(source_months, date '{new_month}')")[0][0]

    # 3 no new file, the fact table should not change
    _, noop_s = timed(lambda: run_dbt(["build"], str(inc), target))
    noop_split = split_seconds(target)
    after_noop = q(inc, "select count(*) from marts.fct_trips")[0][0]
    same = q(inc, "select count(*) from marts.fct_trips")[0][0] == q(full, "select count(*) from marts.fct_trips")[0][0]
    hours_same = q(inc, STATION_HOUR) == q(full, STATION_HOUR)
    validated_diff = rows_differ(inc, full, "intermediate.int_trips_validated", VALIDATED_COLS)  # loaded_at left out, it differs per warehouse

    return {
        "full": full, "tests": tests, "docs": docs,
        "timings_seconds": {
            "load_raw_all_months": load_s,
            "dbt_build_full_refresh": full_s,
            "load_raw_one_new_month": inc_load_s,
            "dbt_build_incremental_one_new_month": inc_s,
            "dbt_build_no_new_data": noop_s,
            "int_trips_validated_full_refresh": validate_full_s,
            "int_trips_validated_incremental_one_new_month": validate_inc_s,
        },
        # summed per node, with 4 threads these can add up to more than the wall time above
        "dbt_node_seconds": {"full_refresh": full_split, "incremental_one_new_month": inc_split, "no_new_data": noop_split},
        "incremental": {
            "fct_rows_before": before, "fct_rows_inserted_for_new_month": after - before,
            "fct_rows_inserted_on_noop_run": after_noop - after, "matches_full_refresh_row_count": same,
            "station_hour_rows_before": hours_before, "station_hour_rows_rebuilt_for_new_month": hours_rebuilt,
            "station_hour_rows_added_for_new_month": hours_after - hours_before,
            "station_hour_matches_full_refresh_row_for_row": hours_same,
            "validated_rows_differing_from_full_refresh": validated_diff,
        },
    }


def run(src: Path, workdir: Path, repeat: int = 1) -> dict:
    months = [TRIP_FILE.match(p.name).group(1) for p in trip_files(src)]
    if len(months) < 2:
        raise SystemExit("need at least two monthly files to time an incremental run")
    if repeat < 1:
        raise SystemExit("--repeat must be at least 1")
    rounds = [timed_round(src, workdir, months) for _ in range(repeat)]
    last = rounds[-1]
    # row counts must not move between rounds, only the clock may
    for key in ("tests", "docs", "incremental"):
        if any(r[key] != last[key] for r in rounds):
            raise RuntimeError(f"{key} differs between rounds")
    full = last["full"]

    return {
        "tests": last["tests"], "docs": last["docs"],
        "source": str(src),
        "months": months,
        "machine": f"{platform.system()} {platform.machine()}, python {platform.python_version()}, duckdb {duckdb.__version__}",
        "rounds": repeat,
        # median over the rounds, every round is kept below so the spread can be seen
        "timings_seconds": median_of_runs([r["timings_seconds"] for r in rounds]),
        "dbt_node_seconds": median_of_runs([r["dbt_node_seconds"] for r in rounds]),
        "timings_seconds_each_round": {k: [r["timings_seconds"][k] for r in rounds] for k in last["timings_seconds"]},
        "incremental": last["incremental"],
        "station_hour": station_hour(full),
        "quality": quality(full),
        "top_stations": top_stations(full),
        "shortage": shortage(full),
        "cohorts": cohorts(full),
        "seasonality": seasonality(full),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", default="data/sample", type=Path)
    ap.add_argument("--out", type=Path, help="write results json here")
    ap.add_argument("--repeat", type=int, default=1, help="time the builds this many times and report the median")
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        res = run(args.src, Path(tmp), args.repeat)
    text = json.dumps(res, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n")


if __name__ == "__main__":
    main()
