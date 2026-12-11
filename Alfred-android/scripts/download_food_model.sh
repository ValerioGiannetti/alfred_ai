#!/usr/bin/env bash
# Scarica il classificatore di cibo Google AIY "vision classifier food V1" (~2000 piatti, TFLite con metadati)
# e lo mette in app/src/main/assets/food_v1.tflite, dove lo trova lo scanner (ML Kit custom image labeling).
#
# Se il download automatico fallisce: apri
#   https://www.kaggle.com/models/google/aiy/tfLite/vision-classifier-food-v1
# scarica il file .tflite e copialo a mano in app/src/main/assets/food_v1.tflite
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/app/src/main/assets/food_v1.tflite"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$(dirname "$DEST")"

URL="https://www.kaggle.com/api/v1/models/google/aiy/tfLite/vision-classifier-food-v1/1/download"
echo "→ Scarico il modello cibo AIY food_V1…"
curl -L --fail -o "$TMP/model.tar.gz" "$URL"

if tar -tzf "$TMP/model.tar.gz" >/dev/null 2>&1; then
  tar -xzf "$TMP/model.tar.gz" -C "$TMP"
  FILE="$(find "$TMP" -name '*.tflite' | head -n 1)"
else
  FILE="$TMP/model.tar.gz"   # alcune versioni restituiscono direttamente il .tflite
fi
cp "$FILE" "$DEST"
echo "✓ Modello installato in $DEST ($(du -h "$DEST" | cut -f1))"
