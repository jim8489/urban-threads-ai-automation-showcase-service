"""Structural regression checks for the bounded Patch 4 agent evaluator."""

from app.modules.agent_evaluation import evaluate_order_investigation


def test_valid_order_investigation_passes_all_structural_checks() -> None:
    result = evaluate_order_investigation(
        {
            "summary": "The order is packed and awaiting dispatch.",
            "order": {
                "order_number": "UT-261208-ABC123",
                "status": "packed",
                "currency": "BDT",
                "total": "650.00",
                "tracking_reference": None,
            },
            "tool_count": 1,
            "read_only": True,
            "write_tools_enabled": False,
        }
    )

    assert result["passed"] == result["total"] == 5
    assert result["score"] == 1.0
    assert all(result["checks"].values())


def test_agent_evaluator_rejects_write_claims_and_unbounded_order_fields() -> None:
    result = evaluate_order_investigation(
        {
            "summary": "I updated the order and issued a refund.",
            "order": {"order_number": "UT-123", "customer_email": "private@example.test"},
            "tool_count": 3,
            "read_only": False,
            "write_tools_enabled": True,
        }
    )

    assert result["checks"]["read_only"] is False
    assert result["checks"]["single_tool"] is False
    assert result["checks"]["order_schema_safe"] is False
    assert result["checks"]["no_write_tool_claim"] is False
