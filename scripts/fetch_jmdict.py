"""Scarica JMdict (inglese, solo parole comuni) in data/jmdict-eng-common.json.

Fonte: https://github.com/scriptin/jmdict-simplified (file derivati da JMdict,
licenza CC BY-SA 4.0, (c) EDRDG). Il file NON va messo su GitHub.

Uso:  python scripts/fetch_jmdict.py                    ultima release (sul PC)
      python scripts/fetch_jmdict.py --pinned --slim    versione fissata e ridotta (nel Dockerfile)
Solo libreria standard: gira anche prima che le dipendenze del progetto siano installate.
"""
import argparse
import hashlib
import io
import json
import urllib.request
import zipfile
from pathlib import Path

API = "https://api.github.com/repos/scriptin/jmdict-simplified/releases/latest"
OUT = Path(__file__).resolve().parents[1] / "data" / "jmdict-eng-common.json"

# Versione fissata per le build: stesso file a ogni build, impronta controllata (come i digest delle immagini).
# Un link diretto al file della release, non l'API di GitHub (che limita le richieste anonime).
PINNED_URL = ("https://github.com/scriptin/jmdict-simplified/releases/download/"
              "3.6.2%2B20261026175559/jmdict-eng-common-3.6.2%2B20261026175559.json.zip")
PINNED_SHA256 = "a6b049ec605fa1135f02fa772edee6a71cffcbe6f7e321143667946f93b32dde"


def pick_asset(release: dict) -> dict:
    """Sceglie il file 'jmdict-eng-common-...json.zip' tra quelli della release."""
    names = []
    for asset in release["assets"]:
        names.append(asset["name"])
        if asset["name"].startswith("jmdict-eng-common-") and asset["name"].endswith(".json.zip"):
            return asset
    raise RuntimeError(f"File jmdict-eng-common non trovato. Disponibili: {names}")


def extract_json(zip_bytes: bytes) -> bytes:
    """Estrae il primo file .json dallo zip, tutto in memoria."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        names = [n for n in archive.namelist() if n.endswith(".json")]
        if not names:
            raise RuntimeError("Nessun file .json dentro lo zip")
        return archive.read(names[0])


def verify_sha256(data: bytes, expected: str) -> None:
    """Ferma la build se il file scaricato non è quello atteso (file cambiato o manomesso)."""
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise RuntimeError(f"Impronta SHA-256 diversa: attesa {expected}, ottenuta {actual}")


def slim(data: dict) -> dict:
    """Tiene solo i campi che Dictionary legge: stesse ricerche e stessi quiz, circa metà della RAM."""
    words = []
    for word in data["words"]:
        words.append({
            "kanji": [{"text": k["text"], "common": k["common"]} for k in word["kanji"]],
            "kana": [{"text": k["text"], "common": k["common"]} for k in word["kana"]],
            "sense": [{"partOfSpeech": s["partOfSpeech"],
                       "gloss": [{"lang": "eng", "text": g["text"]} for g in s["gloss"] if g["lang"] == "eng"]}
                      for s in word["sense"]],
        })
    meta = {key: data[key] for key in ("version", "dictDate", "tags") if key in data}
    return {**meta, "words": words}


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "nihongo-agent"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def main() -> None:
    parser = argparse.ArgumentParser(description="Scarica il dizionario JMdict")
    parser.add_argument("--pinned", action="store_true", help="versione fissata con impronta controllata")
    parser.add_argument("--slim", action="store_true", help="tiene solo i campi usati dal codice")
    args = parser.parse_args()
    if args.pinned:
        print("Scarico la versione fissata...")
        archive = fetch(PINNED_URL)
        verify_sha256(archive, PINNED_SHA256)
    else:
        asset = pick_asset(json.loads(fetch(API)))
        print(f"Scarico {asset['name']} ({asset['size'] / 1e6:.1f} MB)...")
        archive = fetch(asset["browser_download_url"])
    data = extract_json(archive)
    meta = json.loads(data)
    if args.slim:
        meta = slim(meta)
        data = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes(data)
    print(f"Salvato {OUT}: {len(meta['words'])} parole, dizionario del {meta['dictDate']}, "
          f"{len(data) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()