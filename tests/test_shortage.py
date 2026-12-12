"""rebalancing shortage marts checked against values worked out by hand in tests/fixtures/README.md"""

from pathlib import Path

import pytest

from conftest import Warehouse
from pipeline.run import run_pipeline

SHORTAGE = Path(__file__).parent / "fixtures" / "shortage"
MONTH_EDGE = Path(__file__).parent / "fixtures" / "month_edge"
HOURS = """select station_code, strftime(hour_start, '%m-%d %H'), trips_out, trips_in, running_net_flow,
                  month_running_net_flow, cumulative_net_outflow, is_over_capacity
           from marts.mart_rebalancing_shortage order by 1, 2"""


@pytest.fixture(scope="module")
def short(tmp_path_factory):
    # ts-s has 2 docks and loses 4 bikes by 9 am on jan 8
    d = tmp_path_factory.mktemp("shortage")
    db = d / "s.duckdb"
    run_pipeline(SHORTAGE, str(db), full_refresh=True, target_path=d / "target")
    return Warehouse(db)


def test_running_net_flow_by_hand(short):
    assert short.q(HOURS) == [
        # ts-b gains on jan 8 and never comes close to its 15 docks
        ("TS-B", "01-08 07", 0, 2, 2, 2, 0, False),
        ("TS-B", "01-08 08", 1, 1, 2, 2, 0, False),
        ("TS-B", "01-08 09", 0, 2, 4, 4, 0, False),
        ("TS-B", "01-08 17", 1, 0, 3, 3, 0, False),
        ("TS-B", "01-09 07", 0, 1, 1, 4, 0, False),  # the day total restarts at midnight, the month total does not
        ("TS-B", "01-09 18", 1, 0, 0, 3, 0, False),
        # k1 k2 leave at 7, 2 lost equals capacity 2 so not over yet
        ("TS-S", "01-08 07", 2, 0, -2, -2, 2, False),
        # k3 k5 leave and k4 docks, 3 lost is more than 2 docks
        ("TS-S", "01-08 08", 2, 1, -3, -3, 3, True),
        ("TS-S", "01-08 09", 1, 0, -4, -4, 4, True),
        # k7 brings one back but the day is still 3 down
        ("TS-S", "01-08 17", 0, 1, -3, -3, 3, True),
        ("TS-S", "01-09 07", 1, 0, -1, -4, 1, False),
        ("TS-S", "01-09 18", 0, 1, 0, -3, 0, False),
    ]


def test_month_total_is_in_minus_out(short):
    # ts-s in k4 k7 k9 = 3, out k1 k2 k3 k5 k6 k8 = 6, so -3 at its last january hour, ts-b the mirror +3
    got = short.q("""select station_code, month_running_net_flow from marts.mart_rebalancing_shortage
                     qualify row_number() over (partition by station_code order by hour_start desc) = 1 order by 1""")
    assert got == [("TS-B", 3), ("TS-S", -3)]


def test_station_summary_by_hand(short):
    got = short.q("""select station_code, capacity, active_hours, strftime(worst_hour_start, '%m-%d %H'), worst_running_net_flow,
                            worst_cumulative_net_outflow, shortage_hours, shortage_days, typical_shortage_hour, shortage_rank
                     from marts.mart_station_shortage order by 1""")
    assert got == [
        # ts-b never drops below its midnight count, its lowest point is 0 at jan 9 18:00
        ("TS-B", 15, 6, "01-09 18", 0, 0, 0, 0, None, 2),
        # ts-s bottoms out at -4 at 9 am, 3 hours over capacity all on jan 8, 8 9 and 17 tie once each so 8 wins
        ("TS-S", 2, 6, "01-08 09", -4, 4, 3, 1, 8, 1),
    ]


def test_month_running_resets_on_a_month_edge(tmp_path):
    # j1 docks at ts-b 2024-02-01 00:10 so it counts in february at ts-b even though it is in the january file
    db = tmp_path / "e.duckdb"
    run_pipeline(MONTH_EDGE, str(db), full_refresh=True, target_path=tmp_path / "t")
    got = Warehouse(db).q("""select station_code, strftime(hour_start, '%m-%d %H'), month_running_net_flow
                             from marts.mart_rebalancing_shortage order by 1, 2""")
    assert got == [
        ("TS-A", "01-31 10", 1),
        ("TS-A", "01-31 23", 0),
        ("TS-A", "02-01 00", 1),
        ("TS-A", "02-01 09", 0),
        ("TS-B", "01-31 10", -1),
        ("TS-B", "02-01 00", 0),  # starts february at 0, j1 in and f1 out
        ("TS-B", "02-01 09", 1),
    ]


def test_unknown_capacity_gives_no_shortage(mini):
    # ts-old is in the trips but not in the station feed so its capacity and shortage stay unknown
    assert mini.q("""select capacity, shortage_hours, shortage_rank, worst_running_net_flow from marts.mart_station_shortage
                     where station_code = 'TS-OLD'""") == [(None, None, None, -1)]
    assert mini.q("select is_over_capacity from marts.mart_rebalancing_shortage where station_code = 'TS-OLD'") == [(None,)]
    # ts-a lowest point is c4 leaving dockless at 17:00 on jan 3
    assert mini.q("""select worst_hour_start::varchar, worst_running_net_flow from marts.mart_station_shortage
                     where station_code = 'TS-A'""") == [("2024-01-03 17:00:00", -1)]
