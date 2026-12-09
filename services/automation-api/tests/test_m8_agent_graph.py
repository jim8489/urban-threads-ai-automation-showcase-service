"""The M8 LangGraph is a fixed read-only graph with bounded nodes."""

import pytest

from app.modules.m8_agent_graph import build_order_investigation_graph


class FakeOrder:
    order_number = "UT-261208-ABC123"
    status = "confirmed"
    currency = "BDT"
    total = "650.00"
    tracking_reference = None


class FakeConnector:
    async def find_orders(self, search: str):
        assert search == "UT-261208-ABC123"
        return [FakeOrder()]


class FakeProvider:
    async def complete(self, messages):
        return "Order UT-261208-ABC123 is confirmed."


@pytest.mark.asyncio
async def test_agent_graph_executes_one_read_only_tool_then_summarizes():
    graph = build_order_investigation_graph(FakeConnector(), FakeProvider())
    result = await graph.ainvoke(
        {"order_number": "UT-261208-ABC123"}, config={"recursion_limit": 3}
    )
    assert result["order"]["status"] == "confirmed"
    assert result["tool_call"]["tool_name"] == "find_order_by_exact_order_number"
    assert "confirmed" in result["summary"]
