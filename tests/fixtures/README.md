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

Four clean trips in two monthly files, written to test the incremental `fct_station_hour` on a month boundary:

| ride_id | file | trip |
|---|---|---|
| J1 | 202401 | TS-A 2024-01-31 23:50 to TS-B 2024-02-01 00:10 |
| J2 | 202401 | TS-B 2024-01-31 10:00 to TS-A 10:20 |
| F1 | 202402 | TS-B 2024-02-01 00:20 to TS-A 00:45 |
| F2 | 202402 | TS-A 2024-02-01 09:00 to TS-B 09:15 |

TS-B at 2024-02-01 00:00 gets J1 docking (January file) and F1 leaving (February file). Loading January alone gives that hour 0 out and 1 in; adding February must make it 1 out and 1 in, not 1 out and 0 in. The full table of 7 station hours is in `tests/test_incremental.py`.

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

None of these rows are mixed into the real data or the reported results.
