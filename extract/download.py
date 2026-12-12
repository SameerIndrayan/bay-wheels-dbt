"""download the raw files and write a manifest with url, date, size and sha256"""

import argparse
import calendar
import datetime as dt
import hashlib
import json
from pathlib import Path

import requests

from extract.sources import LICENSES, STATION_INFO_URL, month_range, trip_url, weather_url

MANIFEST_NAME = "manifest.json"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(url: str, dest: Path, kind: str, session=None, today=None) -> dict:
    """download one url to dest and return its manifest entry, never raises on http errors"""
    session = session or requests.Session()
    retrieved = (today or dt.date.today()).isoformat()
    entry = {"kind": kind, "url": url, "file": dest.name, "retrieved_on": retrieved, "license": LICENSES[kind]}
    try:
        resp = session.get(url, timeout=120)
        resp.raise_for_status()
    except requests.RequestException as exc:
        # keep going, the manifest records the failure so the app can say the file is missing
        entry.update(status="failed", error=str(exc), bytes=0, sha256=None)
        return entry
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(resp.content)
    entry.update(status="ok", bytes=len(resp.content), sha256=sha256_bytes(resp.content))
    return entry


def write_manifest(entries: list[dict], out_dir: Path) -> Path:
    path = out_dir / MANIFEST_NAME
    old = {}
    if path.exists():
        # merge so a partial rerun does not wipe earlier entries
        old = {e["file"]: e for e in json.loads(path.read_text())["files"]}
    for e in entries:
        old[e["file"]] = e
    files = sorted(old.values(), key=lambda e: (e["kind"], e["file"]))
    path.write_text(json.dumps({"files": files}, indent=2) + "\n")
    return path


def download_all(first: str, last: str, out_dir: Path, session=None, today=None) -> list[dict]:
    entries = []
    for month in month_range(first, last):
        entries.append(fetch(trip_url(month), out_dir / f"{month}-baywheels-tripdata.csv.zip", "trips", session, today))
    entries.append(fetch(STATION_INFO_URL, out_dir / "station_information.json", "stations", session, today))
    start = f"{first[:4]}-{first[4:]}-01"
    last_day = calendar.monthrange(int(last[:4]), int(last[4:]))[1]  # last day of the final month
    end = f"{last[:4]}-{last[4:]}-{last_day:02d}"
    entries.append(fetch(weather_url(start, end), out_dir / "weather_daily.json", "weather", session, today))
    write_manifest(entries, out_dir)
    return entries


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--first", default="202401", help="first month yyyymm")
    ap.add_argument("--last", default="202412", help="last month yyyymm")
    ap.add_argument("--out", default="data/raw", type=Path)
    args = ap.parse_args(argv)
    entries = download_all(args.first, args.last, args.out)
    for e in entries:
        print(f"{e['status']:6} {e['bytes']:>12,} {e['file']}")
    failed = [e for e in entries if e["status"] != "ok"]
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
