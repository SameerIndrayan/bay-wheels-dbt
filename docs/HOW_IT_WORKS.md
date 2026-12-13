# How it works

Written for someone who knows Python, pandas and SQL basics but has not used dbt or built a warehouse. To see the whole method on 22 rows you can check by hand, start with [WORKED_EXAMPLE.md](WORKED_EXAMPLE.md).

## ELT, not ETL

ETL cleans data before it is stored. ELT stores the raw data first, unchanged, and does the cleaning inside the database with SQL. The advantage: when a cleaning rule turns out to be wrong you change the SQL and rebuild, you never have to download again, and you can always compare the cleaned table to the raw rows.

Here:

- **E**xtract is `extract/download.py`. It saves the files and a `manifest.json` that says where each file came from, when, how big it was and its sha256 hash (a fingerprint that changes if one byte changes).
- **L**oad is `extract/load_raw.py`. It puts each file into DuckDB under the `raw` schema without changing any value. Every trip column is stored as text, even dates and numbers, so nothing is lost if a value is malformed. Each row gets `_source_file` (which file it came from) and `_loaded_at`. A `load_log` table counts rows per file. Columns are matched by name, and a name the table has not seen becomes a new text column. DuckDB treats `RIDE_ID` and `ride_id` as the same name, so the loader compares names in lower case: a month whose header only changes letter case goes into the existing columns instead of stopping the load with "column already exists". A month with a header and no rows loads 0 rows and is still logged, so a rerun skips it.
- **T**ransform is dbt.

## DuckDB

DuckDB is a database that lives in one file, like SQLite, but is built for analytics (scanning millions of rows and aggregating). No server is needed. `warehouse/bay_wheels.duckdb` is the whole warehouse.

## dbt

dbt is a tool that runs SQL `select` statements in the right order and saves each result as a view or table. Each `.sql` file in `warehouse/models/` is one model. Inside a model, `{{ ref('stg_trips') }}` means "the table made by stg_trips"; dbt uses those references to work out the order (the lineage graph). `{{ source('raw', 'trips') }}` points at a table that dbt did not make, the raw data.

`dbt build` does everything: loads the seeds (small CSVs in `seeds/`), builds the models in order, and runs the tests after each model.

`.yml` files next to the models hold the description of each column and the tests.

## The layers

1. **staging** (views): one model per source. Rename columns, cast types (`try_cast` returns null instead of crashing on bad values), pull rows out of the JSON documents. No rows are removed.
2. **intermediate**: `int_trips_validated` (an incremental table, see below) adds one true/false column per cleaning rule and then `reject_reason`, which is the *first* rule the row fails. Using the first rule means every bad row is counted exactly once, so the reject counts add up.
3. **marts** (tables): what an analyst queries. The star schema plus analysis tables.

## The cleaning rules, in order

| Rule | Why |
|---|---|
| missing_ride_id | cannot be a key |
| duplicate_ride_id | the same ride twice; the first copy (earlier file) is kept |
| missing_timestamp | start or end time missing or not a date |
| end_before_start | impossible |
| over_24_hours | most likely a bike that was not docked properly or went missing, not a ride |
| under_60_seconds | false starts, re-docks |
| missing_start_location | cannot place the ride |
| missing_end_location | no end station and no end point, the bike was never returned |
| outside_bay_area | a point outside lat 36.9 to 38.2, lon -123.1 to -121.5, usually a GPS error like 0,0 |
| same_station_under_2_min | took a bike out and put it straight back |
| unknown_rider_type / unknown_bike_type | values outside the known lists |

Dockless rides (no station id) are kept and flagged, because they are real rides.

### First reason vs every rule

The first-reason count answers "why was this row thrown away" with one answer per row, which is what makes raw = fact + rejected add up. Its weakness is that it hides overlap: a 30-second ride that starts and ends at the same dock fails under_60_seconds and same_station_under_2_min, but it only shows up under under_60_seconds because that rule is checked first. Looking at the first-reason table alone, same_station_under_2_min looks like a small problem (10,878 rows in 2024) when 42,244 rows actually break it.

`trip_rule_failures` fixes this by *unpivoting* the flags: turning the twelve true/false columns into rows, one row per (rejected row, rule it fails). In SQL that is one small `select ... where fails_<rule>` per rule glued together with `union all` (dbt writes the twelve selects from the rule list in `macros/reject_rules.sql`). Each row also carries `reject_reason`, `is_first_reason` (true for exactly one row per rejected line) and `rules_failed`.

- Count all rows per `failed_rule`: how many rows break each rule.
- Count only `is_first_reason` rows: the same numbers as `trip_rejects`.
- Count rows where `is_first_reason` is false, grouped by `reject_reason` and `failed_rule`: which rule hides which.

A flag that comes out null (for example the Bay Area check on a row with no coordinates, or the duration rules on a row with no end time) means the rule could not be checked, so it is not counted as a failure, the same way `reject_reason` treats it.

One overlap to read with care: a row that ends before it starts has a negative duration, which is also "under 2 minutes", so if it starts and ends at the same station it also fails same_station_under_2_min (13 rows in 2024). That second rule is a side effect of the first, not a separate problem.

## Window functions used

A window function computes a value for each row using other rows, without collapsing the rows like `group by` does.

- `row_number() over (partition by ride_id order by source_file, started_at)` numbers the copies of each ride id: 1 for the first, 2 for the next. Anything above 1 is a duplicate.
- `rank() over (order by trips_started desc)` gives the busiest station rank 1. Ties get the same rank and the next rank is skipped (1, 2, 2, 4).
- `sum(trips_started) over ()` with an empty window is the grand total on every row, so `trips_started / sum(...) over ()` is the share.
- `sum(trips_started) over (order by trips_started desc rows between unbounded preceding and current row)` is a running total down the ranking: "the top N stations hold X% of starts".
- `ntile(4) over (order by trips_started desc)` splits stations into four equal-sized groups.
- `sum(net_flow) over (partition by station_code, flow_date order by hour_start rows between unbounded preceding and current row)` is the running net flow in the shortage mart: for each station it adds up the hours of one day in order and starts again at 0 at midnight, because `partition by` cuts the rows into separate groups. The same sum with `partition by station_code, flow_month` runs over the whole month.
- `row_number() over (partition by station_code order by running_net_flow, hour_start)` puts each station's lowest running value first; keeping row 1 gives the worst hour, and `hour_start` in the order makes the earliest hour win a tie.
- `first_value(activity_month) over (partition by station_code order by activity_month ...)` gives each station its first active month, its cohort, and `lag(activity_month)` the month it was last active before this one (see Station cohorts below).
- `avg(trips) over (order by date_day rows between 27 preceding and current row)` is the 28-day moving average, and `avg(trips) over (partition by month_start)` over `avg(trips) over (partition by year)` is the month index (see Seasonality and rain below).

## Star schema

A star schema has one **fact** table in the middle (things that happened, here rides) and **dimension** tables around it (descriptions: stations, dates, rider types, bike types). The fact holds keys that point to the dimensions. Analysts join the fact to whichever dimensions they need.

- `fct_trips`: one row per clean ride (the "grain"). Keys: `start_date`, `start_hour`, `start_station_code`, `end_station_code`, `rider_type`, `bike_type`. Measures: `duration_seconds`, `distance_km` (straight-line, haversine formula).
- `dim_station`: one row per station code. Built from the GBFS feed plus any code seen in trips that the feed no longer lists, so every key in the fact has a match.
- `dim_date`: one row per day of 2024, with weekday and weekend flags.
- `dim_time_of_day`: 24 rows, one per start hour. `part_of_day` is night (22 to 5), morning (6 to 11), afternoon (12 to 16) or evening (17 to 21). `commute_peak` is am_peak for 7 to 9 and pm_peak for 16 to 18. Those hours were picked by counting weekday starts per hour in 2024: starts jump from 45,901 at 6 to 119,401 at 7 and peak at 218,062 at 8, then fall to 104,709 at 10; in the afternoon they rise from 147,485 at 15 to 208,329 at 16, peak at 285,104 at 17 and drop to 159,554 at 19. The flag is about the hour only, so a Saturday 8 am ride is also flagged; join `dim_date.is_weekend` to keep weekday commutes.
- `dim_weather_day`: one row per day of Open-Meteo weather for San Francisco. `is_rain_day` is true when precipitation is over 2 mm (the dbt var `rain_mm_threshold`), so a day with a light drizzle is not counted as rainy. `weather_type` splits days into dry (0 mm), light (over 0 up to 2 mm) and rain (over 2 mm), so a later rain vs dry comparison can leave the in-between days out instead of lumping them with dry days. In 2024: 265 dry, 43 light, 58 rain.
- `dim_rider_type`, `dim_bike_type`: from seed CSVs.

The `relationships` test from `fct_trips.start_date` to `dim_weather_day` also checks the weather download: if a day with rides were missing from the weather file, the build would fail instead of silently dropping that day from a weather join.

Natural keys (the codes themselves) are used instead of generated surrogate ids because they are stable and readable.

`fct_station_hour` is a second fact at a coarser grain, one row per station and clock hour, and shares `dim_station`, `dim_date` and `dim_time_of_day` with `fct_trips`. Two facts sharing dimensions is sometimes called a galaxy or constellation schema; the README draws both stars in one diagram.

## Incremental model

`fct_trips` is `materialized='incremental'`. The first run builds it from everything. On later runs dbt only inserts rows whose `source_file` is not in the table yet:

```sql
{% if is_incremental() %}
  and source_file not in (select distinct source_file from {{ this }})
{% endif %}
```

So adding January 2025 only processes January 2025. `unique_key='ride_id'` with `delete+insert` means a re-processed ride replaces its old row instead of duplicating it. `tests/test_incremental.py` checks that building month by month gives exactly the same table as one full rebuild.

### Validation, incremental with a duplicate lookup

`fct_trips` reads from `int_trips_validated`. If that were a view, every run would still validate every raw row, because the duplicate rule needs to know whether a ride id was seen before, and a view answers that by numbering all 3.35 million rows with `ROW_NUMBER() OVER (PARTITION BY ride_id ...)`. So `int_trips_validated` is also an incremental table, loaded one source file at a time with the `append` strategy:

1. take only the staged rows whose `source_file` is not in the table yet (the new month),
2. look up just the new month's ride ids in the rows already validated and count how many copies each has (`earlier_copies`),
3. number the copies inside the new month with `ROW_NUMBER()` and add the earlier count, so `ride_id_copy` comes out exactly as in a full rebuild: a ride published in November and again in December is copy 1 in November and copy 2 in December,
4. apply every other rule to the new rows only; none of them looks at other rows.

Worked example from `tests/fixtures/month_edge/`: J1 is in the January file, and the February file publishes it again with milliseconds. After January, J1 is copy 1 and clean. When February is added, the February J1 is the only J1 in the new rows, so the window alone would call it copy 1; the lookup finds 1 earlier copy, so it becomes copy 2 and is rejected as `duplicate_ride_id`.

"Earlier file wins" only works if months arrive in order. If someone loads December and then a forgotten November, the November copy should have won, but the December copy is already in the fact table. The model checks for this before it runs and stops with an error asking for `--full-refresh`, which `tests/test_incremental.py` checks. A second test changes an already validated raw row by hand and checks the next incremental run leaves its result alone, which shows the old months really are not read again.

What it bought, measured by `bench/benchmark.py` on the full 2024 files when the change was made (one round): adding December, the models of an incremental `dbt build` took 2.70 seconds in total instead of 4.09, and the whole build 4.57 seconds instead of 5.08. The gain is small next to the full refresh because a build with no new file at all still pays for dbt start-up, 120 tests that each read a whole table, and the marts that are rebuilt every run. The benchmark also compares the incremental `int_trips_validated` with a full refresh row by row: 0 of 3,353,269 rows differ. The current numbers, the median of 3 rounds, are in the README.

### Station hours, incremental with a month boundary

`fct_station_hour` has one row per station and clock hour (for example TS-B, 2024-01-02 08:00) with `trips_out` (clean trips that started there that hour), `trips_in` (clean trips that were docked there that hour) and `net_flow = trips_in - trips_out`. Negative net flow means the station lost bikes that hour, which is what a rebalancing crew cares about. A ride from 8:50 to 9:05 is out in the 8:00 hour at its start station and in in the 9:00 hour at its end station, because that is when the dock emptied and when it filled. Dockless ends are left out: a bike left on the street did not take or give a dock.

It is built in two steps. `int_station_hourly_flows` (a view) turns every clean trip into two events, an out at the start station and an in at the end station, with `union all`, and counts them per station, hour and source month. `fct_station_hour` adds up the source months into one row per station and hour.

Loading it one month at a time is harder than for `fct_trips` because a station hour can get trips from two files. A ride in the January file that ends at 00:10 on 1 February counts in the 1 February 00:00 hour, and the February file adds rides that start in that same hour. If the incremental run only counted February's trips and replaced the row, the January ride would be lost. So the incremental run:

1. finds the months not in the table yet (each row keeps `source_months`, the list of months whose trips it counts),
2. finds every station hour those months touch,
3. rebuilds just those station hours from all months, and `delete+insert` on `unique_key=['station_code', 'hour_start']` swaps the old rows for the new ones.

On the full 2024 build 102 station hours get trips from two files, all within a day of a month boundary: 72 on the last day of a month (mostly late evening, because the later file also publishes rides that started before midnight) and 30 on the first. `tests/fixtures/month_edge/` is a four-trip, two-file fixture built around exactly that case, and the test checks that the edge hour goes from 0 out and 1 in after January to 1 out and 1 in after February, and that the whole table equals a full rebuild.

## Rebalancing shortage

The question: at which stations do bikes run out, and at what time of day? The trip files cannot say how many bikes were docked at a station at any moment, because nobody publishes the starting count and the vans that move bikes are not in the files. What the trips do show is how many bikes a station gained or lost since a given time.

`mart_rebalancing_shortage` takes every row of `fct_station_hour` and adds `running_net_flow`, the sum of `net_flow` from midnight up to that hour. At -5 the station has 5 fewer bikes than at midnight. Hours with no trips have no row, but they would add 0, so the running total does not need them: its value just stays the same until the next hour with a trip.

The shortage rule uses the station's capacity from the GBFS feed (number of docks). A station cannot hold more bikes than it has docks, so at midnight it has at most `capacity` bikes. If by some hour it has lost more than `capacity` bikes since midnight, it would be below zero unless someone brought bikes in. So `is_over_capacity` (lost since midnight > capacity) marks hours where the station certainly needed a refill. It is a lower bound: a station that started the day half empty runs out sooner and is not flagged.

Worked example from `tests/fixtures/shortage/`: TS-S has 2 docks. On 8 January it loses 2 bikes at 07:00 (running -2, equal to capacity, not over), then 2 out and 1 in at 08:00 (running -3, over), 1 out at 09:00 (-4, over) and 1 in at 17:00 (-3, still over). On 9 January the count starts again at 0. So TS-S has 3 shortage hours on 1 day and its worst hour is 8 January 09:00.

`mart_station_shortage` sums this up per station: the worst hour, how many shortage hours and days, the hour of day that comes up most among them, and a `rank()` on shortage hours. Stations that are no longer in the GBFS feed have no capacity, so their shortage columns are null rather than 0.

The window function check: `month_running_net_flow` is the same running sum restarted each month. At a station's last hour with a trip in a month it must equal all that month's trips in minus trips out at the station. `assert_running_net_flow_ends_at_month_total` counts those directly from `fct_trips` (an out in the month a trip started, an in in the month it was docked) and fails on any station and month where the two differ. If the window were ordered wrong, partitioned wrong or skipped rows, the last value would not match.

In 2024, 683 station hours at 46 of the 544 stations with a known capacity are over capacity, on 198 station days. 338 of the 683 fall between 15:00 and 19:59 and 596 are on weekdays. Koshland Park (27 docks) has the most, 130 hours on 36 days, with a worst point of -39 at 18:00 on 11 June 2024; Webster St at Clay St (19 docks) is second with 91. The top stations are mostly in neighbourhoods west and north of downtown San Francisco (Lower Haight, Pacific Heights, Nob Hill), which fits rides leaving them in the afternoon and not coming back the same day.

## Station cohorts

A cohort analysis groups things by when they started and follows each group over time. The usual version follows riders: of the people who first rode in March, how many still ride in April, May, June? The Bay Wheels files have no rider id, so that is impossible here. What the files do let us follow is stations. So the cohort of a station is the first month it had a clean trip, and the question becomes: of the stations that first showed up in a month, how many still have trips 1, 2 and 3 months later, and who rides from them?

`mart_station_month_activity` has one row per station and calendar month with at least one clean trip. A trip counts at its start station in the month it started and at its end station in the month it was docked, the same rule as the station hours, so a ride from 23:50 on 31 March to 00:05 on 1 April makes the start station active in March and the end station active in April. `union` (not `union all`) of the start and end sides means a round trip counts once at its station. Two window functions tag each row:

- `first_value(activity_month) over (partition by station_code order by activity_month rows between unbounded preceding and unbounded following)` puts the station's earliest month on every one of its rows, which is the cohort month. `months_since_first` is the number of whole months from it.
- `lag(activity_month) over (partition by station_code order by activity_month)` is the station's previous active month, so `months_since_previous_active` is 1 for a station that was also active the month before and 2 or more for one that came back after a quiet month.

`mart_station_cohort_retention` is the triangle. It has one row per cohort month and month offset, from 0 up to the last month in the data, which is why it is a triangle: the January cohort has 12 rows, the December cohort only 1. Rows are generated for every offset first and then joined to the activity, so a month where no station of the cohort was active still shows up as 0 instead of going missing. A month after the data ends has no row at all, which is different from 0: nobody knows yet.

- `share_active` is active stations divided by cohort stations. It is not cumulative: a station that skips a month and comes back counts as active again.
- `rides`, `member_rides` and `casual_rides` count distinct rides that started or ended at any station of the cohort in that month. Distinct matters: a ride between two stations of the same cohort is one ride, not two. Summing the station rows would count it twice.
- `member_share` is member rides over rides, and `first_month_member_share` repeats month 0's value on every row (`first_value` again) so the drift is one subtraction.

Worked example from `tests/fixtures/cohort/`: TS-A, TS-B and TS-C first have trips in January, so the January cohort has 3 stations. In February only TS-A has trips (1 of 3 active), in March TS-A and TS-C (2 of 3), in April TS-A and TS-B (2 of 3). TS-N is the February cohort: active in February, quiet in March (share 0, member share null) and back in April. The full table, ride by ride, is in `tests/fixtures/README.md`.

`assert_cohort_triangle_consistent` fails if a cohort is not fully active in its own month, if the cohort sizes do not add up to the number of distinct station codes in `fct_trips` (counted again from the fact), if a station month or a triangle cell appears twice, or if a station is active before its cohort month.

Two things to keep in mind when reading the 2024 numbers. First, the files start in January 2024, so the January cohort is every station that was already running, 554 of the 585 codes; it is "stations already open", not "stations opened in January". Second, a cohort is the first month a station code appears, and codes change. Some later cohorts are real new stations (3rd St at King St from March, West Crissy Field from April), some are temporary event stations (Outside Lands in August, Hardly Strictly Bluegrass in October, both active one month only, which is why August's cohort reads 0 after month 0), and some are the same dock under a new code (`Sf-Z17` until June and `SF-Z17` from July, both Alemany Blvd at Ocean Ave). So a "new" cohort can be a rename, and a January station that goes quiet can be the same rename seen from the other side.

In 2024 the January cohort stays almost whole: 553 of 554 are active in February, 552 in March, 551 in April (99.46%) and 534 in December (96.39%). Its member share is 74.99% in January, 74.00% in April and 79.87% in December. The 31 stations that first appear later hold 102,886 of the 6,159,138 station rides counted in `mart_station_month_activity` (a ride counts once at each of its stations there).

## Seasonality and rain

The question: how much does rain cut ridership? The easy answer compares the average day with rain to the average day without. In 2024 that says rain days have 46.5% fewer trips. The catch is that rain in San Francisco falls mostly in winter, and winter is quiet anyway, so part of that gap is just "it is January". To take season out, a rain day should only be compared with dry days that are otherwise alike.

`mart_daily_trips` has one row per calendar day, with the clean trips that started that day. It is built from `dim_date`, not from the trips, so a day without a single trip is still a row with 0. That matters for the moving average:

- `avg(trips) over (order by date_day rows between 27 preceding and current row)` averages this row and the 27 rows before it. `ROWS` counts rows, not days. If a day with no trips had no row, the window would quietly stretch over 29 days. With one row per day, 28 rows are always 28 days. `RANGE BETWEEN INTERVAL 27 DAY PRECEDING` would also work, but the date spine keeps the rule simple and also makes the zero day count in the averages below.
- For the first 27 days the window is short. `ma28_days` says how many days are in it, and `trips_ma28` is left null until there are 28, so the start of the series is not a noisy average of a few days.
- `month_index` is `avg(trips) over (partition by month_start) / avg(trips) over (partition by year)`. Both are window averages, so every day carries its month's mean and the year's mean without a `group by`. 1.34 for October 2024 means an October day had 34% more trips than the average 2024 day.

`mart_rain_lift` groups the days by month and weekday type (Monday to Friday, or Saturday and Sunday) and compares inside each group. Weather types come from `dim_weather_day`: rain is over 2 mm, dry is 0 mm, and the light days in between are left out of both sides so a drizzle does not water down either average. `rain_lift = rain mean / dry mean - 1`, so -0.3 is 30% fewer trips. A group with no rain day or no dry day has a null lift, it has nothing to compare.

To get one number for the year, each rain day is set against the dry mean of its own group: the lift is total trips on rain days over the trips those days would have had at their group's dry mean, minus 1. That is the same as weighting each group by its rain days. `bench/benchmark.py` works it out from `mart_rain_lift`.

Worked example from `tests/fixtures/seasonality/`: 38 days with 2 trips a day except a spike of 4 on 5 January, no trip on 10 January, and rain days with 1, 0 and 1 trips. The 28-day average on 2 February covers 6 January to 2 February: 56 - 2 (10 Jan) - 1 (16 Jan) - 2 (20 Jan) = 51, over 28 is 1.821429. If 10 January had no row, the same 28 rows would reach back to 5 January and give 2.0. Every value is in `tests/fixtures/README.md`.

`assert_seasonality_consistent` fails if the series skips a day, if its trips do not add up to `fct_trips`, if the 28-day average differs from the same mean computed with a plain self join on `date_day between d - 27 and d`, or if a group's rain, dry and light days do not fit in its days.

In 2024: the plain gap is -46.5%, the within-month and weekday-type lift is -37.4%, so about 9 points of the plain gap is season. Rain costs more on weekends (-46.6% on 21 rain days) than on weekdays (-32.6% on 37 rain days): commuters still ride, people out for fun do not. All 14 groups with both kinds of day show fewer trips on rain days. This is still an observational comparison, not an experiment. Rainy weeks can differ in other ways (a holiday week, a storm warning that kept people home), and with one to eight rain days per group a single odd day moves a group's lift a lot.

## Tests

- **Generic dbt tests** in the `.yml` files: `unique` and `not_null` on every key, `relationships` (every key in the fact exists in its dimension), `accepted_values` (rider type is member or casual).
- **Singular dbt tests** in `warehouse/tests/`: a SQL query that should return zero rows. If it returns rows, the test fails and those rows are the evidence. Four check that no impossible trip reaches the fact table. `assert_raw_reconciles` checks, per source file, raw rows = fact rows + rejected rows. `assert_station_demand_shares_sum_to_one` checks the window function maths. `assert_rule_failures_match_rejects` checks, per source file, that the first-reason rows in `trip_rule_failures` equal `trip_rejects` and that its row count equals the sum of `rules_failed`. `assert_station_hour_unique` checks there is one row per (station_code, hour_start), and `assert_station_hour_matches_trips` checks, per station, that the outs and ins in `fct_station_hour` add up to the station starts and ends in `fct_trips`; a wrong incremental run that dropped or double counted a boundary hour fails one of the two. `assert_shortage_hour_unique` checks the shortage mart keeps the same grain after its join to `dim_station`, and `assert_running_net_flow_ends_at_month_total` checks the running net flow, `assert_cohort_triangle_consistent` the cohort triangle, and `assert_seasonality_consistent` the daily series and its moving average, as described above.
- **pytest** in `tests/`: runs the whole pipeline on `tests/fixtures/mini/`, 22 made-up trips each built to hit one rule, and compares results with answers worked out by hand (for example 0.01 degree of latitude is 1.112 km, and 2024-01-03 with 6.2 mm of rain is a rain day while 2024-01-02 with 0 mm is dry). `tests/fixtures/shortage/` is a nine-trip fixture where a 2-dock station drains past its capacity; `tests/test_shortage.py` checks every running value in it against the table in `tests/fixtures/README.md`. `tests/fixtures/cohort/` is an eleven-trip, four-file fixture with five stations in three cohorts, and `tests/test_cohort.py` checks every station month and every triangle cell against the table worked out by hand. `tests/fixtures/seasonality/` is a 38-day series with set trip counts and rain days, and `tests/test_seasonality.py` checks the 28-day average at the edges of the window, the month index and every lift cell against the hand table. It also tests the download manifest, the loader's handling of new columns, the incremental logic on the real extract, and the Streamlit page.

## The benchmark and the README numbers

`python -m bench.benchmark --src data/raw --repeat 3` builds the warehouse from empty three times. Each round times a full refresh of all 12 files, then a second warehouse with 11 files that gets December added (the incremental run), then one more build with no new file. One run on a laptop can be off by a few tenths of a second because of whatever else the machine is doing, so the benchmark keeps every round in `timings_seconds_each_round` and reports the median: with 3 rounds that is the middle one, so one slow round does not move it. The row counts have to come out the same in every round, otherwise the benchmark stops, since only the clock is allowed to change.

The README quotes many of these numbers. `bench/readme_numbers.py` rebuilds each table row and sentence it expects from `bench/results_2024_full.json` (and the sample line from `bench/results_sample.json`) and looks for it in `README.md` word for word; `tests/test_readme_numbers.py` runs it, so a rerun of the benchmark that changes a number fails the tests until the README is updated. It only checks numbers the benchmark writes; the ones from the data-quality report and the findings file are checked by `quality.findings --check` and by their own tests.

The screenshots come from `python scripts/screenshot.py` with the page running on port 8599 on the full warehouse. Besides the still images it saves `docs/img/tabs.gif`: it scrolls each section heading of the Analyses tab to the top of the window and takes a picture, switches to the Data quality tab and does the same, and `scripts/gif.py` scales the 10 pictures to 900 pixels wide and puts them in one looping GIF with Pillow.

## The data-quality report

`quality/dq_report.py` reads three tables from the finished warehouse and writes [dq_report.md](dq_report.md):

- `raw.load_log`: how many lines each trip file had when it was loaded.
- `marts.fct_trips` and `marts.trip_rejects`: where each line ended up. Both keep `source_file`, so counts can be lined up per file.

It prints the reconciliation line (raw = fact + rejected + unexplained, where unexplained should be 0), rejected rows per reason as a percent of raw and of all rejects, then the every-rule view from `marts.trip_rule_failures` (rows breaking each rule, how many of those were counted under it as first reason, how many were hidden by an earlier rule, and which first reason hides which rule), the same counts per source month, a reason by month grid, and the first real rejected row per reason so anyone can find it in the downloaded file and check the reason by eye.

"Source month" is the file a row came from, not the day the ride started: a ride that starts on 31 May and ends on 1 June is in the June file, and if May also published it, the June copy is the one rejected as a duplicate.

`tests/test_dq_report.py` checks the counts on the 22-row fixture (16 rejects, 3 of them under_60_seconds, so 3 / 22 = 13.636% of raw) and on a small two-month warehouse built by hand inside the test, including a deliberately missing fact row that must show up as 1 unexplained row. For the every-rule view it checks that fixture row P1 (30 seconds long, starting in New York) is counted under both under_60_seconds and outside_bay_area: 17 rule rows from 16 rejected rows, outside_bay_area 3 instead of 2.

## The findings file

`quality/findings.py` writes [findings.md](findings.md), one short finding for each of the four analyses. Every number in it comes from a named SQL query in the `QUERIES` dict in `quality/findings_sql.py`, and the file prints each query under the finding that uses it, so a reader can see exactly which mart and which columns a number came from. `findings.py` itself only turns the query rows into text: one function per section, with small helpers for the parts that change when a run is too short (no shortage hour, no full 28-day window, no rain day with a dry day to compare). Two flags make that checkable:

- `python -m quality.findings --query rain_matched` runs one query and prints its rows, so one number can be checked without reading the rest.
- `python -m quality.findings --check` builds the text again from the warehouse and exits with 1 if it differs from the committed file, so a number edited by hand or left over from an older build shows up.

Some numbers are worked out from two query results rather than read straight from one row. The "points of the plain gap that are season" in the rain finding is the matched lift minus the plain lift (-37.4 minus -46.5 is 9.1 points). The share of shortage hours one station holds is its shortage hours over the total (130 of 683 is 19.0%). Both are done in `render`, next to the sentence that prints them.

The rain lift inside month and weekday type pools the cells by weighting each cell with its rain days: the sum of rain days times the rain-day mean over the sum of rain days times the dry-day mean, minus 1. That is the same as asking "if each rain day had been a dry day of its own month and day type, how many trips would it have had", and comparing the totals.

`tests/test_findings.py` runs the queries on the shortage, cohort and seasonality fixtures and on the 22-row mini fixture and compares them with the hand tables in `tests/fixtures/README.md` (for example the mini fixture has 5 station starts, 3 of them at TS-A, so the busiest station holds 60%). It also checks that every query is printed in the file and that `--check` fails after a number is changed by hand.

## The worked example

[WORKED_EXAMPLE.md](WORKED_EXAMPLE.md) walks the 22-row mini fixture through every step with the arithmetic written out. Its prose is written by hand, but its tables are not typed: `quality/worked_example.py` builds the fixture in a temp folder, runs one query per table and prints them as markdown, and `--check` exits with 1 if any of the six tables is not in the doc word for word. `tests/test_worked_example.py` runs that check on the `mini` build the other tests use, shows that a changed count is caught, and redoes the haversine, the demand shares and the TS-A running sums in plain Python.

## The page

`app/streamlit_app.py` reads the marts with DuckDB. Each chart has a "How this number is made" box with the exact SQL and a CSV download of the rows behind it. If the download manifest lists a file that failed, the page says so instead of showing a partial number as complete.

The net flow heatmap has one row per station and one column per hour of day (0 to 23). Each cell is the station's trips in minus trips out in that hour, summed over the whole year from `fct_station_hour` and divided by the number of days the table covers (366 for 2024). `fct_station_hour` has no row for an hour with no trips, so the query crosses the stations with the 24 rows of `dim_time_of_day` first and fills the missing hours with 0; dividing only by the days that had a row would make quiet stations look busier than they are. Red cells lose bikes on an average day, blue cells gain them, and gray is 0.

The stations are the top N by clean trips started (`mart_station_demand`) plus the top M by shortage hours (`mart_station_shortage`), with two sliders for N and M. A station that ran short at least once gets its shortage hours in its label and a circle at its most common shortage hour. The circle often sits hours after the reddest cells: a shortage is counted on the running total since midnight, so a station that loses bikes at 8:00 and gets few back stays down all day and crosses its dock count in the afternoon.

The query is checked by hand on the `shortage` fixture in `tests/test_app_metrics.py`: over its 2 days TS-S loses 3 bikes in the 7:00 hour (K1, K2 and K8), so its cell is -1.5, and its hours add up to -3, the same month total as `test_shortage.py`. `tests/test_app_page.py` runs the page with Streamlit's AppTest on that fixture and checks the cell values, the labels and the one circle at 8:00, that the sliders change the rows, and, when `warehouse/bay_wheels.duckdb` has been built, that the page runs on the full year with Market St at Steuart St on the first row and a circle for Koshland Park.

The cohort triangle reads `mart_station_cohort_retention` as it is, one row per cohort and month since the cohort's first month. Each row of the chart is a cohort (its first month and, in brackets, how many stations it has), each column is months since that first month, so the first column is always 100% and the triangle gets shorter the later a cohort starts. A radio button switches the cells between two numbers: the share of the cohort's stations with at least one clean trip that month, and the member share of the rides at those stations. Two kinds of empty cell mean different things and are kept apart. A cell past December 2024 is blank because the month is not in the data yet. A cell inside the data where no station of the cohort had a ride shows 0% in the active view and "no rides" in the member view, because a member share of 0 rides is not 0, it is undefined.

The daily trips chart reads `mart_daily_trips`: the thin light line is trips per day, the dark line is the 28-day moving average, and orange dots sit on the daily line on rain days (over 2 mm in `dim_weather_day`; a wet day up to 2 mm counts as light and is not marked). The average line starts on the 28th day, because the mart leaves it empty until the window holds 28 calendar days; drawing it from day 1 would show an average of 1, 2, 3 days as if it were the same thing. The chart shows rain days falling below the line, but it cannot by itself say how much of that is rain and how much is winter, since most rain days are in the quiet months. That is what `mart_rain_lift` is for (see the seasonality section).

Both are checked with AppTest in `tests/test_app_page.py`. On the `cohort` fixture the triangle cells are the hand table in `tests/fixtures/README.md` (the January cohort of 3 stations is 100%, 33%, 67%, 67%; the February cohort shows "no rides" in March in the member view). On the `seasonality` fixture the chart has 38 days and 72 trips, no average for the first 27 days, 53/28 on 28 January, and dots on exactly 16 January, 20 January (0 trips) and 6 February, not on the light rain day 23 January. `tests/test_app_metrics.py` checks the two queries on the same fixtures.

### Data-quality tab and the explain panel

The page has two tabs. Analyses holds the charts above; Data quality holds the cleaning numbers that `docs/dq_report.md` also prints, but live from the warehouse the page points at:

- **Reconciliation per file**: one row per trip file from `raw.load_log`, with the lines the loader copied, the rows of that file in `fct_trips`, the rows in `trip_rejects` and what is left (`raw - fct - rejected`). Both tables carry `source_file`, so the counts are joined on it. Unexplained must be 0 in every row; if it is not, a raw line got lost or counted twice between layers.
- **Rejected rows by reason**: one bar per first failing rule.
- **Rejected rows by reason and month**: a grid with a row per reason and a column per source file. The query crosses every reason with every file before counting, so a month where a reason never happened is a 0 cell, not a missing one. The color is the share of that file's lines, because a count alone would make the busy summer files look dirtier just for being bigger; the number written in the cell is the count.
- **Every rule each rejected row breaks**: from `trip_rule_failures`, rows breaking each rule, how many were counted under it as first reason and how many were hidden by a rule checked earlier.

The "Explain this number" panel sits under the four tiles. Pick a tile and it shows the SQL that breaks the tile down and the rows that come out: rows per file from the load log for raw rows, rows per file in `fct_trips`, rows per file and reason in `trip_rejects`. It adds the rows column up and says whether that matches the tile, which is computed by a different query (`row_reconciliation`), so the two act as a check on each other. The dbt tests tile is not SQL: it counts the results whose `unique_id` starts with `test.` in `run_results.json` and the panel lists them by status, plus the names of any that did not pass.

`tests/test_app_metrics.py` checks the queries by hand on two fixtures. On `mini` (one file, 22 lines) the file row is 22 = 6 + 16 + 0, the grid has 12 reasons in one column adding up to 16, and P1 makes outside_bay_area 3 rows broken with 2 counted first and 1 hidden. On `month_edge` (two files) January is 2 = 2 + 0 and February 3 = 2 + 1, the one reject being the February copy of J1, so the grid is `duplicate_ride_id`: 0 in January and 1 (33.333% of 3 lines) in February. `tests/test_app_page.py` runs the page with AppTest on both fixtures and checks the tab names, the tables and grid cells shown, and for each tile that the explain rows add up to it (22, 6 and 16 on `mini`).

### Lineage panel

Every `dbt build` writes `warehouse/target/manifest.json`, a big JSON file that describes every model, source, seed and test in the project. For each model it lists `depends_on.nodes`: the models and sources its SQL names with `ref()` and `source()`. That list is the lineage graph, and `app/lineage.py` only reads it, it never parses SQL.

To get the lineage of one mart, `upstream_ids` starts at the mart and keeps following `depends_on` until there is nothing new; that is every table the mart's rows pass through. It then sorts them so a parent always comes before its child (a topological sort: repeatedly take a node whose parents are all already placed). When two nodes are both ready, the one from the earlier layer goes first (raw, seed, staging, intermediate, marts), then by name, so the order is the same every time. The layer is the folder under `models/` (the second part of the model's `fqn`); sources are "raw" and seeds are "seed".

The dimensions a fact joins to are not in `depends_on`, because `fct_trips` does not select from them; the join only happens in queries on top. What ties them together is the `relationships` tests in `_core.yml` (every `start_station_code` in `fct_trips` must exist in `dim_station`). In the manifest each test is its own node with `test_metadata.name = "relationships"`, the column, and `to: ref('dim_station')`, attached to the model it tests. The panel draws those as dashed arrows labelled with the column.

`tests/test_lineage.py` checks this on a small manifest written by hand (`tests/fixtures/manifest/`, explained in the fixtures README): the chain for `fct_trips` must be `raw.trips, stg_trips, int_trips_validated, fct_trips`, without `stg_stations` which only feeds `dim_station`, and its dimensions must be the two from relationships tests and not the unique test. The same file checks the manifest dbt writes for the `mini` fixture build, where `mart_station_shortage` has 11 nodes and `int_station_hourly_flows` comes after `fct_trips` even though its folder is intermediate. `tests/test_app_page.py` runs the page with AppTest, checks the line under the picker and the graph for `fct_trips`, switches to `mart_station_cohort_retention`, and checks the page says so when there is no manifest.

### dbt docs site

`dbt docs generate` reads the project and asks DuckDB what each table really looks like (column names and types). It writes that to `catalog.json` next to `manifest.json` and an `index.html` that is the docs website. With `--static` it also writes `static_index.html`, which has both JSON files pasted inside it, so it opens straight from disk without running `dbt docs serve`. `pipeline/docs.py` writes all of this to `warehouse/target_docs/` and not to `warehouse/target/`, because docs generate also writes a `run_results.json` and would replace the one from `dbt build` that the page counts tests from.

The docs check compares the two files. For each model, the columns in `catalog.json` are what is built, the columns with a description in the yml files are what is documented. A column built but not described is a hole in the docs; a column described but not built is a stale description left after a rename. The first run found no stale columns and 17 undescribed ones, all on `int_trips_validated` (the columns it passes through from `stg_trips` had descriptions only in staging, dbt does not copy them), so those are now written out too.

The lineage graph on the docs site opens on `+fct_trips+`: the `+` before means every ancestor, the `+` after every descendant. `graph_nodes` works out the same set from `depends_on`: walk parents up, walk children down, and drop generic tests (nodes with `test_metadata`) because the docs graph hides them. Children of the fact pull in their own children, but not their other parents, so `dim_station` is not in the `fct_trips` graph even though `mart_station_demand` reads both.

`scripts/docs_lineage.py` opens `static_index.html#!/model/model.bay_wheels.fct_trips` in headless Chrome with Playwright, clicks the lineage button, makes it full screen and saves the picture. Before saving it asks the page which nodes it drew (the docs site is an AngularJS app, its `graph` service holds the drawn elements) and exits with an error if they are not the ones `graph_nodes` gives, so a wrong picture is not saved quietly.

`tests/test_docs.py` checks `graph_nodes` on the hand-written manifest (5 nodes for `fct_trips`, and `fct_trips` left out of `+dim_station+`), checks the gap finder on a tiny made-up manifest and catalog, and runs docs generate on the `mini` fixture build: 22 of 22 models described, no gaps, the catalog columns of `fct_trips` equal to what DuckDB's `describe` gives, and 25 nodes in the `fct_trips` graph, the same count the screenshot shows on the full build.

### The README diagrams

The README has two mermaid diagrams, which GitHub draws from text: a flowchart from the download to the page, and the star schema. Diagrams drawn by hand go stale the first time someone adds a model, so `pipeline/diagram.py` reads both back and compares them to things the build writes.

- **Flowchart vs manifest.** Every box inside a subgraph whose id starts with `dbt_` must be a model, seed or source in `manifest.json`, and every one of those must have a box (28 on this project: 4 sources, 2 seeds, 22 models). The solid arrows between them must be exactly the `depends_on` pairs, 27 of them, no more and no fewer. Source ids are written `raw_trips` because mermaid ids cannot contain the dot in `raw.trips`.
- **Flowchart vs page.** The dotted arrows into the three page boxes (top of the page, Analyses tab, Data quality tab) must be the tables that part of `app/streamlit_app.py` reads. The checker splits the page file at `st.tabs`, `with quality:` and `with analyses:`, collects the `metrics.run(DB, "...")` query names in each part, and pulls the `raw.` and `marts.` table names out of those queries in `app/metrics.py`. The lineage panel adds `manifest.json`, the tests tile adds `run_results.json`.
- **Star schema vs tests and columns.** Each relationship line must be one `relationships` test, labelled `fact column = dimension key`; the key must be marked `PK` in the dimension and the column `FK` in the fact. The mark on the dimension end is `||` (exactly one) when the fact column has a `not_null` test and `|o` (zero or one) when it does not, which is the case for the two station codes because dockless rides have none. Each listed column and its type must exist in the warehouse, read from DuckDB's `information_schema.columns`.

`python -m pipeline.diagram` prints the counts and every mismatch and exits with an error if there is one; CI runs it after the build on the committed extract. `tests/test_diagram.py` checks it on a small flowchart and star drawn by hand from the hand-written manifest, then removes an arrow, adds a model that does not exist (`int_trips_deduped`, which was in the first design but never built), adds a shortcut arrow, flips a `|o` to `||` and changes a type, and checks each gives exactly one message. It also runs the check on the README against the manifest and warehouse from the `mini` fixture build.

## The changelog and the CI badge

`CHANGELOG.md` follows the usual layout: a `## [Unreleased]` heading for changes not yet in a release, then one `## [x.y.z] - yyyy-mm-dd` heading per release, newest first. The version number is semantic versioning: the first number goes up for a change that breaks how the project is used, the second for new features, the third for fixes. 1.0.0 is the first release, with everything from the first commits to the version bump. Each line ends with the pull request it came from, like `(#26)`, so a reader can open the pull request for the details; the first commits went straight to `main` and are listed under Foundation without a number.

`pipeline/changelog.py` checks it. It reads the commit subjects from `git log`, keeps the ones GitHub writes when it merges a pull request (`Merge pull request #26 from ...`) and fails if any of those numbers has no `(#n)` in the changelog. It also fails on a heading that is not `[x.y.z] - date` with a real date, on versions out of order (compared as numbers, so 1.10.0 is newer than 1.9.0), and on `[Unreleased]` anywhere but the top. GitHub Actions normally checks out only the last commit, which has no merge commits in it, so the CI checkout sets `fetch-depth: 0` to get the whole history; on a shallow clone the check says so instead of passing with nothing to check.

The badge at the top of the README is an image GitHub draws from the last run of `.github/workflows/ci.yml` (green when it passed), wrapped in a link to that workflow's runs. The check makes sure the image and the link name the same workflow file, that the file exists, that the repo in the URL is the `origin` remote, and that the workflow runs on both `push` and `pull_request`. It also checks the README has a What I learned and a Next steps section with text under them. `tests/test_changelog.py` runs each check on a small changelog, README and workflow written by hand, breaks them one way at a time (a pull request left out, 1.0.0 listed above 1.1.0, a month 13, a badge pointing at a missing workflow, a workflow without `pull_request`, an empty section) and checks each gives exactly the expected message, then runs the check on the real repo.

### The release check

A release is a version number written in three places: `version` in `pyproject.toml` (the Python package), `version` in `warehouse/dbt_project.yml` (the dbt project) and the newest `## [x.y.z]` heading in the changelog. Git adds a fourth, the tag `v1.0.0` that marks the commit the release was cut from. It is easy to bump one and forget another, so `pipeline/release.py` reads all of them and fails when they disagree. If a `v1.0.0` tag exists it reads `pyproject.toml` as it was at that tag with `git show v1.0.0:pyproject.toml`, which catches a tag made before the bump. It only does this when the tag is on the commit being checked, which is the case when the tag is pushed and CI runs on it. On a branch or pull request the commit under test is not the tagged one, so a tag somewhere else in the history (for example a GitHub release made from `main` before this branch merged) is printed but not judged, and on a clone without tags it skips that part.

The release entry also has a Measured results list: rows raw, kept and rejected, the largest reject reason, the test and documentation counts, the three `dbt build` times, the incremental vs full refresh comparison, the busiest station, the shortage hours, the January station cohort, the rain lift and the CI extract. These are the results `docs/DESIGN.md` set out to measure. The check writes each line itself from `bench/results_2024_full.json` and `bench/results_sample.json` with the same rounding the README uses (seconds to 2 decimals, the rain lift to 1) and looks for it, word for word, under the Measured results heading of the newest release. So the numbers in the changelog cannot be typed by hand and slowly drift from the benchmark; if a rerun changes a number, the check fails until the entry is updated or a new release is written.

`tests/test_release.py` runs it on a small changelog and a made-up benchmark with round numbers, where every line was worked out by hand (an incremental build of 6 s against a full refresh of 8 s is 25% less, a cohort share of 0.75 is 75.00%), then breaks one thing at a time (each version field left at 0.1.0, the results heading renamed, 980 kept rows written as 981, a tag holding 0.1.0) and checks each gives exactly one message. It also checks that the lines only count under their own heading, builds a throwaway git repo to check the tag is read only when it sits on the current commit, and runs the check on the real repo.
