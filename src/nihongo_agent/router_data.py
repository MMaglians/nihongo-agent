"""Dataset del router (Settimana 10): categorie, pulizia, deduplica, contaminazione, split."""
import json
import random
import re
import unicodedata
from pathlib import Path
from typing import NamedTuple

from google.genai import types
from pydantic import BaseModel

from nihongo_agent.evaluation_v1 import EXPECTED_ROUTE
from nihongo_agent.retry import generate_with_retry

NO_PREVIOUS = "(nessuno)"  # lo stesso testo di last_model_text() in graph.py


class Category(NamedTuple):
    route: str
    description: str
    n: int               # quanti messaggi sintetici generare
    examples: list[str]  # esempi scritti a mano, MAI presi dal test
    words: str = ""      # "" | "words" | "kanji" | "verbs": parole JMdict da dare al generatore


CATEGORIES = {
    "parola": Category("usa_tool", "chiede il significato di UNA parola giapponese in forma da dizionario (kanji o kana)", 50,
                       ["Che vuol dire <parola>?", "<parola> cosa significa?"], "words"),
    "lettura": Category("usa_tool", "chiede come si legge o si pronuncia UNA parola giapponese scritta in kanji", 40,
                        ["Come si legge <parola>?", "Lettura di <parola>?"], "kanji"),
    "quiz": Category("usa_tool", "chiede un quiz o di essere interrogato sul vocabolario, a volte dicendo quante domande", 40,
                     ["Mi fai qualche domanda sul lessico?", "quiz! 5 parole"]),
    "risposta_quiz": Category("usa_tool", "risponde alla domanda a scelta multipla appena ricevuta dal tutor con una lettera tra A, B, C e D, a volte con un dubbio o un commento", 40,
                              ["C", "dico la A ma non sono sicuro"]),
    "progressi": Category("usa_tool", "chiede come vanno i suoi progressi nei quiz, quanti errori ha fatto o di ripassare le parole sbagliate", 30,
                          ["Come sto andando?", "Ripassiamo quelle che ho sbagliato"]),
    "appunti_espliciti": Category("recupera", "chiede che cosa ha scritto nei suoi appunti o visto a lezione su un argomento di giapponese, nominando appunti, lezione o quaderno", 60,
                                  ["Cosa avevo annotato sulla particella ni?", "Nella lezione sui numeri cosa abbiamo visto?"]),
    "grammatica_espressioni": Category("recupera", "chiede una regola di grammatica, come si dice un'espressione o un gruppo di parole a tema (mesi, colori, famiglia...), SENZA nominare gli appunti", 80,
                                       ["Quando si usa wa e quando ga?", "Come si dicono i colori in giapponese?"]),
    "forma_coniugata": Category("recupera", "chiede il significato o la traduzione di un verbo giapponese CONIUGATO (forma -masu, -mashita, -te o -nai), in kana, kanji o romaji", 60,
                                ["Che vuol dire <verbo coniugato>?", "Traduzione di <verbo coniugato>?"], "verbs"),
    "saluti_chiacchiera": Category("rispondi", "saluta, ringrazia, fa conversazione o commenti senza chiedere nulla sul giapponese", 50,
                                   ["Buonasera!", "Grazie, per oggi basta così"]),
    "meta": Category("rispondi", "chiede che cosa sa fare il tutor, come funziona o chi l'ha creato", 30,
                     ["Che cosa puoi fare per me?", "Come funzioni?"]),
    "cultura_generale": Category("rispondi", "fa una domanda di cultura generale, scienza, matematica o sul Giappone come paese (viaggi, cibo, storia) che NON riguarda la lingua giapponese", 60,
                                 ["Quanti abitanti ha Osaka?", "Qual è la radice quadrata di 81?"]),
    "metodo_di_studio": Category("rispondi", "chiede consigli su come studiare o organizzarsi, o esprime motivazione o frustrazione, senza chiedere contenuti di lingua", 60,
                                 ["Quante ore al giorno dovrei studiare?", "Mi sto scoraggiando con i kanji"]),
}

# rotta di ogni categoria: quelle dell'eval v1 (stessa fonte di verità) più le nuove
ROUTE_OF = {**EXPECTED_ROUTE, **{name: c.route for name, c in CATEGORIES.items()}}

STYLES = [
    "informale, a volte senza punteggiatura",
    "breve, meno di 8 parole",
    "cortese e completo",
    "con qualche errore di battitura",
    "con parole giapponesi in romaji dove ha senso",
    "con una frase di contesto prima della domanda",
]

# argomenti del test che i dati di addestramento NON devono toccare (oltre alle parole giapponesi)
FORBIDDEN_PHRASES = ["giorni della settimana", "chiedere un permesso", "imasu", "arimasu",
                     "yomimasu", "tokoro", "agemasu", "moraimasu", "dare e ricevere"]
FORBIDDEN_FORMS = ["読む", "覚える", "待つ", "食べる", "飲む", "行く"]  # forme base dei verbi coniugati del test
GENERIC_PREVIOUS = [
    "Ciao! Sono il tuo tutor di giapponese: chiedimi una parola, un quiz o qualcosa dei tuoi appunti.",
    "Esatto! Vuoi continuare con un'altra domanda?",
    "Nei tuoi appunti non ho trovato questo argomento.",
    "Ecco cosa ho trovato nel dizionario. Vuoi un quiz su queste parole?",
    "Prego! Se vuoi possiamo ripassare le parole sbagliate.",
]

JP = re.compile(r"[\u3040-\u30ff\u3400-\u9fff々ー]+")  # kana, kanji, ripetizione, allungamento
KANJI = re.compile(r"[\u3400-\u9fff]")


class Batch(BaseModel):
    messages: list[str]


# --- testo ---
def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[^\w\s]", " ", text)  # \w comprende anche kana e kanji
    return " ".join(text.split())


def jp_runs(text: str) -> list[str]:
    return JP.findall(text)


def trigrams(text: str) -> set[str]:
    t = normalize(text)
    return {t[i:i + 3] for i in range(len(t) - 2)} or {t}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0

def containment(a: set, b: set) -> float:
    """Quota della frase più corta contenuta nell'altra: scopre le parafrasi "allungate"."""
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0

# --- file ---
def read_jsonl(path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path, rows: list[dict]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _fields(path) -> list[list[str]]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            rows.append([part.strip() for part in line.split("|")])
    return rows


def format_quiz(q: dict) -> str:
    options = "\n".join(f"{letter}) {text}" for letter, text in q["options"].items())
    return f"Domanda: che cosa significa {q['word']} ({q['reading']})?\n{options}"


def load_test_set(v1_path, extra_path, dictionary) -> list[dict]:
    """Test congelato: le 28 domande della v1 (categoria | tool | domanda) e le tue
    (categoria | messaggio | previous facoltativo; previous = quiz -> domanda di quiz finta)."""
    rows = [{"message": q, "previous": NO_PREVIOUS, "category": cat, "route": ROUTE_OF[cat], "source": "v1_eval"}
            for cat, _tool, q in _fields(v1_path)]
    for fields in _fields(extra_path):
        cat, message = fields[0], fields[1]
        if cat not in ROUTE_OF:
            raise ValueError(f"categoria sconosciuta nel test: {cat!r}")
        previous = fields[2] if len(fields) > 2 else NO_PREVIOUS
        if previous == "quiz":
            previous = format_quiz(dictionary.quiz(1)[0])
        rows.append({"message": message, "previous": previous, "category": cat,
                     "route": ROUTE_OF[cat], "source": "extra"})
    return rows


# --- contaminazione ---
def forbidden_terms(test: list[dict], dictionary) -> set[str]:
    """Parole giapponesi del test più tutte le loro grafie e letture nel dizionario."""
    terms = set(FORBIDDEN_FORMS)
    for row in test:
        for run in jp_runs(row["message"]):
            terms.add(run)
            for entry in dictionary.lookup(run):
                terms.update(entry["kanji"] + entry["readings"])
    return terms


def contamination_reason(message: str, test_grams: list[tuple[str, set]], forbidden: set[str],
                         threshold: float = 0.7) -> str | None:
    norm = normalize(message)
    for phrase in FORBIDDEN_PHRASES:
        if re.search(rf"\b{re.escape(phrase)}\b", norm):  # \b = confine di parola
            return f"argomento del test: {phrase}"
    for run in jp_runs(message):
        if run in forbidden:
            return f"parola del test: {run}"
        for term in forbidden:  # una parola del test con kanji anche dentro una frase più lunga
            if KANJI.search(term) and term in run:
                return f"parola del test: {term}"
    if jp_runs(message):  # parola giapponese nuova: stessa frase-modello ma contenuto diverso
        return None
    grams = trigrams(message)
    for test_message, test_set in test_grams:
        if jaccard(grams, test_set) >= threshold or (
                min(len(grams), len(test_set)) >= 8 and containment(grams, test_set) >= 0.85):
            return f"quasi uguale a: {test_message}"
    return None


# --- pulizia e split ---
def dedup(rows: list[dict], threshold: float = 0.8) -> tuple[list[dict], list[dict]]:
    """Toglie i doppioni esatti (dopo normalize) e quelli quasi uguali (trigrammi)."""
    kept, removed, seen, kept_grams = [], [], set(), []
    for row in rows:
        key = normalize(row["message"])
        grams = trigrams(row["message"])
        if key in seen or any(jaccard(grams, g) >= threshold for g in kept_grams):
            removed.append(row)
            continue
        seen.add(key)
        kept_grams.append(grams)
        kept.append(row)
    return kept, removed


def split_stratified(rows: list[dict], val_frac: float = 0.1, seed: int = 10):
    """Validazione presa da ogni categoria nella stessa proporzione (seme fisso)."""
    rng = random.Random(seed)
    train, val = [], []
    for cat in sorted({r["category"] for r in rows}):
        group = [r for r in rows if r["category"] == cat]
        rng.shuffle(group)
        k = max(1, round(len(group) * val_frac))
        val += group[:k]
        train += group[k:]
    return train, val


def build_previous(category: str, rng: random.Random, dictionary) -> str:
    if category == "risposta_quiz":
        return format_quiz(dictionary.quiz(1)[0])
    return rng.choice(GENERIC_PREVIOUS) if rng.random() < 0.3 else NO_PREVIOUS


# --- generazione ---
def sample_words(dictionary, kind: str, n: int, forbidden: set[str], rng: random.Random) -> list[str]:
    pool = []
    for w in dictionary.words:
        pos = [p for s in w["sense"] for p in s["partOfSpeech"]]
        if kind == "verbs" and not any(p.startswith(("v1", "v5")) for p in pos):
            continue
        if kind in ("kanji", "verbs") and not w["kanji"]:
            continue
        forms = [k["text"] for k in w["kanji"] + w["kana"]]
        if not forbidden.intersection(forms):
            pool.append(forms[0])
    return rng.sample(pool, min(n, len(pool)))


def generation_prompt(category: str, n: int, style: str, words: list[str]) -> str:
    c = CATEGORIES[category]
    lines = [
        "Generi dati per addestrare un classificatore di messaggi.",
        f"Scrivi {n} messaggi DIVERSI che uno studente italiano di giapponese, principiante,",
        "potrebbe scrivere al suo tutor in chat.",
        f"Tipo di messaggio: {c.description}.",
        f"Stile: {style}.",
        "Esempi del tipo (non copiarli): " + " / ".join(c.examples),
    ]
    if words:
        what = "verbi: coniugali tu" if c.words == "verbs" else "parole"
        lines.append(f"Usa queste {what}, una per messaggio: " + ", ".join(words))
    lines.append("Varia lunghezza, struttura e parole iniziali. Un messaggio per elemento, senza numerazione.")
    return "\n".join(lines)


def generate_batch(client, model: str, prompt: str) -> list[str]:
    config = types.GenerateContentConfig(response_mime_type="application/json",
                                         response_schema=Batch, temperature=1.0)
    response = generate_with_retry(client, model=model, contents=prompt, config=config)
    return [m.strip() for m in Batch.model_validate_json(response.text or "").messages if m.strip()]