# Data-quality report

Built by `python -m quality.dq_report` from 12 trip file(s), the full monthly files (data/raw), months 2024-01 to 2024-12.
Every raw trip line ends up either in `marts.fct_trips` or in `marts.trip_rejects` with one reason, the first cleaning rule it fails (order and thresholds in [HOW_IT_WORKS.md](HOW_IT_WORKS.md#the-cleaning-rules-in-order)).

## Reconciliation

raw rows 3,353,269 = fct_trips 3,297,278 + rejected 55,991 + unexplained 0 (1.670% of raw rejected)

## Rejected rows by reason

| Reason | Rows | % of raw | % of rejected |
|---|---:|---:|---:|
| under_60_seconds | 44,133 | 1.316 | 78.822 |
| same_station_under_2_min | 10,878 | 0.324 | 19.428 |
| over_24_hours | 891 | 0.027 | 1.591 |
| duplicate_ride_id | 44 | 0.001 | 0.079 |
| end_before_start | 39 | 0.001 | 0.070 |
| missing_end_location | 3 | <0.001 | 0.005 |
| outside_bay_area | 2 | <0.001 | 0.004 |
| unknown_bike_type | 1 | <0.001 | 0.002 |
| **total** | **55,991** | **1.670** | 100.000 |

## Every rule each rejected row breaks

The table above counts each row once, under its first failing rule, so a row that breaks a later rule too is invisible under that later rule. This table counts a row under every rule it breaks (from `marts.trip_rule_failures`), so the rows column can add up to more than the rejected total.

32,230 of 55,991 rejected rows break more than one rule, 88,224 rule failures in all.

| Rule | Rows breaking it | % of raw | Counted as first reason | Hidden by an earlier rule |
|---|---:|---:|---:|---:|
| under_60_seconds | 44,133 | 1.316 | 44,133 | 0 |
| same_station_under_2_min | 42,244 | 1.260 | 10,878 | 31,366 |
| over_24_hours | 893 | 0.027 | 891 | 2 |
| missing_end_location | 859 | 0.026 | 3 | 856 |
| duplicate_ride_id | 44 | 0.001 | 44 | 0 |
| end_before_start | 39 | 0.001 | 39 | 0 |
| unknown_bike_type | 8 | <0.001 | 1 | 7 |
| outside_bay_area | 4 | <0.001 | 2 | 2 |

Where the overlap is:

| Counted under (first reason) | Also breaks | Rows |
|---|---|---:|
| under_60_seconds | same_station_under_2_min | 31,353 |
| over_24_hours | missing_end_location | 854 |
| end_before_start | same_station_under_2_min | 13 |
| under_60_seconds | unknown_bike_type | 7 |
| duplicate_ride_id | missing_end_location | 2 |
| duplicate_ride_id | over_24_hours | 2 |
| under_60_seconds | outside_bay_area | 2 |

## Rejected rows by source month

Month is the file a row came from, not the day the ride started. A ride that crosses midnight at month end can be published in both files, the later copy is rejected as duplicate_ride_id.

| Month | Raw rows | In fct_trips | Rejected | % of raw | Unexplained |
|---|---:|---:|---:|---:|---:|
| 2024-01 | 191,662 | 185,910 | 5,752 | 3.001 | 0 |
| 2024-02 | 207,172 | 201,368 | 5,804 | 2.802 | 0 |
| 2024-03 | 251,470 | 244,733 | 6,737 | 2.679 | 0 |
| 2024-04 | 269,900 | 263,052 | 6,848 | 2.537 | 0 |
| 2024-05 | 296,466 | 289,520 | 6,946 | 2.343 | 0 |
| 2024-06 | 303,100 | 299,441 | 3,659 | 1.207 | 0 |
| 2024-07 | 311,850 | 307,921 | 3,929 | 1.260 | 0 |
| 2024-08 | 328,606 | 324,732 | 3,874 | 1.179 | 0 |
| 2024-09 | 334,732 | 331,229 | 3,503 | 1.047 | 0 |
| 2024-10 | 378,317 | 374,270 | 4,047 | 1.070 | 0 |
| 2024-11 | 261,311 | 258,742 | 2,569 | 0.983 | 0 |
| 2024-12 | 218,683 | 216,360 | 2,323 | 1.062 | 0 |

## Rows by reason and month

| Month | under_60_seconds | same_station_under_2_min | over_24_hours | duplicate_ride_id | end_before_start | missing_end_location | outside_bay_area | unknown_bike_type |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2024-01 | 4,935 | 752 | 61 | 0 | 4 | 0 | 0 | 0 |
| 2024-02 | 4,972 | 776 | 52 | 0 | 4 | 0 | 0 | 0 |
| 2024-03 | 5,798 | 865 | 72 | 0 | 2 | 0 | 0 | 0 |
| 2024-04 | 5,904 | 876 | 62 | 0 | 6 | 0 | 0 | 0 |
| 2024-05 | 5,941 | 939 | 60 | 0 | 4 | 0 | 2 | 0 |
| 2024-06 | 2,520 | 1,013 | 82 | 44 | 0 | 0 | 0 | 0 |
| 2024-07 | 2,804 | 1,044 | 81 | 0 | 0 | 0 | 0 | 0 |
| 2024-08 | 2,696 | 1,079 | 99 | 0 | 0 | 0 | 0 | 0 |
| 2024-09 | 2,409 | 998 | 95 | 0 | 0 | 0 | 0 | 1 |
| 2024-10 | 2,793 | 1,153 | 101 | 0 | 0 | 0 | 0 | 0 |
| 2024-11 | 1,723 | 756 | 68 | 0 | 19 | 3 | 0 | 0 |
| 2024-12 | 1,638 | 627 | 58 | 0 | 0 | 0 | 0 | 0 |

## One example row per reason

The first row per reason by file and start time, so it can be found in the raw file.

| Reason | ride_id | File | started_at | ended_at | Seconds |
|---|---|---|---|---|---:|
| under_60_seconds | 4A9B170F52762122 | 202401-baywheels-tripdata.csv.zip | 2024-01-01 00:09:45 | 2024-01-01 00:10:12 | 27 |
| same_station_under_2_min | 4F882EDFF763B717 | 202401-baywheels-tripdata.csv.zip | 2024-01-01 00:26:50 | 2024-01-01 00:27:57 | 67 |
| over_24_hours | DDFD35CFDFF2C9FA | 202401-baywheels-tripdata.csv.zip | 2024-01-01 00:02:32 | 2024-01-02 01:02:20 | 89,988 |
| duplicate_ride_id | 2F4467801815634F | 202406-baywheels-tripdata.csv.zip | 2024-05-31 18:28:10.611 | 2024-06-01 17:18:48.126 | 82,238 |
| end_before_start | F05E08ACB15AF90A | 202401-baywheels-tripdata.csv.zip | 2024-01-03 21:00:17 | 2024-01-03 21:00:16 | -1 |
| missing_end_location | 712FFDC55BE18F8B | 202411-baywheels-tripdata.csv.zip | 2024-11-02 02:10:44.719 | 2024-11-03 02:10:40.856 | 86,396 |
| outside_bay_area | 094F5921CC91A8A7 | 202405-baywheels-tripdata.csv.zip | 2024-05-30 16:31:38 | 2024-05-30 16:38:37 | 419 |
| unknown_bike_type | 62F461BD58FFB38C | 202409-baywheels-tripdata.csv.zip | 2024-09-03 14:06:35.167 | 2024-09-03 14:12:52.991 | 378 |
