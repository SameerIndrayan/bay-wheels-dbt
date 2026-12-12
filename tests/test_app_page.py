import base64
from pathlib import Path

import numpy as np
import plotly.io as pio
import pytest
from streamlit.testing.v1 import AppTest

from pipeline.run import run_pipeline

# absolute path, apptest resolves relative paths from the test file folder
APP = str(Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")
SHORTAGE = Path(__file__).parent / "fixtures" / "shortage"
COHORT = Path(__file__).parent / "fixtures" / "cohort"
SEASON = Path(__file__).parent / "fixtures" / "seasonality"
FULL = Path(__file__).resolve().parent.parent / "warehouse" / "bay_wheels.duckdb"  # built by python -m pipeline.run, not in git


def test_page_renders_fixture_numbers(mini, monkeypatch):
    monkeypatch.setenv("BAY_WHEELS_DB", str(mini.path))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    tiles = {m.label: m.value for m in at.metric}
    assert tiles["Raw rows loaded"] == "22"
    assert tiles["Rides in fct_trips"] == "6"
    # 16 of 22 is 72.73 percent
    assert tiles["Rows rejected"] == "16 (72.73%)"
    assert any("Unexplained rows" in md.value and "**0**" in md.value for md in at.markdown)


def test_page_says_when_warehouse_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("BAY_WHEELS_DB", str(tmp_path / "nope.duckdb"))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert at.error and "No warehouse" in at.error[0].value


def _arr(v):
    # plotly 6 packs numeric arrays as base64 with a dtype and shape, unpack them to compare values
    if isinstance(v, dict) and "bdata" in v:
        a = np.frombuffer(base64.b64decode(v["bdata"]), dtype=v["dtype"])
        return a.reshape([int(n) for n in v["shape"].split(",")]) if "shape" in v else a
    return np.asarray(v)


def _chart(at, first_trace):
    # plotly charts come back as unknown elements, the figure json sits in proto.spec, picked by the name of the first trace
    for c in at.get("plotly_chart"):
        fig = pio.from_json(c.proto.spec)
        if fig.data and fig.data[0].name == first_trace:
            return fig
    return None


def _heatmap(at):
    return _chart(at, "net flow")


def test_net_flow_heatmap_on_shortage_fixture(tmp_path, monkeypatch):
    db = tmp_path / "s.duckdb"
    run_pipeline(SHORTAGE, str(db), full_refresh=True, target_path=tmp_path / "t")
    monkeypatch.setenv("BAY_WHEELS_DB", str(db))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    fig = _heatmap(at)
    assert fig is not None
    heat, marks = fig.data
    z = _arr(heat.z)
    assert list(heat.y) == ["Test Small (TS-S), 3 h short", "Test B (TS-B)"]  # names from the fixture station feed
    assert list(heat.x) == list(range(24))
    # worked out in the fixture readme, over 2 days
    assert z[0, 7] == -1.5 and z[0, 8] == -0.5 and z[0, 17] == 0.5
    assert z[1, 7] == 1.5 and z[1, 9] == 1.0 and z[1, 0] == 0
    # only ts-s is marked, at 8 am where its shortage hours tie and the earliest wins
    assert marks.type == "scatter" and list(marks.y) == ["Test Small (TS-S), 3 h short"] and list(_arr(marks.x)) == [8]
    labels = [b.label for b in at.get("download_button")] if at.get("download_button") else []
    assert labels.count("Download as CSV") >= 3  # reasons, demand and the heatmap each have one


def test_net_flow_heatmap_follows_the_sliders(tmp_path, monkeypatch):
    db = tmp_path / "s.duckdb"
    run_pipeline(SHORTAGE, str(db), full_refresh=True, target_path=tmp_path / "t")
    monkeypatch.setenv("BAY_WHEELS_DB", str(db))
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.slider(key="top_demand").set_value(1).run()
    at.slider(key="top_shortage").set_value(0).run()
    assert not at.exception
    assert list(_heatmap(at).data[0].y) == ["Test Small (TS-S), 3 h short"]  # only demand rank 1 is left
    at.slider(key="top_demand").set_value(2).run()
    assert list(_heatmap(at).data[0].y) == ["Test Small (TS-S), 3 h short", "Test B (TS-B)"]


def _page_on(src, tmp_path, monkeypatch):
    # build a fixture warehouse and run the page on it
    db = tmp_path / "w.duckdb"
    run_pipeline(src, str(db), full_refresh=True, target_path=tmp_path / "t")
    monkeypatch.setenv("BAY_WHEELS_DB", str(db))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    return at


def _cells(fig):
    # heatmap z as nested lists with nan turned into none so they compare
    return [[None if np.isnan(v) else round(float(v), 4) for v in row] for row in _arr(fig.data[0].z)]


def test_cohort_triangle_on_cohort_fixture(tmp_path, monkeypatch):
    at = _page_on(COHORT, tmp_path, monkeypatch)
    fig = _chart(at, "share_active")
    assert fig is not None
    heat = fig.data[0]
    assert list(heat.y) == ["2024-01 (3)", "2024-02 (1)", "2024-03 (1)"]  # cohort month and its station count
    assert list(heat.x) == [0, 1, 2, 3]
    # same triangle as test_cohort.py, files end in april so later cells are empty
    assert _cells(fig) == [[1.0, 0.3333, 0.6667, 0.6667], [1.0, 0.0, 1.0, None], [1.0, 0.0, None, None]]
    assert [list(r) for r in heat.text] == [["100%", "33%", "67%", "67%"], ["100%", "0%", "100%", ""], ["100%", "0%", "", ""]]
    # switch to the member share of the cohort's rides
    at.radio(key="cohort_view").set_value("Member share of the cohort's rides").run()
    assert not at.exception
    fig = _chart(at, "member_share")
    # jan cohort 2 of 4, 2 of 2, 0 of 2, 1 of 3 members, ts-n has no ride in march and ts-z none in april
    assert _cells(fig) == [[0.5, 1.0, 0.0, 0.3333], [0.6667, None, 0.5, None], [0.0, None, None, None]]
    assert [list(r) for r in fig.data[0].text] == [["50%", "100%", "0%", "33%"], ["67%", "no rides", "50%", ""],
                                                    ["0%", "no rides", "", ""]]
    labels = [b.label for b in at.get("download_button")]
    assert labels.count("Download as CSV") >= 5  # reasons, demand, heatmap, triangle and daily trips


def test_daily_trips_chart_on_seasonality_fixture(tmp_path, monkeypatch):
    at = _page_on(SEASON, tmp_path, monkeypatch)
    fig = _chart(at, "trips per day")
    assert fig is not None
    daily, avg, rain = fig.data
    assert avg.name == "28-day average" and rain.name == "rain day (over 2 mm)"
    days = [str(d)[:10] for d in daily.x]
    assert (len(days), days[0], days[-1], int(_arr(daily.y).sum())) == (38, "2024-01-01", "2024-02-07", 72)
    ma = _arr(avg.y).astype(float)
    assert np.isnan(ma[:27]).all()  # no line until 28 days are in the window
    # worked out in the fixture readme, 53 trips over jan 1 to 28 and 50 over jan 10 to feb 6
    assert round(ma[27], 6) == round(53 / 28, 6) and round(ma[36], 6) == round(50 / 28, 6)
    # the three rain days sit on the daily line, jan 20 at 0 trips, jan 23 is light rain and not marked
    assert [str(d)[:10] for d in rain.x] == ["2024-01-16", "2024-01-20", "2024-02-06"]
    assert list(_arr(rain.y)) == [1, 0, 1]
    assert any("from marts.mart_daily_trips" in c.value for c in at.code)  # its sql sits under the chart


@pytest.mark.skipif(not FULL.exists(), reason="full 2024 warehouse not built here")
def test_page_on_full_warehouse(monkeypatch):
    monkeypatch.setenv("BAY_WHEELS_DB", str(FULL))
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception
    heat, marks = _heatmap(at).data
    # default 15 busiest plus 10 most short, some stations are in both lists
    assert 15 <= len(heat.y) <= 25 and len(heat.x) == 24
    assert heat.y[0].startswith("Market St at Steuart St")  # demand rank 1
    assert any(y.startswith("Koshland Park") for y in marks.y)  # shortage rank 1
    coh = _chart(at, "share_active").data[0]
    assert coh.y[0] == "2024-01 (554)" and len(coh.x) == 12  # every station open in january, 12 months
    daily, avg, rain = _chart(at, "trips per day").data
    assert len(daily.x) == 366 and len(rain.x) == 58  # leap year, 58 days over 2 mm
    # lineage reads warehouse/target, written by the same full build
    assert at.selectbox(key="lineage_mart").value == "fct_trips"
    assert '"int_trips_validated" -> "fct_trips";' in _dot(at)
    # data quality tab, 12 monthly files and every line accounted for
    rec = _frame(at, "unexplained_rows")
    assert len(rec) == 12 and rec.unexplained_rows.sum() == 0 and rec.raw_rows.sum() == rec.fct_rows.sum() + rec.rejected_rows.sum()
    heat = _chart(at, "rejects by reason and month").data[0]
    assert len(heat.x) == 12 and heat.y[0] == "under_60_seconds"  # the biggest reason on top
    assert int(_arr(heat.text).sum()) == rec.rejected_rows.sum()


def _dot(at):
    # graphviz charts come back as unknown elements too, the dot text sits in proto.spec
    charts = at.get("graphviz_chart")
    return charts[0].proto.spec if charts else None


def test_lineage_panel_on_mini_build(mini, monkeypatch):
    # the mini build wrote its manifest next to its duckdb file
    monkeypatch.setenv("BAY_WHEELS_DB", str(mini.path))
    monkeypatch.setenv("BAY_WHEELS_TARGET", str(mini.path.parent / "target"))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    box = at.selectbox(key="lineage_mart")
    assert box.value == "fct_trips" and len(box.options) == 17
    assert any(md.value == "**raw**: raw.trips → **staging**: stg_trips → **intermediate**: int_trips_validated → **marts**: fct_trips"
               for md in at.markdown)
    dot = _dot(at)
    assert '"raw.trips" -> "stg_trips";' in dot and '"int_trips_validated" -> "fct_trips";' in dot
    assert '"fct_trips" -> "dim_bike_type" [style=dashed' in dot  # dimensions hang off the fact
    tiles = {m.label: m.value for m in at.metric}
    assert tiles["dbt tests passing"].split(" / ")[0] == tiles["dbt tests passing"].split(" / ")[1]  # same target folder
    box.set_value("mart_station_cohort_retention").run()
    assert not at.exception
    assert any(md.value.endswith("**marts**: fct_trips, mart_station_month_activity, mart_station_cohort_retention")
               for md in at.markdown)
    assert '"mart_station_month_activity" -> "mart_station_cohort_retention";' in _dot(at)


def test_lineage_panel_without_manifest(mini, tmp_path, monkeypatch):
    monkeypatch.setenv("BAY_WHEELS_DB", str(mini.path))
    monkeypatch.setenv("BAY_WHEELS_TARGET", str(tmp_path))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert any("No dbt manifest" in i.value for i in at.info)
    tiles = {m.label: m.value for m in at.metric}
    assert tiles["dbt tests passing"] == "not run"


EDGE = Path(__file__).parent / "fixtures" / "month_edge"


def _frame(at, column):
    # apptest does not give dataframes their key back, so pick the table by a column only it has
    return next(d.value for d in at.dataframe if column in d.value.columns)


def test_data_quality_tab_on_fixture(mini, monkeypatch):
    monkeypatch.setenv("BAY_WHEELS_DB", str(mini.path))
    monkeypatch.setenv("BAY_WHEELS_TARGET", str(mini.path.parent / "target"))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert [t.label for t in at.tabs] == ["Analyses", "Data quality"]
    # one file, 22 lines = 6 kept + 16 rejected, nothing left over
    rec = _frame(at, "unexplained_rows")
    assert [tuple(r) for r in rec[["month", "raw_rows", "fct_rows", "rejected_rows", "unexplained_rows"]].values] == [
        ("2024-01", 22, 6, 16, 0)]
    assert any(md.value == "1 file(s), 0 unexplained row(s) in all." for md in at.markdown)
    # reason by month grid, 12 reasons in one month column, under_60_seconds first with s1 s2 p1
    heat = _chart(at, "rejects by reason and month").data[0]
    assert list(heat.x) == ["2024-01"] and len(heat.y) == 12 and heat.y[0] == "under_60_seconds"
    assert int(_arr(heat.text).sum()) == 16 and _arr(heat.text)[0][0] == 3
    assert round(float(_arr(heat.z)[0][0]), 3) == 13.636  # 3 of 22 lines
    # every rule view, p1 also breaks outside_bay_area so 17 failures from 16 rows
    rules = _frame(at, "hidden_by_earlier_rule").set_index("failed_rule")
    assert tuple(rules.loc["outside_bay_area", ["rows_breaking", "first_reason_rows", "hidden_by_earlier_rule"]]) == (3, 2, 1)
    assert any("1 of 16 rejected rows break more than one rule, 17 rule failures in all." in md.value for md in at.markdown)


def test_data_quality_tab_on_two_months(tmp_path, monkeypatch):
    at = _page_on(EDGE, tmp_path, monkeypatch)
    rec = _frame(at, "unexplained_rows")
    # the february copy of j1 is the only reject, 1 of 3 lines in that file
    assert [tuple(r) for r in rec[["month", "raw_rows", "fct_rows", "rejected_rows", "unexplained_rows"]].values] == [
        ("2024-01", 2, 2, 0, 0), ("2024-02", 3, 2, 1, 0)]
    heat = _chart(at, "rejects by reason and month").data[0]
    assert list(heat.x) == ["2024-01", "2024-02"] and list(heat.y) == ["duplicate_ride_id"]
    assert [list(r) for r in _arr(heat.text)] == [[0, 1]]  # january is a 0 cell, not a gap
    assert [round(float(v), 4) for v in _arr(heat.z)[0]] == [0.0, 33.3333]


def test_explain_panel_rows_add_up_to_each_tile(mini, monkeypatch):
    monkeypatch.setenv("BAY_WHEELS_DB", str(mini.path))
    monkeypatch.setenv("BAY_WHEELS_TARGET", str(mini.path.parent / "target"))
    at = AppTest.from_file(APP, default_timeout=60).run()
    box = at.selectbox(key="explain_tile")
    assert box.options == ["Raw rows loaded", "Rides in fct_trips", "Rows rejected", "dbt tests passing"]
    for tile, rows, total in [("Raw rows loaded", 1, 22), ("Rides in fct_trips", 1, 6), ("Rows rejected", 12, 16)]:
        at.selectbox(key="explain_tile").set_value(tile).run()
        assert not at.exception
        f = next(d.value for d in at.dataframe if list(d.value.columns)[-1] == "rows")  # the explain table ends in rows
        assert (len(f), int(f.rows.sum())) == (rows, total)
        assert any(md.value == f"{rows} row(s) above add up to **{total}**, which matches the tile ({total})."
                   for md in at.markdown)
    assert any("from marts.trip_rejects" in c.value for c in at.code)  # the sql of the picked tile is shown
    at.selectbox(key="explain_tile").set_value("dbt tests passing").run()
    assert not at.exception
    tiles = {m.label: m.value for m in at.metric}
    passed = int(tiles["dbt tests passing"].split(" / ")[0])
    st = _frame(at, "status")
    assert list(st.status) == ["pass"] and list(st.tests) == [passed]  # every test of the mini build passes
