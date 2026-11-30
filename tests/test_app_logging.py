"""Log JSON per i container: formato, livelli, minimizzazione dei dati, segreti mascherati."""
import io
import json

from nihongo_agent.app_logging import minimize, redact, setup_logging
from nihongo_agent.graph import run_turn_v1
from nihongo_agent.tracing import TraceLog

FAKE_KEY = "fake-key-1234567890"  # finta: nessuna chiave vera nei test


def lines(stream: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_one_json_line_per_event():
    out = io.StringIO()
    logger = setup_logging("INFO", stream=out)
    logger.info("avvio", extra={"fields": {"backend": "local"}})
    [row] = lines(out)
    assert row["level"] == "INFO" and row["msg"] == "avvio" and row["backend"] == "local"
    assert row["logger"] == "nihongo" and row["time"].endswith("+00:00")


def test_level_filters_debug():
    out = io.StringIO()
    logger = setup_logging("WARNING", stream=out)
    logger.info("non si vede")
    logger.warning("si vede")
    assert [r["msg"] for r in lines(out)] == ["si vede"]


def test_setup_twice_does_not_duplicate():
    out = io.StringIO()
    setup_logging("INFO", stream=out)
    logger = setup_logging("INFO", stream=out)
    logger.info("una volta")
    assert len(lines(out)) == 1


def test_secret_is_redacted(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    out = io.StringIO()
    logger = setup_logging("INFO", stream=out)
    logger.error("errore con %s", FAKE_KEY)
    text = out.getvalue()
    assert FAKE_KEY not in text and "[REDACTED]" in text


def test_redact_ignores_short_or_missing_values():
    assert redact("abc", env={"GEMINI_API_KEY": ""}) == "abc"
    assert redact("abc", env={"GEMINI_API_KEY": "abc"}) == "abc"


def test_minimize_keeps_only_lengths():
    fields = {"text": "猫はかわいい", "args": {"word": "猫"}, "route": "usa_tool"}
    small = minimize(fields, log_content=False)
    assert small["text"] == {"chars": 6}
    assert small["args"] == {"chars": len('{"word": "猫"}')}
    assert small["route"] == "usa_tool"
    assert minimize(fields, log_content=True) == fields


def test_tracelog_sends_events_to_logger():
    out = io.StringIO()
    trace = TraceLog(logger=setup_logging("INFO", stream=out))
    trace.event("user", text="cosa vuol dire 猫?")
    trace.event("limit", max_steps=6)
    trace.event("error", text="risposta vuota")
    user, limit, error = lines(out)
    assert user["kind"] == "user" and user["level"] == "INFO" and user["text"] == {"chars": 17}
    assert limit["level"] == "WARNING" and limit["max_steps"] == 6
    assert error["level"] == "ERROR"
    assert trace.events[0]["text"] == "cosa vuol dire 猫?"  # la copia in memoria resta completa


def test_tracelog_without_logger_writes_nothing(capsys):
    TraceLog().event("user", text="ciao")
    assert capsys.readouterr().err == ""


def test_graph_turn_produces_json_logs():
    """Un turno completo con il client finto: nei log rotta, tool e risposta, senza contenuti."""
    from test_graph import FakeClient, call_response, make, route_response, text_response
    out = io.StringIO()
    trace = TraceLog(logger=setup_logging("INFO", stream=out))
    client = FakeClient(responses=[route_response("usa_tool"),
                                   call_response("lookup_word", {"word": "猫"}), text_response("gatto")])
    run_turn_v1(make(client, trace=trace), "t1", "猫?")
    rows = lines(out)
    kinds = [r["kind"] for r in rows]
    assert {"user", "route", "tool", "final"} <= set(kinds)
    assert "猫" not in out.getvalue() and "gatto" not in out.getvalue()