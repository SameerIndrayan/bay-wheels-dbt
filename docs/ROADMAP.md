# Roadmap

Done in the first session (foundation): download script with manifest, committed 1-in-50 extract, raw loader, dbt staging, validation with reject reasons, star schema with incremental `fct_trips`, station demand mart, dbt and pytest tests, benchmark, thin Streamlit page, CI.

Next, one pull request each, in this order:

1. Data-quality report: `quality/dq_report.py` writes `docs/dq_report.md` with rejected rows by reason and month.
2. Per-rule flag counts (a row can fail several rules) next to first-reason counts.
3. `dim_time_of_day` and `dim_weather_day`, with relationship tests from the fact.
4. `int_station_hourly_flows` and incremental `fct_station_hour` (in and out per station per hour).
5. Rebalancing shortage mart: running net flow with `SUM() OVER` per station and day, worst hour, hours where net outflow exceeds capacity.
6. Window-function check: running net flow at a month's last hour equals total in minus out.
7. Station cohort retention mart (first month with trips, active 1, 2, 3 months later, member vs casual share).
8. Seasonality mart: 28-day moving average, month index, rain vs dry day lift within month and weekday type.
9. Make the validation step incremental so a new month does not rescan all raw rows; measure again.
10. `docs/findings.md` with one finding per analysis, numbers from the full 2024 run.
11. Streamlit: net-flow heatmap, cohort triangle, seasonality chart.
12. Streamlit: lineage panel per mart read from dbt `manifest.json`.
13. Streamlit: data-quality tab and an "explain this number" panel with row counts.
14. dbt docs site and its lineage graph screenshot.
15. Re-measure benchmark on the full year, refresh README results and screenshots.
16. README: CI badge, "What I learned", "Next steps"; CHANGELOG.md; v1.0.0 release.
