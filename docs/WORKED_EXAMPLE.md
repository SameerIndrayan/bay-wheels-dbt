# Worked example: 22 rows through the warehouse

This follows one small file through every step of the method, from raw CSV rows to the station ranking and the running net flow, so each number can be checked with a pencil. The file is the hand-written test fixture `tests/fixtures/mini/202401-baywheels-tripdata.csv` (22 rows, made-up stations `TS-A`, `TS-B`, `TS-C` and `TS-OLD`). It is small on purpose; the full 2024 data goes through exactly the same SQL.

Every table below is printed by the code, not typed in. To get them yourself:

```bash
python -m quality.worked_example          # builds the fixture in a temp folder and prints every table
python -m quality.worked_example --check  # exits 1 if a table here no longer matches the build
```

`tests/test_worked_example.py` runs the same check in CI, so if a model changes and a number here goes stale the tests fail.

## 1. The input

The station feed (`tests/fixtures/mini/station_information.json`) lists `TS-A` (10 docks), `TS-B` (15) and `TS-C` (20), plus one entry with no short code that cannot be joined to trips. `TS-OLD` appears in a trip but not in the feed, like a real station that has since been removed.

The trip file has 22 rows. Six are normal rides:

| ride_id | start | end | from | to | why it is interesting |
|---|---|---|---|---|---|
| C1 | 2 Jan 08:00 | 08:15 | TS-A | TS-B | plain ride |
| C2 | 2 Jan 08:30 | 08:40 | TS-B | TS-A | plain ride |
| C3 | 2 Jan 09:00 | 09:20 | (none) | TS-A | dockless start, it has a point but no station |
| C4 | 3 Jan 17:00 | 17:30 | TS-A | (none) | dockless end |
| C5 | 3 Jan 12:00 | 12:30 | TS-A | TS-A | round trip, 30 minutes |
| C6 | 3 Jan 08:05 | 08:25 | TS-OLD | TS-B | from a code missing from the feed |

The other 16 are each built to break one rule: a second copy of C1, a row with a blank ride id, T1 with no end time, T2 with "not a time" as its start, E1 that ends 10 minutes before it starts, L1 that lasts 25 hours, S1 (30 s) and S2 (0 s), N1 with no start station and no start point, N2 with no end station and no end point, O1 starting in New York (40.7128, -74.0060), O2 ending at 0,0, R1 that goes back to TS-A after 90 s, U1 with rider type "unknown", U2 with bike type "docked_bike", and P1, a 30 second ride that also starts in New York.

## 2. Load: nothing changes

`extract/load_raw.py` copies all 22 rows into `raw.trips` as text. "not a time" stays "not a time". Nothing is dropped yet, which is what lets the last step compare the result with the raw count.

## 3. Staging and validation: one flag per rule, one reason per row

`stg_trips` casts the text: `try_cast` turns "not a time" into null instead of failing. `int_trips_validated` then works out `duration_seconds` (end minus start), sets a true/false column for every rule, and picks `reject_reason`, the first rule in the order that the row breaks.

Durations to check by hand: C1 is 08:00 to 08:15, 15 x 60 = 900 s. E1 is 11:00 to 10:50, -600 s. L1 is 08:00 on 4 Jan to 09:00 on 5 Jan, 25 x 3600 = 90000 s, more than the 86400 s in a day. T1 and T2 have a null time, so their duration is null.

| ride_id | copy | duration s | rules broken | outcome |
|---|---|---|---|---|
| C1 | 1 | 900 | 0 | kept |
| C2 | 1 | 600 | 0 | kept |
| C3 | 1 | 1200 | 0 | kept |
| C4 | 1 | 1800 | 0 | kept |
| C5 | 1 | 1800 | 0 | kept |
| C6 | 1 | 1200 | 0 | kept |
| (blank) | 1 | 900 | 1 | missing_ride_id |
| C1 | 2 | 900 | 1 | duplicate_ride_id |
| E1 | 1 | -600 | 1 | end_before_start |
| L1 | 1 | 90000 | 1 | over_24_hours |
| N1 | 1 | 1200 | 1 | missing_start_location |
| N2 | 1 | 1200 | 1 | missing_end_location |
| O1 | 1 | 1200 | 1 | outside_bay_area |
| O2 | 1 | 1200 | 1 | outside_bay_area |
| P1 | 1 | 30 | 2 | under_60_seconds |
| R1 | 1 | 90 | 1 | same_station_under_2_min |
| S1 | 1 | 30 | 1 | under_60_seconds |
| S2 | 1 | 0 | 1 | under_60_seconds |
| T1 | 1 | null | 1 | missing_timestamp |
| T2 | 1 | null | 1 | missing_timestamp |
| U1 | 1 | 1200 | 1 | unknown_rider_type |
| U2 | 1 | 1200 | 1 | unknown_bike_type |

Things worth checking in that table:

- **copy** is `row_number() over (partition by ride_id order by source_file, started_at, loaded_at)`. The two C1 rows are identical, so which one gets 1 does not matter: one is kept and the other gets 2 and is a duplicate.
- **S2 is 0 s and still under_60_seconds.** The rule is `duration >= 0 and duration < 60`. E1 at -600 s does not break it, because a negative duration is already caught by end_before_start.
- **R1 is 90 s**, so it passes the 60 second rule, but it starts and ends at TS-A in under 120 s, so it is same_station_under_2_min. C5 is also a TS-A round trip but lasts 1800 s, so it is kept.
- **P1 breaks 2 rules**: under_60_seconds (order 6) and outside_bay_area (order 9, 40.7128 is above the 38.2 latitude limit). The earlier rule wins, so P1 is counted once, as under_60_seconds.
- **T1 and T2 break 1 rule, not 4.** With a null duration the duration rules come out null, meaning "could not check", and null is not counted as a failure.
- **C3 and C4 are kept.** A dockless ride has no station id but does have a point inside the Bay Area box, so it is a real ride. They are flagged with `is_dockless_start` and `is_dockless_end`.

## 4. The count adds back up

| raw rows | kept in fct_trips | in trip_rejects |
|---|---|---|
| 22 | 6 | 16 |

6 + 16 = 22. The dbt test `assert_raw_reconciles` does this sum per file and fails if any row is unaccounted for.

## 5. First reason vs every rule

`trip_rule_failures` has one row per (rejected row, rule it breaks), so it can count both ways:

| rule | order | rows that break it | rows where it is the first reason |
|---|---|---|---|
| missing_ride_id | 1 | 1 | 1 |
| duplicate_ride_id | 2 | 1 | 1 |
| missing_timestamp | 3 | 2 | 2 |
| end_before_start | 4 | 1 | 1 |
| over_24_hours | 5 | 1 | 1 |
| under_60_seconds | 6 | 3 | 3 |
| missing_start_location | 7 | 1 | 1 |
| missing_end_location | 8 | 1 | 1 |
| outside_bay_area | 9 | 3 | 2 |
| same_station_under_2_min | 10 | 1 | 1 |
| unknown_rider_type | 11 | 1 | 1 |
| unknown_bike_type | 12 | 1 | 1 |

The last column adds up to 16, one per rejected row. The third column adds up to 17, because P1 shows up twice: outside_bay_area is broken by O1, O2 and P1 (3) but is the first reason for only O1 and O2 (2). On the full 2024 data the same gap is much bigger for same_station_under_2_min: first reason for 10,878 rows, broken by 42,244.

## 6. One fact row in full

| ride_id | start_date | start_hour | duration s | distance km | from | to |
|---|---|---|---|---|---|---|
| C1 | 2024-01-02 | 8 | 900 | 1.112 | TS-A | TS-B |

`distance_km` is the straight-line (haversine) distance from `macros/haversine_km.sql`, with an earth radius of 6371 km. C1 goes from (37.7749, -122.4194) to (37.7849, -122.4194): same longitude, 0.01 degrees of latitude apart.

- 0.01 degrees in radians: 0.01 x pi / 180 = 0.000174533
- `a = sin(0.000174533 / 2)^2 + cos(lat1) x cos(lat2) x sin(0 / 2)^2 = 0.0000872665^2 + 0 = 7.6154e-9`
- `2 x asin(sqrt(a)) = 2 x 0.0000872665 = 0.000174533`
- distance = 6371 x 0.000174533 = 1.11195 km, rounded to 3 places: 1.112

With no longitude change the formula is just radius times the angle, which is why a degree of latitude is about 111 km everywhere.

## 7. Station demand: rank, share, running share, quartile

`mart_station_demand` counts starts and ends at each station from `fct_trips` and joins them onto every row of `dim_station`, so a station with no rides still gets a row.

Starts: TS-A has C1, C4 and C5 (3), TS-B has C2 (1), TS-OLD has C6 (1). C3 started dockless and has no station, so there are 5 station starts. Ends: TS-A has C2, C3 and C5 (3), TS-B has C1 and C6 (2). C4 ended dockless.

| station | starts | ends | net | rank | share | running share | quartile |
|---|---|---|---|---|---|---|---|
| TS-A | 3 | 3 | 0 | 1 | 0.6 | 0.6 | 1 |
| TS-B | 1 | 2 | 1 | 2 | 0.2 | 0.8 | 2 |
| TS-OLD | 1 | 0 | -1 | 2 | 0.2 | 1 | 3 |
| TS-C | 0 | 0 | 0 | 4 | 0 | 1 | 4 |

- **net** = ends minus starts: TS-B gained a bike (2 - 1), TS-OLD lost one (0 - 1).
- **rank** is `rank() over (order by trips_started desc)`. TS-B and TS-OLD tie on 1 start and both get rank 2, so rank 3 is skipped and TS-C is 4.
- **share** is `trips_started / sum(trips_started) over ()`. The empty `over ()` puts the grand total, 5, on every row: 3 / 5 = 0.6 and 1 / 5 = 0.2.
- **running share** is the same sum with `order by trips_started desc, station_code rows between unbounded preceding and current row`, a total down the ranking: 3 / 5, then (3 + 1) / 5 = 0.8, then 5 / 5 = 1. `station_code` breaks the TS-B / TS-OLD tie so the order is always the same. On the real data this column answers "the top N stations hold X% of starts".
- **quartile** is `ntile(4)`. Four stations into four groups gives one each, so TS-B and TS-OLD land in different quartiles even though they tie. `ntile` cuts by row count, not by value, unlike `rank`.
- **TS-C** has no rides but is in the feed, so it is kept with zeros. **TS-OLD** is not in the feed; `dim_station` adds it from the trips so the fact's station key always has a match.

## 8. Station hours and the running net flow

`fct_station_hour` counts, per station and clock hour, a trip "out" in the hour it started and "in" in the hour it docked. Dockless ends are left out. `mart_rebalancing_shortage` adds two running sums of `net_flow` (in minus out): one that restarts at midnight (`partition by station_code, flow_date`) and one that restarts each month (`partition by station_code, flow_month`). Here is TS-A:

| station | hour | out | in | net | since midnight | since month start | docks | over docks |
|---|---|---|---|---|---|---|---|---|
| TS-A | 2024-01-02 08:00 | 1 | 1 | 0 | 0 | 0 | 10 | false |
| TS-A | 2024-01-02 09:00 | 0 | 1 | 1 | 1 | 1 | 10 | false |
| TS-A | 2024-01-03 12:00 | 1 | 1 | 0 | 0 | 1 | 10 | false |
| TS-A | 2024-01-03 17:00 | 1 | 0 | -1 | -1 | 0 | 10 | false |

- 2 Jan 08:00: C1 leaves at 08:00, C2 docks at 08:40. Net 0.
- 2 Jan 09:00: C3 docks at 09:20. Net +1, running 1 on both sums.
- 3 Jan 12:00: C5 leaves and comes back in the same hour. Net 0. The midnight sum starts again on a new day, so it is 0; the month sum carries on at 1.
- 3 Jan 17:00: C4 leaves and ends dockless, so there is no "in" anywhere. Net -1: -1 since midnight, 0 for the month.

The last month value, 0, equals TS-A's January ins minus outs (3 - 3), the same as its `net` in step 7. The dbt test `assert_running_net_flow_ends_at_month_total` checks exactly that for every station and month; a window ordered or partitioned wrongly would end on a different number.

**over docks** asks whether the station lost more bikes since midnight than it has docks (`-running > capacity`). TS-A never loses more than 1 against 10 docks, so it is never short. `tests/fixtures/shortage/` and the shortage section of [HOW_IT_WORKS.md](HOW_IT_WORKS.md#rebalancing-shortage) work through a station that is.

## Where to go next

- [HOW_IT_WORKS.md](HOW_IT_WORKS.md) explains each layer and test in general terms.
- `tests/fixtures/README.md` works out the other fixtures (month boundary, shortage, cohorts, seasonality) the same way.
- [findings.md](findings.md) has the same queries run on the full 2024 data.
