"""quality/findings.py checked against the hand written fixtures, expected values from tests/fixtures/README.md"""

from pathlib import Path

import duckdb
import pytest

from pipeline.run import run_pipeline
from quality import findings

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    # one warehouse per fixture the findings read, built once for this file
    out = {}
    for name in ("shortage", "cohort", "seasonality"):
        d = tmp_path_factory.mktemp(f"find_{name}")
        db = d / "w.duckdb"
        run_pipeline(FIXTURES / name, str(db), full_refresh=True, target_path=d / "target")
        out[name] = db
    return out


def test_demand_on_mini(mini):
    d = findings.collect(mini.path)
    # starts: ts-a c1 c4 c5, ts-b c2, ts-old c6, ts-c none, so 5 station starts over 4 stations in dim_station
    assert [(r["demand_rank"], r["station_code"], r["trips_started"], r["share_pct"], r["cumulative_pct"])
            for r in d["demand_top"]] == [
        (1, "TS-A", 3, 60.0, 60.0), (2, "TS-B", 1, 20.0, 80.0), (2, "TS-OLD", 1, 20.0, 100.0), (4, "TS-C", 0, 0.0, 100.0)]
    sp = d["demand_spread"][0]
    assert (sp["stations"], sp["stations_with_starts"], sp["station_starts"], sp["stations_for_half"]) == (4, 3, 5, 1)
    assert (sp["top_quartile_stations"], sp["top_quartile_pct"], sp["bottom_quartile_pct"]) == (1, 60.0, 0.0)  # ntile 1 is ts-a, ntile 4 is ts-c
    # ends: ts-a c2 c3 c5, ts-b c1 c6, so ts-old loses one and ts-b gains one
    assert [(r["station_code"], r["trips_started"], r["trips_ended"], r["net_bikes_gained"]) for r in d["demand_net"]] == [
        ("TS-OLD", 1, 0, -1), ("TS-B", 1, 2, 1)]


def test_shortage_by_hand(built):
    d = findings.collect(built["shortage"])
    # ts-s is over its 2 docks at 08 09 and 17 on monday jan 8, one of those hours is in 15 to 19
    assert d["shortage_totals"] == [{"shortage_hours": 3, "stations_short": 1, "station_days": 1, "hours_15_to_19": 1,
                                     "weekday_hours": 3, "stations_with_capacity": 2}]
    assert d["shortage_top"] == [{"shortage_rank": 1, "station_code": "TS-S", "station_name": d["shortage_top"][0]["station_name"],
                                  "capacity": 2, "shortage_hours": 3, "shortage_days": 1, "typical_shortage_hour": 8,
                                  "worst_hour": "2024-01-08 09:00:00", "worst_running_net_flow": -4}]
    # ts-s is also the biggest yearly loser, 6 out and 3 in
    assert d["shortage_vs_net"] == [{"top_shortage_stations": 1, "also_top10_net_loss": 1}]
    assert [(r["station_code"], r["net_bikes_gained"]) for r in d["demand_net"]] == [("TS-S", -3), ("TS-B", 3)]
    # two stations fill quartiles 1 and 2, nothing lands in quartile 4
    assert d["demand_spread"][0]["bottom_quartile_pct"] is None
    md = findings.render(d)
    assert "**3 station hours ran dry, 33.3% of them between 15:00 and 19:59" in md  # 1 of 3
    assert "has 100.0% on its own.**" in md
    assert "| 1 | " in md and "| 2 | 3 | 1 | 8 | 2024-01-08 09:00 (-4) |" in md
    assert "and the bottom quartile n/a." in md


def test_cohorts_by_hand(built):
    d = findings.collect(built["cohort"])
    # the triangle in the fixture readme, february and march have no row 3 months on because april is the last month
    assert [tuple(r.values()) for r in d["cohort_triangle"]] == [
        ("2024-01", 3, 33.33, 66.67, 50.0, 33.33),  # 1 of 3 in feb, 2 of 3 in apr, q1 q3 of 4 rides then q10 of 3
        ("2024-02", 1, 0.0, None, 66.67, None),
        ("2024-03", 1, 0.0, None, 0.0, None),
    ]
    assert d["cohort_first_last"] == [{"cohort": "2024-01", "last_month": "2024-04", "cohort_stations": 3, "active_stations": 2,
                                       "active_pct": 66.67, "member_first_pct": 50.0, "member_last_pct": 33.33}]
    assert d["cohort_later_mix"][0]["cohorts"] == 0  # no later cohort reaches 3 months
    md = findings.render(d)
    assert "**66.67% of the stations already open in 2024-01 are still active in 2024-04.**" in md
    assert "No later cohort has three months of data yet." in md
    assert "| 2024-02 | 1 | 0.0% | not yet | 66.67% | not yet |" in md


def test_later_cohort_mix_pooled_by_rides(tmp_path):
    # hand made retention rows, data runs to june so feb and mar have a month 3 and apr does not
    db = tmp_path / "c.duckdb"
    con = duckdb.connect(str(db))
    con.execute("create schema marts")
    con.execute("""create table marts.mart_station_cohort_retention (cohort_month date, months_since_first int,
                   activity_month date, cohort_stations int, rides int, member_rides int)""")
    con.execute("""insert into marts.mart_station_cohort_retention values
        ('2024-01-01', 0, '2024-01-01', 10, 100, 80),
        ('2024-01-01', 5, '2024-06-01', 10, 100, 90),
        ('2024-02-01', 0, '2024-02-01', 2, 10, 2),
        ('2024-02-01', 3, '2024-05-01', 2, 20, 10),
        ('2024-03-01', 0, '2024-03-01', 1, 30, 9),
        ('2024-03-01', 3, '2024-06-01', 1, 10, 6),
        ('2024-04-01', 0, '2024-04-01', 5, 50, 50),
        ('2024-04-01', 2, '2024-06-01', 5, 50, 50)""")
    rows = findings.run_query(con, "cohort_later_mix")
    con.close()
    # (2 + 9) / (10 + 30) and (10 + 6) / (20 + 10), weighted by rides so the small feb cohort does not count as much as mar
    assert rows == [{"cohorts": 2, "stations": 3, "member_m0_pct": 27.5, "member_m3_pct": 53.33}]


def test_seasonality_by_hand(built):
    d = findings.collect(built["seasonality"])
    # 72 trips over 38 days, the 28 day average runs 50 / 28 on feb 6 to 53 / 28 on jan 28
    assert d["season_year"] == [{"days": 38, "trips": 72, "avg_daily_trips": 1.9, "ma28_low_day": "2024-02-06", "ma28_low": 2.0,
                                 "ma28_high_day": "2024-01-28", "ma28_high": 2.0}]
    assert d["season_months"] == [{"month": "2024-01", "avg_daily_trips": 2.0, "month_index": 1.004},
                                  {"month": "2024-02", "avg_daily_trips": 2.0, "month_index": 0.98}]
    # 2 trips on 3 rain days against 68 on 34 dry days
    assert d["rain_plain"] == [{"rain_days": 3, "dry_days": 34, "rain_avg": 1.0, "dry_avg": 2.0, "plain_lift_pct": -66.7}]
    # weekdays 1 + 1 against 2 + 2, the weekend 0 against 2, all three 2 against 6
    assert d["rain_matched"] == [
        {"day_type": "all", "cells": 3, "cells_negative": 3, "rain_days": 3, "matched_lift_pct": -66.7},
        {"day_type": "weekday", "cells": 2, "cells_negative": 2, "rain_days": 2, "matched_lift_pct": -50.0},
        {"day_type": "weekend", "cells": 1, "cells_negative": 1, "rain_days": 1, "matched_lift_pct": -100.0},
    ]
    md = findings.render(d)
    assert "rain days have 66.7% fewer trips, not the 66.7% fewer a plain comparison gives" in md
    assert "so about 0.0 points of the plain gap are season" in md
    assert "50.0% fewer trips on 2 weekday rain days and 100.0% fewer on 1 weekend rain days" in md
    assert "| Month index | 1.004 | 0.98 |" in md


def test_less_or_more():
    assert findings.less_or_more(-37.4) == "37.4% fewer"
    assert findings.less_or_more(5.0) == "5.0% more"


def test_every_query_is_shown_in_the_doc(built):
    # the done rule for the doc: each number comes from a query whose sql and command are printed next to it
    md = findings.render(findings.collect(built["shortage"]))
    for name, sql in findings.QUERIES.items():
        if name == "source":
            continue  # the header line names the files, the build command is printed instead
        assert f"`python -m quality.findings --query {name}`" in md
        assert sql.strip() in md


def test_check_and_query_flags(built, tmp_path, capsys):
    db, out = built["seasonality"], tmp_path / "findings.md"
    assert findings.main(["--db", str(db), "--out", str(out)]) == 0
    assert out.read_text().startswith("# Findings from the 2024 run")
    assert findings.main(["--db", str(db), "--out", str(out), "--check"]) == 0
    out.write_text(out.read_text().replace("66.7%", "60.0%"))  # someone edits a number by hand
    assert findings.main(["--db", str(db), "--out", str(out), "--check"]) == 1
    capsys.readouterr()
    assert findings.main(["--db", str(db), "--query", "rain_plain"]) == 0
    assert "'plain_lift_pct': -66.7" in capsys.readouterr().out


def test_table_helpers():
    assert findings.md_row(1, "TS-A", "60.0%") == "| 1 | TS-A | 60.0% |"
    assert findings.table(["Rank", "Station"], ["---:", "---"], [[1, "a"], [2, "b"]]) == [
        "| Rank | Station |", "|---:|---|", "| 1 | a |", "| 2 | b |"]
    assert findings.table(["Month"], ["---"], []) == ["| Month |", "|---|"]  # no rows still gives a header


def test_member_m3_cell():
    assert findings.member_m3_cell({"member_m3_pct": 40.0, "active_m3_pct": 50.0}) == "40.0%"
    assert findings.member_m3_cell({"member_m3_pct": None, "active_m3_pct": 0.0}) == "no rides"  # month in the data, no ride
    assert findings.member_m3_cell({"member_m3_pct": None, "active_m3_pct": None}) == "not yet"  # month past the data


def test_ma28_text():
    assert findings.ma28_text({"ma28_low": None}) == "and the 28-day moving average has no full window yet."
    y = {"ma28_low": 1234.0, "ma28_low_day": "2024-01-28", "ma28_high": 9876.0, "ma28_high_day": "2024-09-01"}
    assert findings.ma28_text(y) == "and the 28-day moving average from 1,234 a day (2024-01-28) to 9,876 (2024-09-01)."


def test_short_runs_take_the_empty_branches(built):
    # cohort fixture: no station drains past its docks, all 5 stations in its gbfs file have a capacity
    md = findings.render(findings.collect(built["cohort"]))
    assert "**No station hour ran over capacity** at the 5 stations with a known capacity." in md
    assert "`python -m quality.findings --query shortage_top`" in md  # the queries are still printed
    # shortage fixture: 9 trips over 2 days, too short for a 28 day window and no dry day to set a rain day against
    md = findings.render(findings.collect(built["shortage"]))
    assert "(9 over 2 days)" in md and "has no full window yet." in md
    assert "No rain day has a dry day of the same month and weekday type to compare with." in md
