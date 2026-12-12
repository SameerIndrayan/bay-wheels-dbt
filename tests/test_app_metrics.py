import json
from pathlib import Path

import pytest

from app import metrics
from conftest import Warehouse
from pipeline.run import run_pipeline

SHORTAGE = Path(__file__).parent / "fixtures" / "shortage"
EDGE = Path(__file__).parent / "fixtures" / "month_edge"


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
    assert metrics.dbt_test_results(tmp_path) == {"total": 2, "passed": 1, "by_status": {"pass": 1, "fail": 1},
                                                  "not_passed": ["test.b"]}  # the model row is not a test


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


COHORT = Path(__file__).parent / "fixtures" / "cohort"
SEASON = Path(__file__).parent / "fixtures" / "seasonality"


@pytest.fixture(scope="module")
def coh(tmp_path_factory):
    # cohort fixture, ts-a ts-b ts-c from january, ts-n new in february, ts-z new in march, files up to april
    d = tmp_path_factory.mktemp("cohort_app")
    run_pipeline(COHORT, str(d / "c.duckdb"), full_refresh=True, target_path=d / "target")
    return Warehouse(d / "c.duckdb")


@pytest.fixture(scope="module")
def sea(tmp_path_factory):
    # seasonality fixture, 38 days with rain on jan 16 jan 20 and feb 6
    d = tmp_path_factory.mktemp("season_app")
    run_pipeline(SEASON, str(d / "s.duckdb"), full_refresh=True, target_path=d / "target")
    return Warehouse(d / "s.duckdb")


def test_cohort_triangle_query_by_hand(coh):
    m = metrics.run(str(coh.path), "cohort_triangle")
    assert "mart_station_cohort_retention" in m.sql
    got = [(r.cohort, r.months_since_first, r.activity_month, r.active_stations, r.cohort_stations, round(r.share_active, 4), r.rides)
           for r in m.frame.itertuples()]
    assert got == [
        ("2024-01", 0, "2024-01", 3, 3, 1.0, 4),  # a b c, q1 to q4
        ("2024-01", 1, "2024-02", 1, 3, 0.3333, 2),  # only a
        ("2024-01", 2, "2024-03", 2, 3, 0.6667, 2),  # a and c
        ("2024-01", 3, "2024-04", 2, 3, 0.6667, 3),  # a and b
        ("2024-02", 0, "2024-02", 1, 1, 1.0, 3),  # ts-n
        ("2024-02", 1, "2024-03", 0, 1, 0.0, 0),  # ts-n quiet in march, a row with 0 not a missing row
        ("2024-02", 2, "2024-04", 1, 1, 1.0, 2),
        ("2024-03", 0, "2024-03", 1, 1, 1.0, 1),  # ts-z
        ("2024-03", 1, "2024-04", 0, 1, 0.0, 0),
    ]
    # member share is empty where the cohort had no ride, not 0
    assert m.frame.member_share.isna().tolist() == [False] * 5 + [True] + [False] * 2 + [True]


def test_daily_trips_query_by_hand(sea):
    f = metrics.run(str(sea.path), "daily_trips").frame
    assert (len(f), int(f.trips.sum())) == (38, 72)
    assert f.trips_ma28.isna().sum() == 27  # jan 1 to jan 27 have no full window
    assert round(f.trips_ma28[f.date_day == "2024-01-28"].iloc[0], 6) == round(53 / 28, 6)
    rain = f[f.is_rain_day]
    assert [(str(r.date_day.date()), r.trips) for r in rain.itertuples()] == [("2024-01-16", 1), ("2024-01-20", 0), ("2024-02-06", 1)]
    assert list(f[f.weather_type == "light"].date_day.dt.strftime("%m-%d")) == ["01-23"]  # light rain is not marked


@pytest.fixture(scope="module")
def edge(tmp_path_factory):
    # two month fixture, the only reject is the february copy of j1
    d = tmp_path_factory.mktemp("edge_app")
    run_pipeline(EDGE, str(d / "e.duckdb"), full_refresh=True, target_path=d / "target")
    return Warehouse(d / "e.duckdb")


def test_reconciliation_by_file_on_two_months(edge):
    f = metrics.run(str(edge.path), "reconciliation_by_file").frame
    # january j1 j2 both kept, february f1 f2 kept and the j1 copy rejected, so 1 of 3 is 33.33 pct
    assert [tuple(r) for r in f[["month", "raw_rows", "fct_rows", "rejected_rows", "unexplained_rows"]].values] == [
        ("2024-01", 2, 2, 0, 0), ("2024-02", 3, 2, 1, 0)]
    assert list(f.pct_rejected.round(4)) == [0.0, 33.3333]


def test_reasons_by_month_fill_zero_months(edge):
    f = metrics.run(str(edge.path), "rejects_by_reason_month").frame
    # january has no duplicate but still gets its 0 cell
    assert [tuple(r) for r in f[["month", "reject_reason", "rows"]].values] == [
        ("2024-01", "duplicate_ride_id", 0), ("2024-02", "duplicate_ride_id", 1)]
    assert list(f.pct_of_file.round(4)) == [0.0, 33.3333]


def test_reasons_by_month_add_up_on_fixture(mini):
    f = metrics.run(str(mini.path), "rejects_by_reason_month").frame
    assert len(f) == 12 and set(f.month) == {"2024-01"}  # 12 reasons in one file
    assert f.rows.sum() == 16 and f.iloc[0].reject_reason == "under_60_seconds" and f.iloc[0].rows == 3


def test_rule_failures_on_fixture(mini):
    f = metrics.run(str(mini.path), "rule_failures").frame.set_index("failed_rule")
    # 12 rules in check order, p1 is under 60 s first and also outside the box, so 17 rule rows from 16 lines
    assert len(f) == 12 and f.check_order.is_monotonic_increasing
    assert f.rows_breaking.sum() == 17 and f.first_reason_rows.sum() == 16
    assert tuple(f.loc["outside_bay_area", ["rows_breaking", "first_reason_rows", "hidden_by_earlier_rule"]]) == (3, 2, 1)
    assert tuple(f.loc["under_60_seconds", ["rows_breaking", "first_reason_rows", "hidden_by_earlier_rule"]]) == (3, 3, 0)
    assert round(f.loc["outside_bay_area", "pct_of_raw"], 3) == 13.636  # 3 / 22
    assert metrics.run(str(mini.path), "multi_rule_rows").frame.rows[0] == 1


def test_tile_breakdowns_add_up_to_the_tiles(mini, edge):
    for w, raw, fct, rej in [(mini, 22, 6, 16), (edge, 5, 4, 1)]:
        assert metrics.run(str(w.path), "tile_raw_rows").frame.rows.sum() == raw
        assert metrics.run(str(w.path), "tile_fct_rows").frame.rows.sum() == fct
        assert metrics.run(str(w.path), "tile_rejected_rows").frame.rows.sum() == rej
    assert list(metrics.run(str(edge.path), "tile_fct_rows").frame.rows) == [2, 2]  # 2 kept in each file
    r = metrics.run(str(edge.path), "tile_rejected_rows").frame
    assert [tuple(x) for x in r.values] == [("202402-baywheels-tripdata.csv", "duplicate_ride_id", 1)]
    assert set(metrics.TILES) == {"Raw rows loaded", "Rides in fct_trips", "Rows rejected"}
