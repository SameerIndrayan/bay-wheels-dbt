"""seasonality marts checked against the 38 day series worked out by hand in tests/fixtures/README.md"""

from pathlib import Path

import pytest

from conftest import Warehouse
from bench.benchmark import seasonality
from pipeline.run import run_pipeline

SEASON = Path(__file__).parent / "fixtures" / "seasonality"


@pytest.fixture(scope="module")
def sea(tmp_path_factory):
    # 2024-01-01 to 2024-02-07, 2 trips a day except jan 5 (4), jan 10 (0), jan 16 (1, rain), jan 20 (0, rain), feb 6 (1, rain)
    d = tmp_path_factory.mktemp("season")
    db = d / "s.duckdb"
    run_pipeline(SEASON, str(db), full_refresh=True, target_path=d / "target")
    return Warehouse(db)


def test_series_has_every_day(sea):
    # jan 10 and jan 20 have no trip at all and are still rows with 0
    assert sea.q("select count(*), sum(trips), min(date_day)::varchar, max(date_day)::varchar from marts.mart_daily_trips") == [
        (38, 72, "2024-01-01", "2024-02-07")]
    assert sea.q("select date_day::varchar, trips from marts.mart_daily_trips where trips <> 2 order by 1") == [
        ("2024-01-05", 4), ("2024-01-10", 0), ("2024-01-16", 1), ("2024-01-20", 0), ("2024-02-06", 1)]


def test_moving_average_frame_by_hand(sea):
    got = sea.q("""select date_day::varchar, ma28_days, round(trips_ma28, 6) from marts.mart_daily_trips
                   where date_day in ('2024-01-01', '2024-01-27', '2024-01-28', '2024-02-01', '2024-02-02', '2024-02-06', '2024-02-07')
                   order by 1""")
    assert got == [
        ("2024-01-01", 1, None),  # one day in the window, no average yet
        ("2024-01-27", 27, None),
        ("2024-01-28", 28, 1.892857),  # jan 1 to 28, 56 + 2 - 2 - 1 - 2 = 53 trips over 28
        ("2024-02-01", 28, 1.892857),  # jan 5 to feb 1 still has the jan 5 spike, 53 / 28
        ("2024-02-02", 28, 1.821429),  # jan 6 to feb 2, spike gone, 51 / 28. without the 0 row for jan 10 it would reach back to jan 5 and give 2.0
        ("2024-02-06", 28, 1.785714),  # jan 10 to feb 6 with the feb 6 rain day, 50 / 28
        ("2024-02-07", 28, 1.857143),  # jan 11 to feb 7, jan 10 dropped out, 52 / 28
    ]


def test_month_index_by_hand(sea):
    # january 59 trips over 31 days, february 13 over 7, the whole series 72 over 38
    got = sea.q("""select strftime(month_start, '%m'), round(any_value(month_avg_trips), 6), round(any_value(year_avg_trips), 6),
                          round(any_value(month_index), 6)
                   from marts.mart_daily_trips group by 1 order by 1""")
    assert got == [("01", 1.903226, 1.894737, 1.004480), ("02", 1.857143, 1.894737, 0.980159)]


def test_rain_lift_cells_by_hand(sea):
    got = sea.q("""select strftime(month_start, '%m'), day_type, days, rain_days, dry_days, light_days,
                          rain_avg_trips, dry_avg_trips, rain_trip_gap, rain_lift
                   from marts.mart_rain_lift order by 1, 2""")
    assert got == [
        ("01", "weekday", 23, 1, 21, 1, 1.0, 2.0, -1.0, -0.5),  # jan 16 rain, jan 23 light left out, dry 4 + 0 + 19 x 2 = 42 over 21
        ("01", "weekend", 8, 1, 7, 0, 0.0, 2.0, -2.0, -1.0),  # jan 20 rain with no trip at all
        ("02", "weekday", 5, 1, 4, 0, 1.0, 2.0, -1.0, -0.5),  # feb 6
        ("02", "weekend", 2, 0, 2, 0, None, 2.0, None, None),  # feb 3 and 4, no rain day to compare
    ]


def test_benchmark_seasonality_numbers(sea):
    got = seasonality(sea.path)
    assert (got["days"], got["rain_days"], got["dry_days"], got["light_days"]) == (38, 3, 34, 1)
    assert [(m["month"], m["days"], m["month_index"]) for m in got["months"]] == [("2024-01", 31, 1.0045), ("2024-02", 7, 0.9802)]
    assert (got["ma28_low"], got["ma28_high"]) == ("2024-02-06 1.8", "2024-01-28 1.9")  # jan 28 to feb 1 tie at 53 / 28, the first day wins
    # 2 trips on 3 rain days against 68 on 34 dry days
    assert (got["rain_avg_trips"], got["dry_avg_trips"], got["raw_rain_lift"]) == (0.6667, 2.0, -0.6667)
    # rain days set against the dry days of their own cell, 1 + 0 + 1 trips against 2 + 2 + 2 expected
    assert (got["cells_with_lift"], got["cells_with_negative_lift"], got["rain_days_matched"]) == (3, 3, 3)
    assert got["rain_days_without_dry_match"] == 0
    assert got["within_month_and_day_type_rain_lift"] == -0.6667
    # weekdays 1 + 1 against 2 + 2, the weekend 0 against 2
    assert got["within_month_rain_lift_by_day_type"] == {"weekday": {"rain_days": 2, "lift": -0.5},
                                                         "weekend": {"rain_days": 1, "lift": -1.0}}


def test_mini_fixture_series(mini):
    # c1 c2 c3 start on jan 2 and c4 c5 c6 on jan 3, the 6.2 mm rain day, two days is far from a full window
    assert mini.q("select date_day::varchar, trips, weather_type, ma28_days, trips_ma28 from marts.mart_daily_trips order by 1") == [
        ("2024-01-02", 3, "dry", 1, None), ("2024-01-03", 3, "rain", 2, None)]
