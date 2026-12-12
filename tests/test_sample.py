import gzip
import io
import json
import zipfile

import pytest

from extract import sample

HEADER = '"ride_id","rideable_type"\r\n'


def make_zip(path, rows):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("202406-baywheels-tripdata.csv", HEADER + "".join(f'"{r}","classic_bike"\r\n' for r in rows))
        z.writestr("__MACOSX/._202406-baywheels-tripdata.csv", "junk")


def test_keep_ride_is_deterministic_and_close_to_rate():
    ids = [f"R{i}" for i in range(20000)]
    kept = [i for i in ids if sample.keep_ride(i, 50)]
    assert kept == [i for i in ids if sample.keep_ride(i, 50)]
    # 20000 / 50 = 400 expected, hash should land within 20 percent
    assert 320 < len(kept) < 480


def test_macosx_member_is_skipped(tmp_path):
    make_zip(tmp_path / "a.zip", ["X"])
    with zipfile.ZipFile(tmp_path / "a.zip") as zf:
        assert sample.trip_csv_member(zf) == "202406-baywheels-tripdata.csv"


def test_two_csvs_in_zip_is_an_error(tmp_path):
    with zipfile.ZipFile(tmp_path / "b.zip", "w") as z:
        z.writestr("a.csv", "x")
        z.writestr("b.csv", "y")
    with zipfile.ZipFile(tmp_path / "b.zip") as zf, pytest.raises(ValueError):
        sample.trip_csv_member(zf)


def test_sample_copies_lines_verbatim(tmp_path):
    rows = [f"R{i}" for i in range(500)]
    make_zip(tmp_path / "t.zip", rows)
    note = sample.sample_trip_zip(tmp_path / "t.zip", tmp_path / "t.csv.gz", 10)
    text = gzip.decompress((tmp_path / "t.csv.gz").read_bytes()).decode()
    lines = text.split("\r\n")
    assert lines[0] + "\r\n" == HEADER
    expected = [r for r in rows if sample.keep_ride(r, 10)]
    assert lines[1:-1] == [f'"{r}","classic_bike"' for r in expected]
    assert note["rows_in_source"] == 500 and note["rows_kept"] == len(expected)


def test_sample_bytes_are_reproducible(tmp_path):
    make_zip(tmp_path / "t.zip", [f"R{i}" for i in range(100)])
    sample.sample_trip_zip(tmp_path / "t.zip", tmp_path / "1.gz", 5)
    sample.sample_trip_zip(tmp_path / "t.zip", tmp_path / "2.gz", 5)
    assert (tmp_path / "1.gz").read_bytes() == (tmp_path / "2.gz").read_bytes()


def test_committed_extract_matches_its_manifest():
    # the real extract in the repo must agree with the counts it claims
    m = json.loads(open("data/sample/SAMPLE_MANIFEST.json").read())
    for note in m["sampling"]:
        if note["file"].endswith(".csv.gz"):
            with gzip.open(f"data/sample/{note['file']}", "rt", newline="") as f:
                n = sum(1 for _ in f) - 1  # minus header
            assert n == note["rows_kept"]
    assert {s["kind"] for s in m["sources"]} == {"trips", "stations", "weather"}
