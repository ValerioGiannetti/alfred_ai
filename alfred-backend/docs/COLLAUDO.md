# Collaudo

Due prove complementari: il **server con i servizi veri** (Groq, Qdrant, sandbox) e la **compilazione dell'app**.

## 1. Il server: `scripts/collaudo.py`

Dopo ogni aggiornamento:

```bash
cd /opt/alfred_ai
docker compose exec alfred python scripts/collaudo.py            # tutto, 2-4 minuti, pochi centesimi
docker compose exec alfred python scripts/collaudo.py --rapido   # senza la missione di scoperta
docker compose exec alfred python scripts/collaudo.py --solo router
```

| Prova | Cosa controlla |
|---|---|
| ambiente | chiave Groq, database scrivibile, Qdrant raggiungibile, modello di segmentazione del corpo |
| groq | il modello veloce e quello principale rispondono |
| router | 12 frasi tipiche arrivano all'agente giusto (compreso «progetto del bracciale per il battito» → Officina) |
| ingegneri | una domanda a meccanico, elettrotecnico, informatico e biochimico, con i loro strumenti |
| cad | build123d nella sandbox: modello, GLB, pacchetto di stampa |
| corpo | ricostruzione 3D da un giro simulato |
| scoperta | una mini missione evolutiva vera (6 programmi) sul problema dei cerchi |
| server | il server in esecuzione via WebSocket: ping, chat, progetti, consumi |
| chiavi | età, chiavi esposte, chiavi nei log |

La prova **server** parte solo con un token: crea un utente dedicato (così la chat di collaudo non finisce nella
tua) aggiungendo a `ALFRED_USERS` una riga `hash=famiglia/collaudo` (vedi `docs/CHIAVI.md` per generare token e
hash), poi:

```bash
docker compose exec -e COLLAUDO_TOKEN=<token> alfred python scripts/collaudo.py
```

Il collaudo usa un database temporaneo e misura il proprio costo a parte (non entra nei consumi). Esce con codice
1 se qualcosa fallisce e salva il dettaglio in `/data/collaudo-<data>.json`: mandamelo se qualcosa è rosso.

## 2. L'app: GitHub Actions

`.github/workflows/android.yml` nel progetto Android compila l'APK a ogni push (o da Actions → Android → Run
workflow). Verde = compila; rosso = il passo «Compila» mostra l'errore di Kotlin. L'APK di debug resta 14 giorni
negli Artifacts. Per le notifiche push nell'APK salva `google-services.json` come secret `GOOGLE_SERVICES_JSON`.
