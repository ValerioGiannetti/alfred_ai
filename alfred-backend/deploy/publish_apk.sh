#!/usr/bin/env bash
# Pubblica sul server l'APK di Alfred appena compilato dal CI (lo lancia il workflow Android via SSH, dopo un merge).
#
#   bash publish_apk.sh <versionCode> [cartella]        # cartella predefinita: /opt/alfred_ai
#
# Prima il CI copia con scp in <cartella>/app-android/ i file alfred.apk, version.json e questo script, poi lo
# esegue come file (NON con "bash -s < script": i comandi docker leggerebbero il resto dello script dall'ingresso).
# Per sicurezza ogni "docker compose exec" legge comunque da /dev/null. Questo script:
#   1. controlla che l'APK corrisponda al manifest (dimensione e SHA-256);
#   2. li copia nel volume dei dati del container di Alfred, in /data/app/android/: prima l'APK con un nome
#      temporaneo, poi lo rinomina, e il manifest per ULTIMO, così Alfred non annuncia mai un APK a metà;
#   3. Alfred se ne accorge entro un minuto e avvisa le app (alfred_agents/app_updates.py).
set -euo pipefail

CODE="${1:?manca il versionCode}"
DIR="${2:-/opt/alfred_ai}"
IMAGE="${ALFRED_IMAGE:-valeriogiannetti/alfred_backend}"
SRC="$DIR/app-android"
DEST="/data/app/android"

cd "$DIR"
[ -f "$SRC/alfred.apk" ] && [ -f "$SRC/version.json" ] || { echo "::error::mancano $SRC/alfred.apk o version.json"; exit 1; }

read -r want_sha want_size want_code < <(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
print(d["sha256"].lower(), d["size"], d["versionCode"])' "$SRC/version.json")
[ "$want_code" = "$CODE" ] || { echo "::error::version.json dice $want_code, atteso $CODE"; exit 1; }
have_sha="$(sha256sum "$SRC/alfred.apk" | cut -d' ' -f1)"
have_size="$(stat -c %s "$SRC/alfred.apk")"
[ "$have_sha" = "$want_sha" ] && [ "$have_size" = "$want_size" ] || {
  echo "::error::APK diverso dal manifest (sha $have_sha/$want_sha, byte $have_size/$want_size)"; exit 1; }

# il servizio con l'immagine di Alfred che monta /data (di solito "alfred")
SERVICE="$(docker compose config --format json | python3 -c '
import json, sys
cfg = json.load(sys.stdin)
img = sys.argv[1]
for n, s in cfg.get("services", {}).items():
    vols = [v.get("target") if isinstance(v, dict) else str(v).split(":")[1] for v in s.get("volumes", [])]
    if str(s.get("image", "")).startswith(img + ":") and "/data" in vols:
        print(n); break' "$IMAGE")"
[ -n "$SERVICE" ] || { echo "::error::nessun servizio con l'immagine $IMAGE monta /data"; exit 1; }

# se il backend si sta riavviando (deploy in contemporanea) si riprova per un paio di minuti
for i in $(seq 1 24); do
  if docker compose exec -T "$SERVICE" mkdir -p "$DEST" </dev/null 2>/dev/null; then break; fi
  [ "$i" = 24 ] && { echo "::error::il container $SERVICE non risponde"; exit 1; }
  sleep 5
done
docker compose cp "$SRC/alfred.apk" "$SERVICE:$DEST/alfred.apk.part"
docker compose exec -T "$SERVICE" mv -f "$DEST/alfred.apk.part" "$DEST/alfred.apk" </dev/null
docker compose cp "$SRC/version.json" "$SERVICE:$DEST/version.json.part"
docker compose exec -T "$SERVICE" mv -f "$DEST/version.json.part" "$DEST/version.json" </dev/null
# controllo finale: dentro il container ci devono essere il manifest giusto e l'APK della dimensione giusta
got="$(docker compose exec -T "$SERVICE" python -c '
import json, os, sys
d = json.load(open(sys.argv[1] + "/version.json"))
print(d["versionCode"], os.path.getsize(sys.argv[1] + "/alfred.apk"))' "$DEST" </dev/null)"
[ "$got" = "$CODE $want_size" ] || { echo "::error::nel container trovo '$got', atteso '$CODE $want_size'"; exit 1; }
rm -f "$SRC/alfred.apk" "$SRC/version.json"
echo "APK $CODE pubblicato e verificato nel container: Alfred avviserà le app entro un minuto"
