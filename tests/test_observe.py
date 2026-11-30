"""Osservabilità: request_id propagato, latenze, token, costo stimato, esito dei tool."""
import io
import json

import pytest

from nihongo_agent import observe
from nihongo_agent.app_logging import setup_logging
from nihongo_agent.graph import run_turn_v1
from nihongo_agent.tracing import TraceLog


def rows(out: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in out.getvalue().splitlines()]


def fake_clock(*values):
    it = iter(values)
    return lambda: next(it)


def test_estimate_cost_uses_the_price_list():
    # 1M token in input a 0,30 $ + 1M in output a 2,50 $
    assert observe.estimate_cost("gemini-3.5-flash-lite", 1_000_000, 1_000_000) == pytest.approx(2.80)
    assert observe.estimate_cost("modello-sconosciuto", 10, 10) is None


def test_request_scope_summary_line():
    out = io.StringIO()
    logger = setup_logging("INFO", stream=out)
    trace = TraceLog(logger=logger)
    with observe.request_scope(logger, "gemini-3.5-flash-lite", clock=fake_clock(10.0, 12.5)) as stats:
        trace.event("route", route="usa_tool")
        trace.event("model", node="agent", seconds=1.2, input_tokens=1000, output_tokens=100,
                    thinking_tokens=None)
        trace.event("tool", name="lookup_word", args={"word": "猫"}, result={"found": True})
        trace.event("tool", name="make_quiz", args={}, result={"error": "boom"})
    *events, request = rows(out)
    assert all(e["request_id"] == stats.request_id for e in events)  # propagato a ogni riga
    assert request["msg"] == "request" and request["status"] == "ok"
    assert request["latency_ms"] == 2500 and request["llm_ms"] == 1200 and request["llm_calls"] == 1
    assert request["input_tokens"] == 1000 and request["output_tokens"] == 100
    assert request["cost_usd"] == pytest.approx((1000 * 0.30 + 100 * 2.50) / 1e6)
    assert request["tools"] == [{"name": "lookup_word", "ok": True}, {"name": "make_quiz", "ok": False}]
    assert request["route"] == "usa_tool"


def test_thinking_tokens_count_as_output():
    stats = observe.RequestStats("x")
    stats.record("model", {"seconds": 0.5, "input_tokens": 10, "output_tokens": 5, "thinking_tokens": 7})
    assert stats.output_tokens == 12


def test_failed_request_is_logged_as_error_and_reraised():
    out = io.StringIO()
    logger = setup_logging("INFO", stream=out)
    with pytest.raises(RuntimeError):
        with observe.request_scope(logger, "gemini-3.5-flash-lite"):
            raise RuntimeError("API giù")
    [request] = rows(out)
    assert request["level"] == "ERROR" and request["status"] == "error" and request["error"] == "RuntimeError"
    assert request["error_code"] is None  # RuntimeError non ha un codice HTTP


def test_no_request_id_outside_a_request():
    assert observe.current_request_id() is None
    trace = TraceLog()
    trace.event("user", text="ciao")
    assert "request_id" not in trace.events[0]


def test_request_id_reaches_tool_events_inside_the_graph():
    """LangGraph può eseguire i nodi in un altro thread: il request_id deve arrivare lo stesso."""
    from test_graph import FakeClient, call_response, make, route_response, text_response
    out = io.StringIO()
    logger = setup_logging("INFO", stream=out)
    trace = TraceLog(logger=logger)
    client = FakeClient(responses=[route_response("usa_tool"),
                                   call_response("lookup_word", {"word": "猫"}), text_response("gatto")])
    graph = make(client, trace=trace)
    with observe.request_scope(logger, "gemini-3.5-flash-lite") as stats:
        run_turn_v1(graph, "t1", "猫?")
    lines = rows(out)
    tool = next(r for r in lines if r.get("kind") == "tool")
    assert tool["request_id"] == stats.request_id
    assert lines[-1]["tools"] == [{"name": "lookup_word", "ok": True}]
    assert lines[-1]["llm_calls"] == 3  # router + agent (chiede il tool) + agent (risponde)
    assert all(e["request_id"] == stats.request_id for e in trace.events)