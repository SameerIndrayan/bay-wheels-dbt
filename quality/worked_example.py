"""print the tables in docs/WORKED_EXAMPLE.md from a build of tests/fixtures/mini, --check fails if the doc no longer has them"""

import argparse
import sys
import tempfile
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / "tests" / "fixtures" / "mini"
DOC = REPO / "docs" / "WORKED_EXAMPLE.md"

QUERIES = {
    "rows": """
        select coalesce(ride_id, '(blank)') as ride_id, ride_id_copy, duration_seconds, rules_failed,
               coalesce(reject_reason, 'kept') as outcome
        from intermediate.int_trips_validated
        order by reject_reason is not null, ride_id nulls first, ride_id_copy""",
    "counts": """
        select (select count(*) from raw.trips), (select count(*) from marts.fct_trips),
               (select count(*) from marts.trip_rejects)""",
    "rules": """
        select failed_rule, min(rule_order), count(*), count(*) filter (where is_first_reason)
        from marts.trip_rule_failures group by 1 order by 2""",
    "c1": """
        select ride_id, start_date::varchar, start_hour, duration_seconds, distance_km, start_station_code, end_station_code
        from marts.fct_trips where ride_id = 'C1'""",
    "demand": """
        select station_code, trips_started, trips_ended, net_bikes_gained, demand_rank,
               round(share_of_starts, 2), round(cumulative_share, 2), demand_quartile
        from marts.mart_station_demand order by demand_rank, station_code""",
    "running": """
        select station_code, strftime(hour_start, '%Y-%m-%d %H:00'), trips_out, trips_in, net_flow,
               running_net_flow, month_running_net_flow, capacity, is_over_capacity
        from marts.mart_rebalancing_shortage where station_code = 'TS-A' order by hour_start""",
}

HEADS = {
    "rows": ["ride_id", "copy", "duration s", "rules broken", "outcome"],
    "counts": ["raw rows", "kept in fct_trips", "in trip_rejects"],
    "rules": ["rule", "order", "rows that break it", "rows where it is the first reason"],
    "c1": ["ride_id", "start_date", "start_hour", "duration s", "distance km", "from", "to"],
    "demand": ["station", "starts", "ends", "net", "rank", "share", "running share", "quartile"],
    "running": ["station", "hour", "out", "in", "net", "since midnight", "since month start", "docks", "over docks"],
}


def cell(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return str(v).lower()  # true and false like sql prints them
    if isinstance(v, float) and v.is_integer():
        return str(int(v))  # durations come back as 900.0, the doc says 900
    return str(v)


def md_table(head, rows) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    lines += ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def tables(db_path) -> dict:
    """every table in the doc by name, as markdown"""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return {name: md_table(HEADS[name], con.execute(sql).fetchall()) for name, sql in QUERIES.items()}
    finally:
        con.close()


def build_mini(workdir: Path) -> Path:
    from pipeline.run import run_pipeline  # imported here so tables() works without dbt on the path
    db = workdir / "mini.duckdb"
    run_pipeline(FIXTURE, str(db), full_refresh=True, target_path=workdir / "target")
    return db


def missing(found: dict, doc_text: str) -> list[str]:
    return [name for name, t in found.items() if t not in doc_text]  # names whose table is not in the doc word for word


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, help="an existing build of the mini fixture, default builds one in a temp folder")
    ap.add_argument("--check", action="store_true", help="exit 1 if a table is not in docs/WORKED_EXAMPLE.md as printed")
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        db = args.db or build_mini(Path(tmp))
        found = tables(db)
    if args.check:
        gone = missing(found, DOC.read_text())
        for name in gone:
            print(f"docs/WORKED_EXAMPLE.md does not have the {name} table as built:\n{found[name]}\n", file=sys.stderr)
        print(f"{len(found) - len(gone)} of {len(found)} tables match")
        return 1 if gone else 0
    for name, t in found.items():
        print(f"## {name}\n\n{t}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
