"""cut a small, deterministic extract of the real files so tests and ci run offline"""

import argparse
import csv
import gzip
import hashlib
import io
import json
import zipfile
from pathlib import Path

KEEP_STATION_FIELDS = ["station_id", "short_name", "name", "lat", "lon", "capacity", "region_id"]


def keep_ride(ride_id: str, one_in: int) -> bool:
    # hash based so the same rides are picked on every run and every machine
    return int(hashlib.sha256(ride_id.encode()).hexdigest(), 16) % one_in == 0


def trip_csv_member(zf: zipfile.ZipFile) -> str:
    # the zips also carry a __MACOSX resource file, skip it
    names = [n for n in zf.namelist() if n.endswith(".csv") and not n.startswith("__MACOSX")]
    if len(names) != 1:
        raise ValueError(f"expected one csv in zip, found {names}")
    return names[0]


def sample_trip_zip(zip_path: Path, out_path: Path, one_in: int) -> dict:
    kept = total = 0
    with zipfile.ZipFile(zip_path) as zf, zf.open(trip_csv_member(zf)) as raw:
        lines = io.TextIOWrapper(raw, encoding="utf-8", newline="")
        header = next(lines)
        # mtime 0 and no stored filename so the gz bytes are the same on every rerun
        with open(out_path, "wb") as fh, gzip.GzipFile(filename="", fileobj=fh, mode="wb", mtime=0) as gz, \
                io.TextIOWrapper(gz, encoding="utf-8", newline="") as out:
            out.write(header)
            for line in lines:
                total += 1
                ride_id = next(csv.reader([line]))[0]  # first column is ride_id
                if keep_ride(ride_id, one_in):
                    out.write(line)  # copy the line byte for byte, no re-formatting
                    kept += 1
    return {"source": zip_path.name, "file": out_path.name, "rows_in_source": total, "rows_kept": kept, "one_in": one_in}


def trim_stations(src: Path, dest: Path) -> dict:
    doc = json.loads(src.read_text())
    stations = [{k: s.get(k) for k in KEEP_STATION_FIELDS} for s in doc["data"]["stations"]]
    dest.write_text(json.dumps({"last_updated": doc.get("last_updated"), "data": {"stations": stations}}, indent=1) + "\n")
    return {"source": src.name, "file": dest.name, "rows_in_source": len(stations), "rows_kept": len(stations)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw", default="data/raw", type=Path)
    ap.add_argument("--out", default="data/sample", type=Path)
    ap.add_argument("--months", nargs="+", default=["202405", "202406"])
    ap.add_argument("--one-in", type=int, default=50, help="keep about 1 ride in N")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    notes = []
    for m in args.months:
        notes.append(sample_trip_zip(args.raw / f"{m}-baywheels-tripdata.csv.zip", args.out / f"{m}-baywheels-tripdata.csv.gz", args.one_in))
    notes.append(trim_stations(args.raw / "station_information.json", args.out / "station_information.json"))
    (args.out / "weather_daily.json").write_text((args.raw / "weather_daily.json").read_text())
    notes.append({"source": "weather_daily.json", "file": "weather_daily.json", "copied": True})
    # carry the download manifest entries over so the extract keeps its provenance
    manifest = json.loads((args.raw / "manifest.json").read_text())
    used = {n["source"] for n in notes}
    provenance = [e for e in manifest["files"] if e["file"] in used]
    (args.out / "SAMPLE_MANIFEST.json").write_text(json.dumps({"sampling": notes, "sources": provenance}, indent=2) + "\n")
    for n in notes:
        print(n)


if __name__ == "__main__":
    main()
