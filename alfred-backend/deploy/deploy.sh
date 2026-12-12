#!/usr/bin/env bash
# Aggiorna Alfred sul server alla versione TAG. Lo lancia il CI/CD via SSH (si può lanciare anche a mano):
#
#   bash deploy.sh 3.2.0-a1b2c3d [cartella]        # cartella predefinita: /opt/alfred_ai
#
# Cosa fa:
#   1. scrive ALFRED_TAG=<TAG> nel .env (il compose usa image: valeriogiannetti/alfred_backend:${ALFRED_TAG});
#   2. scarica solo le immagini di Alfred (non Qdrant né Caddy) e riavvia ciò che è cambiato;
#   3. controlla che il container giri davvero con la nuova immagine e risponda su /health;
#   4. se qualcosa va storto, torna alla versione di prima e termina con errore.
set -euo pipefail

TAG="${1:?manca la versione, es. 3.2.0-a1b2c3d}"
DIR="${2:-/opt/alfred_ai}"
IMAGE="${ALFRED_IMAGE:-valeriogiannetti/alfred_backend}"
CONTAINER="${ALFRED_CONTAINER:-alfred_backend}"

cd "$DIR"
[ -f .env ] || { echo "::error::$DIR/.env non trovato"; exit 1; }

# il compose deve prendere la versione da ${ALFRED_TAG}: con il tag nuovo l'immagine risolta deve cambiare
if ! ALFRED_TAG="$TAG" docker compose config | grep -q "image: ${IMAGE}:${TAG}"; then
  echo "::error::Il docker-compose.yml in $DIR non usa \${ALFRED_TAG}. Cambia la riga dell'immagine in:"
  echo "    image: ${IMAGE}:\${ALFRED_TAG:-latest}"
  exit 1
fi

# le cartelle montate nel container devono essere dell'utente del container (uid 10001): un chown sbagliato
# le rende di sola lettura per Alfred (progetti dell'Officina, corpus degli esperti)
for d in progetti corpus; do
  if [ -d "$d" ]; then
    bad="$(find "$d" -maxdepth 2 ! -uid 10001 -print -quit 2>/dev/null || true)"
    [ -z "$bad" ] || echo "::warning::$DIR/$d non è dell'utente del container (es. $bad): Alfred non potrà scriverci. Come root: chown -R 10001:10001 $DIR/$d"
  fi
done

PREV="$(grep -E '^ALFRED_TAG=' .env | tail -1 | cut -d= -f2- || true)"
echo "Versione attuale: ${PREV:-(nessuna)} → nuova: $TAG"

set_tag() {
  if grep -qE '^ALFRED_TAG=' .env; then
    sed -i -E "s|^ALFRED_TAG=.*|ALFRED_TAG=$1|" .env
  else
    printf '\nALFRED_TAG=%s\n' "$1" >> .env
  fi
}

# servizi che usano l'immagine di Alfred (alfred, corpus, …): solo questi si scaricano
SERVICES="$(docker compose config --format json | python3 -c '
import json, sys
cfg = json.load(sys.stdin)
img = sys.argv[1]
print(" ".join(n for n, s in cfg.get("services", {}).items() if str(s.get("image", "")).startswith(img + ":")))
' "$IMAGE")"
[ -n "$SERVICES" ] || { echo "::error::nessun servizio usa $IMAGE"; exit 1; }
echo "Servizi da aggiornare: $SERVICES"

rollback() {
  echo "::warning::Aggiornamento non riuscito: torno a ${PREV:-(nessuna versione)}"
  docker compose logs --tail 80 "$(echo "$SERVICES" | cut -d' ' -f1)" || true
  if [ -n "$PREV" ]; then
    set_tag "$PREV"
    docker compose up -d $SERVICES || true
  fi
  exit 1
}

set_tag "$TAG"
docker compose pull $SERVICES || rollback
docker compose up -d $SERVICES || rollback

# il container gira con l'immagine nuova?
RUNNING="$(docker inspect -f '{{.Config.Image}}' "$CONTAINER" 2>/dev/null || true)"
[ "$RUNNING" = "${IMAGE}:${TAG}" ] || { echo "::error::$CONTAINER usa $RUNNING"; rollback; }

# risponde? (dentro il container: non dipende da Caddy né dal DNS)
for _ in $(seq 1 40); do
  if docker exec "$CONTAINER" python -c "
import json, os, urllib.request
r = json.load(urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8088'), timeout=3))
assert r.get('ok') and r.get('version') == '$TAG', r
" 2>/dev/null; then
    echo "Alfred $TAG è attivo."
    docker image prune -f >/dev/null || true
    exit 0
  fi
  sleep 5
done
echo "::error::/health non risponde con la versione $TAG dopo 200 secondi"
rollback
