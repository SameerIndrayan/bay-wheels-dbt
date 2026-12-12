import json

from app import metrics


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
