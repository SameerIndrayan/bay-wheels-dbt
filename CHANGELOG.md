# Changelog

Each line names the pull request it came from, except the foundation, which was committed straight to `main` before pull requests were used. `python -m pipeline.changelog` checks that every merged pull request in the git history is listed.

## [Unreleased]

### Added

- `docs/WORKED_EXAMPLE.md`, linked from the README: the 22-row test fixture followed from raw rows to reject reasons, the reconciliation, one haversine distance, the station demand window functions and a running net flow, with the arithmetic written out. `python -m quality.worked_example --check` fails if its tables no longer match a build. (#42)

### Changed

- `quality/findings.py` is split: the named queries now live in `quality/findings_sql.py` and the text code uses small helpers per section. `docs/findings.md` comes out byte for byte the same and `--query` and `--check` work as before. (#41)

### Fixed

- `extract/load_raw.py` no longer stops with "column already exists" when a monthly trip file writes its header in a different letter case (for example `RIDE_ID` instead of `ride_id`); the rows go into the existing columns, and a header-only month loads 0 rows and is logged. (#40)

## [1.0.0] - 2026-12-12

First release: the full 2024 warehouse, its analyses, the page and the checks behind every number in the README.

### Measured results

From the full 2024 files (12 monthly trip files retrieved 2026-12-11), `bench/results_2024_full.json`, Darwin arm64, Python 3.12.14, DuckDB 2.0.1. `python -m pipeline.release` checks each line against that file and the CI extract line against `bench/results_sample.json`.

- Rows: 3,353,269 raw, 3,297,278 in `fct_trips`, 55,991 rejected (1.67%), 0 unexplained.
- Largest reject reason: under_60_seconds, 44,133 rows (1.316% of raw). Dockless starts kept, not rejected: 163,140.
- dbt tests: 120 of 120 pass on the full build. Mart columns described: 160 of 160.
- `dbt build` (median of 3 rounds): full refresh 8.54 s, one new month 5.00 s (41% less, 216,360 trips inserted), no new file 4.62 s (0 rows inserted).
- Incremental vs full refresh: 0 of 3,353,269 validated rows differ.
- Busiest start station: Market St at Steuart St, 38,807 clean trips (1.24% of station starts).
- Rebalancing shortage: 683 station hours at 46 of 544 stations with a known capacity.
- Station cohorts: 554 stations in the 2024-01 cohort, 99.46% still active 3 months later.
- Rain: 37.4% fewer trips on rain days than dry days of the same month and weekday type, against 46.5% in a plain comparison.
- CI extract (1 in 50): 11,892 raw, 11,706 kept, 186 rejected, 0 unexplained.

### Foundation (committed to main on 2026-12-11)

- `python -m extract.download` downloads the 2024 Bay Wheels trip zips, the GBFS station feed and Open-Meteo daily weather and writes a `manifest.json` with URL, retrieval date, size and sha256 for each file. A 1-in-50 hash sample of May and June 2024 plus stations and weather is committed in `data/sample` so everything runs offline.
- `extract/load_raw.py` loads every file unchanged into the DuckDB `raw` schema as text, matching columns by name so a month with a new or reordered column still loads, with a `load_log` table and reruns that skip files already loaded.
- dbt project on DuckDB with staging models for trips, stations and weather, and `int_trips_validated` with one flag per cleaning rule, a single ordered reject reason and duplicate ride ids found across monthly files.
- Star schema: incremental `fct_trips`, `trip_rejects` and station, date, rider type and bike type dimensions, with singular tests that no impossible trip reaches the fact and that raw rows = fact rows + rejected rows per file.
- `mart_station_demand` ranks stations with RANK, share, running share and NTILE window functions.
- `python -m pipeline.run` runs load and `dbt build`; pytest checks every reject rule on a hand-written fixture and incremental runs against a full refresh.
- `python -m bench.benchmark` times full refresh, incremental and no-op builds and records the reconciliation, reject rates, test count and documented columns.
- Streamlit page with Plotly charts for rejects and station demand, with the SQL and a CSV download behind each chart, and a Playwright screenshot script.
- GitHub Actions CI runs pytest, a dbt build on the committed extract and the benchmark on every push and pull request.
- README with the measured 2024 results, `docs/HOW_IT_WORKS.md`, `docs/DESIGN.md` and `docs/ROADMAP.md`.

### Added

- `python -m quality.dq_report` writes `docs/dq_report.md`: rejected rows by reason and by source month, percent of raw, the raw = fact + rejected check and one example row per reason. The report from the full 2024 run is committed. (#19)
- New mart `marts.trip_rule_failures` with one row per rejected row and rule it fails, so a row failing two rules is counted under both. `docs/dq_report.md` shows this every-rule view next to the first-reason counts: in 2024, 32,230 of 55,991 rejected rows fail more than one rule, and same_station_under_2_min is failed by 42,244 rows, not the 10,878 the first-reason table shows. (#20)
- New dimensions `marts.dim_time_of_day` (hour, part of day, am and pm commute peak) and `marts.dim_weather_day` (Open-Meteo daily weather, rain day when over 2 mm, dry / light / rain), joined from `fct_trips.start_hour` and `fct_trips.start_date` with relationships tests. The full build now runs 69 dbt tests. (#21)
- New `intermediate.int_station_hourly_flows` and incremental `marts.fct_station_hour`: clean trips out, trips in and net flow per station and clock hour, out at the start hour and in at the docked hour. A new month rebuilds every station hour its trips touch from all months, so hours on a month boundary keep the earlier file's trips; the incremental table matches a full refresh row for row on the full 2024 build. The full build now runs 85 dbt tests. (#22)
- New marts `marts.mart_rebalancing_shortage` (running net flow per station since midnight and since the first of the month, flagged when the drain beats the station's GBFS docks) and `marts.mart_station_shortage` (worst hour, shortage hours and days, rank per station). A singular test checks the month running total ends at trips in minus out from `fct_trips`. In 2024, 683 station hours at 46 stations are over capacity, Koshland Park has the most with 130. The full build now runs 98 dbt tests. (#23)
- New marts `marts.mart_station_month_activity` (one row per station and active month, cohort month from FIRST_VALUE, gap since the last active month from LAG) and `marts.mart_station_cohort_retention` (the cohort triangle: share of each cohort's stations still active k months later and the member vs casual share of their rides). They stand in for rider cohorts, which the files cannot support without a rider id. In 2024, 551 of the 554 January stations are still active in April (99.46%). The full build now runs 110 dbt tests. (#24)
- New marts `marts.mart_daily_trips` (one row per calendar day, 28-day moving average with `ROWS BETWEEN 27 PRECEDING AND CURRENT ROW` on a date spine so a day with no trips still counts, month index against the yearly daily mean) and `marts.mart_rain_lift` (rain vs dry days inside the same month and weekday type). In 2024 rain days have 37.4% fewer trips than dry days of the same month and weekday type, against 46.5% in a plain comparison. The full build now runs 120 dbt tests. (#25)
- `python -m quality.findings` writes `docs/findings.md`: one short finding each for station demand, rebalancing shortages, station cohorts and seasonality, with every query behind its numbers printed under it. `--query <name>` reruns one query and `--check` fails if the file no longer matches the warehouse. The file from the full 2024 run is committed. (#27)
- The page has a net flow heatmap: trips in minus out per station and hour of day, averaged over every day in `fct_station_hour`, for the busiest stations and the ones with the most shortage hours (two sliders), with each short station circled at its most common shortage hour, plus its SQL and a CSV download. On 2024, Montgomery St BART gains 9.84 bikes a day in the 8:00 hour while Koshland Park loses 9.54 between 7:00 and 9:59. (#28)
- The page has a station cohort triangle (share of each cohort's stations still active k months later, or the member share of their rides, with a switch) and a daily trips chart with the 28-day moving average and rain days over 2 mm marked, each with its SQL and a CSV download. A month with no rides shows "no rides" in the member view, a month after the data is blank. (#29)
- The page has a lineage panel: pick any of the 17 marts and see what it is built from, raw table to staging to intermediate to the mart, read from the `manifest.json` of the last `dbt build`, with the dimensions a fact joins to drawn dashed from its relationships tests. For `fct_trips` that is `raw.trips -> stg_trips -> int_trips_validated -> fct_trips` and 6 dimensions. `BAY_WHEELS_TARGET` points the page at another dbt target folder. (#30)
- The page is split into an Analyses tab and a Data quality tab. The Data quality tab has the reconciliation per trip file, the rejects by reason, a reason by source month grid colored by share of the file and the every-rule counts. An "Explain this number" panel under the tiles shows the SQL and the rows each tile adds up from, and says whether they match the tile. (#31)
- `python -m pipeline.docs` builds the dbt docs site into `warehouse/target_docs/` and checks every built column is described; the 17 columns `int_trips_validated` passes through from staging now have descriptions. `python scripts/docs_lineage.py` captures the docs lineage graph of `fct_trips` with headless Chrome into `docs/img/dbt_docs_lineage_fct_trips.png` and checks the 25 drawn nodes against the manifest. (#32)
- The README architecture chart now draws every dbt model, seed and source (28 nodes, 27 refs) and what each part of the page reads, and a new star schema diagram shows both facts and their 6 dimensions. `python -m pipeline.diagram` (run in CI and the tests) fails when either no longer matches `manifest.json`, the warehouse column types or the page queries. (#34)
- The README has a CI badge linking to the GitHub Actions workflow and short What I learned and Next steps sections. This changelog now has a version heading per release and names the pull request behind each line. `python -m pipeline.changelog` (run in CI and the tests) fails when a merged pull request is missing from it, a version heading is malformed or out of order, or the badge does not point at a workflow that runs on push and pull_request. (#35)
- Release 1.0.0: `pyproject.toml` and `warehouse/dbt_project.yml` are at version 1.0.0 and this entry lists the measured results. `python -m pipeline.release` (run in CI and the tests) fails when the two version fields and the newest changelog heading disagree, when a results line no longer matches `bench/results_2024_full.json`, or when a `v1.0.0` tag on the commit being checked holds another version. (#36)

### Changed

- `intermediate.int_trips_validated` is now an incremental table. A new month is validated on its own and its ride ids are looked up in the rows already validated, so it no longer re-reads every raw row to find duplicates. A month that sorts before one already validated stops the build and asks for `--full-refresh`. On the full 2024 build the incremental table matches a full refresh row for row; adding December now takes 4.57 s of `dbt build` against 5.08 s before, with model time down from 4.09 s to 2.70 s. (#26)
- `python -m bench.benchmark --repeat N` times every step in N rounds and reports the median, keeping each round in the results. The README results are rerun on the full 2024 files with 3 rounds (incremental `dbt build` 5.00 s, full refresh 8.54 s, no-op 4.62 s), every data number is unchanged, and `python -m bench.readme_numbers` (run by the tests) checks every benchmark number in the README against `bench/results_2024_full.json`. The page screenshots are retaken and `docs/img/tabs.gif` walks through both tabs. (#33)

[Unreleased]: https://github.com/SameerIndrayan/bay-wheels-dbt/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/SameerIndrayan/bay-wheels-dbt/releases/tag/v1.0.0
