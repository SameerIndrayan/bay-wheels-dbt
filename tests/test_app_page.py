from pathlib import Path

from streamlit.testing.v1 import AppTest

# absolute path, apptest resolves relative paths from the test file folder
APP = str(Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")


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
