# Data

All inputs are public. `python -m extract.download` fetches them into `data/raw/` (not committed) and writes `data/raw/manifest.json` with the URL, retrieval date, byte size and sha256 of every file. `python -m extract.sample` then cuts the small extract in `data/sample/` that is committed so tests and CI run without network.

| Source | URL | Licence | Retrieved |
|---|---|---|---|
| Bay Wheels monthly trip files, Jan to Dec 2024 | `https://s3.amazonaws.com/baywheels-data/YYYYMM-baywheels-tripdata.csv.zip` (index: https://s3.amazonaws.com/baywheels-data/index.html) | Bay Wheels System Data License Agreement, https://www.lyft.com/bikes/bay-wheels/system-data | 2026-12-11 |
| Bay Wheels GBFS station_information | https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json | Bay Wheels System Data License Agreement (GBFS open feed) | 2026-12-11 |
| Open-Meteo historical daily weather, San Francisco (37.7749, -122.4194), 2024-01-01 to 2024-12-31 | https://archive-api.open-meteo.com/v1/archive (full query in `extract/sources.py`) | CC BY 4.0, Open-Meteo | 2026-12-11 |

The trip data is published by Lyft for Bay Wheels under the licence above. This project is not affiliated with Lyft, Bay Wheels or the Metropolitan Transportation Commission, and nothing here is anyone's internal data.

## What is in a trip file

One row per ride: `ride_id, rideable_type, started_at, ended_at, start_station_name, start_station_id, end_station_name, end_station_id, start_lat, start_lng, end_lat, end_lng, member_casual`. Timestamps are local time without a zone. Station ids are short codes such as `SF-G10-2`. There is no rider id, so a rider cannot be followed across rides. Each zip also contains a `__MACOSX/` resource file that the loader skips.

All twelve 2024 files have the same header. Older years use a different layout (for example `duration_sec` and `bike_id`), which is why the loader matches columns by name rather than by position.

## The committed extract (`data/sample/`)

| File | What it is |
|---|---|
| `202405-baywheels-tripdata.csv.gz` | 5,786 of 296,466 real May 2024 rides |
| `202406-baywheels-tripdata.csv.gz` | 6,106 of 303,100 real June 2024 rides |
| `station_information.json` | the 660 stations in the GBFS feed, trimmed to id, short code, name, lat, lon, capacity, region |
| `weather_daily.json` | the full 2024 Open-Meteo response |
| `SAMPLE_MANIFEST.json` | the counts above plus the download manifest entries (URL, date, sha256) |

A ride is kept when `sha256(ride_id) mod 50 == 0`. That rule is deterministic, so the same rides are picked on every machine, and the lines are copied byte for byte from the original file. Because it is a sample, any counts computed on it are about 1/50 of the real totals and station-level numbers are noisy. Results reported in the README say which input they came from.

## Synthetic data

`tests/fixtures/` holds a handful of hand-written trips used to check each cleaning rule against a known answer. Those rows are made up and are never mixed into the real data or the reported results.
