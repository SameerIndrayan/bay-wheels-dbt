import json
from pathlib import Path

import pytest

from app import metrics
from pipeline import diagram

SMALL = Path(__file__).parent / "fixtures" / "manifest" / "manifest.json"  # hand written, see fixtures/README.md

# drawn by hand from the small manifest: 10 nodes, 9 refs, plus one page part reading the demand mart
SMALL_FLOW = """flowchart LR
    subgraph dbt_raw [raw]
        raw_trips[(raw.trips)]
        raw_stations[(raw.stations)]
    end
    subgraph dbt_seeds [seeds]
        rider_types[/rider_types.csv/]
    end
    subgraph dbt_models [models]
        stg_trips[stg_trips]
        stg_stations[stg_stations]
        int_trips_validated[int_trips_validated]
        fct_trips[fct_trips]
        dim_station[dim_station]
        dim_rider_type[dim_rider_type]
        mart_station_demand[mart_station_demand]
    end
    tab_analyses[Analyses tab]
    raw_trips --> stg_trips
    raw_stations --> stg_stations
    stg_trips --> int_trips_validated
    int_trips_validated --> fct_trips
    int_trips_validated --> dim_station
    stg_stations --> dim_station
    rider_types --> dim_rider_type
    fct_trips --> mart_station_demand
    dim_station --> mart_station_demand
    mart_station_demand -.-> tab_analyses
"""

# fct_trips has no not_null on either key in the small manifest, so both links are zero or one
SMALL_ER = """erDiagram
    dim_station |o--o{ fct_trips : "start_station_code = station_code"
    dim_rider_type |o--o{ fct_trips : "rider_type = rider_type"
    fct_trips {
        varchar start_station_code FK
        varchar rider_type FK
    }
    dim_station {
        varchar station_code PK
    }
    dim_rider_type {
        varchar rider_type PK
    }
"""

READS = {"tab_analyses": {"mart_station_demand"}}


@pytest.fixture(scope="module")
def small():
    return json.loads(SMALL.read_text())


def flow_errs(text, man, reads=READS):
    return diagram.check_flowchart(diagram.parse_flowchart(text), diagram.manifest_graph(man), reads)


def star_errs(text, man, columns=None):
    return diagram.check_star(diagram.parse_er(text), diagram.relationships(man), diagram.not_null(man), columns)


def test_small_manifest_graph_by_hand(small):
    g = diagram.manifest_graph(small)
    # sources take the schema in front, the four tests are not nodes
    assert g["nodes"] == {"raw_trips", "raw_stations", "rider_types", "stg_trips", "stg_stations", "int_trips_validated",
                          "fct_trips", "dim_station", "dim_rider_type", "mart_station_demand"}
    assert len(g["edges"]) == 9 and ("rider_types", "dim_rider_type") in g["edges"]
    assert diagram.relationships(small) == {("dim_station", "fct_trips", "start_station_code", "station_code"),
                                            ("dim_rider_type", "fct_trips", "rider_type", "rider_type")}


def test_hand_drawn_small_diagrams_match(small):
    flow = diagram.parse_flowchart(SMALL_FLOW)
    assert flow["nodes"]["fct_trips"] == "dbt_models" and flow["nodes"]["tab_analyses"] is None
    assert len(flow["edges"]) == 10  # 9 refs and the dotted page edge
    assert flow_errs(SMALL_FLOW, small) == []
    assert star_errs(SMALL_ER, small) == []


def test_missing_ref_and_stale_node_are_caught(small):
    gone = SMALL_FLOW.replace("    stg_stations --> dim_station\n", "")
    assert flow_errs(gone, small) == ["flowchart: manifest edge stg_stations --> dim_station is missing"]
    stale = SMALL_FLOW.replace("        dim_rider_type[dim_rider_type]\n", "        dim_rider_type[dim_rider_type]\n        int_trips_deduped[x]\n")
    assert flow_errs(stale, small) == ["flowchart: int_trips_deduped is drawn as a dbt node but is not in the manifest"]
    extra = SMALL_FLOW + "    stg_trips --> fct_trips\n"  # a shortcut that skips the validation step
    assert flow_errs(extra, small) == ["flowchart: edge stg_trips --> fct_trips is not a ref in the manifest"]
    outside = SMALL_FLOW.replace("        rider_types[/rider_types.csv/]\n", "").replace("    end\n", "    end\n    rider_types[/rider_types.csv/]\n", 1)
    assert flow_errs(outside, small) == ["flowchart: rider_types is in the manifest but not in a dbt_ subgraph"]


def test_page_edges_must_match_what_the_page_reads(small):
    assert flow_errs(SMALL_FLOW, small, {"tab_analyses": {"mart_station_demand", "dim_station"}}) == [
        "flowchart: tab_analyses reads dim_station but no edge dim_station --> tab_analyses"]
    assert flow_errs(SMALL_FLOW, small, {"tab_analyses": set()}) == [
        "flowchart: edge mart_station_demand --> tab_analyses but the page code there does not read it"]
    assert flow_errs(SMALL_FLOW, small, {**READS, "tab_quality": set()}) == ["flowchart: no node tab_quality for that part of the page"]


def test_star_marks_keys_and_types(small):
    one = SMALL_ER.replace('dim_station |o--o{', 'dim_station ||--o{')  # start_station_code has no not_null, so this is wrong
    assert star_errs(one, small) == ["star: fct_trips.start_station_code -> dim_station drawn ||, should be |o"]
    no_pk = SMALL_ER.replace("varchar station_code PK", "varchar station_code")
    assert star_errs(no_pk, small) == ["star: dim_station.station_code should be listed as PK"]
    no_rel = SMALL_ER.replace('    dim_rider_type |o--o{ fct_trips : "rider_type = rider_type"\n', "")
    assert star_errs(no_rel, small) == ["star: relationships test fct_trips.rider_type = rider_type -> dim_rider_type is not drawn"]
    cols = {"fct_trips": {"start_station_code": "varchar", "rider_type": "varchar"},
            "dim_station": {"station_code": "varchar"}, "dim_rider_type": {"rider_type": "integer"}}
    assert star_errs(SMALL_ER, small, cols) == ["star: dim_rider_type.rider_type is integer in the warehouse, drawn as varchar"]


def test_app_reads_splits_the_page_by_tab():
    src = '''missing = metrics.download_problems(x)
tests = metrics.dbt_test_results(TARGET)
pick = st.selectbox("Tile", [*metrics.TILES])
analyses, quality = st.tabs(["Analyses", "Data quality"])
with quality:
    m = metrics.run(DB, "q_rejects")
with analyses:
    m = metrics.run(DB, "q_demand")
    man = lineage.load(TARGET / "manifest.json")
'''
    queries = {"q_tile": "select * from raw.load_log", "q_rejects": "select * from marts.trip_rejects",
               "q_demand": "select * from marts.mart_station_demand d join marts.dim_station s using (station_code)"}
    tiles = {"Raw rows loaded": ("q_tile", "note")}
    assert diagram.app_reads(src, queries, tiles) == {
        "page_top": {"download_manifest", "run_results_json", "raw_load_log"},
        "tab_quality": {"trip_rejects"},
        "tab_analyses": {"mart_station_demand", "dim_station", "manifest_json"}}


def test_parser_refuses_lines_it_cannot_read():
    with pytest.raises(ValueError):
        diagram.parse_flowchart("flowchart LR\n    a -- label --> b\n")
    with pytest.raises(ValueError):
        diagram.parse_er("erDiagram\n    a }|..|{ b : x\n")


def test_readme_diagrams_match_the_real_build(mini):
    # the mini build parses the whole dbt project, so its manifest has every model, seed, source and test
    target = Path(mini.path).parent / "target"
    man = json.loads((target / "manifest.json").read_text())
    g = diagram.manifest_graph(man)
    assert len(g["nodes"]) == 28 and len(g["edges"]) == 27 and len(diagram.relationships(man)) == 10
    errs = diagram.check(diagram.README.read_text(), man, diagram.APP.read_text(), diagram.warehouse_columns(str(mini.path)))
    assert errs == []
    # and the page really is split into the three parts the chart draws
    reads = diagram.app_reads(diagram.APP.read_text(), metrics.QUERIES, metrics.TILES)
    assert reads["tab_quality"] == {"raw_load_log", "fct_trips", "trip_rejects", "trip_rule_failures"}
