#!/usr/bin/env bash
# Scarica i 3 modelli Vosk e li mette negli assets dell'app:
#   model-it  : vosk-model-small-it-0.22     (~48 MB)  trascrizione comandi in italiano
#   model-en  : vosk-model-small-en-us-0.15  (~40 MB)  wake word: "alfred" è nel suo vocabolario
#   model-spk : vosk-model-spk-0.4           (~13 MB)  riconoscimento del parlante (solo la tua voce)
# StorageService.sync() richiede un file "uuid" in ogni cartella: lo generiamo qui.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ASSETS="$ROOT/app/src/main/assets"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$ASSETS"

fetch() {  # $1 = nome modello sul sito, $2 = cartella negli assets
  local name="$1" dest="$ASSETS/$2"
  echo "→ Scarico $name…"
  curl -L --fail -o "$TMP/$name.zip" "https://alphacephei.com/vosk/models/$name.zip"
  unzip -q "$TMP/$name.zip" -d "$TMP"
  rm -rf "$dest"
  mkdir -p "$dest"
  cp -R "$TMP/$name/." "$dest/"
  # identificativo FISSO (nome del modello): StorageService.sync() ricopia i modelli solo se cambia, quindi
  # un aggiornamento dell'app non ricopia 100 MB a ogni versione
  echo "$name" > "$dest/uuid"
  echo "✓ $2 ($(du -sh "$dest" | cut -f1))"
}

fetch vosk-model-small-it-0.22    model-it
fetch vosk-model-small-en-us-0.15 model-en
fetch vosk-model-spk-0.4          model-spk

echo "Fatto. Modelli in $ASSETS"
