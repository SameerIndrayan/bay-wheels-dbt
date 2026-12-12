# Test fixtures

Everything in `mini/` is synthetic and written by hand. The station codes `TS-A`, `TS-B`, `TS-C` and `TS-OLD` do not exist in the Bay Wheels system. Each trip row is built to hit one cleaning rule (or none), so the expected outputs in `tests/test_models.py` can be worked out on paper:

| ride_id | expected outcome |
|---|---|
| C1 to C6 | clean, kept in fct_trips (C3 dockless start, C4 dockless end, C5 a 30 minute round trip, C6 from a code missing from the station feed) |
| second C1 | duplicate_ride_id |
| blank id | missing_ride_id |
| T1, T2 | missing_timestamp (no end time, start time not a date) |
| E1 | end_before_start |
| L1 | over_24_hours (25 hours) |
| S1, S2 | under_60_seconds (30 s and 0 s) |
| N1 | missing_start_location |
| N2 | missing_end_location |
| O1, O2 | outside_bay_area (start in New York, end at 0,0) |
| R1 | same_station_under_2_min (90 s back at TS-A) |
| U1 | unknown_rider_type |
| U2 | unknown_bike_type (docked_bike) |
| P1 | under_60_seconds, it is also outside the bay area but the earlier rule wins |

So the first-reason counts in `trip_rejects` have 16 rows, and `trip_rule_failures` (every rule a row breaks) has 17: P1 is counted under both under_60_seconds and outside_bay_area, which makes outside_bay_area 3 there instead of 2. N1, N2, T1 and T2 have checks that come out null (no point, no end time); null means the rule could not be checked and is not counted as a failure.

Station hours in `fct_station_hour`: a trip is out at the hour it started and in at the hour it docked, dockless ends are left out. On 2024-01-02 that gives TS-A 08:00 one out (C1) and one in (C2), TS-A 09:00 one in (C3, dockless start) and TS-B 08:00 one out (C2) and one in (C1). Over both days there are 7 station hours with 5 outs and 5 ins, the same totals as `mart_station_demand`.

## month_edge

Four clean trips and one duplicate in two monthly files, written to test the incremental `fct_station_hour` and `int_trips_validated` on a month boundary:

| ride_id | file | trip |
|---|---|---|
| J1 | 202401 | TS-A 2024-01-31 23:50 to TS-B 2024-02-01 00:10 |
| J2 | 202401 | TS-B 2024-01-31 10:00 to TS-A 10:20 |
| F1 | 202402 | TS-B 2024-02-01 00:20 to TS-A 00:45 |
| F2 | 202402 | TS-A 2024-02-01 09:00 to TS-B 09:15 |
| J1 | 202402 | the January ride again, with milliseconds (23:50:00.412 to 00:10:00.388) |

TS-B at 2024-02-01 00:00 gets J1 docking (January file) and F1 leaving (February file). Loading January alone gives that hour 0 out and 1 in; adding February must make it 1 out and 1 in, not 1 out and 0 in. The full table of 7 station hours is in `tests/test_incremental.py`.

The second J1 is how the real files publish a ride that crosses midnight at a month end. It is `ride_id_copy` 2 and rejected as `duplicate_ride_id` (its only failed rule), so it adds no station hour. When February is added on its own, the first J1 is not in the new file at all, so the incremental validation only gets this right if it looks the new ride ids up in the rows it already validated.

## shortage

Nine clean trips in January between `TS-S` (2 docks) and `TS-B` (15 docks), written so one station drains past its capacity:

| ride_id | trip |
|---|---|
| K1, K2 | TS-S 2024-01-08 07:10 and 07:40 to TS-B |
| K3 | TS-S 08:05 to TS-B 08:20 |
| K4 | TS-B 08:30 to TS-S 08:50 |
| K5 | TS-S 08:45 to TS-B 09:05 |
| K6 | TS-S 09:15 to TS-B 09:40 |
| K7 | TS-B 17:10 to TS-S 17:25 |
| K8 | TS-S 2024-01-09 07:20 to TS-B 07:45 |
| K9 | TS-B 18:00 to TS-S 18:20 |

Running net flow at TS-S on 8 January, hour by hour:

| hour | out | in | net | running since midnight | over 2 docks? |
|---|---|---|---|---|---|
| 07 | 2 (K1, K2) | 0 | -2 | -2 | no, 2 is not more than 2 |
| 08 | 2 (K3, K5) | 1 (K4) | -1 | -3 | yes |
| 09 | 1 (K6) | 0 | -1 | -4 | yes |
| 17 | 0 | 1 (K7) | +1 | -3 | yes |

On 9 January the day total starts again at 0: -1 at 07 (K8) and 0 at 18 (K9), never over. So TS-S has 3 shortage hours on 1 day, its worst hour is 2024-01-08 09:00 at -4, and the typical shortage hour is 8 (8, 9 and 17 appear once each, the earliest wins). The month total does not restart: TS-S is -4 after 9 January 07:00 and ends January at -3, which is 3 in (K4, K7, K9) minus 6 out (K1, K2, K3, K5, K6, K8). TS-B is the mirror image, +3 for the month, and never short. All of it is asserted in `tests/test_shortage.py`.

## cohort

Eleven clean trips in four monthly files (January to April 2024) between five made-up stations, written so the station cohort triangle can be filled in on paper. TS-A, TS-B and TS-C first show up in January, TS-N in February and TS-Z in March.

| ride_id | file | trip | rider |
|---|---|---|---|
| Q1 | 202401 | TS-A to TS-B, 10 Jan | member |
| Q2 | 202401 | TS-B to TS-A, 10 Jan | casual |
| Q3 | 202401 | TS-A to TS-C, 10 Jan | member |
| Q4 | 202401 | TS-C round trip, 30 min | casual |
| Q5 | 202402 | TS-A to TS-N, 12 Feb | member |
| Q6 | 202402 | TS-N to TS-A, 12 Feb | member |
| Q7 | 202402 | TS-N round trip, 20 min | casual |
| Q8 | 202403 | TS-A to TS-Z, 14 Mar | casual |
| Q9 | 202403 | TS-C 31 Mar 23:50 to TS-A 1 Apr 00:05 | casual |
| Q10 | 202404 | TS-N to TS-B, 16 Apr | member |
| Q11 | 202404 | TS-B to TS-N, 16 Apr | casual |

A trip counts at its start station in the month it started and at its end station in the month it docked, so Q9 makes TS-C active in March and TS-A active in April. Active months per station: TS-A Jan Feb Mar Apr, TS-B Jan Apr, TS-C Jan Mar, TS-N Feb Apr, TS-Z Mar.

The triangle (share active = active stations / cohort stations, rides counted once even when both ends are cohort stations):

| cohort | months later | active | share active | rides | member rides | member share |
|---|---|---|---|---|---|---|
| Jan (A, B, C) | 0 | A B C | 3/3 | Q1 Q2 Q3 Q4 = 4 | Q1 Q3 = 2 | 0.5 |
| Jan | 1 | A | 1/3 | Q5 Q6 = 2 | 2 | 1.0 |
| Jan | 2 | A C | 2/3 | Q8 Q9 = 2 | 0 | 0.0 |
| Jan | 3 | A B | 2/3 | Q9 Q10 Q11 = 3 | Q10 = 1 | 0.333 |
| Feb (N) | 0 | N | 1/1 | Q5 Q6 Q7 = 3 | 2 | 0.667 |
| Feb | 1 | none | 0/1 | 0 | 0 | null |
| Feb | 2 | N | 1/1 | Q10 Q11 = 2 | 1 | 0.5 |
| Mar (Z) | 0 | Z | 1/1 | Q8 = 1 | 0 | 0.0 |
| Mar | 1 | none | 0/1 | 0 | 0 | null |

April is the last month in the files, so there is no row past it and no April cohort (no station is new in April). Summing station rides instead of counting rides would give the January cohort 7 in January (A 3, B 2, C 2) because Q1, Q2 and Q3 each touch two of its stations; the mart says 4. All of it is asserted in `tests/test_cohort.py`.

## seasonality

A 38 day series, 2024-01-01 (a Monday) to 2024-02-07, written to check the 28 day moving average frame, the month index and the rain lift on paper. Every day has 2 clean trips between `TS-A` and `TS-B` (8:00 and 9:00, 15 minutes each) except:

| day | trips | weather | why |
|---|---|---|---|
| Fri 5 Jan | 4 | dry | a spike that sits in the window from 5 Jan to 1 Feb |
| Wed 10 Jan | 0 | dry | a day with no trip at all, there is no row for it in `fct_trips` |
| Tue 16 Jan | 1 | rain, 8.0 mm | |
| Sat 20 Jan | 0 | rain, 5.5 mm | a rain day with no trip |
| Tue 23 Jan | 2 | light, 1.0 mm | wet but not over 2 mm, left out of both sides of the lift |
| Tue 6 Feb | 1 | rain, 12.0 mm | |

Every other day is dry (0.0 mm). January has 59 trips (62 - 3), February 13 (14 - 1), 72 in all. The CSV rows and the weather file were written once by a short loop from this table and then committed.

28 day moving average, `AVG(trips) OVER (ORDER BY day ROWS BETWEEN 27 PRECEDING AND CURRENT ROW)`. With a base of 2 a day the window sum is 56 plus the changes inside it (5 Jan +2, 10 Jan -2, 16 Jan -1, 20 Jan -2, 6 Feb -1):

| day | window | sum | average |
|---|---|---|---|
| 1 Jan to 27 Jan | fewer than 28 days | | null |
| 28 Jan | 1 Jan to 28 Jan | 56 + 2 - 2 - 1 - 2 = 53 | 1.892857 |
| 1 Feb | 5 Jan to 1 Feb | 53 | 1.892857 |
| 2 Feb | 6 Jan to 2 Feb | 56 - 2 - 1 - 2 = 51 | 1.821429 |
| 6 Feb | 10 Jan to 6 Feb | 56 - 2 - 1 - 2 - 1 = 50 | 1.785714 |
| 7 Feb | 11 Jan to 7 Feb | 56 - 1 - 2 - 1 = 52 | 1.857143 |

ROWS counts rows, not days. If 10 Jan had no row, the 28 rows ending on 2 Feb would reach back to 5 Jan and give 56 / 28 = 2.0 instead of 1.821429, which is why `mart_daily_trips` builds every day from `dim_date` and fills missing days with 0.

Month index: January 59 / 31 = 1.903226 a day, February 13 / 7 = 1.857143, the whole series 72 / 38 = 1.894737, so the index is 1.004480 for January and 0.980159 for February.

Rain lift per month and weekday type (rain days over 2 mm against dry days at 0 mm):

| cell | rain days | dry days | rain mean | dry mean | lift |
|---|---|---|---|---|---|
| Jan weekday (23 days) | 16 Jan: 1 | 21 days, 4 + 0 + 19 x 2 = 42 | 1.0 | 2.0 | -0.5 |
| Jan weekend (8 days) | 20 Jan: 0 | 7 days, 14 | 0.0 | 2.0 | -1.0 |
| Feb weekday (5 days) | 6 Feb: 1 | 4 days, 8 | 1.0 | 2.0 | -0.5 |
| Feb weekend (2 days) | none | 2 days, 4 | null | 2.0 | null |

Over the series, the 3 rain days have 2 trips and the dry days of their own cells would predict 2 + 2 + 2 = 6, so the within-cell lift is 2 / 6 - 1 = -0.6667. The plain year-wide comparison (2 / 3 against 68 / 34) gives the same -0.6667 here because the series has no season; on the real data the two differ. All of it is asserted in `tests/test_seasonality.py`.

None of these rows are mixed into the real data or the reported results.

## manifest

`manifest/manifest.json` is a hand-written cut of a dbt manifest with only the fields `app/lineage.py` reads (`resource_type`, `name`, `fqn`, `depends_on.nodes`, `test_metadata`, `attached_node`, `config.materialized`, `schema`). It has two raw sources, two staging views, `int_trips_validated`, `fct_trips`, `dim_station`, `dim_rider_type` (from the `rider_types` seed), `mart_station_demand` and four tests. Walking the parents of `fct_trips` by hand gives `raw.trips -> stg_trips -> int_trips_validated -> fct_trips`; `stg_stations` and the seed are not upstream of it. Its two relationships tests point at `dim_station` and `dim_rider_type`, and the unique test on `ride_id` is not a join, so `fct_trips` has three tests and two joined dimensions.

`tests/test_docs.py` reads the same manifest for the docs lineage graph. `+fct_trips+` in dbt docs is every ancestor, the model and every descendant, with generic tests hidden: `raw.trips`, `stg_trips`, `int_trips_validated`, `fct_trips` and `mart_station_demand` (its three generic tests are hidden). For `+dim_station+` the descendant `mart_station_demand` is in but its other parent `fct_trips` is not, which is how dbt's selector works too.
