from bench.benchmark import quality, top_stations


def test_quality_numbers_on_fixture(mini):
    got = quality(mini.path)
    assert (got["raw_rows"], got["fct_rows"], got["rejected_rows"], got["unexplained_rows"]) == (22, 6, 16, 0)
    # 3 of 22 rows were under a minute, 13.636 percent
    assert got["rejects_by_reason"]["under_60_seconds"] == {"rows": 3, "pct_of_raw": 13.636}
    assert got["dockless_start_rows_kept"] == 1


def test_top_stations_on_fixture(mini):
    top = top_stations(mini.path, 2)
    assert [(t["rank"], t["code"], t["trips_started"], t["share_pct"]) for t in top] == [(1, "TS-A", 3, 60.0), (2, "TS-B", 1, 20.0)]
