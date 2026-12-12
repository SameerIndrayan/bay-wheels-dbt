from bench.benchmark import cohorts, quality, shortage, station_hour, top_stations


def test_quality_numbers_on_fixture(mini):
    got = quality(mini.path)
    assert (got["raw_rows"], got["fct_rows"], got["rejected_rows"], got["unexplained_rows"]) == (22, 6, 16, 0)
    # 3 of 22 rows were under a minute, 13.636 percent
    assert got["rejects_by_reason"]["under_60_seconds"] == {"rows": 3, "pct_of_raw": 13.636}
    assert got["dockless_start_rows_kept"] == 1


def test_top_stations_on_fixture(mini):
    top = top_stations(mini.path, 2)
    assert [(t["rank"], t["code"], t["trips_started"], t["share_pct"]) for t in top] == [(1, "TS-A", 3, 60.0), (2, "TS-B", 1, 20.0)]


def test_station_hour_numbers_on_fixture(mini):
    # one source file so no hour is shared by two months, 7 hours with 5 outs and 5 ins as in test_models
    assert station_hour(mini.path) == {"rows": 7, "trips_out": 5, "trips_in": 5, "rows_from_two_source_months": 0}


def test_shortage_numbers_on_fixture(mini):
    # no station in the mini fixture loses more bikes than it has docks, ts-a ts-b ts-old have hours, ts-old has no capacity so 2 are rated
    assert shortage(mini.path) == {"shortage_hours": 0, "stations_with_shortage": 0, "station_days_with_shortage": 0,
                                   "stations_with_capacity": 2, "top_stations": []}


def test_cohort_numbers_on_fixture(mini):
    # one january cohort of ts-a ts-b ts-old and no later month so m1 to m3 stay null, members c1 c3 c4 of 6 rides
    got = cohorts(mini.path)
    assert got["station_months"] == 3 and got["station_months_after_a_gap"] == 0
    assert got["triangle"] == [{"cohort": "2024-01", "stations": 3, "active_m1": None, "active_m2": None, "active_m3": None,
                                "member_share_m0": 0.5, "member_share_m3": None}]


def test_rows_differ_counts_both_ways(tmp_path):
    import duckdb
    from bench.benchmark import rows_differ
    # a has 1 twice and 2, b has 1 2 3, so a extra 1 one way and 3 the other way, 2 rows differ
    for name, rows in (("a", [1, 1, 2]), ("b", [1, 2, 3])):
        con = duckdb.connect(str(tmp_path / f"{name}.duckdb"))
        con.execute("create schema s; create table s.t (x int)")
        con.executemany("insert into s.t values (?)", [[r] for r in rows])
        con.close()
    assert rows_differ(tmp_path / "a.duckdb", tmp_path / "b.duckdb", "s.t", "x") == 2
    assert rows_differ(tmp_path / "a.duckdb", tmp_path / "a.duckdb", "s.t", "x") == 0


def test_model_seconds_reads_one_model(tmp_path):
    import json
    from bench.benchmark import model_seconds
    # a test whose name ends the same way must not be counted
    (tmp_path / "run_results.json").write_text(json.dumps({"results": [
        {"unique_id": "model.bay_wheels.int_trips_validated", "execution_time": 1.2344},
        {"unique_id": "model.bay_wheels.fct_trips", "execution_time": 9.0},
        {"unique_id": "test.bay_wheels.int_trips_validated", "execution_time": 5.0},
    ]}))
    assert model_seconds(tmp_path, "int_trips_validated") == 1.234


def test_split_seconds_sums_models_and_tests(tmp_path):
    import json
    from bench.benchmark import split_seconds
    # seeds are neither, 1.5 + 0.25 model seconds and 2.0 test seconds
    (tmp_path / "run_results.json").write_text(json.dumps({"results": [
        {"unique_id": "model.bay_wheels.a", "execution_time": 1.5},
        {"unique_id": "model.bay_wheels.b", "execution_time": 0.25},
        {"unique_id": "test.bay_wheels.c", "execution_time": 2.0},
        {"unique_id": "seed.bay_wheels.d", "execution_time": 9.0},
    ]}))
    assert split_seconds(tmp_path) == {"models": 1.75, "tests": 2.0}


def test_median_odd_and_even():
    from bench.benchmark import median
    # 3 runs give the middle one, 4 runs the mean of 2.0 and 3.0
    assert median([4.5, 1.0, 2.0]) == 2.0
    assert median([1.0, 3.0, 2.0, 10.0]) == 2.5
    assert median([7.1234]) == 7.123


def test_median_of_runs_keeps_the_nesting():
    from bench.benchmark import median_of_runs
    # each leaf is the median of its own key, so models and tests come from different rounds
    runs = [{"a": 5.0, "b": {"models": 1.0, "tests": 9.0}},
            {"a": 4.0, "b": {"models": 3.0, "tests": 7.0}},
            {"a": 6.0, "b": {"models": 2.0, "tests": 8.0}}]
    assert median_of_runs(runs) == {"a": 5.0, "b": {"models": 2.0, "tests": 8.0}}
