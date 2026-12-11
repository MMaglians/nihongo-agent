"""Il prompt comune del router resta allineato a quello in produzione."""
import importlib.util
from pathlib import Path

from nihongo_agent.graph import ROUTER_PROMPT

_path = Path(__file__).resolve().parents[1] / "finetune" / "router_prompt.py"
_spec = importlib.util.spec_from_file_location("router_prompt", _path)
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)


def test_production_variant_is_the_router_prompt_plus_json_line():
    assert rp.PROMPTS["produzione"].startswith(ROUTER_PROMPT + "\n")


def test_build_prompt_and_target():
    row = {"message": "Come si legge 駅?", "previous": "(nessuno)", "route": "usa_tool"}
    p = rp.build_prompt(row, "politica")
    assert "Messaggio dello studente: Come si legge 駅?" in p and p.endswith('"rispondi"}')
    assert rp.target(row) == '{"route": "usa_tool"}'


def test_parse_route_is_strict():
    assert rp.parse_route(' {"route": "recupera"}\n') == ("recupera", True)
    assert rp.parse_route('```json\n{"route": "recupera"}\n```') == (None, False)
    assert rp.parse_route('{"route": "dizionario"}') == (None, False)
    assert rp.parse_route("usa_tool") == (None, False)