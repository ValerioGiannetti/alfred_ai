# Domande sul server → DevOps (e niente promesse a vuoto)

## Il problema
"Quali container si sono fermati?" → Alfred rispondeva: «serve il DevOps, li sta già controllando, le arriverà la
risposta». La risposta non arrivava mai.

Perché:
1. Ogni messaggio passa dal **router** (`brain.route`), che sceglie gli esperti. Se non ne sceglie nessuno, risponde
   Alfred da solo, **senza** i tool del server (`server_status`, `container_logs`, …).
2. Gli esperti lavorano **solo nello stesso turno**: non esiste un meccanismo per "passare la pratica" a DevOps e
   rispondere dopo. Gli unici lavori davvero in background sono `deep_research` e le regole «quando… allora…».
3. Alfred sapeva dalle istruzioni che i container sono di DevOps, e ha *inventato* che DevOps stesse lavorando.

## La correzione

### 1. `server_guard` (`alfred-backend/alfred_agents/brain.py`)
Una rete di sicurezza dopo il router, come `project_guard` (Officina) e `training_guard` (scheda):

```
route() → project_guard → training_guard → server_guard
```

- `SERVER_CUE`: parole che indicano senza dubbi il server — container, docker, caddy, qdrant, deploy, "i log",
  "nei log", certificato https/ssl/tls, "il/del/sul server", "il backend è giù", spazio su disco, RAM o CPU del
  server, pull request, build o workflow falliti.
- **Nessun esperto scelto** + `SERVER_CUE` → la richiesta va a **devops**.
- **Altri esperti scelti** + un incidente o una domanda di stato (`SERVER_STATUS_CUE`: container fermato, giù,
  crash, log, riavvio…) → **devops si aggiunge** agli altri (massimo tre esperti in tutto).
- **Eccezioni**: "salvalo sul server", "mettilo in un file sul server" (`_SAVE_ON_SERVER`) sono file, non lo stato
  del server; "scrivimi un docker compose per il progetto" con l'Officina scelta resta all'Officina; un link
  `https://…`, "cerca su GitHub" o un "certificato medico" non toccano DevOps.
- Se DevOps non è registrato non cambia nulla. Ogni correzione finisce nel log: `Smistamento corretto: server →
  devops (era alfred)`.

Il controllo vale anche quando decide il router locale (il modello addestrato sui log), perché `route()` applica le
guardie a qualunque smistamento.

### 2. Niente promesse di risposte future (prompt)
- `skills/_carattere.md` (vale per tutta la squadra): mai "ti arriverà la risposta", "sta controllando", "ti faccio
  sapere" se in questo turno non è partito davvero un lavoro in background. Se manca un esperto, dirlo e suggerire
  come chiederlo («DevOps, quali container sono fermi?»).
- `skills/alfred/SKILL.md`: la stessa regola tra le regole fisse, più due esempi per il router ("quali container si
  sono fermati?", "guarda i log di caddy").

## Test
`tests/test_units.py::test_domande_sul_server_vanno_a_devops`: domande sul server senza esperti → devops; niente
doppioni; aggiunta accanto ad altri esperti in caso di incidente; massimo tre; nessun falso positivo su file salvati
sul server, docker compose di un progetto, meteo, link https, ricerche su GitHub, certificato medico.

## Verificare sul server
```
cd /opt/alfred_ai
docker compose logs --since 3h alfred | grep -iE "router|smistamento|devops|esperto"
```
`Router locale: alfred` o nessuna riga con devops per la domanda sui container = il caso corretto da questa modifica.
Dopo il deploy, per la stessa domanda si vede `Smistamento corretto: server → devops`.

Se DevOps risponde «Docker non collegato (DOCKER_HOST)» o «riservate agli amministratori (DEVOPS_ADMINS)», il
problema è nella configurazione del `.env`, non nello smistamento.
