"""Prompt comune ai tre modelli del router (base, LoRA, Gemini) e lettura della risposta.

Solo libreria standard: lo importano sia Colab (senza le dipendenze del progetto) sia il PC.
"""
import json

ROUTES = ("usa_tool", "recupera", "rispondi")

_JSON_LINE = 'Rispondi solo con un JSON: {{"route": "usa_tool" | "recupera" | "rispondi"}}'

PROMPTS = {
    # il prompt del router in produzione (graph.py, ROUTER_PROMPT) più la riga sul JSON
    "produzione": (
        "Classifica il messaggio di uno studente di giapponese in UNA categoria.\n"
        "- usa_tool: chiede significato o lettura di una parola giapponese, un quiz, "
        "risponde a una domanda del quiz (anche solo con una lettera) o chiede i suoi progressi;\n"
        "- recupera: chiede qualcosa che ha studiato o scritto nei suoi appunti "
        "(lezioni, grammatica vista, esempi presi a lezione);\n"
        "- rispondi: saluti, domande generali, conversazione, tutto il resto.\n"
        "Ultimo messaggio del tutor (per capire il contesto): {previous}\n"
        "Messaggio dello studente: {question}\n" + _JSON_LINE
    ),
    # la politica di finetune/LABELING.md scritta nel prompt
    "politica": (
        "Classifica il messaggio di uno studente di giapponese in UNA categoria.\n"
        "- usa_tool: significato o lettura di UNA parola giapponese in forma da dizionario; "
        "richiesta di un quiz; risposta a una domanda del quiz (anche solo una lettera); "
        "progressi o ripasso delle parole sbagliate;\n"
        "- recupera: ogni altro contenuto di lingua giapponese: grammatica, espressioni, "
        "gruppi di parole su un tema, verbi coniugati (-masu, -mashita, -te, -nai), "
        "traduzioni dall'italiano, e tutto ciò che nomina appunti o lezioni;\n"
        "- rispondi: tutto ciò che non è contenuto di lingua giapponese: saluti, conversazione, "
        "domande sul tutor, cultura generale (anche sul Giappone come paese), metodo di studio "
        "e motivazione.\n"
        "Ultimo messaggio del tutor (per capire il contesto): {previous}\n"
        "Messaggio dello studente: {question}\n" + _JSON_LINE
    ),
}


def build_prompt(row: dict, variant: str) -> str:
    return PROMPTS[variant].format(previous=row["previous"], question=row["message"])


def target(row: dict) -> str:
    """La risposta che il modello deve imparare: lo stesso JSON dello schema Route."""
    return json.dumps({"route": row["route"]})


def parse_route(text: str) -> tuple[str | None, bool]:
    """(rotta, json_valido). Severo: niente blocchi ```json, niente testo attorno."""
    try:
        data = json.loads(text.strip())
    except (json.JSONDecodeError, AttributeError):
        return None, False
    if isinstance(data, dict) and data.get("route") in ROUTES:
        return data["route"], True
    return None, False