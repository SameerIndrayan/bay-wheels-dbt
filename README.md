# bay-wheels-dbt

A dbt project on DuckDB that loads the public Bay Wheels bike-share trip files for 2024, cleans them with stated rules, and models them into a tested star schema. A small Streamlit page with Plotly charts shows the results and the SQL behind each number.

![Streamlit page built from the full 2024 files](docs/img/app_overview.png)

## Problem

The monthly Bay Wheels trip files are public, but they are not ready to analyse. Some rides last a few seconds, some last more than a day, a few end before they start, dockless rides have no station id, and rides that cross midnight at the end of a month are published in both monthly files. Anyone who counts trips per station straight from the CSVs gets numbers that are off by an amount they cannot state.

This project answers "how many rides, from where, and how many rows were thrown away and why" in a way that can be checked: every raw row ends up either in the fact table or in a rejects table with one reason, and a dbt test fails if the two do not add back up to the raw count.

## Approach

ELT, in three steps:

1. **Extract** (`extract/download.py`): download the twelve 2024 trip zips from the public S3 bucket, the GBFS station feed and Open-Meteo daily weather for San Francisco. A `manifest.json` records URL, retrieval date, size and sha256 for each file. See [docs/DATA.md](docs/DATA.md).
2. **Load** (`extract/load_raw.py`): copy every file unchanged into the DuckDB `raw` schema. Trip columns stay text, columns are matched by name so a month with a new or reordered column still loads, and a `load_log` table records rows per file. Reruns skip files already loaded.
3. **Transform** (dbt, `warehouse/`):
   - `staging`: types, names, timestamps parsed; JSON documents unnested into rows.
   - `intermediate`: `int_trips_validated` gives each row one boolean per cleaning rule, a single `reject_reason` (the first rule it fails in a fixed order) and `rules_failed`, how many rules it fails. Duplicate ride ids are found with `ROW_NUMBER() OVER (PARTITION BY ride_id ...)`. `int_station_hourly_flows` counts clean trips out and in per station, clock hour and source month.
   - `marts`: `fct_trips` (incremental, one source month at a time), `fct_station_hour` (trips out, trips in and net flow per station and clock hour, also incremental by source month), `trip_rejects`, `trip_rule_failures` (every rule a rejected row fails, one row per row and rule), `dim_station`, `dim_date`, `dim_time_of_day` (hour, part of day, commute peak), `dim_weather_day` (daily weather, rain day over 2 mm), `dim_rider_type`, `dim_bike_type`, and the first analysis, `mart_station_demand` (RANK, share, running share with `SUM() OVER`, NTILE quartiles).

Tests: dbt generic tests (unique, not_null, relationships, accepted_values), singular tests for impossible trips (bad durations, end before start, points outside the Bay Area box, instant round trips), a reconciliation test, and pytest checks against a hand-written fixture whose expected outputs are worked out on paper in [tests/fixtures/README.md](tests/fixtures/README.md).

## Architecture

```mermaid
flowchart LR
    S3[(Bay Wheels S3<br/>monthly trip zips)] --> DL[extract/download.py<br/>manifest.json]
    GBFS[(GBFS station feed)] --> DL
    OM[(Open-Meteo daily weather)] --> DL
    DL --> LR[extract/load_raw.py]
    LR --> RAW[(DuckDB raw schema<br/>trips, stations, weather_daily, load_log)]
    RAW --> STG[staging views<br/>stg_trips, stg_stations, stg_weather]
    STG --> INT[int_trips_validated<br/>one flag per rule + reject_reason]
    INT --> FCT[fct_trips<br/>incremental]
    INT --> REJ[trip_rejects]
    INT --> RF[trip_rule_failures]
    FCT --> FLOW[int_station_hourly_flows]
    FLOW --> FSH[fct_station_hour<br/>incremental]
    STG --> DIMS[dim_station, dim_date, dim_time_of_day,<br/>dim_weather_day, dim_rider_type, dim_bike_type]
    FCT --> DEM[mart_station_demand]
    DIMS --> DEM
    FCT --> APP[Streamlit + Plotly page]
    REJ --> APP
    DEM --> APP
```

Star schema: `fct_trips` has one row per clean ride and foreign keys `start_date -> dim_date` and `dim_weather_day`, `start_hour -> dim_time_of_day`, `start_station_code` and `end_station_code -> dim_station`, `rider_type -> dim_rider_type`, `bike_type -> dim_bike_type`. Every key is checked with a dbt `relationships` test. `fct_station_hour` is a second fact at a coarser grain, one row per station and clock hour, with `station_code -> dim_station`, `flow_date -> dim_date` and `hour_of_day -> dim_time_of_day`.

## Results

Produced by `python -m bench.benchmark --src data/raw --out bench/results_2024_full.json` after `python -m extract.download` (files retrieved 2026-12-11). Machine: Darwin arm64, Python 3.12.14, DuckDB 2.0.1. Full output: [bench/results_2024_full.json](bench/results_2024_full.json).

| What | 2024, all 12 files |
|---|---|
| Raw rows loaded | 3,353,269 |
| Rows in `fct_trips` | 3,297,278 |
| Rows rejected | 55,991 (1.67%) |
| Unexplained rows (raw - fact - rejected) | 0 |
| dbt tests passing on the full build | 85 of 85 |
| Mart columns with a description | 92 of 92 |
| Dockless starts kept (no station id, flagged not rejected) | 163,140 |

Rejected rows by reason (first failing rule):

| Reason | Rows | % of raw |
|---|---|---|
| under_60_seconds | 44,133 | 1.316 |
| same_station_under_2_min | 10,878 | 0.324 |
| over_24_hours | 891 | 0.027 |
| duplicate_ride_id | 44 | 0.001 |
| end_before_start | 39 | 0.001 |
| missing_end_location | 3 | <0.001 |
| outside_bay_area | 2 | <0.001 |
| unknown_bike_type | 1 | <0.001 |

The table above counts each row once, under the first rule it fails. Many rows fail more than one: 32,230 of the 55,991 rejected rows break two or more rules (88,224 rule failures in all). `trip_rule_failures` has one row per row and rule, so the overlap can be counted:

| Rule | Rows breaking it | Counted as first reason | Hidden by an earlier rule |
|---|---|---|---|
| under_60_seconds | 44,133 | 44,133 | 0 |
| same_station_under_2_min | 42,244 | 10,878 | 31,366 |
| over_24_hours | 893 | 891 | 2 |
| missing_end_location | 859 | 3 | 856 |
| unknown_bike_type | 8 | 1 | 7 |
| outside_bay_area | 4 | 2 | 2 |

So most quick same-station returns are also under a minute, and 854 of the rides over 24 hours also have no end location, which fits bikes that were never docked rather than long rides. duplicate_ride_id (44) and end_before_start (39) have no rows hidden by an earlier rule.

[docs/dq_report.md](docs/dq_report.md), written by `python -m quality.dq_report`, splits these by source month and shows one real example row per reason. The reject share is 2.3% to 3.0% per file from January to May and 1.0% to 1.3% from June on; most of that drop is under_60_seconds (5,941 rows in May, 2,520 in June).

Run times (seconds, one run each, so treat them as rough):

| Step | Seconds |
|---|---|
| Load all 12 files into raw | 4.69 |
| `dbt build --full-refresh` (models + 85 tests) | 5.62 |
| Load one new month (December) | 0.80 |
| `dbt build` incremental, one new month (216,360 trips and 137,242 new station hours inserted) | 3.89 |
| `dbt build` with no new file (0 rows inserted) | 3.75 |

The incremental build ends with the same `fct_trips` row count as the full refresh, and `fct_station_hour` matches the full refresh row for row. It is only about 31% faster here because the validation view still reads all raw rows to find duplicate ride ids, and because most of the time is dbt start-up and tests. Making that step incremental is on the [roadmap](docs/ROADMAP.md).

Busiest start stations in 2024: Market St at Steuart St (38,807 clean trips started, 1.24% of all station starts), San Francisco Caltrain Station - Townsend St (32,006), Powell St BART North (29,467). Demand is spread out: the top station holds just over 1% of starts.

Time of day and weather, from the two newer dimensions: the six commute peak hours (7 to 9 and 16 to 18, picked from weekday starts by hour) hold 1,229,852 of 2,469,008 weekday rides, 49.8%. Open-Meteo has 58 rain days (over 2 mm) in 2024, 43 days with lighter rain and 265 dry days. Rain days average 5,284 clean rides against 9,710 on other days, but most rain falls in winter, so this raw gap mixes weather with season; the seasonality mart on the roadmap compares within month and weekday type.

Station hours, from `fct_station_hour`: 1,804,538 station-hour rows across 585 stations hold 3,134,138 station starts and 3,096,066 station ends (the gap is dockless rides, which have a station on one side only). A trip counts as out in the hour it started and in at the hour it was docked; 596,107 station-to-station trips cross an hour mark and land in two different hours. 102 station hours get trips from two monthly files, all within a day of a month boundary: 72 on the 30th or 31st, mostly late evening, because the later month's file also publishes rides that started before midnight, and 30 on the 1st. That is why adding December rebuilt 137,248 station hours but added only 137,242 new ones: 6 hours on the evening of 30 November (18:00 to 23:00) already held November-file trips and got December-file trips too. The largest one-hour drain is the temporary Outside Lands festival station on 9 August 2024 at 22:00, 248 trips out and 2 in.

One finding from the cleaning: the 44 duplicate ride ids are rides that cross midnight on the last day of a month. They appear in both monthly files, once with milliseconds and once without, so counting the files naively double counts them.

The same benchmark on the committed 1-in-50 extract (`--src data/sample`, used by CI) is in [bench/results_sample.json](bench/results_sample.json): 11,892 raw rows, 11,706 kept, 186 rejected, 0 unexplained.

## How to run

Needs Python 3.11 or newer.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# offline, on the committed extract
python -m pipeline.run --src data/sample --full-refresh
python -m pytest

# full 2024 data (about 137 MB of zips)
python -m extract.download --first 202401 --last 202412 --out data/raw
python -m pipeline.run --src data/raw --full-refresh
python -m bench.benchmark --src data/raw
python -m quality.dq_report   # writes docs/dq_report.md from warehouse/bay_wheels.duckdb

# the page
streamlit run app/streamlit_app.py
```

`pipeline.run` writes `warehouse/bay_wheels.duckdb`. To use dbt directly: `cd warehouse && BAY_WHEELS_DB=$PWD/bay_wheels.duckdb dbt build --profiles-dir .`

[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) explains the layers, the star schema, the incremental logic and every test.

## Limitations

- This is a local DuckDB file, not a cloud warehouse. It fits one year of trips on a laptop.
- The trip files have no rider id, so nothing here follows individual riders over time.
- Station capacity comes from today's GBFS snapshot, not from 2024. Stations that were moved or resized during the year carry today's values; 27 feed entries without a short code cannot be joined to trips and are dropped.
- The cleaning thresholds (60 seconds, 24 hours, 2 minutes, the lat/lon box) are judgement calls, set as dbt vars or in one model so they are easy to change. A different threshold changes the reject counts.
- Timestamps are local Pacific time without a zone, as published. The daylight-saving hour in November is ambiguous and is not corrected.
- Run times are from a single run on one laptop.
- The commute peak flag is per hour and does not know the weekday; join `dim_date.is_weekend` for weekday commutes. Weather is one point in San Francisco, so East Bay and San Jose rides get San Francisco weather.
- `fct_station_hour` only has hours with at least one trip; an hour with no trips at a station has no row, so a later running total must fill those gaps or treat them as zero. Net flow counts trips only, Bay Wheels staff moving bikes by van are not in the files.
- So far station demand and hourly station flows are modelled; rebalancing shortages, station cohorts and weather seasonality are planned in [docs/ROADMAP.md](docs/ROADMAP.md).

Data: Bay Wheels trip data is provided under the Bay Wheels System Data License Agreement; weather data by Open-Meteo under CC BY 4.0. This project is not affiliated with Lyft or Bay Wheels.
