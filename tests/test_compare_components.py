from unittest.mock import patch

from app.ai.tools.components import CompareComponentsArguments, compare_components


def _fake_metrics(component, time_window):
    return {
        "metrics_available": True,
        "latency_ms": 12.5,
        "error_rate": 0.0,
        "cpu_percent": 10.0,
    }


def test_compare_components_single_component_returns_inspection() -> None:
    args = CompareComponentsArguments(component_ids=["redis-1"], metrics=["latency_ms"])
    with patch("app.ai.tools.components.summarized_metrics", side_effect=_fake_metrics):
        result = compare_components(args)

    assert result["comparison_performed"] is False
    assert "without peer comparison" in result["note"]
    assert len(result["components"]) == 1
    assert result["components"][0]["component_id"] == "redis-1"
    assert "latency_ms" in result["components"][0]["metrics"]


def test_compare_components_multiple_components_preserves_comparison() -> None:
    args = CompareComponentsArguments(component_ids=["db-1", "db-2"], metrics=["latency_ms"])
    with patch("app.ai.tools.components.summarized_metrics", side_effect=_fake_metrics):
        result = compare_components(args)

    assert result["peer_types_match"] is True
    assert len(result["components"]) == 2
    assert [c["component_id"] for c in result["components"]] == ["db-1", "db-2"]
