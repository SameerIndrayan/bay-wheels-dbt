"""docs/WORKED_EXAMPLE.md has every table the mini build prints, and the hand arithmetic in it holds"""

import math

from quality import worked_example as we


def test_doc_has_every_table_as_built(mini):
    found = we.tables(mini.path)
    assert set(found) == {"rows", "counts", "rules", "c1", "demand", "running"}
    assert we.missing(found, we.DOC.read_text()) == []


def test_check_flags_a_stale_table(mini):
    found = we.tables(mini.path)
    stale = we.DOC.read_text().replace("| 22 | 6 | 16 |", "| 22 | 7 | 15 |")  # a doc that says one more row was kept
    assert we.missing(found, stale) == ["counts"]


def test_main_check_passes_on_the_mini_build(mini, capsys):
    assert we.main(["--db", str(mini.path), "--check"]) == 0
    assert "6 of 6 tables match" in capsys.readouterr().out


def test_cell_formatting():
    assert we.cell(900.0) == "900"  # whole floats lose the .0
    assert we.cell(1.112) == "1.112"
    assert we.cell(None) == "null"
    assert we.cell(False) == "false"
    assert we.cell(-600.0) == "-600"


def test_md_table():
    assert we.md_table(["a", "b"], [(1, None)]) == "| a | b |\n|---|---|\n| 1 | null |"


def test_c1_distance_by_hand():
    # same longitude, 0.01 degree of latitude, so the haversine is just radius times the angle
    assert round(6371 * math.radians(0.01), 3) == 1.112
    assert "| C1 | 2024-01-02 | 8 | 900 | 1.112 | TS-A | TS-B |" in we.DOC.read_text()


def test_demand_shares_by_hand():
    # 5 station starts: ts-a 3, ts-b 1, ts-old 1, c3 started dockless
    starts = {"TS-A": 3, "TS-B": 1, "TS-OLD": 1, "TS-C": 0}
    total = sum(starts.values())
    assert total == 5
    assert [starts[s] / total for s in ("TS-A", "TS-B", "TS-OLD", "TS-C")] == [0.6, 0.2, 0.2, 0.0]
    running = [3 / 5, 4 / 5, 5 / 5, 5 / 5]  # down the ranking, ts-b before ts-old on the code
    assert [round(r, 2) for r in running] == [0.6, 0.8, 1.0, 1.0]


def test_running_net_flow_by_hand(mini):
    # ts-a nets per hour 0, +1 on 2 jan then 0, -1 on 3 jan, day sum restarts at midnight, month sum does not
    nets = [(1, 0), (1, 1), (2, 0), (2, -1)]
    day, month, got = {}, 0, []
    for d, n in nets:
        day[d] = day.get(d, 0) + n
        month += n
        got.append((day[d], month))
    assert got == [(0, 0), (1, 1), (0, 1), (-1, 0)]
    assert mini.q("""select running_net_flow, month_running_net_flow from marts.mart_rebalancing_shortage
                     where station_code = 'TS-A' order by hour_start""") == got
