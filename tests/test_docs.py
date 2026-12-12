from pathlib import Path

import duckdb
import pytest

from pipeline import docs

SMALL = Path(__file__).parent / "fixtures" / "manifest" / "manifest.json"  # hand written, see fixtures/README.md


@pytest.fixture(scope="module")
def small():
    return docs.load(SMALL.parent, SMALL.name)


def test_fct_trips_graph_on_small_manifest(small):
    # worked by hand: three parents up to raw.trips, mart_station_demand below, the three generic tests on it are hidden
    assert docs.graph_nodes(small, "fct_trips") == [
        "model.bay_wheels.fct_trips", "model.bay_wheels.int_trips_validated", "model.bay_wheels.mart_station_demand",
        "model.bay_wheels.stg_trips", "source.bay_wheels.raw.trips"]


def test_other_parents_of_a_child_are_not_pulled_in(small):
    # mart_station_demand is below dim_station but its other parent fct_trips is not part of +dim_station+
    got = docs.graph_nodes(small, "dim_station")
    assert "model.bay_wheels.fct_trips" not in got
    assert got == [
        "model.bay_wheels.dim_station", "model.bay_wheels.int_trips_validated", "model.bay_wheels.mart_station_demand",
        "model.bay_wheels.stg_stations", "model.bay_wheels.stg_trips", "source.bay_wheels.raw.stations",
        "source.bay_wheels.raw.trips"]
    with pytest.raises(KeyError):
        docs.graph_nodes(small, "fct_nope")


def test_column_gaps_finds_stale_and_undescribed():
    manifest = {"nodes": {
        "model.p.a": {"resource_type": "model", "name": "a", "columns": {"x": {"description": "ok"}, "gone": {"description": "old"}}},
        "model.p.b": {"resource_type": "model", "name": "b", "columns": {}},
        "model.p.c": {"resource_type": "model", "name": "c", "columns": {"Z": {"description": "upper case in the yml"}}},
        "test.p.t": {"resource_type": "test", "name": "t", "columns": {}}}}
    catalog = {"nodes": {"model.p.a": {"columns": {"x": {}, "y": {}}}, "model.p.c": {"columns": {"z": {}}}}}
    # a has one column the table lost and one nobody described, b was never built, c matches once case is ignored
    assert docs.column_gaps(manifest, catalog) == {
        "a": {"not_built": False, "stale": ["gone"], "undescribed": ["y"]},
        "b": {"not_built": True, "stale": [], "undescribed": []}}


def test_docs_generate_on_mini_build(mini, tmp_path):
    page = docs.generate(str(mini.path), tmp_path)
    assert page.exists() and "fct_trips" in page.read_text()  # static page carries the manifest and catalog inline
    s = docs.summary(tmp_path)
    assert s["models"] == 22 and s["models_with_description"] == 22
    assert s["column_gaps"] == {}  # every built column is described, nothing in the yml that the table lacks
    catalog = docs.load(tmp_path, "catalog.json")
    con = duckdb.connect(str(mini.path), read_only=True)
    try:
        cols = [r[0] for r in con.execute("describe marts.fct_trips").fetchall()]
    finally:
        con.close()
    assert sorted(catalog["nodes"]["model.bay_wheels.fct_trips"]["columns"]) == sorted(cols)
    manifest = docs.load(tmp_path, "manifest.json")
    got = docs.graph_nodes(manifest, "fct_trips")
    # same 25 nodes the headless chrome capture checks against: raw.trips, 12 models and 12 singular tests
    assert len(got) == 25
    assert sum(u.startswith("model.") for u in got) == 12 and sum(u.startswith("test.") for u in got) == 12
    assert docs.lineage_url(page, "fct_trips", manifest).endswith("static_index.html#!/model/model.bay_wheels.fct_trips")
