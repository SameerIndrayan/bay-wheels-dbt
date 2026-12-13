import gzip
import json
import zipfile

import duckdb

from extract import load_raw

HDR = "ride_id,rideable_type,started_at\n"


def write_gz(path, text):
    path.write_bytes(gzip.compress(text.encode()))


def rows(db, sql):
    con = duckdb.connect(str(db))
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_trip_files_matches_zip_and_gz_only(tmp_path):
    for n in ["202405-baywheels-tripdata.csv.gz", "202406-baywheels-tripdata.csv.zip", "notes.txt", "manifest.json"]:
        (tmp_path / n).write_text("x")
    assert [p.name for p in load_raw.trip_files(tmp_path)] == [
        "202405-baywheels-tripdata.csv.gz", "202406-baywheels-tripdata.csv.zip"]


def test_loads_text_unchanged_with_source_file(tmp_path):
    write_gz(tmp_path / "202405-baywheels-tripdata.csv.gz", HDR + "A,classic_bike,2024-05-01 08:00:00.123\nB,electric_bike,\n")
    db = tmp_path / "w.duckdb"
    report = load_raw.load_all(tmp_path, str(db))
    assert report == {"202405-baywheels-tripdata.csv.gz": 2}
    got = rows(db, "select ride_id, started_at, _source_file from raw.trips order by ride_id")
    # the timestamp stays a string with its milliseconds, typing is dbt's job
    assert got == [("A", "2024-05-01 08:00:00.123", "202405-baywheels-tripdata.csv.gz"),
                   ("B", None, "202405-baywheels-tripdata.csv.gz")]


def test_zip_with_macosx_member_is_read(tmp_path):
    with zipfile.ZipFile(tmp_path / "202406-baywheels-tripdata.csv.zip", "w") as z:
        z.writestr("202406-baywheels-tripdata.csv", HDR + "C,classic_bike,2024-06-01 09:00:00\n")
        z.writestr("__MACOSX/._202406-baywheels-tripdata.csv", "\x00\x05junk")
    db = tmp_path / "w.duckdb"
    assert load_raw.load_all(tmp_path, str(db)) == {"202406-baywheels-tripdata.csv.zip": 1}


def test_new_column_in_later_month_is_added(tmp_path):
    write_gz(tmp_path / "202405-baywheels-tripdata.csv.gz", HDR + "A,classic_bike,2024-05-01 08:00:00\n")
    write_gz(tmp_path / "202406-baywheels-tripdata.csv.gz",
             "ride_id,started_at,rideable_type,bike_share_for_all_trip\nB,2024-06-01 08:00:00,classic_bike,Y\n")
    db = tmp_path / "w.duckdb"
    load_raw.load_all(tmp_path, str(db))
    got = rows(db, "select ride_id, rideable_type, bike_share_for_all_trip from raw.trips order by ride_id")
    # columns are matched by name, so a reordered header still lands in the right place
    assert got == [("A", "classic_bike", None), ("B", "classic_bike", "Y")]


def test_rerun_skips_loaded_months(tmp_path):
    write_gz(tmp_path / "202405-baywheels-tripdata.csv.gz", HDR + "A,classic_bike,x\n")
    db = tmp_path / "w.duckdb"
    load_raw.load_all(tmp_path, str(db))
    write_gz(tmp_path / "202406-baywheels-tripdata.csv.gz", HDR + "B,classic_bike,y\nC,classic_bike,z\n")
    report = load_raw.load_all(tmp_path, str(db))
    assert report == {"202405-baywheels-tripdata.csv.gz": 0, "202406-baywheels-tripdata.csv.gz": 2}
    assert rows(db, "select count(*) from raw.trips") == [(3,)]
    assert rows(db, "select source_file, row_count from raw.load_log order by 1") == [
        ("202405-baywheels-tripdata.csv.gz", 1), ("202406-baywheels-tripdata.csv.gz", 2)]


def test_months_filter_and_json_docs(tmp_path):
    write_gz(tmp_path / "202405-baywheels-tripdata.csv.gz", HDR + "A,classic_bike,x\n")
    write_gz(tmp_path / "202406-baywheels-tripdata.csv.gz", HDR + "B,classic_bike,y\n")
    (tmp_path / "station_information.json").write_text(json.dumps({"data": {"stations": [{"short_name": "SF-1"}]}}))
    db = tmp_path / "w.duckdb"
    report = load_raw.load_all(tmp_path, str(db), months=["202405"])
    assert report == {"202405-baywheels-tripdata.csv.gz": 1, "station_information.json": 1}
    assert rows(db, "select payload->>'$.data.stations[0].short_name' from raw.stations") == [("SF-1",)]


def test_real_extract_loads_every_row(tmp_path):
    db = tmp_path / "w.duckdb"
    report = load_raw.load_all(load_raw.Path("data/sample"), str(db))
    m = json.loads(open("data/sample/SAMPLE_MANIFEST.json").read())
    expected = {n["file"]: n["rows_kept"] for n in m["sampling"] if n["file"].endswith(".gz")}
    assert {k: v for k, v in report.items() if k.endswith(".gz")} == expected


def test_header_that_only_changes_case_lands_in_the_same_columns(tmp_path):
    write_gz(tmp_path / "202405-baywheels-tripdata.csv.gz", HDR + "A,classic_bike,2024-05-01 08:00:00\n")
    # same three columns written in upper case, duckdb names are case insensitive so this is not a new column
    write_gz(tmp_path / "202406-baywheels-tripdata.csv.gz", HDR.upper() + "B,electric_bike,2024-06-01 08:00:00\n")
    db = tmp_path / "w.duckdb"
    report = load_raw.load_all(tmp_path, str(db))
    assert report == {"202405-baywheels-tripdata.csv.gz": 1, "202406-baywheels-tripdata.csv.gz": 1}
    got = rows(db, "select ride_id, rideable_type, started_at from raw.trips order by ride_id")
    assert got == [("A", "classic_bike", "2024-05-01 08:00:00"), ("B", "electric_bike", "2024-06-01 08:00:00")]
    # no extra column was made for the upper case names, 3 trip columns plus _source_file and _loaded_at
    assert rows(db, "select count(*) from information_schema.columns where table_schema='raw' and table_name='trips'") == [(5,)]


def test_mixed_case_header_matches_old_columns_and_adds_new_one(tmp_path):
    write_gz(tmp_path / "202405-baywheels-tripdata.csv.gz", HDR + "A,classic_bike,x\n")
    write_gz(tmp_path / "202406-baywheels-tripdata.csv.gz", "Ride_Id,rideable_type,started_at,Is_Equity\nB,classic_bike,y,Y\n")
    db = tmp_path / "w.duckdb"
    load_raw.load_all(tmp_path, str(db))
    # the new column keeps the name as published, the old one is matched whatever its case
    assert rows(db, "select ride_id, is_equity from raw.trips order by ride_id") == [("A", None), ("B", "Y")]


def test_header_only_month_loads_zero_rows_and_is_logged(tmp_path):
    write_gz(tmp_path / "202405-baywheels-tripdata.csv.gz", HDR + "A,classic_bike,x\n")
    write_gz(tmp_path / "202406-baywheels-tripdata.csv.gz", HDR)
    db = tmp_path / "w.duckdb"
    report = load_raw.load_all(tmp_path, str(db))
    assert report == {"202405-baywheels-tripdata.csv.gz": 1, "202406-baywheels-tripdata.csv.gz": 0}
    # logged with 0 rows so a rerun skips it instead of loading it again
    assert rows(db, "select row_count from raw.load_log where source_file like '202406%'") == [(0,)]
