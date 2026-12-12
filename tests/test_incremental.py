"""incremental fct_trips and fct_station_hour must end up identical to a full refresh"""

from pathlib import Path

from conftest import Warehouse
from pipeline.run import run_pipeline

SAMPLE = Path("data/sample")
MONTH_EDGE = Path(__file__).parent / "fixtures" / "month_edge"
STATION_HOUR = """select station_code, hour_start::varchar, trips_out, trips_in, net_flow, source_months::varchar
                  from marts.fct_station_hour order by station_code, hour_start"""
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
    assert Warehouse(inc).q(STATION_HOUR) == Warehouse(full).q(STATION_HOUR)


def test_month_end_rides_published_twice_are_rejected_once(tmp_path):
    # rides that cross midnight on may 31 appear in both the may and june files, the june copy is the duplicate
    db = tmp_path / "w.duckdb"
    run_pipeline(SAMPLE, str(db), full_refresh=True, target_path=tmp_path / "t")
    w = Warehouse(db)
    dups = w.q("""select r.ride_id, r.source_file, f.source_file from marts.trip_rejects r
                  join marts.fct_trips f using (ride_id) where r.reject_reason = 'duplicate_ride_id'""")
    assert dups, "expected at least one cross-month duplicate in the extract"
    assert all(rej == "202406-baywheels-tripdata.csv.gz" and kept == "202405-baywheels-tripdata.csv.gz" for _, rej, kept in dups)


def test_station_hour_on_a_month_edge_equals_full_refresh(tmp_path):
    # j1 leaves ts-a 2024-01-31 23:50 and docks ts-b 2024-02-01 00:10 (january file)
    # f1 leaves ts-b 2024-02-01 00:20 (february file), so ts-b 00:00 on feb 1 gets counts from both files
    full = tmp_path / "full.duckdb"
    run_pipeline(MONTH_EDGE, str(full), full_refresh=True, target_path=tmp_path / "t1")

    inc = tmp_path / "inc.duckdb"
    run_pipeline(MONTH_EDGE, str(inc), full_refresh=True, months=["202401"], target_path=tmp_path / "t2")
    w = Warehouse(inc)
    edge = "select trips_out, trips_in, source_months::varchar from marts.fct_station_hour where station_code = 'TS-B' and hour_start = '2024-02-01 00:00'"
    # january alone, only j1 docking
    assert w.q(edge) == [(0, 1, "[2024-01-01]")]
    run_pipeline(MONTH_EDGE, str(inc), months=["202401", "202402"], target_path=tmp_path / "t2")
    # february added, the hour keeps j1 and gains f1 instead of being replaced by february alone
    assert w.q(edge) == [(1, 1, "[2024-01-01, 2024-02-01]")]
    run_pipeline(MONTH_EDGE, str(inc), target_path=tmp_path / "t2")

    assert w.q(STATION_HOUR) == Warehouse(full).q(STATION_HOUR) == [
        ("TS-A", "2024-01-31 10:00:00", 0, 1, 1, "[2024-01-01]"),
        ("TS-A", "2024-01-31 23:00:00", 1, 0, -1, "[2024-01-01]"),
        ("TS-A", "2024-02-01 00:00:00", 0, 1, 1, "[2024-02-01]"),
        ("TS-A", "2024-02-01 09:00:00", 1, 0, -1, "[2024-02-01]"),
        ("TS-B", "2024-01-31 10:00:00", 1, 0, -1, "[2024-01-01]"),
        ("TS-B", "2024-02-01 00:00:00", 1, 1, 0, "[2024-01-01, 2024-02-01]"),
        ("TS-B", "2024-02-01 09:00:00", 0, 1, 1, "[2024-02-01]"),
    ]
