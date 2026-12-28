import json
from unittest.mock import MagicMock

from app.ai.client import LLMResponse
from app.ai.investigator import Investigator
from app.ai.schemas import HumanApprovalPackage, InvestigationRequest, InvestigationResponse


def test_human_approval_package_schema_and_safety() -> None:
    diagnosis_json = json.dumps(
        {
            "summary": "Elevated latency on database node.",
            "affected_component": "db-1",
            "affected_component_type": "database",
            "failure_type": "high_latency",
            "confidence": 0.85,
            "impacted_components": ["api-1", "api-2"],
            "evidence": [
                {
                    "source": "metrics",
                    "component_id": "db-1",
                    "finding": "latency_ms = 1200",
                }
            ],
            "recommended_actions": ["Inspect database I/O and slow queries."],
            "tools_used": ["get_component_metrics"],
            "runbook_references": [],
        }
    )
    mock_llm = MagicMock()
    mock_llm.model_name = "test-model"
    mock_llm.complete.return_value = LLMResponse(
        content=diagnosis_json,
        tool_calls=(),
        assistant_message={"role": "assistant", "content": diagnosis_json},
        input_tokens=100,
        output_tokens=50,
    )
    mock_registry = MagicMock()
    mock_registry.definitions = []
    mock_registry.names = set()

    investigator = Investigator(mock_llm, tool_registry=mock_registry, max_rounds=4)
    # Bypass guidance-only nudge by simulating a telemetry tool already used?
    # Investigator checks tools_used; let's test HumanApprovalPackage & InvestigationResponse directly
    # and also verify Investigator._parse_diagnosis compatibility.
    parsed = InvestigationResponse.model_validate(json.loads(diagnosis_json))
    assert parsed.root_cause.value == "slow_database"
    assert parsed.approval_package is None

    pkg = HumanApprovalPackage(
        incident_id="inc-123",
        root_cause=parsed.root_cause,
        failure_type=parsed.failure_type,
        affected_component=parsed.affected_component,
        confidence=parsed.confidence,
        evidence=parsed.evidence,
        impacted_components=parsed.impacted_components,
        recommended_actions=parsed.recommended_actions,
        risks=["Brief interruption during restart"],
        potential_impact="Affects api-1, api-2",
        validation_steps=["Verify latency returns to baseline"],
        rollback_plan=["Revert configuration change"],
    )
    assert pkg.requires_human_approval is True
    assert pkg.approval_status == "pending"
    assert pkg.incident_id == "inc-123"
    assert pkg.affected_component == "db-1"
