"""station cohort marts checked against the triangle worked out by hand in tests/fixtures/README.md"""

from pathlib import Path

import pytest

from conftest import Warehouse
from bench.benchmark import cohorts
from pipeline.run import run_pipeline

COHORT = Path(__file__).parent / "fixtures" / "cohort"


@pytest.fixture(scope="module")
def coh(tmp_path_factory):
    # four monthly files, ts-a ts-b ts-c from january, ts-n new in february, ts-z new in march
    d = tmp_path_factory.mktemp("cohort")
    db = d / "c.duckdb"
    run_pipeline(COHORT, str(db), full_refresh=True, target_path=d / "target")
    return Warehouse(db)


def test_station_months_by_hand(coh):
    got = coh.q("""select station_code, strftime(cohort_month, '%m'), strftime(activity_month, '%m'), months_since_first,
                          months_since_previous_active, rides, member_rides, casual_rides
                   from marts.mart_station_month_activity order by 1, 3""")
    assert got == [
        ("TS-A", "01", "01", 0, None, 3, 2, 1),  # q1 q3 member, q2 casual
        ("TS-A", "01", "02", 1, 1, 2, 2, 0),  # q5 q6
        ("TS-A", "01", "03", 2, 1, 1, 0, 1),  # q8
        ("TS-A", "01", "04", 3, 1, 1, 0, 1),  # q9 docks here on apr 1 00:05 though it is in the march file
        ("TS-B", "01", "01", 0, None, 2, 1, 1),
        ("TS-B", "01", "04", 3, 3, 2, 1, 1),  # quiet for two months then q10 q11
        ("TS-C", "01", "01", 0, None, 2, 1, 1),  # q4 is a round trip at ts-c and counts once
        ("TS-C", "01", "03", 2, 2, 1, 0, 1),  # q9 leaves on mar 31 23:50
        ("TS-N", "02", "02", 0, None, 3, 2, 1),
        ("TS-N", "02", "04", 2, 2, 2, 1, 1),
        ("TS-Z", "03", "03", 0, None, 1, 0, 1),
    ]


def test_cohort_triangle_by_hand(coh):
    got = coh.q("""select strftime(cohort_month, '%m'), months_since_first, cohort_stations, active_stations,
                          round(share_active, 4), rides, member_rides, casual_rides, round(member_share, 4),
                          round(first_month_member_share, 4)
                   from marts.mart_station_cohort_retention order by 1, 2""")
    assert got == [
        # january cohort a b c, 4 rides q1 to q4 with 2 members
        ("01", 0, 3, 3, 1.0, 4, 2, 2, 0.5, 0.5),
        ("01", 1, 3, 1, 0.3333, 2, 2, 0, 1.0, 0.5),  # only a, q5 q6 both members
        ("01", 2, 3, 2, 0.6667, 2, 0, 2, 0.0, 0.5),  # a and c, q8 q9 both casual
        ("01", 3, 3, 2, 0.6667, 3, 1, 2, 0.3333, 0.5),  # a and b, q9 q10 q11
        ("02", 0, 1, 1, 1.0, 3, 2, 1, 0.6667, 0.6667),  # ts-n with q5 q6 q7
        ("02", 1, 1, 0, 0.0, 0, 0, 0, None, 0.6667),  # ts-n skips march, the row is still there with 0
        ("02", 2, 1, 1, 1.0, 2, 1, 1, 0.5, 0.6667),  # and comes back in april
        ("03", 0, 1, 1, 1.0, 1, 0, 1, 0.0, 0.0),  # ts-z only has q8
        ("03", 1, 1, 0, 0.0, 0, 0, 0, None, 0.0),
        # no april cohort and no month 4 or later, april is the last month in the files
    ]


def test_ride_between_two_cohort_stations_counts_once(coh):
    # q1 goes a to b, both january stations, so the january cohort has 4 rides in january not 5 station visits
    assert coh.q("""select sum(rides) from marts.mart_station_month_activity
                    where cohort_month = date '2024-01-01' and activity_month = date '2024-01-01'""") == [(7,)]
    assert coh.q("""select rides from marts.mart_station_cohort_retention
                    where cohort_month = date '2024-01-01' and months_since_first = 0""") == [(4,)]


def test_mini_fixture_is_one_cohort(mini):
    # the mini fixture only has january 2 and 3, so every station is in the january cohort and there is no month 1
    assert mini.q("""select cohort_month::varchar, months_since_first, cohort_stations, active_stations
                     from marts.mart_station_cohort_retention""") == [("2024-01-01", 0, 3, 3)]


def test_benchmark_cohort_rows(coh):
    # same triangle in the wide form the benchmark writes, ts-b ts-c ts-n are the 3 station months after a gap
    got = cohorts(coh.path)
    assert (got["station_months"], got["station_months_after_a_gap"]) == (11, 3)
    assert [tuple(r.values()) for r in got["triangle"]] == [
        ("2024-01", 3, 0.3333, 0.6667, 0.6667, 0.5, 0.3333),
        ("2024-02", 1, 0.0, 1.0, None, 0.6667, None),
        ("2024-03", 1, 0.0, None, None, 0.0, None),
    ]
