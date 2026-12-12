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


def _heatmap(at):
    # plotly charts come back as unknown elements, the figure json sits in proto.spec
    for c in at.get("plotly_chart"):
        fig = pio.from_json(c.proto.spec)
        if fig.data[0].type == "heatmap":
            return fig
    return None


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
