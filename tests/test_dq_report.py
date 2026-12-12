"""checks quality/dq_report.py against the hand written fixture (tests/fixtures/README.md) and a hand made two month warehouse"""

import duckdb

from quality import dq_report


def test_counts_on_fixture(mini):
    d = dq_report.collect(mini.path)
    assert (d["raw_rows"], d["fct_rows"], d["rejected_rows"], d["unexplained_rows"]) == (22, 6, 16, 0)
    assert d["by_reason"]["under_60_seconds"] == 3  # s1 s2 and p1
    assert sum(d["by_reason"].values()) == 16
    assert list(d["by_reason"])[0] == "under_60_seconds"  # biggest reason first
    assert d["by_month"] == [{"month": "2024-01", "source_file": "202401-baywheels-tripdata.csv",
                              "raw_rows": 22, "fct_rows": 6, "rejected_rows": 16}]


def test_examples_on_fixture(mini):
    ex = dq_report.collect(mini.path)["examples"]
    assert ex["under_60_seconds"]["ride_id"] == "S1"  # s1 and s2 both start 12:00, ride id breaks the tie
    assert ex["outside_bay_area"]["ride_id"] == "O1"
    assert ex["missing_timestamp"]["ride_id"] == "T1"  # t2 has no start time so it sorts last
    assert ex["missing_ride_id"]["ride_id"] is None


def test_markdown_on_fixture(mini):
    md = dq_report.render(dq_report.collect(mini.path))
    assert "raw rows 22 = fct_trips 6 + rejected 16 + unexplained 0 (72.727% of raw rejected)" in md  # 16 / 22
    assert "| under_60_seconds | 3 | 13.636 | 18.750 |" in md  # 3 / 22 and 3 / 16
    assert "| 2024-01 | 22 | 6 | 16 | 72.727 | 0 |" in md
    assert "| missing_ride_id | (blank) |" in md
    assert "plain csv files" in md


def two_month_warehouse(path):
    # just the three tables the report reads, counts picked by hand
    con = duckdb.connect(str(path))
    con.execute("create schema raw; create schema marts")
    con.execute("create table raw.load_log (source_file varchar, kind varchar, row_count bigint)")
    con.execute("""insert into raw.load_log values
        ('202401-baywheels-tripdata.csv.zip', 'trips', 10),
        ('202402-baywheels-tripdata.csv.zip', 'trips', 4000000),
        ('station_information.json', 'stations', 1)""")
    con.execute("create table marts.fct_trips (ride_id varchar, source_file varchar)")
    con.execute("insert into marts.fct_trips select 'a' || i, '202401-baywheels-tripdata.csv.zip' from range(7) t(i)")
    con.execute("insert into marts.fct_trips select 'b' || i, '202402-baywheels-tripdata.csv.zip' from range(3999998) t(i)")
    con.execute("""create table marts.trip_rejects (ride_id varchar, reject_reason varchar, source_file varchar,
                   started_at timestamp, ended_at timestamp, duration_seconds double)""")
    con.execute("""insert into marts.trip_rejects values
        ('x1', 'under_60_seconds', '202401-baywheels-tripdata.csv.zip', '2024-01-05 10:00', '2024-01-05 10:00:20', 20),
        ('x2', 'under_60_seconds', '202401-baywheels-tripdata.csv.zip', '2024-01-03 09:00', '2024-01-03 09:00:10', 10),
        ('x3', 'over_24_hours',    '202401-baywheels-tripdata.csv.zip', '2024-01-01 00:00', '2024-01-02 01:00', 90000),
        ('y1', 'under_60_seconds', '202402-baywheels-tripdata.csv.zip', '2024-02-01 08:00', '2024-02-01 08:00:30', 30),
        ('y2', 'duplicate_ride_id','202402-baywheels-tripdata.csv.zip', '2024-01-31 23:50', '2024-02-01 00:10', 1200)""")
    # x1 and y1 are also same station round trips, x1 also left the box, so 5 lines give 8 rule rows
    con.execute("""create table marts.trip_rule_failures (ride_id varchar, source_file varchar, failed_rule varchar,
                   rule_order int, reject_reason varchar, is_first_reason boolean, rules_failed int)""")
    con.execute("""insert into marts.trip_rule_failures values
        ('x1', '202401-baywheels-tripdata.csv.zip', 'under_60_seconds',         6, 'under_60_seconds', true,  3),
        ('x1', '202401-baywheels-tripdata.csv.zip', 'outside_bay_area',         9, 'under_60_seconds', false, 3),
        ('x1', '202401-baywheels-tripdata.csv.zip', 'same_station_under_2_min', 10, 'under_60_seconds', false, 3),
        ('x2', '202401-baywheels-tripdata.csv.zip', 'under_60_seconds',         6, 'under_60_seconds', true,  1),
        ('x3', '202401-baywheels-tripdata.csv.zip', 'over_24_hours',            5, 'over_24_hours',    true,  1),
        ('y1', '202402-baywheels-tripdata.csv.zip', 'under_60_seconds',         6, 'under_60_seconds', true,  2),
        ('y1', '202402-baywheels-tripdata.csv.zip', 'same_station_under_2_min', 10, 'under_60_seconds', false, 2),
        ('y2', '202402-baywheels-tripdata.csv.zip', 'duplicate_ride_id',        2, 'duplicate_ride_id', true, 1)""")
    con.close()


def test_two_months_split_and_zero_cells(tmp_path):
    db = tmp_path / "two.duckdb"
    two_month_warehouse(db)
    d = dq_report.collect(db)
    # 10 + 4,000,000 raw, 7 + 3,999,998 kept, 5 rejected, the json row in load_log is not a trip file
    assert (d["raw_rows"], d["fct_rows"], d["rejected_rows"], d["unexplained_rows"]) == (4000010, 4000005, 5, 0)
    assert d["by_reason"] == {"under_60_seconds": 3, "duplicate_ride_id": 1, "over_24_hours": 1}
    assert [(m["month"], m["raw_rows"], m["rejected_rows"]) for m in d["by_month"]] == [("2024-01", 10, 3), ("2024-02", 4000000, 2)]
    assert d["examples"]["under_60_seconds"]["ride_id"] == "x2"  # earliest start in the first file
    md = dq_report.render(d)
    assert "| 2024-01 | 10 | 7 | 3 | 30.000 | 0 |" in md
    assert "| 2024-02 | 4,000,000 | 3,999,998 | 2 | <0.001 | 0 |" in md  # 2 / 4m is 0.00005 percent
    # columns are reasons in the by reason order: under_60_seconds, duplicate_ride_id, over_24_hours
    assert "| 2024-01 | 2 | 0 | 1 |" in md
    assert "| 2024-02 | 1 | 1 | 0 |" in md
    assert "the full monthly files (data/raw)" in md


def test_every_rule_view_on_fixture(mini):
    d = dq_report.collect(mini.path)
    # p1 is the only row with two rules, it is counted as under_60_seconds first and also as outside_bay_area
    assert d["by_rule"]["outside_bay_area"] == {"rows": 3, "first_reason": 2}  # o1 o2 first, p1 hidden
    assert d["by_rule"]["under_60_seconds"] == {"rows": 3, "first_reason": 3}  # s1 s2 p1
    assert d["multi_rule_rows"] == 1
    assert d["overlap"] == [{"counted_under": "under_60_seconds", "also_breaks": "outside_bay_area", "rows": 1}]
    md = dq_report.render(d)
    assert "1 of 16 rejected rows break more than one rule, 17 rule failures in all." in md
    assert "| outside_bay_area | 3 | 13.636 | 2 | 1 |" in md  # 3 / 22
    assert "| under_60_seconds | outside_bay_area | 1 |" in md
    # the first reason table is still there next to it
    assert "| outside_bay_area | 2 | 9.091 | 12.500 |" in md


def test_every_rule_view_two_months(tmp_path):
    db = tmp_path / "two.duckdb"
    two_month_warehouse(db)
    d = dq_report.collect(db)
    # under_60_seconds 3 rows all first, same_station 2 rows both hidden, then ties broken by check order
    assert d["by_rule"] == {
        "under_60_seconds": {"rows": 3, "first_reason": 3},
        "same_station_under_2_min": {"rows": 2, "first_reason": 0},
        "duplicate_ride_id": {"rows": 1, "first_reason": 1},
        "over_24_hours": {"rows": 1, "first_reason": 1},
        "outside_bay_area": {"rows": 1, "first_reason": 0},
    }
    assert d["multi_rule_rows"] == 2  # x1 and y1
    md = dq_report.render(d)
    assert "2 of 5 rejected rows break more than one rule, 8 rule failures in all." in md
    assert "| same_station_under_2_min | 2 | <0.001 | 0 | 2 |" in md  # 2 / 4,000,010
    assert "| under_60_seconds | same_station_under_2_min | 2 |" in md
    assert "| under_60_seconds | outside_bay_area | 1 |" in md


def test_no_overlap_table_when_nothing_overlaps(tmp_path):
    db = tmp_path / "flat.duckdb"
    two_month_warehouse(db)
    con = duckdb.connect(str(db))
    con.execute("delete from marts.trip_rule_failures where not is_first_reason")
    con.execute("update marts.trip_rule_failures set rules_failed = 1")
    con.close()
    md = dq_report.render(dq_report.collect(db))
    assert "0 of 5 rejected rows break more than one rule, 5 rule failures in all." in md
    assert "Where the overlap is" not in md


def test_unexplained_rows_show_up(tmp_path):
    db = tmp_path / "gap.duckdb"
    two_month_warehouse(db)
    con = duckdb.connect(str(db))
    con.execute("delete from marts.fct_trips where ride_id = 'a0'")  # one raw row now has nowhere to go
    con.close()
    d = dq_report.collect(db)
    assert d["unexplained_rows"] == 1
    assert "| 2024-01 | 10 | 6 | 3 | 30.000 | 1 |" in dq_report.render(d)


def test_pct():
    assert dq_report.pct(3, 22) == "13.636"
    assert dq_report.pct(0, 22) == "0.000"
    assert dq_report.pct(1, 3353269) == "<0.001"
    assert dq_report.pct(1, 0) == "n/a"


def test_main_writes_the_file(mini, tmp_path):
    out = tmp_path / "docs" / "dq.md"
    dq_report.main(["--db", str(mini.path), "--out", str(out)])
    assert out.read_text().startswith("# Data-quality report")
