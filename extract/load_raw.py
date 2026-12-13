"""load the downloaded files unchanged into the duckdb raw schema (the L in elt)"""

import argparse
import datetime as dt
import re
import tempfile
import zipfile
from pathlib import Path

import duckdb

from extract.sample import trip_csv_member

TRIP_FILE = re.compile(r"^(\d{6})-baywheels-tripdata\.csv(\.zip|\.gz)?$")
DEFAULT_DB = "warehouse/bay_wheels.duckdb"


def trip_files(src: Path) -> list[Path]:
    # every monthly trip file in the folder, zip from s3 or csv.gz from the sample, oldest first
    return sorted(p for p in src.iterdir() if TRIP_FILE.match(p.name))


def ensure_schema(con):
    con.execute("create schema if not exists raw")
    con.execute("""create table if not exists raw.load_log (
        source_file varchar primary key, kind varchar, row_count bigint, column_list varchar, loaded_at timestamp)""")


def loaded_files(con) -> set[str]:
    return {r[0] for r in con.execute("select source_file from raw.load_log").fetchall()}


def _csv_path(path: Path, tmp: Path) -> Path:
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as zf:
            return Path(zf.extract(trip_csv_member(zf), tmp))
    return path  # duckdb reads .csv and .csv.gz directly


def load_trip_file(con, path: Path, loaded_at: dt.datetime) -> int:
    """append one month to raw.trips, adding any column the table has not seen yet"""
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = _csv_path(path, Path(tmp))
        # all_varchar keeps the text exactly as published, typing happens in dbt staging
        con.execute("create or replace temp table _incoming as select * from read_csv(?, header=true, all_varchar=true)",
                    [str(csv_path)])
    cols = [r[0] for r in con.execute("select column_name from (describe _incoming)").fetchall()]
    exists = con.execute("select count(*) from information_schema.tables where table_schema='raw' and table_name='trips'").fetchone()[0]
    if not exists:
        con.execute("create table raw.trips as select *, ''::varchar as _source_file, null::timestamp as _loaded_at from _incoming limit 0")
    # lower case because duckdb names ignore case, RIDE_ID and ride_id are one column
    have = {r[0].lower() for r in con.execute("select column_name from information_schema.columns where table_schema='raw' and table_name='trips'").fetchall()}
    for c in cols:
        if c.lower() not in have:
            # schema drift: a new column in a later month becomes a new nullable column
            con.execute(f'alter table raw.trips add column "{c}" varchar')
            have.add(c.lower())
    con.execute("insert into raw.trips by name select *, ? as _source_file, ? as _loaded_at from _incoming", [path.name, loaded_at])
    n = con.execute("select count(*) from _incoming").fetchone()[0]
    con.execute("insert into raw.load_log values (?, 'trips', ?, ?, ?)", [path.name, n, ",".join(cols), loaded_at])
    con.execute("drop table _incoming")
    return n


def load_json_doc(con, path: Path, table: str, loaded_at: dt.datetime) -> int:
    """store a json document as one row, staging models pull fields out of it"""
    con.execute(f"create or replace table raw.{table} (payload json, _source_file varchar, _loaded_at timestamp)")
    con.execute(f"insert into raw.{table} values (?::json, ?, ?)", [path.read_text(), path.name, loaded_at])
    con.execute("delete from raw.load_log where source_file = ?", [path.name])
    con.execute("insert into raw.load_log values (?, ?, 1, 'payload', ?)", [path.name, table, loaded_at])
    return 1


def load_all(src: Path, db_path: str, replace: bool = False, months: list[str] | None = None) -> dict:
    """load every trip file not loaded yet, plus the station and weather json, returns rows per file"""
    loaded_at = dt.datetime.now().replace(microsecond=0)
    con = duckdb.connect(db_path)
    try:
        if replace:
            con.execute("drop schema if exists raw cascade")
        ensure_schema(con)
        done = loaded_files(con)
        report = {}
        for p in trip_files(src):
            if months and TRIP_FILE.match(p.name).group(1) not in months:
                continue
            if p.name in done:
                report[p.name] = 0  # already in raw, skipping keeps reruns idempotent
                continue
            report[p.name] = load_trip_file(con, p, loaded_at)
        for name, table in [("station_information.json", "stations"), ("weather_daily.json", "weather_daily")]:
            if (src / name).exists():
                report[name] = load_json_doc(con, src / name, table, loaded_at)
        return report
    finally:
        con.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", default="data/sample", type=Path, help="folder with trip files and json")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--replace", action="store_true", help="drop the raw schema first")
    ap.add_argument("--months", nargs="*", help="only these yyyymm months")
    args = ap.parse_args(argv)
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    for name, n in load_all(args.src, args.db, args.replace, args.months).items():
        print(f"{n:>10,} {name}")


if __name__ == "__main__":
    main()
