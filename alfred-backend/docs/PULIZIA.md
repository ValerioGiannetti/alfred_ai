# Pulizia: doppioni e file vecchi (server)

Primo pezzo della pulizia di server, telefono e PC: qui c'è il **server**. Il codice è in
`alfred_agents/cleanup.py`, i test in `tests/test_cleanup.py`.

## Cosa cerca

Solo nella cartella dei progetti (`PROJECTS_DIR`, sul server `/opt/alfred_ai/progetti`) e in Qdrant:

| Categoria | Cosa | Come la riconosce |
|---|---|---|
| `temp` | cartelle `.tmp-<id>` rimaste da una scrittura interrotta | nome `.tmp-*`, più vecchie di un'ora |
| `orphan` | cartelle `<utente>/<id>-<nome>` di progetti eliminati | l'`id` non è più nella tabella `projects` di quell'utente |
| `old` | file in `ricerche/` e `scoperte/` mai più toccati | più vecchi di `CLEANUP_OLD_DAYS` (180 giorni) |
| `duplicate` | file con lo stesso contenuto | stessa dimensione, poi stesso SHA-256; resta il più vecchio |
| `collection` | la vecchia memoria di Qdrant dopo un cambio di modello | esiste la collection configurata ma Alfred ne usa un'altra |

Non tocca mai il database, i documenti personali né le cartelle dei progetti vivi. I doppioni si cercano solo
fuori dalle cartelle dei progetti, perché quelle sono una copia del database e si rigenerano da sole.

## Il cestino

- `trash(voci)` sposta tutto in `PROJECTS_DIR/.cestino/<AAAAMMGG-HHMMSS>/`, mantenendo i percorsi, con un
  `manifest.json` che riporta l'elenco e la data di scadenza.
- `restore(lotto)` rimette ogni voce al suo posto. Se nel frattempo lì c'è già un file, quella voce resta nel
  cestino e viene segnalata.
- `purge()` elimina davvero i lotti scaduti, dopo `CLEANUP_TRASH_DAYS` (30 giorni).
- La collection di Qdrant non si può spostare: il suo «cestino» è un'eliminazione programmata, che avviene solo
  alla scadenza del lotto. Recuperare il lotto annulla l'eliminazione.
- Il nome del lotto è controllato con un'espressione regolare, così nessuno può far uscire un percorso dalla
  cartella.

## Il ciclo automatico

Ogni 6 ore svuota i lotti scaduti. Una volta al mese rifà l'analisi e avvisa gli amministratori (chat + push)
solo se si possono liberare almeno 200 MB.

## Con Alfred (agente DevOps, solo amministratori)

| Tool | Cosa fa |
|---|---|
| `cleanup_scan` | analisi; ogni voce ha un codice tra [ ] |
| `cleanup_trash` | propone di spostare nel cestino le voci scelte (per codice o categoria): **card di conferma** |
| `cleanup_bin` | lotti nel cestino, spazio e data di eliminazione |
| `cleanup_restore` | rimette al suo posto un lotto |

Spostare nel cestino ha il tipo d'azione `files.delete`, che è nella lista `NEVER` di `autonomy.py`: non esiste
un'autorizzazione permanente che permetta ad Alfred di farlo da solo.

Le immagini Docker vecchie non sono qui: le toglie già `deploy.sh` (`docker image prune`) dopo ogni
aggiornamento riuscito, e il container di Alfred non ha comunque il permesso di cancellarle.

## Prossimi passi

- **Telefono**: foto e video doppi o quasi uguali, download e APK vecchi, con il cestino di sistema di
  Android.
- **PC**: le cartelle che sceglierai tu nell'app desktop.

Entrambi mandano ad Alfred solo il riepilogo, mai i file.
