"""checks the dbt models on the hand written fixture, every expected value is worked out in tests/fixtures/README.md"""

import pytest


def test_every_raw_row_is_kept_or_rejected(mini):
    assert mini.q("select count(*) from raw.trips") == [(22,)]
    assert mini.q("select count(*) from marts.fct_trips") == [(6,)]
    assert mini.q("select count(*) from marts.trip_rejects") == [(16,)]


def test_reject_reasons_match_the_hand_count(mini):
    got = dict(mini.q("select reject_reason, count(*) from marts.trip_rejects group by 1"))
    assert got == {
        "duplicate_ride_id": 1,
        "missing_ride_id": 1,
        "missing_timestamp": 2,
        "end_before_start": 1,
        "over_24_hours": 1,
        "under_60_seconds": 3,
        "missing_start_location": 1,
        "missing_end_location": 1,
        "outside_bay_area": 2,
        "same_station_under_2_min": 1,
        "unknown_rider_type": 1,
        "unknown_bike_type": 1,
    }


@pytest.mark.parametrize("ride_id,reason", [
    ("T1", "missing_timestamp"), ("T2", "missing_timestamp"), ("E1", "end_before_start"),
    ("L1", "over_24_hours"), ("S2", "under_60_seconds"), ("N1", "missing_start_location"),
    ("N2", "missing_end_location"), ("O1", "outside_bay_area"), ("O2", "outside_bay_area"),
    ("R1", "same_station_under_2_min"), ("U2", "unknown_bike_type"),
    # p1 is both too short and outside the box, the earlier rule in the order wins
    ("P1", "under_60_seconds"),
])
def test_single_rows_get_the_expected_reason(mini, ride_id, reason):
    assert mini.q(f"select reject_reason from marts.trip_rejects where ride_id = '{ride_id}'") == [(reason,)]


def test_clean_rides_in_fact(mini):
    assert [r[0] for r in mini.q("select ride_id from marts.fct_trips order by ride_id")] == ["C1", "C2", "C3", "C4", "C5", "C6"]


def test_fact_columns_for_c1(mini):
    row = mini.q("""select start_date::varchar, start_hour, duration_seconds, distance_km,
                    start_station_code, end_station_code, rider_type, bike_type
                    from marts.fct_trips where ride_id = 'C1'""")
    # 0.01 degree of latitude is 6371 * pi / 180 * 0.01 = 1.11195 km
    assert row == [("2024-01-02", 8, 900.0, 1.112, "TS-A", "TS-B", "member", "classic_bike")]


def test_dockless_flags(mini):
    got = mini.q("select ride_id, is_dockless_start, is_dockless_end from marts.fct_trips where ride_id in ('C3','C4') order by 1")
    assert got == [("C3", True, False), ("C4", False, True)]


def test_dim_station_keeps_codes_missing_from_feed(mini):
    got = mini.q("select station_code, station_name, capacity, in_current_feed from marts.dim_station order by 1")
    # the feed entry without a short code is dropped, ts-old comes from the trips with no capacity
    assert got == [
        ("TS-A", "Test A", 10, True),
        ("TS-B", "Test B", 15, True),
        ("TS-C", "Test C", 20, True),
        ("TS-OLD", "Old Test Dock", None, False),
    ]


def test_weather_arrays_unnest_side_by_side(mini):
    got = mini.q("select weather_date::varchar, precipitation_mm, wind_max_kmh from staging.stg_weather order by 1")
    assert got == [("2024-01-02", 0.0, 12.0), ("2024-01-03", 6.2, 30.1)]


def test_dim_date_covers_2024(mini):
    assert mini.q("select count(*), min(date_day)::varchar, max(date_day)::varchar from marts.dim_date") == [(366, "2024-01-01", "2024-12-31")]
    assert mini.q("select day_name, is_weekend from marts.dim_date where date_day = '2024-01-06'") == [("Saturday", True)]


def test_station_demand_window_functions(mini):
    got = mini.q("""select station_code, trips_started, trips_ended, net_bikes_gained, demand_rank,
                    round(share_of_starts, 4), round(cumulative_share, 4), demand_quartile
                    from marts.mart_station_demand order by demand_rank, station_code""")
    # starts: ts-a has c1 c4 c5, ts-b has c2, ts-old has c6, c3 is dockless so 5 station starts in all
    # ends: ts-a has c2 c3 c5, ts-b has c1 c6, c4 ended dockless
    assert got == [
        ("TS-A", 3, 3, 0, 1, 0.6, 0.6, 1),
        ("TS-B", 1, 2, 1, 2, 0.2, 0.8, 2),
        ("TS-OLD", 1, 0, -1, 2, 0.2, 1.0, 3),
        ("TS-C", 0, 0, 0, 4, 0.0, 1.0, 4),
    ]


def test_rule_failures_count_p1_under_both_rules(mini):
    got = mini.q("""select failed_rule, reject_reason, is_first_reason, rules_failed
                    from marts.trip_rule_failures where ride_id = 'P1' order by rule_order""")
    # p1 is 30 s long and starts in new york, under_60_seconds is checked before outside_bay_area
    assert got == [("under_60_seconds", "under_60_seconds", True, 2), ("outside_bay_area", "under_60_seconds", False, 2)]


def test_rule_failures_per_rule_hand_count(mini):
    got = dict(mini.q("select failed_rule, count(*) from marts.trip_rule_failures group by 1"))
    # same as the first reason counts except outside_bay_area picks up p1 on top of o1 and o2
    assert got == {
        "duplicate_ride_id": 1, "missing_ride_id": 1, "missing_timestamp": 2, "end_before_start": 1,
        "over_24_hours": 1, "under_60_seconds": 3, "missing_start_location": 1, "missing_end_location": 1,
        "outside_bay_area": 3, "same_station_under_2_min": 1, "unknown_rider_type": 1, "unknown_bike_type": 1,
    }
    # 16 rejected lines, p1 breaks two rules so 17 rows
    assert mini.q("select count(*), count(*) filter (where is_first_reason) from marts.trip_rule_failures") == [(17, 16)]


def test_null_flags_are_not_counted_as_failures(mini):
    # n1 has no start point so the bay area check is null, it must not count as outside_bay_area
    assert mini.q("select failed_rule from marts.trip_rule_failures where ride_id = 'N1'") == [("missing_start_location",)]
    # t1 has no end time so the duration rules are null too
    assert mini.q("select failed_rule from marts.trip_rule_failures where ride_id = 'T1'") == [("missing_timestamp",)]


def test_clean_rows_break_no_rule(mini):
    assert mini.q("select count(*) from intermediate.int_trips_validated where reject_reason is null and rules_failed > 0") == [(0,)]
    assert mini.q("select count(*) from intermediate.int_trips_validated where reject_reason is not null and rules_failed = 0") == [(0,)]


def test_dim_weather_day_rain_flag(mini):
    got = mini.q("""select weather_date::varchar, precipitation_mm, is_rain_day, weather_type
                    from marts.dim_weather_day order by 1""")
    # 6.2 mm on jan 3 is over the 2 mm cut, jan 2 had none
    assert got == [("2024-01-02", 0.0, False, "dry"), ("2024-01-03", 6.2, True, "rain")]


def test_trips_by_rain_day(mini):
    got = mini.q("""select w.is_rain_day, count(*) from marts.fct_trips f
                    join marts.dim_weather_day w on w.weather_date = f.start_date group by 1 order by 1""")
    # c1 c2 c3 start on jan 2, c4 c5 c6 on jan 3
    assert got == [(False, 3), (True, 3)]


def test_dim_time_of_day_hours(mini):
    assert mini.q("select count(*), min(hour), max(hour), count(*) filter (where is_commute_peak) from marts.dim_time_of_day") == [(24, 0, 23, 6)]
    got = mini.q("""select hour, hour_label, part_of_day, commute_peak, is_commute_peak
                    from marts.dim_time_of_day where hour in (0, 6, 7, 9, 10, 12, 16, 18, 19, 21, 22) order by 1""")
    # edges of each band worked out from the case statements
    assert got == [
        (0, "00:00", "night", None, False),
        (6, "06:00", "morning", None, False),
        (7, "07:00", "morning", "am_peak", True),
        (9, "09:00", "morning", "am_peak", True),
        (10, "10:00", "morning", None, False),
        (12, "12:00", "afternoon", None, False),
        (16, "16:00", "afternoon", "pm_peak", True),
        (18, "18:00", "evening", "pm_peak", True),
        (19, "19:00", "evening", None, False),
        (21, "21:00", "evening", None, False),
        (22, "22:00", "night", None, False),
    ]


def test_trips_by_time_of_day(mini):
    got = mini.q("""select f.ride_id, t.part_of_day, t.commute_peak from marts.fct_trips f
                    join marts.dim_time_of_day t on t.hour = f.start_hour order by 1""")
    # c1 08:00 c2 08:30 c3 09:00 c6 08:05 am peak, c4 17:00 pm peak, c5 12:00 midday
    assert got == [
        ("C1", "morning", "am_peak"), ("C2", "morning", "am_peak"), ("C3", "morning", "am_peak"),
        ("C4", "evening", "pm_peak"), ("C5", "afternoon", None), ("C6", "morning", "am_peak"),
    ]


def test_station_hour_flows_on_jan_2(mini):
    got = mini.q("""select station_code, hour_of_day, trips_out, trips_in, net_flow from marts.fct_station_hour
                    where flow_date = '2024-01-02' and station_code in ('TS-A', 'TS-B') order by 1, 2""")
    # c1 leaves ts-a 08:00 docks ts-b 08:15, c2 leaves ts-b 08:30 docks ts-a 08:40, c3 starts dockless and docks ts-a 09:20
    assert got == [
        ("TS-A", 8, 1, 1, 0),
        ("TS-A", 9, 0, 1, 1),
        ("TS-B", 8, 1, 1, 0),
    ]


def test_station_hour_totals_match_station_demand(mini):
    # 7 station hours, 5 station starts and 5 station ends, same totals as mart_station_demand
    assert mini.q("select count(*), sum(trips_out), sum(trips_in) from marts.fct_station_hour") == [(7, 5, 5)]
    # c4 left ts-a at 17:00 and ended dockless so the hour has an out and no in
    assert mini.q("""select trips_out, trips_in, net_flow from marts.fct_station_hour
                     where station_code = 'TS-A' and hour_start = '2024-01-03 17:00'""") == [(1, 0, -1)]
