"""incremental fct_trips must end up identical to a full refresh on the real extract"""

from pathlib import Path

from conftest import Warehouse
from pipeline.run import run_pipeline

SAMPLE = Path("data/sample")
FACT = "select ride_id, started_at, duration_seconds, start_station_code, source_file from marts.fct_trips order by ride_id"


def test_month_by_month_equals_full_refresh(tmp_path):
    full = tmp_path / "full.duckdb"
    run_pipeline(SAMPLE, str(full), full_refresh=True, target_path=tmp_path / "t1")

    inc = tmp_path / "inc.duckdb"
    run_pipeline(SAMPLE, str(inc), full_refresh=True, months=["202405"], target_path=tmp_path / "t2")
    w = Warehouse(inc)
    may_rows = w.q("select count(*) from marts.fct_trips")[0][0]
    # second run adds june only
    run_pipeline(SAMPLE, str(inc), months=["202405", "202406"], target_path=tmp_path / "t2")
    after_june = w.q("select source_file, count(*) from marts.fct_trips group by 1 order by 1")
    assert after_june[0] == ("202405-baywheels-tripdata.csv.gz", may_rows)

    # third run with no new file changes nothing
    run_pipeline(SAMPLE, str(inc), target_path=tmp_path / "t2")
    assert w.q("select count(*), count(distinct ride_id) from marts.fct_trips")[0] == (
        sum(n for _, n in after_june), sum(n for _, n in after_june))

    assert Warehouse(inc).q(FACT) == Warehouse(full).q(FACT)


def test_month_end_rides_published_twice_are_rejected_once(tmp_path):
    # rides that cross midnight on may 31 appear in both the may and june files, the june copy is the duplicate
    db = tmp_path / "w.duckdb"
    run_pipeline(SAMPLE, str(db), full_refresh=True, target_path=tmp_path / "t")
    w = Warehouse(db)
    dups = w.q("""select r.ride_id, r.source_file, f.source_file from marts.trip_rejects r
                  join marts.fct_trips f using (ride_id) where r.reject_reason = 'duplicate_ride_id'""")
    assert dups, "expected at least one cross-month duplicate in the extract"
    assert all(rej == "202406-baywheels-tripdata.csv.gz" and kept == "202405-baywheels-tripdata.csv.gz" for _, rej, kept in dups)
