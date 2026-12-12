"""incremental int_trips_validated, fct_trips and fct_station_hour must end up identical to a full refresh"""

from pathlib import Path

import duckdb
import pytest

from conftest import Warehouse
from pipeline.run import run_pipeline

SAMPLE = Path("data/sample")
MONTH_EDGE = Path(__file__).parent / "fixtures" / "month_edge"
STATION_HOUR = """select station_code, hour_start::varchar, trips_out, trips_in, net_flow, source_months::varchar
                  from marts.fct_station_hour order by station_code, hour_start"""
FACT = "select ride_id, started_at, duration_seconds, start_station_code, source_file from marts.fct_trips order by ride_id"
# every column the validation step computes, so a wrong copy number or flag on an incremental run shows up
VALIDATED = """select ride_id, source_file, started_at::varchar, ride_id_copy, reject_reason, rules_failed,
                      fails_duplicate_ride_id, is_dockless_start, is_dockless_end
               from intermediate.int_trips_validated order by source_file, ride_id, started_at, ride_id_copy"""
REJECTS = "select ride_id, reject_reason, source_file from marts.trip_rejects order by source_file, ride_id, reject_reason"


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
    # the validation table is built a month at a time too and must match row for row, duplicates included
    assert Warehouse(inc).q(VALIDATED) == Warehouse(full).q(VALIDATED)
    assert Warehouse(inc).q(REJECTS) == Warehouse(full).q(REJECTS)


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
    # the february file publishes j1 again with milliseconds, that copy is rejected so it adds no station hour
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


VALIDATED_EDGE = """select ride_id, source_file, ride_id_copy, reject_reason, rules_failed
                    from intermediate.int_trips_validated order by source_file, ride_id"""


def test_new_month_duplicate_is_found_from_the_earlier_file(tmp_path):
    # january alone, j1 is the first copy and clean
    db = tmp_path / "w.duckdb"
    run_pipeline(MONTH_EDGE, str(db), full_refresh=True, months=["202401"], target_path=tmp_path / "t")
    w = Warehouse(db)
    jan = "202401-baywheels-tripdata.csv"
    feb = "202402-baywheels-tripdata.csv"
    assert w.q(VALIDATED_EDGE) == [("J1", jan, 1, None, 0), ("J2", jan, 1, None, 0)]
    # february added, its j1 copy only exists in the table from january so the lookup has to find it there
    run_pipeline(MONTH_EDGE, str(db), months=["202401", "202402"], target_path=tmp_path / "t")
    assert w.q(VALIDATED_EDGE) == [
        ("J1", jan, 1, None, 0),
        ("J2", jan, 1, None, 0),
        ("F1", feb, 1, None, 0),
        ("F2", feb, 1, None, 0),
        ("J1", feb, 2, "duplicate_ride_id", 1),  # second copy, breaks only the duplicate rule
    ]
    assert w.q("select ride_id, source_file from marts.trip_rejects") == [("J1", feb)]
    assert w.q("select ride_id, source_file from marts.fct_trips order by ride_id") == [
        ("F1", feb), ("F2", feb), ("J1", jan), ("J2", jan)]


def test_incremental_run_does_not_revalidate_earlier_months(tmp_path):
    # build january, then break j2 in raw, a full rescan would now reject it but an incremental run must not look
    db = tmp_path / "w.duckdb"
    run_pipeline(MONTH_EDGE, str(db), full_refresh=True, months=["202401"], target_path=tmp_path / "t")
    con = duckdb.connect(str(db))
    con.execute("update raw.trips set member_casual = 'tourist' where ride_id = 'J2'")
    con.close()
    run_pipeline(MONTH_EDGE, str(db), months=["202401", "202402"], target_path=tmp_path / "t")
    w = Warehouse(db)
    # j2 keeps the result from the january run, only the february rows were validated
    assert w.q("select reject_reason from intermediate.int_trips_validated where ride_id = 'J2'") == [(None,)]
    assert w.q("select count(*) from intermediate.int_trips_validated where source_file like '202402%'") == [(3,)]


def test_month_loaded_out_of_order_asks_for_full_refresh(tmp_path):
    # february first then january, the january j1 should win but february already kept its copy
    db = tmp_path / "w.duckdb"
    run_pipeline(MONTH_EDGE, str(db), full_refresh=True, months=["202402"], target_path=tmp_path / "t")
    with pytest.raises(RuntimeError, match="full-refresh"):
        run_pipeline(MONTH_EDGE, str(db), months=["202401", "202402"], target_path=tmp_path / "t")
    # a full refresh puts it right, the february copy of j1 is the one rejected
    run_pipeline(MONTH_EDGE, str(db), full_refresh=True, target_path=tmp_path / "t")
    assert Warehouse(db).q("select ride_id, source_file from marts.trip_rejects") == [("J1", "202402-baywheels-tripdata.csv")]
