#!/usr/bin/env bash
# Scarica il modello MediaPipe Pose Landmarker per il coach di allenamento.
#   ./scripts/download_pose_model.sh        → full (più preciso, consigliato)
#   ./scripts/download_pose_model.sh lite   → lite (più veloce sui telefoni economici)
set -euo pipefail
VARIANT="${1:-full}"
case "$VARIANT" in full|lite|heavy) ;; *) echo "Usa: full | lite | heavy"; exit 1 ;; esac
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/app/src/main/assets/pose_landmarker_${VARIANT}.task"
[ "$VARIANT" = "heavy" ] && DEST="$ROOT/app/src/main/assets/pose_landmarker_full.task"  # l'app cerca full/lite
mkdir -p "$(dirname "$DEST")"
URL="https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_${VARIANT}/float16/latest/pose_landmarker_${VARIANT}.task"
echo "→ Scarico $URL"
curl -L --fail -o "$DEST" "$URL"
echo "✓ $DEST ($(du -h "$DEST" | cut -f1))"
