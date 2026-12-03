"""Quale indice degli appunti usa la chat: locale (file JSON) o Cosmos DB.

Si sceglie con NOTES_BACKEND=local (default) oppure NOTES_BACKEND=cosmos.
I due indici hanno lo stesso metodo search(): il grafo non cambia.
Con il backend locale, NOTES_DIR sceglie la cartella (default notes/, privata;
nel servizio pubblico demo_notes/, appunti dimostrativi versionati su GitHub).
"""
import os
from pathlib import Path

from nihongo_agent.azure_notes import CosmosNotesIndex
from nihongo_agent.notes import INDEX_PATH, NOTES_DIR, ROOT, NotesIndex

BACKENDS = ("local", "cosmos")
EMPTY = "lancia prima scripts/index_notes_cosmos.py"


def count_items(container) -> int:
    rows = container.query_items("SELECT VALUE COUNT(1) FROM c", enable_cross_partition_query=True)
    return next(iter(rows))


def notes_paths(value: str | None = None) -> tuple[Path, Path]:
    """(cartella degli appunti, file di cache degli embedding). Una cache per cartella."""
    value = (value if value is not None else os.getenv("NOTES_DIR", "")).strip()
    if not value:
        return NOTES_DIR, INDEX_PATH
    folder = Path(value) if Path(value).is_absolute() else ROOT / value
    if not folder.is_dir():
        raise RuntimeError(f"NOTES_DIR={value!r}: la cartella {folder} non esiste")
    if folder.resolve() == NOTES_DIR.resolve():
        return NOTES_DIR, INDEX_PATH
    return folder, INDEX_PATH.with_name(f"notes_index_{folder.name}.json")


def make_notes_index(embed, embed_model: str, backend: str | None = None, container=None):
    """Ritorna (indice, descrizione da stampare)."""
    backend = (backend or os.getenv("NOTES_BACKEND", "local")).strip().lower()
    if backend == "local":
        folder, cache = notes_paths()
        index, rebuilt = NotesIndex.load_or_build(embed, embed_model, folder=folder, path=cache)
        state = "indice ricostruito" if rebuilt else "indice dalla cache"
        return index, f"locale {folder.name}/, {len(index.chunks)} pezzi ({state})"
    if backend == "cosmos":
        from azure.cosmos.exceptions import CosmosResourceNotFoundError
        if container is None:
            from nihongo_agent.azure_config import notes_container
            container = notes_container()
        try:
            n = count_items(container)
        except CosmosResourceNotFoundError:
            raise RuntimeError(f"Database o container Cosmos inesistente: {EMPTY}") from None
        if n == 0:
            raise RuntimeError(f"Il container Cosmos è vuoto: {EMPTY}")
        return CosmosNotesIndex(container, embed), f"Cosmos DB, {n} pezzi"
    raise ValueError(f"NOTES_BACKEND={backend!r} non valido: usa uno tra {BACKENDS}")