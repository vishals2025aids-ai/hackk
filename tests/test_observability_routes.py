from app.observability.routes import _points_from_results


def test_prometheus_range_results_are_bounded_to_numeric_points(client, monkeypatch) -> None:
    calls: list[str] = []

    def fake_query(query: str, **_) -> list[dict]:
        calls.append(query)
        return [
            {
                "metric": {},
                "values": [[1_700_000_000, "1.5"], [1_700_000_005, "NaN"]],
            }
        ]

    monkeypatch.setattr("app.observability.routes.query_prometheus_range", fake_query)

    response = client.get("/observability/timeseries?minutes=5")

    assert response.status_code == 200
    assert len(calls) == 6
    assert response.json()["window_minutes"] == 5
    assert response.json()["series"]["http_latency_ms"] == [
        {"timestamp": "2023-11-14T22:13:20Z", "value": 1.5}
    ]


def test_range_parser_combines_series_and_ignores_malformed_values() -> None:
    points = _points_from_results(
        [
            {"values": [[100, "1.25"], [105, "bad"]]},
            {"values": [[100, "2.75"]]},
        ]
    )

    assert len(points) == 1
    assert points[0].value == 4.0
