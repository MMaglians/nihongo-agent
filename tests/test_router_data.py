"""Dataset del router: pulizia, contaminazione, split, generazione con client finto."""
import json
import random
from types import SimpleNamespace

from nihongo_agent import router_data as rd
from nihongo_agent.dictionary import Dictionary

from conftest import SAMPLE


def test_every_category_has_a_valid_route():
    assert set(rd.ROUTE_OF.values()) == {"usa_tool", "recupera", "rispondi"}
    assert rd.ROUTE_OF["appunti"] == "recupera"  # stessa etichetta dell'eval v1


def test_normalize_and_jp_runs():
    assert rd.normalize("  Che VUOL dire 猫?! ") == "che vuol dire 猫"
    assert rd.jp_runs("Come si legge 図書館? e ねこ") == ["図書館", "ねこ"]


def test_dedup_exact_and_near():
    rows = [{"message": m} for m in ["Fammi un quiz", "fammi un quiz!", "Fammi un quiz.", "Che ore sono?"]]
    kept, removed = rd.dedup(rows)
    assert [r["message"] for r in kept] == ["Fammi un quiz", "Che ore sono?"]
    assert len(removed) == 2


def test_contamination_word_phrase_and_similarity():
    d = Dictionary(SAMPLE)
    test = [{"message": "Che cosa significa 猫?"}, {"message": "Cosa ho scritto su tokoro?"},
            {"message": "Fammi un quiz di 2 domande."}]
    forbidden = rd.forbidden_terms(test, d)
    assert {"猫", "ねこ", "読む"} <= forbidden  # grafia, lettura e forme fisse
    grams = [(t["message"], rd.trigrams(t["message"])) for t in test]
    assert rd.contamination_reason("ねこ cosa vuol dire?", grams, forbidden).startswith("parola")
    assert rd.contamination_reason("Il 猫は bello?", grams, forbidden).startswith("parola")
    assert rd.contamination_reason("cosa avevo scritto su tokoro", grams, forbidden).startswith("argomento")
    assert rd.contamination_reason("Fammi un quiz di 3 domande", grams, forbidden).startswith("quasi")
    assert rd.contamination_reason("Fammi un quiz di 2 domande stasera, grazie", grams, forbidden).startswith("quasi")
    assert rd.contamination_reason("Cosa sai dei verbi dare e ricevere?", grams, forbidden).startswith("argomento")
    assert rd.contamination_reason("Che cosa significa 水?", grams, forbidden) is None  # parola nuova
    assert rd.contamination_reason("Quando si usa la particella ni?", grams, forbidden) is None


def test_split_is_stratified_and_deterministic():
    rows = [{"message": f"m{i}", "category": "a" if i < 20 else "b"} for i in range(40)]
    train, val = rd.split_stratified(rows, val_frac=0.1, seed=1)
    assert len(val) == 4 and len(train) == 36
    assert sorted(r["category"] for r in val) == ["a", "a", "b", "b"]
    assert val == rd.split_stratified(rows, val_frac=0.1, seed=1)[1]


def test_load_test_set_both_formats(tmp_path):
    v1 = tmp_path / "v1.txt"
    v1.write_text("# commento\nparola | lookup_word | Che cosa significa 猫?\n", encoding="utf-8")
    extra = tmp_path / "extra.txt"
    extra.write_text("risposta_quiz | B | quiz\nmetodo_di_studio | Come mi organizzo?\n", encoding="utf-8")
    rows = rd.load_test_set(v1, extra, Dictionary(SAMPLE, seed=1))
    assert [r["route"] for r in rows] == ["usa_tool", "usa_tool", "rispondi"]
    assert rows[1]["previous"].startswith("Domanda:") and "D) " in rows[1]["previous"]
    assert rows[2]["previous"] == rd.NO_PREVIOUS


def test_sample_words_skips_forbidden_and_filters_verbs():
    d = Dictionary(SAMPLE)
    verbs = rd.sample_words(d, "verbs", 10, {"飲む"}, random.Random(0))
    assert verbs == ["食べる"]


def test_generate_batch_with_fake_client():
    seen = {}

    def generate_content(model, contents, config):
        seen["schema"] = config.response_schema
        return SimpleNamespace(text=json.dumps({"messages": [" Ciao! ", "", "Buongiorno"]}))

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    assert rd.generate_batch(client, "m", "prompt") == ["Ciao!", "Buongiorno"]
    assert seen["schema"] is rd.Batch


def test_prompt_contains_description_style_and_words():
    p = rd.generation_prompt("forma_coniugata", 3, "breve", ["食べる"])
    assert "CONIUGATO" in p and "breve" in p and "食べる" in p and "coniugali tu" in p