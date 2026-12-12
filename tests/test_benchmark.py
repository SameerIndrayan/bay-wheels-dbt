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
