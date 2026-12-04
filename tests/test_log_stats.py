"""Statistiche dai log: percentili, medie, righe da saltare."""
import json

import pytest

from nihongo_agent.log_stats import filter_since, load_requests, summarize, to_markdown

def request(latency, cost=0.0001, status="ok", tools=()):
    return {"msg": "request", "status": status, "latency_ms": latency, "llm_ms": latency - 100,
            "input_tokens": 1000, "output_tokens": 50, "cost_usd": cost,
            "model": "gemini-3.5-flash-lite", "tools": list(tools)}


def test_load_skips_other_lines(tmp_path):
    path = tmp_path / "run.jsonl"
    lines = [json.dumps({"msg": "user"}), "Agente> ciao", json.dumps(request(1000)), ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    rows, skipped = load_requests([path])
    assert len(rows) == 1 and skipped == 1


def test_percentiles_and_means():
    rows = [request(ms) for ms in range(100, 2100, 100)]  # 20 richieste: 100, 200, ..., 2000 ms
    s = summarize(rows)
    assert s["latency_p50_ms"] == pytest.approx(1050)
    assert s["latency_p95_ms"] == pytest.approx(1905)
    assert s["cost_mean_usd"] == pytest.approx(0.0001)
    assert s["cost_per_1000_usd"] == pytest.approx(0.1)
    assert s["small_sample"] is False


def test_errors_are_counted_but_not_in_latency():
    rows = [request(1000), request(99999, status="error"),
            request(2000, tools=[{"name": "make_quiz", "ok": False}])]
    s = summarize(rows)
    assert s["errors"] == 1 and s["latency_p95_ms"] < 2000.1 and s["tool_errors"] == 1
    assert s["small_sample"] is True
    assert "non è una stima affidabile" in to_markdown(s)


def test_missing_price_is_not_counted_as_zero():
    s = summarize([request(1000, cost=None), request(1000, cost=0.0002)])
    assert s["cost_mean_usd"] == pytest.approx(0.0002) and s["requests_without_price"] == 1


def test_no_request_lines_raises():
    with pytest.raises(ValueError):
        summarize([])
        

def test_load_accepts_prefix_copied_from_render(tmp_path):
    path = tmp_path / "render.jsonl"
    line = json.dumps(request(1500))
    path.write_text(f"11:24:03 [srv-abc12-xyz] {line}\nsolo testo\n{line}\n", encoding="utf-8")
    rows, skipped = load_requests([path])
    assert len(rows) == 2 and skipped == 1


def test_filter_since_keeps_only_later_requests():
    rows = [{"time": "2026-12-04T09:40:59+00:00"}, {"time": "2026-12-04T09:41:07+00:00"},
            {"time": "2026-12-04T10:02:13+00:00"}, {"msg": "request"}]
    kept = filter_since(rows, "2026-12-04T09:41:07")
    assert [r.get("time") for r in kept] == ["2026-12-04T09:41:07+00:00", "2026-12-04T10:02:13+00:00"]
    assert filter_since(rows, None) == rows