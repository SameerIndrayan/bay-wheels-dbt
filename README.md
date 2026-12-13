# bay-wheels-dbt

[![ci](https://github.com/SameerIndrayan/bay-wheels-dbt/actions/workflows/ci.yml/badge.svg)](https://github.com/SameerIndrayan/bay-wheels-dbt/actions/workflows/ci.yml)

A dbt project on DuckDB that loads the public Bay Wheels bike-share trip files for 2024, cleans them with stated rules, and models them into a tested star schema. A small Streamlit page with Plotly charts shows the results and the SQL behind each number.

Current release: 1.0.0 (2026-12-12). [CHANGELOG.md](CHANGELOG.md) lists what is in it and its measured results.

![Streamlit page built from the full 2024 files](docs/img/app_overview.png)

![The Analyses tab section by section, then the Data quality tab](docs/img/tabs.gif)

## Problem

The monthly Bay Wheels trip files are public, but they are not ready to analyse. Some rides last a few seconds, some last more than a day, a few end before they start, dockless rides have no station id, and rides that cross midnight at the end of a month are published in both monthly files. Anyone who counts trips per station straight from the CSVs gets numbers that are off by an amount they cannot state.

This project answers "how many rides, from where, and how many rows were thrown away and why" in a way that can be checked: every raw row ends up either in the fact table or in a rejects table with one reason, and a dbt test fails if the two do not add back up to the raw count.

## Approach

ELT, in three steps:

1. **Extract** (`extract/download.py`): download the twelve 2024 trip zips from the public S3 bucket, the GBFS station feed and Open-Meteo daily weather for San Francisco. A `manifest.json` records URL, retrieval date, size and sha256 for each file. See [docs/DATA.md](docs/DATA.md).
2. **Load** (`extract/load_raw.py`): copy every file unchanged into the DuckDB `raw` schema. Trip columns stay text, columns are matched by name so a month with a new or reordered column still loads, and a `load_log` table records rows per file. Reruns skip files already loaded.
3. **Transform** (dbt, `warehouse/`):
   - `staging`: types, names, timestamps parsed; JSON documents unnested into rows.
   - `intermediate`: `int_trips_validated` gives each row one boolean per cleaning rule, a single `reject_reason` (the first rule it fails in a fixed order) and `rules_failed`, how many rules it fails. Duplicate ride ids are found with `ROW_NUMBER() OVER (PARTITION BY ride_id ...)`. It is an incremental table: a new month is validated on its own, and its ride ids are looked up in the rows already validated to catch copies from earlier files. `int_station_hourly_flows` counts clean trips out and in per station, clock hour and source month.
   - `marts`: `fct_trips` (incremental, one source month at a time), `fct_station_hour` (trips out, trips in and net flow per station and clock hour, also incremental by source month), `trip_rejects`, `trip_rule_failures` (every rule a rejected row fails, one row per row and rule), `dim_station`, `dim_date`, `dim_time_of_day` (hour, part of day, commute peak), `dim_weather_day` (daily weather, rain day over 2 mm), `dim_rider_type`, `dim_bike_type`, and two analyses: `mart_station_demand` (RANK, share, running share with `SUM() OVER`, NTILE quartiles) and the rebalancing shortage pair, `mart_rebalancing_shortage` (running net flow per station and day with `SUM() OVER (PARTITION BY station, day ORDER BY hour)`, flagged when the drain since midnight is more than the station's docks) and `mart_station_shortage` (worst hour per station with ROW_NUMBER, shortage hours ranked with RANK), and the station cohort pair, `mart_station_month_activity` (each station's first month with a clean trip via FIRST_VALUE, the gap since its last active month via LAG) and `mart_station_cohort_retention` (the cohort triangle: share of each cohort's stations still active k months later and the member vs casual share of their rides), and the seasonality pair, `mart_daily_trips` (one row per calendar day with a 28-day moving average, `AVG() OVER (ORDER BY day ROWS BETWEEN 27 PRECEDING AND CURRENT ROW)`, and a month index against the yearly daily mean) and `mart_rain_lift` (rain vs dry days inside the same month and weekday type).

Tests: dbt generic tests (unique, not_null, relationships, accepted_values), singular tests for impossible trips (bad durations, end before start, points outside the Bay Area box, instant round trips), a reconciliation test, a window-function check that each station's running net flow at its last hour of a month equals that month's trips in minus out, a check that every station cohort is whole in its own month and the cohorts add up to every station in the fact, a check that the daily series has every day and every trip and that its 28-day average matches the same mean worked out with a date range join, and pytest checks against a hand-written fixture whose expected outputs are worked out on paper in [tests/fixtures/README.md](tests/fixtures/README.md).

## Architecture

Every box in the `dbt_` groups is one node of the dbt manifest (28: 4 sources, 2 seeds, 22 models) and every solid arrow between them is a `ref` or `source` in the SQL. Dotted arrows are what each part of the page reads. `python -m pipeline.diagram` fails when this chart or the star schema below no longer matches `warehouse/target/manifest.json`, the warehouse columns or the queries in `app/`; CI and the tests run it.

```mermaid
flowchart LR
    subgraph extract [extract and load, python]
        s3[(Bay Wheels S3<br/>monthly trip zips)]
        gbfs[(GBFS station feed)]
        meteo[(Open-Meteo daily weather)]
        download[extract/download.py]
        download_manifest[(data/raw/manifest.json<br/>url, date, sha256)]
        load_raw[extract/load_raw.py]
    end
    subgraph dbt_raw [raw schema, dbt sources]
        raw_trips[(raw.trips)]
        raw_stations[(raw.stations)]
        raw_weather_daily[(raw.weather_daily)]
        raw_load_log[(raw.load_log<br/>rows per file)]
    end
    subgraph dbt_seeds [seeds]
        rider_types[/rider_types.csv/]
        bike_types[/bike_types.csv/]
    end
    subgraph dbt_staging [staging, views]
        stg_trips[stg_trips]
        stg_stations[stg_stations]
        stg_weather[stg_weather]
    end
    subgraph dbt_intermediate [intermediate]
        int_trips_validated[int_trips_validated<br/>one flag per rule, reject_reason<br/>incremental]
        int_station_hourly_flows[int_station_hourly_flows<br/>view]
    end
    subgraph dbt_core [marts core, star schema]
        fct_trips[fct_trips<br/>incremental]
        fct_station_hour[fct_station_hour<br/>incremental]
        trip_rejects[trip_rejects]
        trip_rule_failures[trip_rule_failures]
        dim_station[dim_station]
        dim_date[dim_date<br/>generated]
        dim_time_of_day[dim_time_of_day<br/>generated]
        dim_weather_day[dim_weather_day]
        dim_rider_type[dim_rider_type]
        dim_bike_type[dim_bike_type]
    end
    subgraph dbt_analytics [marts analytics, window functions]
        mart_station_demand[mart_station_demand]
        mart_rebalancing_shortage[mart_rebalancing_shortage]
        mart_station_shortage[mart_station_shortage]
        mart_station_month_activity[mart_station_month_activity]
        mart_station_cohort_retention[mart_station_cohort_retention]
        mart_daily_trips[mart_daily_trips]
        mart_rain_lift[mart_rain_lift]
    end
    subgraph target [warehouse/target, written by dbt build]
        manifest_json[(manifest.json)]
        run_results_json[(run_results.json)]
    end
    subgraph app [Streamlit + Plotly page]
        page_top[top of the page<br/>tiles, explain this number]
        tab_analyses[Analyses tab<br/>busiest stations, net flow heatmap,<br/>cohort triangle, daily trips, lineage]
        tab_quality[Data quality tab<br/>reconciliation per file, rejects by reason,<br/>reason by month, every rule]
    end

    s3 --> download
    gbfs --> download
    meteo --> download
    download --> download_manifest
    download --> load_raw
    load_raw --> raw_trips
    load_raw --> raw_stations
    load_raw --> raw_weather_daily
    load_raw --> raw_load_log

    raw_trips --> stg_trips
    raw_stations --> stg_stations
    raw_weather_daily --> stg_weather
    stg_trips --> int_trips_validated
    int_trips_validated --> fct_trips
    int_trips_validated --> trip_rejects
    int_trips_validated --> trip_rule_failures
    int_trips_validated --> dim_station
    stg_stations --> dim_station
    stg_weather --> dim_weather_day
    rider_types --> dim_rider_type
    bike_types --> dim_bike_type
    fct_trips --> int_station_hourly_flows
    int_station_hourly_flows --> fct_station_hour

    fct_trips --> mart_station_demand
    dim_station --> mart_station_demand
    fct_station_hour --> mart_rebalancing_shortage
    dim_station --> mart_rebalancing_shortage
    mart_rebalancing_shortage --> mart_station_shortage
    dim_station --> mart_station_shortage
    fct_trips --> mart_station_month_activity
    mart_station_month_activity --> mart_station_cohort_retention
    fct_trips --> mart_station_cohort_retention
    fct_trips --> mart_daily_trips
    dim_date --> mart_daily_trips
    dim_weather_day --> mart_daily_trips
    mart_daily_trips --> mart_rain_lift

    download_manifest -.-> page_top
    raw_load_log -.-> page_top
    fct_trips -.-> page_top
    trip_rejects -.-> page_top
    run_results_json -.-> page_top
    mart_station_demand -.-> tab_analyses
    fct_station_hour -.-> tab_analyses
    mart_station_shortage -.-> tab_analyses
    dim_station -.-> tab_analyses
    dim_time_of_day -.-> tab_analyses
    mart_station_cohort_retention -.-> tab_analyses
    mart_daily_trips -.-> tab_analyses
    manifest_json -.-> tab_analyses
    raw_load_log -.-> tab_quality
    fct_trips -.-> tab_quality
    trip_rejects -.-> tab_quality
    trip_rule_failures -.-> tab_quality
```

`dim_date` and `dim_time_of_day` read no table, they are generated with `range()`. `raw.load_log` feeds no model, only the reconciliation test and the page. `mart_rain_lift` is not on the page; its numbers are in [docs/findings.md](docs/findings.md).

### Star schema

Two facts at two grains share the dimensions. Each line is one dbt `relationships` test, labelled fact column = dimension key; only the keys and a few measures are listed, with the types DuckDB gives them.

```mermaid
erDiagram
    dim_date ||--o{ fct_trips : "start_date = date_day"
    dim_weather_day ||--o{ fct_trips : "start_date = weather_date"
    dim_time_of_day ||--o{ fct_trips : "start_hour = hour"
    dim_station |o--o{ fct_trips : "start_station_code = station_code"
    dim_station |o--o{ fct_trips : "end_station_code = station_code"
    dim_rider_type ||--o{ fct_trips : "rider_type = rider_type"
    dim_bike_type ||--o{ fct_trips : "bike_type = bike_type"
    dim_station ||--o{ fct_station_hour : "station_code = station_code"
    dim_date ||--o{ fct_station_hour : "flow_date = date_day"
    dim_time_of_day ||--o{ fct_station_hour : "hour_of_day = hour"
    fct_trips {
        varchar ride_id PK
        date start_date FK
        bigint start_hour FK
        varchar start_station_code FK
        varchar end_station_code FK
        varchar rider_type FK
        varchar bike_type FK
        double duration_seconds
        double distance_km
    }
    fct_station_hour {
        varchar station_code FK
        timestamp hour_start
        date flow_date FK
        bigint hour_of_day FK
        integer trips_out
        integer trips_in
        integer net_flow
    }
    dim_date {
        date date_day PK
        varchar day_name
        boolean is_weekend
    }
    dim_weather_day {
        date weather_date PK
        double precipitation_mm
        boolean is_rain_day
    }
    dim_time_of_day {
        integer hour PK
        varchar part_of_day
        varchar commute_peak
    }
    dim_station {
        varchar station_code PK
        varchar station_name
        integer capacity
    }
    dim_rider_type {
        varchar rider_type PK
        varchar rider_type_label
    }
    dim_bike_type {
        varchar bike_type PK
        boolean is_electric
    }
```

`fct_trips` has one row per clean ride, `fct_station_hour` one row per station and clock hour with a trip out or in. Station codes are optional on a ride (dockless starts and ends have none), so those two links are drawn zero or one; every other key has a `not_null` test and is drawn exactly one. A filled key that is missing from its dimension fails the `relationships` test, which skips nulls.

## Results

Produced by `python -m bench.benchmark --src data/raw --repeat 3 --out bench/results_2024_full.json` after `python -m extract.download` (files retrieved 2026-12-11). Machine: Darwin arm64, Python 3.12.14, DuckDB 2.0.1. Full output: [bench/results_2024_full.json](bench/results_2024_full.json). `python -m bench.readme_numbers` checks that every number below that comes from the benchmark is quoted as it is in that file, and the test suite runs it.

| What | 2024, all 12 files |
|---|---|
| Raw rows loaded | 3,353,269 |
| Rows in `fct_trips` | 3,297,278 |
| Rows rejected | 55,991 (1.67%) |
| Unexplained rows (raw - fact - rejected) | 0 |
| dbt tests passing on the full build | 120 of 120 |
| Mart columns with a description | 160 of 160 |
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

Run times in seconds. The benchmark times every step in 3 rounds, each starting from empty warehouses, and reports the median round; the range is the fastest and the slowest round, so it shows how much one run moves:

| Step | Median of 3 | Fastest to slowest |
|---|---|---|
| Load all 12 files into raw | 5.37 | 5.08 to 5.58 |
| `dbt build --full-refresh` (models + 120 tests) | 8.54 | 8.38 to 8.65 |
| Load one new month (December) | 0.88 | 0.69 to 0.93 |
| `dbt build` incremental, one new month (216,360 trips and 137,242 new station hours inserted) | 5.00 | 4.99 to 5.03 |
| `dbt build` with no new file (0 rows inserted) | 4.62 | 4.60 to 4.71 |
| `int_trips_validated` alone, full refresh | 0.68 | 0.64 to 0.71 |
| `int_trips_validated` alone, one new month | 0.45 | 0.42 to 0.47 |

Where each build spends its time, summed per model and per test from dbt's `run_results.json` (medians of the 3 rounds; with 4 threads these can add up to more than the wall time):

| Summed node time | Full refresh | Incremental, one new month | No new file |
|---|---|---|---|
| All models | 5.24 | 2.78 | 2.42 |
| All 120 tests | 3.52 | 3.49 | 3.94 |

The incremental build ends with the same `fct_trips` row count as the full refresh, `fct_station_hour` matches it row for row, and so does `int_trips_validated` (0 of 3,353,269 rows differ on ride id, file, start time, copy number, reject reason and rules failed).

Adding one month takes 5.00 seconds, 41% less than a full refresh. The new month itself is a small part of that: `int_trips_validated` validates only the new file and looks up only its ride ids in the rows already validated, and a build with no new file at all still takes 4.62 seconds, spent on dbt start-up, the 120 tests (which read whole tables) and the marts that are rebuilt as full tables every run. The tests alone take more node time than the models in both the incremental and the no-op build. The comparison with the older version, where the validation step was a view, is in [CHANGELOG.md](CHANGELOG.md).

Busiest start stations in 2024: Market St at Steuart St (38,807 clean trips started, 1.24% of all station starts), San Francisco Caltrain Station - Townsend St (32,006), Powell St BART North (29,467). Demand is spread out: the top station holds just over 1% of starts.

Time of day and weather, from the two newer dimensions: the six commute peak hours (7 to 9 and 16 to 18, picked from weekday starts by hour) hold 1,229,852 of 2,469,008 weekday rides, 49.8%. Open-Meteo has 58 rain days (over 2 mm) in 2024, 43 days with lighter rain and 265 dry days. Rain days average 5,284 clean rides against 9,710 on other days, but most rain falls in winter, so this raw gap mixes weather with season; the seasonality marts below take them apart.

Station hours, from `fct_station_hour`: 1,804,538 station-hour rows across 585 stations hold 3,134,138 station starts and 3,096,066 station ends (the gap is dockless rides, which have a station on one side only). A trip counts as out in the hour it started and in at the hour it was docked; 596,107 station-to-station trips cross an hour mark and land in two different hours. 102 station hours get trips from two monthly files, all within a day of a month boundary: 72 on the 30th or 31st, mostly late evening, because the later month's file also publishes rides that started before midnight, and 30 on the 1st. That is why adding December rebuilt 137,248 station hours but added only 137,242 new ones: 6 hours on the evening of 30 November (18:00 to 23:00) already held November-file trips and got December-file trips too. The largest one-hour drain is the temporary Outside Lands festival station on 9 August 2024 at 22:00, 248 trips out and 2 in.

Rebalancing shortages, from `mart_rebalancing_shortage`: an hour counts as a shortage when a station has lost more bikes since midnight (trips out minus trips in) than it has docks in the GBFS feed, so even a full station at midnight would be empty without a van refill. This is a lower bound, since stations rarely start the day full. In 2024, 683 station hours at 46 of the 544 stations with a known capacity meet it, on 198 station days; 338 of them fall between 15:00 and 19:59 and 596 are on weekdays. The ten stations with the most shortage hours:

| Rank | Station | Docks | Shortage hours | Days | Most common hour | Worst hour (running net flow) |
|---|---|---|---|---|---|---|
| 1 | Koshland Park (SF-K21) | 27 | 130 | 36 | 18 | 2024-06-11 18:00 (-39) |
| 2 | Webster St at Clay St (SF-E20) | 19 | 91 | 24 | 16 | 2024-09-11 19:00 (-26) |
| 3 | Leavenworth St at Broadway (SF-D24) | 19 | 50 | 15 | 18 | 2024-05-19 11:00 (-28) |
| 4 | Pierce St at Haight St (SF-K20) | 27 | 43 | 9 | 16 | 2024-09-17 21:00 (-39) |
| 5 | Page St at Scott St (SF-K19) | 27 | 41 | 11 | 17 | 2024-12-11 15:00 (-37) |
| 6 | Polk St at Post St (SF-F23) | 21 | 36 | 9 | 16 | 2024-08-01 15:00 (-26) |
| 7 | Grove St at Divisadero St (SF-J18) | 27 | 31 | 6 | 13 | 2024-12-11 12:00 (-33) |
| 8 | Union Square (SF-F26) | 15 | 23 | 8 | 14 | 2024-05-23 16:00 (-24) |
| 9 | Fell St at Clayton St (SF-K15-2) | 27 | 20 | 6 | 14 | 2024-08-08 18:00 (-39) |
| 10 | Duboce Park (SF-L19) | 19 | 19 | 4 | 16 | 2024-11-14 16:00 (-27) |

The top two hold 221 of the 683 hours. The deepest single-day drain at a station with a known capacity is Page St at Masonic Ave, -40 at 16:00 on 6 August against 32 docks. 41 stations seen in trips are no longer in the feed, so they have no capacity and no shortage count.

The page has a heatmap of net flow (trips in minus trips out) by station and hour of day, averaged over the 366 days, for the 15 busiest stations and the 10 with the most shortage hours (22 stations, 3 are in both lists). Circles mark the stations that ran short at least once, at their most common shortage hour. Downtown hubs fill up in the morning and empty in the evening: Montgomery St BART gains 9.84 bikes on an average day in the 8:00 hour and loses 6.37 in the 17:00 hour. The stations that run short are the opposite, mostly in residential neighbourhoods: Koshland Park loses 9.54 bikes on an average day between 7:00 and 9:59 and gets 1.33 back between 16:00 and 18:59, so its running total since midnight stays low all day and it most often crosses its 27 docks at 18:00, long after the morning drain.

![Net flow heatmap on the full 2024 warehouse](docs/img/net_flow_heatmap.png)

Station cohorts, from `mart_station_cohort_retention`: the trip files have no rider id, so instead of rider cohorts each station is put in the cohort of the first month it had a clean trip, and the triangle shows the share of each cohort still active (at least one clean trip) 1, 2 and 3 months later and the member share of the cohort's rides. The files start in January 2024, so the January cohort is every station already running, 554 of the 585 station codes.

| Cohort | Stations | Active +1 month | +2 | +3 | Member share in first month | Member share 3 months later |
|---|---|---|---|---|---|---|
| 2024-01 | 554 | 99.82% | 99.64% | 99.46% | 74.99% | 74.00% |
| 2024-02 | 3 | 100% | 100% | 66.67% | 82.35% | 57.14% |
| 2024-03 | 2 | 100% | 100% | 100% | 75.05% | 71.92% |
| 2024-04 | 5 | 100% | 100% | 100% | 28.27% | 42.11% |
| 2024-05 | 3 | 100% | 100% | 100% | 31.18% | 51.05% |
| 2024-06 | 1 | 100% | 100% | 100% | 62.24% | 68.81% |
| 2024-07 | 4 | 100% | 100% | 100% | 80.12% | 77.21% |
| 2024-08 | 2 | 0% | 0% | 0% | 36.26% | no rides |
| 2024-09 | 1 | 100% | 100% | 100% | 76.29% | 77.10% |
| 2024-10 | 8 | 87.50% | 87.50% | not yet | 51.48% | not yet |
| 2024-11 | 1 | 100% | not yet | not yet | 28.24% | not yet |
| 2024-12 | 1 | not yet | not yet | not yet | 85.71% | not yet |

"Not yet" means the month is after December 2024, so there is no row; 0% means the month is in the data and no station of the cohort had a trip. The January cohort stays almost whole all year (534 of 554 still active in December, 96.39%), and its member share rises from 74.99% to 79.87% in December. The small later cohorts are a mix of real new stations, event stations and recodes: the August cohort is the Outside Lands festival station and the Emeryville Depot, gone after one month; one of the October stations is the Hardly Strictly Bluegrass festival station; and the April and May cohorts (for example West Crissy Field, Junipero Serra Blvd at Ocean Ave, Great Highway at Judah St) start with mostly casual rides, 28.27% and 31.18% members, and reach 42.11% and 51.05% three months later. Some "new" codes are the same dock renamed, for example `Sf-Z17` until June and `SF-Z17` from July, both Alemany Blvd at Ocean Ave, so a cohort here counts station codes, not physical docks. 17 of the 6,710 station months come after at least one quiet month.

The page draws the same triangle as a heatmap, with a switch between the share of stations active and the member share of their rides. The February cohort drops to 67% (2 of 3 stations) from month 3 to 7, is whole again in months 8 and 9 and back to 67% in month 10; the March cohort is at 50% (1 of 2) in its months 8 and 9.

![Station cohort triangle on the full 2024 warehouse](docs/img/cohort_triangle.png)

Seasonality and rain, from `mart_daily_trips` and `mart_rain_lift`. The month index is a month's mean daily trips over the mean for the whole year (9,009.0 a day, 3,297,278 clean trips over 366 days); it reads 0.67 in January and climbs to 1.34 in October before falling to 0.96 in November and 0.77 in December:

| Month | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mean daily trips | 5,997 | 6,944 | 7,895 | 8,768 | 9,339 | 9,982 | 9,933 | 10,476 | 11,040 | 12,074 | 8,624 | 6,979 |
| Month index | 0.666 | 0.771 | 0.876 | 0.973 | 1.037 | 1.108 | 1.103 | 1.163 | 1.225 | 1.340 | 0.957 | 0.775 |

The 28-day moving average is lowest on 28 January (5,889 a day, its first full window) and highest on 24 October (12,218). The page plots trips per day with the 28-day average over it and the 58 rain days marked on the daily line; the average line starts on 28 January, the first day with a full window.

![Daily trips, 28-day average and rain days on the full 2024 warehouse](docs/img/daily_trips.png)

Rain days (over 2 mm) average 5,284 trips and dry days (0 mm) 9,883, so a plain comparison says rain costs 46.5% of the day's rides. But 53 of the 58 rain days fall in January to March, November and December, the quiet months. Comparing each rain day only with dry days of the same month and weekday type, and weighting each month and day type by its rain days, rain days have 37.4% fewer trips than dry days. So roughly 9 of the 46.5 points in the plain gap are season, not rain. All 58 rain days have dry days to compare with, in 14 month and day type cells, and the lift is negative in all 14:

| Cell | Rain days | Dry days | Mean trips, rain | Mean trips, dry | Lift |
|---|---|---|---|---|---|
| Jan weekday | 8 | 9 | 4,819 | 7,127 | -32.4% |
| Jan weekend | 4 | 3 | 3,412 | 6,654 | -48.7% |
| Feb weekday | 8 | 7 | 5,833 | 8,382 | -30.4% |
| Feb weekend | 4 | 4 | 3,496 | 8,010 | -56.4% |
| Mar weekday | 7 | 11 | 6,739 | 9,513 | -29.2% |
| Mar weekend | 4 | 3 | 5,269 | 8,335 | -36.8% |
| Apr weekday | 1 | 16 | 4,853 | 9,492 | -48.9% |
| Apr weekend | 2 | 5 | 5,441 | 8,652 | -37.1% |
| May weekend | 1 | 7 | 3,955 | 8,172 | -51.6% |
| Oct weekday | 1 | 20 | 11,929 | 12,256 | -2.7% |
| Nov weekday | 6 | 12 | 6,280 | 9,687 | -35.2% |
| Nov weekend | 1 | 5 | 7,097 | 8,826 | -19.6% |
| Dec weekday | 6 | 13 | 4,936 | 8,400 | -41.2% |
| Dec weekend | 5 | 3 | 3,867 | 8,426 | -54.1% |

Rain hurts weekends more than weekdays: -46.6% on the 21 weekend rain days against -32.6% on the 37 weekday rain days, which fits commuters riding anyway and leisure rides being dropped. Many cells hold one to four rain days, so single cells are noisy (the one October rain day lost only 2.7%); the weighted total is the number to quote.

Lineage, from the `manifest.json` that `dbt build` writes. The page has a box to pick any of the 17 models under `models/marts` and draws what it reads from, raw table to staging to intermediate to the mart, with the dimensions it joins to dashed (taken from its `relationships` tests). For `fct_trips` on the full 2024 build the chain is `raw.trips -> stg_trips -> int_trips_validated -> fct_trips`, with 7 relationships tests to 6 dimensions (start and end station both point at `dim_station`) and 18 tests attached to the fact. The longest chain is `mart_station_shortage` with 11 models and sources: trips go `fct_trips -> int_station_hourly_flows -> fct_station_hour -> mart_rebalancing_shortage`, and `raw.stations` comes in through `dim_station`. `int_station_hourly_flows` sits in the intermediate folder but reads a mart, so the chain is ordered by what reads what, not by folder.

![Lineage of fct_trips on the full 2024 build](docs/img/lineage_fct_trips.png)

The same lineage in the dbt docs site, from `dbt docs generate` on the full 2024 build. The docs graph for `fct_trips` opens with `--select +fct_trips+`, everything above and below it: 25 nodes, `raw.trips`, 12 models and 12 singular tests (dbt docs hides the generic unique, not_null and relationships tests, which is why the dimensions do not show here and the page above takes them from the tests instead). Below the fact the graph shows which analyses would change if `fct_trips` changed: station demand, the daily and rain marts, the cohort pair and, through `int_station_hourly_flows` and `fct_station_hour`, the shortage marts. The capture script reads the nodes the page drew and stops if they differ from the ones worked out from `manifest.json`.

![dbt docs lineage graph of fct_trips on the full 2024 build](docs/img/dbt_docs_lineage_fct_trips.png)

To regenerate it (needs `pip install playwright` and a local Chrome):

```bash
python scripts/docs_lineage.py   # dbt docs generate, then headless chrome saves docs/img/dbt_docs_lineage_fct_trips.png
```

`python -m pipeline.docs` alone writes the site to `warehouse/target_docs/` (open `static_index.html`, no server needed) and checks that every column in the warehouse has a description and every described column exists; on the full build all 230 columns of the 22 models pass. `--check` makes that a failure, and CI runs it.

The page has two tabs, Analyses and Data quality. The Data quality tab shows the reconciliation per trip file (12 files, raw lines = rows in `fct_trips` + rejected rows in each, 0 unexplained), the rejects by reason, a grid of rejects by reason and source month, and the every-rule table from `trip_rule_failures`. The grid is colored by the share of each file, so months of different size compare: under_60_seconds is 2.00% to 2.58% of each file from January to May and 0.66% to 0.90% from June to December. All 44 duplicate_ride_id rows are in the June file and started on 31 May, between 18:28 and 23:59.

![Rejected rows by reason and source month on the full 2024 build](docs/img/rejects_by_reason_month.png)

Above the tabs, an "Explain this number" panel takes one of the top tiles and shows the SQL behind it and the rows it adds up from: the 12 load log rows for raw rows, kept rows per file for `fct_trips`, rows per file and reason for the rejects (46 rows on the full build), and the test count by status from `run_results.json` for the dbt tests. Under the table it says whether the rows add up to the tile; on the full build all three do (3,353,269, 3,297,278 and 55,991).

![Explain this number panel open on the raw rows tile](docs/img/explain_panel.png)

[docs/findings.md](docs/findings.md), written by `python -m quality.findings`, has one short finding per analysis with the query behind every number, so each one can be rerun with `python -m quality.findings --query <name>`.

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
python -m bench.benchmark --src data/raw --repeat 3 --out bench/results_2024_full.json
python -m bench.readme_numbers   # every benchmark number in this README still matches the json
python -m quality.dq_report   # writes docs/dq_report.md from warehouse/bay_wheels.duckdb
python -m quality.findings    # writes docs/findings.md, --check tells you if it still matches the warehouse
python -m quality.worked_example --check  # docs/WORKED_EXAMPLE.md still matches a build of the 22-row fixture
python -m pipeline.docs       # dbt docs site in warehouse/target_docs, open static_index.html
python -m pipeline.diagram    # the two diagrams above still match the manifest, columns and page queries
python -m pipeline.changelog  # every merged pull request is in CHANGELOG.md, the badge points at ci.yml
python -m pipeline.release    # version fields match the newest changelog heading, its results match the benchmark json

# the page
streamlit run app/streamlit_app.py

# screenshots and docs/img/tabs.gif, with the page running on port 8599 (needs pip install playwright and a local Chrome)
streamlit run app/streamlit_app.py --server.port 8599 --server.headless true &
python scripts/screenshot.py
```

`pipeline.run` writes `warehouse/bay_wheels.duckdb`. To use dbt directly: `cd warehouse && BAY_WHEELS_DB=$PWD/bay_wheels.duckdb dbt build --profiles-dir .`

[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) explains the layers, the star schema, the incremental logic and every test.

[docs/WORKED_EXAMPLE.md](docs/WORKED_EXAMPLE.md) follows 22 hand-written rows through the whole method (reject reasons, the reconciliation, one haversine distance, the station ranking window functions and a running net flow) so every number can be checked with a pencil. `python -m quality.worked_example --check` rebuilds them and fails if the doc is out of date.

## What I learned

- **Make the row counts a test, not a report.** Writing raw rows = fact rows + rejected rows per file as a dbt test is what surfaced the 44 duplicate ride ids: rides crossing midnight at a month end are published in both monthly files. Counting each file on its own would never have shown them.
- **One reason per row hides overlap.** A single ordered reject reason keeps the counts adding up, but it understates later rules: same_station_under_2_min is the first reason for 10,878 rows and is broken by 42,244. Keeping both views (`trip_rejects` and `trip_rule_failures`) answers both questions.
- **Incremental is not automatically fast.** Making `int_trips_validated` incremental cut a new month's `dbt build` from 5.08 s to 4.57 s in a single run, less than I expected, and in the 3-round rerun a build with no new data still takes 4.62 s against 5.00 s for a new month. On this size of data most of the time is dbt start-up, the tests and the marts rebuilt as tables, so the benchmark needed a no-op run to show that.
- **Window functions need a complete series.** A 28-day moving average with `ROWS BETWEEN 27 PRECEDING` is only 28 days if every day has a row, so it runs on a date spine. The running net flow is a sum, so missing station hours count as zero and it stays exact.
- **A plain comparison mixes causes.** Rain days have 46.5% fewer trips than dry days, but most rain falls in the quiet months; comparing within month and weekday type gives 37.4%.
- **Docs drift unless something checks them.** The README numbers, both diagrams, the dbt column descriptions (17 were missing), the changelog and the release entry are each checked by a script that fails CI when they no longer match the code or the data.

## Next steps

- Use historical GBFS snapshots instead of today's feed, so station capacity and the shortage hours match 2024.
- Add a public holiday flag to `dim_date` and take holidays out of the seasonality and rain comparisons.
- Load 2023 and 2025 to get year over year month indexes and test the incremental build across a year boundary.
- Use hourly weather so a rain day is one where it rained during riding hours, not just over 2 mm in the day.
- Handle the ambiguous daylight-saving hour in November instead of leaving local times uncorrected.
- Run the same dbt project on a cloud warehouse adapter to see which models and timings change off a laptop.

## Limitations

- This is a local DuckDB file, not a cloud warehouse. It fits one year of trips on a laptop.
- The trip files have no rider id, so nothing here follows individual riders over time.
- Station capacity comes from today's GBFS snapshot, not from 2024. Stations that were moved or resized during the year carry today's values; 27 feed entries without a short code cannot be joined to trips and are dropped.
- The cleaning thresholds (60 seconds, 24 hours, 2 minutes, the lat/lon box) are judgement calls, set as dbt vars or in one model so they are easy to change. A different threshold changes the reject counts.
- Timestamps are local Pacific time without a zone, as published. The daylight-saving hour in November is ambiguous and is not corrected.
- Run times are the median of 3 rounds on one laptop; another machine, or the same one under load, gives other numbers.
- The commute peak flag is per hour and does not know the weekday; join `dim_date.is_weekend` for weekday commutes. Weather is one point in San Francisco, so East Bay and San Jose rides get San Francisco weather.
- `fct_station_hour` only has hours with at least one trip; an hour with no trips at a station has no row. The running net flow treats those hours as zero, which is exact for a sum but means a chart over every hour has to fill the gaps. Net flow counts trips only, Bay Wheels staff moving bikes by van are not in the files.
- The shortage rule uses today's GBFS capacity and assumes nothing about how many bikes a station held at midnight, so it only finds hours where a refill was certain. It does not see e-bikes locked beside a full station or docks out of service.
- A station cohort follows a station code. Codes are renamed and stations moved, so a code change looks like one station leaving and a new one joining; the January cohort is left-censored, it holds every station already open when the files start.
- The rain lift uses one daily weather point in San Francisco and does not know when in the day it rained; 2 mm that falls at 4 am counts the same as 2 mm at 5 pm. Public holidays are not marked, so 25 December (2,146 trips, dry) sits in the December weekday dry average and makes rain look a little less costly there. The month index compares months inside one year only, with a single year there is no year over year comparison.
- The page charts rejects, station demand, the net flow heatmap, the cohort triangle and daily trips, and shows the lineage of each mart, with the data-quality checks in their own tab. The lineage panel reads the manifest of the last `dbt build` in `warehouse/target` (or `BAY_WHEELS_TARGET`), so after editing a model it shows the old graph until the next build. It shows `ref()` and `source()` edges and relationships tests only; a join written without a test would not show as a dimension. The daily chart marks rain days but does not adjust for season, the rain lift table above does that. The heatmap averages over every day, so a station that drains hard on a few days can still look pale; the circles and the shortage hours in the label come from the per-day running total, not from the average.

Data: Bay Wheels trip data is provided under the Bay Wheels System Data License Agreement; weather data by Open-Meteo under CC BY 4.0. This project is not affiliated with Lyft or Bay Wheels.
