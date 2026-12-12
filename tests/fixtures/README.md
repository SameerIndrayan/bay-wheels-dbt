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

None of these rows are mixed into the real data or the reported results.
