import importlib.util
import io
import zipfile
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "fetch_jmdict", Path(__file__).resolve().parents[1] / "scripts" / "fetch_jmdict.py")
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)


def test_pick_asset_chooses_eng_common():
    release = {"assets": [{"name": "jmdict-eng-3.6.2+2026.json.zip"},
                          {"name": "jmdict-eng-common-3.6.2+2026.json.zip"},
                          {"name": "jmdict-eng-common-3.6.2+2026.json.tgz"}]}
    assert fetch.pick_asset(release)["name"] == "jmdict-eng-common-3.6.2+2026.json.zip"
    with pytest.raises(RuntimeError, match="non trovato"):
        fetch.pick_asset({"assets": [{"name": "altro.zip"}]})


def test_extract_json_from_zip():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("jmdict-eng-common-3.6.2.json", '{"words": []}')
    assert fetch.extract_json(buffer.getvalue()) == b'{"words": []}'
    



def test_verify_sha256():
    import hashlib
    fetch.verify_sha256(b"abc", hashlib.sha256(b"abc").hexdigest())
    with pytest.raises(RuntimeError, match="SHA-256"):
        fetch.verify_sha256(b"abc", "0" * 64)


def test_slim_keeps_lookup_and_quiz_identical():
    from conftest import SAMPLE
    from nihongo_agent.dictionary import Dictionary
    full, small = Dictionary(SAMPLE, seed=7), Dictionary(fetch.slim(SAMPLE), seed=7)
    assert all(full.lookup(form) == small.lookup(form) for form in full.index)
    assert full.quiz(4) == small.quiz(4)
    assert "id" not in fetch.slim(SAMPLE)["words"][0]               # i campi inutili spariscono