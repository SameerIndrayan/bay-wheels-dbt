import json
from pathlib import Path

import pytest

from app import metrics
from conftest import Warehouse
from pipeline.run import run_pipeline

SHORTAGE = Path(__file__).parent / "fixtures" / "shortage"


@pytest.fixture(scope="module")
def short(tmp_path_factory):
    # shortage fixture built once for both net flow tests
    d = tmp_path_factory.mktemp("shortage_app")
    run_pipeline(SHORTAGE, str(d / "s.duckdb"), full_refresh=True, target_path=d / "target")
    return Warehouse(d / "s.duckdb")


def test_reconciliation_and_reasons_on_fixture(mini):
    r = metrics.run(str(mini.path), "row_reconciliation").frame.iloc[0]
    assert (r.raw_rows, r.fct_rows, r.rejected_rows) == (22, 6, 16)
    reasons = metrics.run(str(mini.path), "rejects_by_reason").frame
    assert reasons.iloc[0].reject_reason == "under_60_seconds" and reasons.iloc[0].rows == 3
    assert round(reasons.pct_of_raw.sum(), 6) == round(100 * 16 / 22, 6)


def test_station_demand_query_keeps_its_sql(mini):
    m = metrics.run(str(mini.path), "station_demand_top")
    assert "mart_station_demand" in m.sql
    assert list(m.frame.station_code[:2]) == ["TS-A", "TS-B"]


def test_source_kind():
    assert metrics.source_kind(["202405-baywheels-tripdata.csv.gz"]) == "committed 1-in-50 sample"
    assert metrics.source_kind(["202405-baywheels-tripdata.csv.zip"]) == "full monthly files"
    assert metrics.source_kind(["a.zip", "b.gz"]) == "mixed or unknown input"


def test_download_problems_lists_failed_files(tmp_path):
    (tmp_path / "m.json").write_text(json.dumps({"files": [
        {"file": "202401.zip", "status": "ok"}, {"file": "weather_daily.json", "status": "failed"}]}))
    assert [p["file"] for p in metrics.download_problems(tmp_path / "m.json", tmp_path / "absent.json")] == ["weather_daily.json"]


def test_dbt_test_results(tmp_path):
    assert metrics.dbt_test_results(tmp_path) is None
    (tmp_path / "run_results.json").write_text(json.dumps({"results": [
        {"unique_id": "test.a", "status": "pass"}, {"unique_id": "test.b", "status": "fail"},
        {"unique_id": "model.x", "status": "success"}]}))
    assert metrics.dbt_test_results(tmp_path) == {"total": 2, "passed": 1}


def test_net_flow_heatmap_query_by_hand(short):
    # shortage fixture, 8 and 9 january so 2 days, ts-s has 6 starts and ts-b 3 so ts-s is demand rank 1
    f = metrics.run(str(short.path), "station_hour_net_flow", {"top_demand": 5, "top_shortage": 5}).frame
    assert len(f) == 48  # 2 stations times 24 hours, quiet hours are 0 rows not missing
    assert list(f.station_code.unique()) == ["TS-S", "TS-B"]
    assert set(f.days) == {2}
    busy = f[(f.trips_out > 0) | (f.trips_in > 0)]
    got = [(r.station_code, r.hour_of_day, r.trips_out, r.trips_in, r.net_flow, r.avg_net_flow_per_day) for r in busy.itertuples()]
    assert got == [
        ("TS-S", 7, 3, 0, -3, -1.5),  # k1 k2 on the 8th and k8 on the 9th
        ("TS-S", 8, 2, 1, -1, -0.5),  # k3 k5 out, k4 in
        ("TS-S", 9, 1, 0, -1, -0.5),  # k6
        ("TS-S", 17, 0, 1, 1, 0.5),   # k7
        ("TS-S", 18, 0, 1, 1, 0.5),   # k9
        ("TS-B", 7, 0, 3, 3, 1.5),    # k1 k2 k8 dock
        ("TS-B", 8, 1, 1, 0, 0.0),    # k4 out, k3 in
        ("TS-B", 9, 0, 2, 2, 1.0),    # k5 k6
        ("TS-B", 17, 1, 0, -1, -0.5),  # k7
        ("TS-B", 18, 1, 0, -1, -0.5),  # k9
    ]
    # every hour of a station adds up to its in minus out, ts-s -3 and ts-b +3 like the month total in test_shortage
    assert f.groupby("station_code").net_flow.sum().to_dict() == {"TS-B": 3, "TS-S": -3}
    s = f.drop_duplicates("station_code").set_index("station_code")
    assert (s.loc["TS-S", "shortage_hours"], s.loc["TS-S", "typical_shortage_hour"]) == (3, 8)
    assert s.loc["TS-B", "shortage_hours"] == 0


def test_net_flow_picks_shortage_stations_outside_the_top(short):
    def q(d, s):
        return list(metrics.run(str(short.path), "station_hour_net_flow", {"top_demand": d, "top_shortage": s}).frame.station_code.unique())

    assert q(0, 1) == ["TS-S"]  # only by shortage rank
    assert q(0, 5) == ["TS-S"]  # ts-b is rank 2 but has 0 shortage hours so it is not picked
    assert q(1, 0) == ["TS-S"]
    assert q(2, 0) == ["TS-S", "TS-B"]
