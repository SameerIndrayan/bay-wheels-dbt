# Changelog

## [Unreleased]

- `python -m quality.dq_report` writes `docs/dq_report.md`: rejected rows by reason and by source month, percent of raw, the raw = fact + rejected check and one example row per reason. The report from the full 2024 run is committed.
- New mart `marts.trip_rule_failures` with one row per rejected row and rule it fails, so a row failing two rules is counted under both. `docs/dq_report.md` shows this every-rule view next to the first-reason counts: in 2024, 32,230 of 55,991 rejected rows fail more than one rule, and same_station_under_2_min is failed by 42,244 rows, not the 10,878 the first-reason table shows.
- New dimensions `marts.dim_time_of_day` (hour, part of day, am and pm commute peak) and `marts.dim_weather_day` (Open-Meteo daily weather, rain day when over 2 mm, dry / light / rain), joined from `fct_trips.start_hour` and `fct_trips.start_date` with relationships tests. The full build now runs 69 dbt tests.
- New `intermediate.int_station_hourly_flows` and incremental `marts.fct_station_hour`: clean trips out, trips in and net flow per station and clock hour, out at the start hour and in at the docked hour. A new month rebuilds every station hour its trips touch from all months, so hours on a month boundary keep the earlier file's trips; the incremental table matches a full refresh row for row on the full 2024 build. The full build now runs 85 dbt tests.
