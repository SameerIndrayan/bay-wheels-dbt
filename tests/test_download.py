import datetime as dt
import hashlib
import io
import json
import zipfile

import pytest
import requests

from extract import download
from extract.sources import month_range, trip_url, weather_url


class FakeResp:
    def __init__(self, content, status=200):
        self.content = content
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


class FakeSession:
    # serves bytes by url, anything unknown is a 404
    def __init__(self, files):
        self.files = files
        self.calls = []

    def get(self, url, timeout=None):
        self.calls.append(url)
        if url in self.files:
            return FakeResp(self.files[url])
        return FakeResp(b"", 404)


def tiny_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("202406-baywheels-tripdata.csv", "ride_id,rideable_type\nA1,classic_bike\n")
    return buf.getvalue()


def test_month_range_crosses_year():
    assert month_range("202411", "202502") == ["202411", "202412", "202501", "202502"]


def test_trip_url_rejects_bad_month():
    assert trip_url("202406").endswith("/202406-baywheels-tripdata.csv.zip")
    with pytest.raises(ValueError):
        trip_url("2024-06")


def test_weather_url_has_dates_and_timezone():
    url = weather_url("2024-06-01", "2024-06-30")
    assert "start_date=2024-06-01" in url and "end_date=2024-06-30" in url
    assert "timezone=America%2FLos_Angeles" in url


def test_fetch_records_hash_size_and_date(tmp_path):
    data = tiny_zip()
    url = trip_url("202406")
    entry = download.fetch(url, tmp_path / "x.zip", "trips", FakeSession({url: data}), dt.date(2026, 12, 11))
    assert entry["status"] == "ok"
    assert entry["bytes"] == len(data)
    assert entry["sha256"] == hashlib.sha256(data).hexdigest()
    assert entry["retrieved_on"] == "2026-12-11"
    assert (tmp_path / "x.zip").read_bytes() == data


def test_fetch_failure_is_recorded_not_raised(tmp_path):
    entry = download.fetch("https://example.invalid/nope.zip", tmp_path / "n.zip", "trips", FakeSession({}))
    assert entry["status"] == "failed"
    assert "404" in entry["error"]
    assert not (tmp_path / "n.zip").exists()


def test_download_all_writes_manifest_with_every_source(tmp_path):
    url = trip_url("202406")
    session = FakeSession({url: tiny_zip(), download.STATION_INFO_URL: b'{"data": {}}'})
    entries = download.download_all("202406", "202406", tmp_path, session, dt.date(2026, 12, 11))
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    kinds = {e["kind"]: e["status"] for e in manifest["files"]}
    # weather url was not served by the fake so it shows up as failed, the rest are ok
    assert kinds == {"trips": "ok", "stations": "ok", "weather": "failed"}
    assert len(entries) == 3
    # the weather request covers the whole month
    assert any("end_date=2024-06-30" in c for c in session.calls)


def test_manifest_merges_with_earlier_runs(tmp_path):
    a = {"kind": "trips", "file": "a.zip", "status": "ok"}
    b = {"kind": "trips", "file": "b.zip", "status": "ok"}
    download.write_manifest([a], tmp_path)
    download.write_manifest([b], tmp_path)
    files = json.loads((tmp_path / "manifest.json").read_text())["files"]
    assert [f["file"] for f in files] == ["a.zip", "b.zip"]
