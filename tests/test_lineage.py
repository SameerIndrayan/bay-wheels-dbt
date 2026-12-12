from pathlib import Path

import pytest

from app import lineage

SMALL = Path(__file__).parent / "fixtures" / "manifest" / "manifest.json"  # hand written, see fixtures/README.md


@pytest.fixture(scope="module")
def small():
    return lineage.load(SMALL)


def test_fct_trips_chain_on_small_manifest(small):
    # raw file to typed view to validated rows to the fact, stg_stations and the seed are not upstream of the fact
    assert lineage.upstream_chain(small, "fct_trips") == ["raw.trips", "stg_trips", "int_trips_validated", "fct_trips"]
    assert lineage.by_layer(small, "fct_trips") == {
        "raw": ["raw.trips"], "staging": ["stg_trips"], "intermediate": ["int_trips_validated"], "marts": ["fct_trips"]}
    assert lineage.edges(small, "fct_trips") == [
        ("raw.trips", "stg_trips"), ("stg_trips", "int_trips_validated"), ("int_trips_validated", "fct_trips")]


def test_fct_trips_dimensions_come_from_relationships_tests(small):
    # the unique test on ride_id is not a join, only the two relationships tests count
    assert lineage.joined_dimensions(small, "fct_trips") == [
        {"column": "rider_type", "dimension": "dim_rider_type", "key": "rider_type"},
        {"column": "start_station_code", "dimension": "dim_station", "key": "station_code"}]


def test_mart_with_two_branches_on_small_manifest(small):
    # worked by hand: both raw tables first, then staging by name, the validated rows, and dim_station before fct_trips by name
    assert lineage.upstream_chain(small, "mart_station_demand") == [
        "raw.stations", "raw.trips", "stg_stations", "stg_trips", "int_trips_validated", "dim_station", "fct_trips",
        "mart_station_demand"]
    assert lineage.by_layer(small, "dim_rider_type") == {"seed": ["rider_types"], "marts": ["dim_rider_type"]}


def test_marts_list_and_node_table(small):
    assert lineage.marts(small) == ["dim_rider_type", "dim_station", "fct_trips", "mart_station_demand"]
    rows = {r["name"]: r for r in lineage.node_table(small, "fct_trips")}
    assert rows["raw.trips"]["materialized"] == "source table" and rows["raw.trips"]["relation"] == "raw.trips"
    assert rows["fct_trips"]["materialized"] == "incremental" and rows["fct_trips"]["relation"] == "marts.fct_trips"
    assert rows["fct_trips"]["tests"] == 3 and rows["stg_trips"]["tests"] == 1 and rows["int_trips_validated"]["tests"] == 0


def test_dot_marks_the_mart_and_dashes_its_dimensions(small):
    d = lineage.dot(small, "fct_trips")
    assert '"stg_trips" -> "int_trips_validated";' in d
    assert '"fct_trips" [' in d and "penwidth=3" in d.split('"fct_trips" [')[1].split("\n")[0]
    assert '"fct_trips" -> "dim_station" [style=dashed' in d and 'label="start_station_code"' in d
    assert "stg_stations" not in d  # dimensions are shown, not their own upstream


def test_unknown_model_and_missing_file(small, tmp_path):
    with pytest.raises(KeyError):
        lineage.upstream_chain(small, "fct_nope")
    assert lineage.load(tmp_path / "manifest.json") is None


def test_real_manifest_from_the_mini_build(mini):
    # manifest dbt wrote for the mini fixture build, chain worked out from the ref() calls in the model sql
    m = lineage.load(mini.path.parent / "target" / "manifest.json")
    assert lineage.upstream_chain(m, "fct_trips") == ["raw.trips", "stg_trips", "int_trips_validated", "fct_trips"]
    # int_station_hourly_flows sits in the intermediate folder but reads fct_trips, so it comes after the fact
    assert lineage.upstream_chain(m, "mart_station_shortage") == [
        "raw.stations", "raw.trips", "stg_stations", "stg_trips", "int_trips_validated", "dim_station", "fct_trips",
        "int_station_hourly_flows", "fct_station_hour", "mart_rebalancing_shortage", "mart_station_shortage"]
    dims = {d["dimension"] for d in lineage.joined_dimensions(m, "fct_trips")}
    assert dims == {"dim_date", "dim_weather_day", "dim_time_of_day", "dim_station", "dim_rider_type", "dim_bike_type"}
    assert len(lineage.joined_dimensions(m, "fct_trips")) == 7  # start and end station both point at dim_station
    assert len(lineage.marts(m)) == 17  # 10 in core, 7 in analytics
