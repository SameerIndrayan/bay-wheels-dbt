# Roadmap

Done in the first session (foundation): download script with manifest, committed 1-in-50 extract, raw loader, dbt staging, validation with reject reasons, star schema with incremental `fct_trips`, station demand mart, dbt and pytest tests, benchmark, thin Streamlit page, CI.

Done since: data-quality report (`quality/dq_report.py`, `docs/dq_report.md`); per-rule failure counts (`trip_rule_failures`) next to the first-reason counts; `dim_time_of_day` and `dim_weather_day` with relationship tests from the fact; `int_station_hourly_flows` and incremental `fct_station_hour`; the rebalancing shortage marts with the running net flow check; the station cohort marts with the cohort triangle; the seasonality marts with the 28-day moving average and the rain lift; incremental `int_trips_validated`; `docs/findings.md` written by `quality/findings.py`; the net flow heatmap on the page; the cohort triangle and daily trips chart on the page; the lineage panel per mart from the dbt manifest; the data-quality tab and the explain this number panel; the dbt docs site and its `fct_trips` lineage screenshot; the benchmark rerun on the full year as the median of 3 rounds with the README numbers checked against it, and the tabs GIF; the README architecture and star schema diagrams checked against the manifest; the CI badge, What I learned and Next steps in the README and the 1.0.0 changelog checked against the merged pull requests; release 1.0.0 with both version fields bumped, the measured results in the changelog checked against the benchmark json by `pipeline/release.py`, and the `v1.0.0` tag.

Next, one pull request each, in this order:

1. ~~`int_station_hourly_flows` and incremental `fct_station_hour` (in and out per station per hour).~~ Done.
2. ~~Rebalancing shortage mart: running net flow with `SUM() OVER` per station and day, worst hour, hours where net outflow exceeds capacity.~~ Done.
3. ~~Window-function check: running net flow at a month's last hour equals total in minus out.~~ Done.
4. ~~Station cohort retention mart (first month with trips, active 1, 2, 3 months later, member vs casual share).~~ Done.
5. ~~Seasonality mart: 28-day moving average, month index, rain vs dry day lift within month and weekday type.~~ Done.
6. ~~Make the validation step incremental so a new month does not rescan all raw rows; measure again.~~ Done.
7. ~~`docs/findings.md` with one finding per analysis, numbers from the full 2024 run.~~ Done.
8. ~~Streamlit: net-flow heatmap with shortage stations marked, cohort triangle, seasonality chart.~~ Done.
9. ~~Streamlit: lineage panel per mart read from dbt `manifest.json`.~~ Done.
10. ~~Streamlit: data-quality tab and an "explain this number" panel with row counts.~~ Done.
11. ~~dbt docs site and its lineage graph screenshot.~~ Done.
12. ~~Re-measure benchmark on the full year, refresh README results and screenshots.~~ Done.
13. ~~README: CI badge, "What I learned", "Next steps"; CHANGELOG.md; v1.0.0 release.~~ Done.
