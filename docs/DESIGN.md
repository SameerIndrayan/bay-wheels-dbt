# Design: bay-wheels-dbt

## Problem
Bike-share operations and analytics teams need to answer where bikes run short, when, and which riders stay, but the public Bay Wheels trip files are messy: dockless rides without station ids, impossible durations, swapped timestamps, coordinates outside the Bay Area, duplicate ride ids and schema drift between months. This project builds a tested ELT warehouse in DuckDB with dbt that turns twelve months of raw trip files, station metadata and daily weather into a star schema. It then answers four questions with SQL window functions: station demand ranking, net-flow rebalancing shortages by hour, station cohort retention (stations grouped by their first month with trips, split by member vs casual rides) and weather-adjusted seasonality. A data-quality report counts every rejected row and gives the reason, so a reader can see that the cleaning changed the numbers by a stated amount.

Target roles: Analytics Engineer, Data Engineer, Data Analyst and Data Science roles at small and mid-size companies that ask for dbt, warehouse modeling, ELT pipelines and SQL (Fireworks, Mill, IDME, Simbe, T-Mobile, HPE, Allstate, Pacific Life)

## Data (real, public)
- Bay Wheels system data, monthly trip files (e.g. 2024 months, file pattern YYYYMM-baywheels-tripdata.csv.zip): https://s3.amazonaws.com/baywheels-data/202406-baywheels-tripdata.csv.zip (Bay Wheels System Data License Agreement (public, open use with attribution; terms at https://www.lyft.com/bikes/bay-wheels/system-data))
- Bay Wheels bucket index (lists all available monthly files): https://s3.amazonaws.com/baywheels-data/index.html (Bay Wheels System Data License Agreement)
- Bay Wheels GBFS station_information (station names, coordinates, capacity): https://gbfs.lyft.com/gbfs/2.3/bay/en/station_information.json (Bay Wheels System Data License Agreement (GBFS open feed, no key))
- Open-Meteo Historical Weather API, daily temperature, precipitation and wind for San Francisco (37.7749, -122.4194): https://archive-api.open-meteo.com/v1/archive?latitude=37.7749&longitude=-122.4194&start_date=2024-01-01&end_date=2024-12-31&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max&timezone=America%2FLos_Angeles (CC BY 4.0 (Open-Meteo, free without API key for non-commercial use))

Project type: dbt-analytics-pipeline

## Architecture
data-pipeline; UI: single-page-visualization; stack: Python 3, dbt-core, dbt-duckdb, DuckDB (local file warehouse; no cloud warehouse used), SQL with window functions (RANK, LAG, SUM OVER, NTILE, FIRST_VALUE), Streamlit, Plotly, pandas (only for the UI layer), requests, pytest, GitHub Actions (optional, runs dbt build on a small sample)

The README architecture and star schema diagrams are checked against the dbt manifest by `pipeline/diagram.py`. The version in `pyproject.toml` and `warehouse/dbt_project.yml`, the newest changelog release and its measured results are checked against each other and the benchmark json by `pipeline/release.py`.

## Modules
- extract/download.py: fetches monthly zips, station JSON and weather JSON, writes a manifest.json with source URL, retrieval date, byte size and sha256 for each file
- extract/load_raw.py: loads files unchanged into the DuckDB raw schema with a _source_file and _loaded_at column, handling column drift across months
- dbt staging models: stg_trips (types, renamed columns, timestamps parsed in America/Los_Angeles), stg_stations, stg_weather
- dbt intermediate models: int_trips_validated (flags each rule that fails, one row per ride with reject_reason, duplicates found inside it so no separate int_trips_deduped), int_station_hourly_flows (in and out per station per hour)
- dbt marts, star schema: fct_trips (incremental by month, unique_key ride_id), fct_station_hour (incremental), dim_station, dim_date, dim_time_of_day, dim_rider_type, dim_bike_type, dim_weather_day
- dbt analyses with window functions: station_demand_rank, rebalancing_shortage (running net flow with SUM OVER and the worst hour per station), station_cohort_retention (first_value cohort month per station, months since first trip, member vs casual share), seasonality (28-day moving average and year-over-year-style month index, rain vs dry day lift)
- dbt tests: generic unique, not_null, relationships, accepted_values plus custom singular tests for impossible trips (negative duration, over 24 hours, under 60 seconds, end before start, coordinates outside the Bay Area box, start equals end station with under 2 minutes) and a reconciliation test that raw rows = fct rows + rejected rows
- quality/dq_report.py: builds rejected-row counts by reason and month from the rejects table and writes docs/dq_report.md
- quality/findings.py: writes docs/findings.md with the query behind every number, --check compares it with the warehouse
- quality/findings_sql.py: the named queries findings.py runs and prints, kept apart so the text code stays short
- pipeline/run.py: load plus dbt build in one command; bench/benchmark.py: timings and counts into bench/results_*.json
- pipeline/docs.py, pipeline/diagram.py, pipeline/changelog.py, pipeline/release.py: checks that the dbt docs, README diagrams, changelog and release entry still match the code and data
- app/streamlit_app.py: Plotly charts for the four analyses, a lineage view per mart read from dbt manifest.json, the data-quality table, an 'explain this number' panel showing the SQL and the row counts behind each metric, and CSV export of each chart's data
- docs/HOW_IT_WORKS.md: plain explanation of ELT, layers, star schema, incremental logic and each test, written for a data science student
- docs/findings.md: one short written finding per analysis, with the numbers copied from the model output

## Results to measure
- Rows loaded raw vs rows in fct_trips vs rows rejected, with the three numbers reconciling exactly (zero unexplained rows)
- Percent of rides rejected per rule and per month (e.g. share with duration under 60 seconds, share with missing station id kept as dockless rather than rejected)
- Count of dbt tests passing (target: all generic and custom tests pass on a full build), and number of columns with descriptions in the dbt docs (target: 100% of mart columns)
- Incremental run time vs full refresh run time on the same data, in seconds, and rows processed on a second run after adding one new month
- Top 10 stations by trips and by share of total, plus the rebalancing shortage metric: stations and hours where cumulative net outflow exceeds station capacity from GBFS
- Cohort retention: share of stations from each first-trip month that still have trips 1, 2 and 3 months later, and how the member vs casual mix of those trips moves
- Weather effect: difference in average daily trips on days with rain over 2 mm vs dry days, within the same month and weekday type

## Tests
- Generic dbt tests: unique and not_null on every primary key, relationships from fct_trips to every dimension, accepted_values on rider type and bike type
- Custom singular dbt tests for impossible trips: duration under 0, over 24 hours, end before start, coordinates outside lat 36.9 to 38.2 and lon -123.1 to -121.5
- Reconciliation test: raw row count equals fct_trips plus rejected rows for every source month
- Hand-checked fixture: a seed of about 30 hand-written trips with known expected outputs (hourly flow, station cohort month, rejection reason) compared against the model results with dbt unit-style singular tests
- Incremental test: run build twice, assert the second run adds zero duplicate ride_ids and a new month adds only its own rows
- pytest for download.py manifest writing (URL, date, sha256) using a local tiny zip, and for dq_report.py counts
- Window function checks: running net flow at the last hour of a month equals the month's total inflow minus outflow per station

## Demo
One screenshot of the Streamlit page titled 'Bay Wheels warehouse': top row of metric tiles (rides loaded, rides rejected with percent, tests passing), a Plotly heatmap of net bike flow by station-hour with the worst shortage stations marked, a station cohort retention triangle, a bar chart of rejected rows by reason, and a lineage panel showing raw to staging to intermediate to fct_trips and its dimensions, with an 'explain this number' box open beside one metric showing its SQL and row counts. A second screenshot shows the dbt docs lineage graph for fct_trips.

## Changes from the first draft
- Rider cohorts were replaced by station cohorts. The public trip files have no rider or account id (only ride_id, which is unique per ride), so no analysis can follow one rider from month to month. A cohort of stations by first month with trips uses only columns that exist, and member vs casual is kept as a split inside each cohort.
- Trip files name stations by their short code (for example SF-G10-2), while the GBFS feed keys stations by a UUID. dim_station is keyed by the short code (GBFS short_name), and stations that appear in trips but no longer in the live feed are kept with an unknown capacity.
- The station feed is a current snapshot, not a 2024 history, so capacity used in the shortage metric is today's capacity. This is stated in the limitations.
