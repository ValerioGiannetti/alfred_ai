#!/usr/bin/env bash
# Installa (o aggiorna) la Sentinella di Alfred sull'host. Va lanciato con sudo dalla cartella del repo:
#   sudo bash alfred-backend/sentinel/install.sh --url https://alfred-ai-be.duckdns.org --alfred-env /opt/alfred_ai/.env
# Cosa fa:
#   1. copia sentinella.py in /opt/alfred-sentinella e crea il servizio systemd «alfred-sentinella»;
#   2. alla prima installazione genera il token e lo scrive in /etc/alfred-sentinella.env (permessi 600) e, se
#      indichi --alfred-env, anche nel .env di Alfred (SENTINEL_TOKEN): il token non viene mai stampato;
#   3. chiede se attivare «LogLevel VERBOSE» in SSH (serve per vedere l'impronta della chiave usata negli accessi);
#   4. avvia il servizio. Poi va riavviato Alfred, perché legga il token.
# Non modifica nient'altro sul server.
set -euo pipefail

URL="" ALFRED_ENV="" WATCH_EXTRA="" YES=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --url) URL="$2"; shift 2 ;;
    --alfred-env) ALFRED_ENV="$2"; shift 2 ;;
    --watch) WATCH_EXTRA="$2"; shift 2 ;;
    -y|--yes) YES=1; shift ;;
    *) echo "Opzione sconosciuta: $1"; exit 2 ;;
  esac
done

[[ $EUID -eq 0 ]] || { echo "Lancialo con sudo."; exit 1; }
command -v python3 >/dev/null || { echo "Serve python3 sull'host."; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || { echo "Serve Python 3.10 o più recente."; exit 1; }

HERE="$(cd "$(dirname "$0")" && pwd)"
CONF=/etc/alfred-sentinella.env

install -d -m 755 /opt/alfred-sentinella
install -m 755 "$HERE/sentinella.py" /opt/alfred-sentinella/sentinella.py
install -d -m 700 /var/lib/alfred-sentinella

if [[ ! -f $CONF ]]; then
  [[ -n $URL ]] || { echo "Prima installazione: indica --url https://<dominio di Alfred>"; exit 2; }
  TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(36))')"
  umask 077
  cat > "$CONF" <<EOF
# Sentinella di Alfred. Il token deve essere uguale a SENTINEL_TOKEN nel .env di Alfred.
ALFRED_URL=$URL
SENTINEL_TOKEN=$TOKEN
INTERVAL=60
# File in più da sorvegliare (separati da virgola), es. i docker-compose dei progetti
WATCH_EXTRA=$WATCH_EXTRA
EOF
  chmod 600 "$CONF"
  if [[ -n $ALFRED_ENV ]]; then
    if grep -q '^SENTINEL_TOKEN=.\+' "$ALFRED_ENV" 2>/dev/null; then
      echo "ATTENZIONE: $ALFRED_ENV ha già un SENTINEL_TOKEN: non lo tocco. Allinealo a mano con $CONF."
    else
      sed -i '/^SENTINEL_TOKEN=$/d' "$ALFRED_ENV"
      printf '\nSENTINEL_TOKEN=%s\n' "$TOKEN" >> "$ALFRED_ENV"
      echo "Token scritto in $ALFRED_ENV (SENTINEL_TOKEN)."
    fi
  else
    echo "Copia SENTINEL_TOKEN da $CONF nel .env di Alfred (sudo cat $CONF), senza incollarlo in chat."
  fi
  unset TOKEN
else
  echo "Configurazione esistente in $CONF: la lascio com'è (aggiorno solo il programma)."
fi

# SSH: impronta della chiave negli accessi
if ! sshd -T 2>/dev/null | grep -qi '^loglevel verbose'; then
  ans="n"
  if [[ $YES -eq 1 ]]; then ans="s"; else read -r -p "Attivo LogLevel VERBOSE in SSH (consigliato)? [s/N] " ans; fi
  if [[ $ans =~ ^[sSyY] ]]; then
    install -d /etc/ssh/sshd_config.d
    echo "LogLevel VERBOSE   # Sentinella di Alfred: impronta della chiave negli accessi" > /etc/ssh/sshd_config.d/50-alfred-sentinella.conf
    if sshd -t; then
      systemctl reload ssh 2>/dev/null || systemctl reload sshd
      echo "SSH: LogLevel VERBOSE attivo."
    else
      rm -f /etc/ssh/sshd_config.d/50-alfred-sentinella.conf
      echo "SSH: la configurazione non passa il controllo, modifica annullata."
    fi
  fi
fi

cat > /etc/systemd/system/alfred-sentinella.service <<'EOF'
[Unit]
Description=Sentinella di Alfred (sorveglianza accessi e file critici)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /opt/alfred-sentinella/sentinella.py
Restart=always
RestartSec=15
# legge tutto, scrive solo il suo stato
ProtectSystem=strict
ReadWritePaths=/var/lib/alfred-sentinella -/var/lib/rkhunter -/var/log/rkhunter.log
ProtectHome=read-only
PrivateTmp=true
NoNewPrivileges=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
MemoryMax=200M
CPUQuota=20%

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now alfred-sentinella
systemctl restart alfred-sentinella
sleep 2
systemctl --no-pager --lines=5 status alfred-sentinella || true
echo
echo "Fatto. Ora riavvia Alfred perché legga SENTINEL_TOKEN (es. cd /opt/alfred_ai && docker compose up -d)."
echo "Entro un paio di minuti ti arriva «🛡️ Sentinella attiva». Log: journalctl -u alfred-sentinella -f"
