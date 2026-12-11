# Le chiavi di Alfred: controllo e rotazione

Alfred tiene d'occhio le chiavi (API key, token, segreti) senza mai mostrarle: conosce solo un'**impronta** (i
primi 12 caratteri dell'hash SHA-256), che cambia quando cambi la chiave.

- «**Le chiavi sono a posto?**» → DevOps elenca le chiavi configurate, da quanti giorni non si cambiano, quali sono
  esposte e se qualcuna compare nei log dei container (ultimi 7 giorni).
- «**La chiave di Groq è finita in una chat**» → la segna come esposta e ti avvisa (anche con le notifiche degli
  amministratori, `DEVOPS_ADMINS`) finché non la sostituisci.
- Le chiavi più vecchie di `SECRETS_ROTATE_DAYS` (180 giorni) diventano "da cambiare".
- Dopo la rotazione non devi fare altro: l'impronta cambia e l'età riparte da zero.

> Le chiavi di Groq, Google (client secret) e Qdrant sono state incollate in chat in passato: segnale come esposte
> («segna come esposte le chiavi di Groq, Google e Qdrant») e cambiale per prime.

## Procedura generale

1. Crea la chiave nuova nel servizio (senza cancellare ancora la vecchia).
2. Sul server: `nano /opt/alfred_ai/.env`, sostituisci il valore, salva.
3. `cd /opt/alfred_ai && docker compose up -d alfred` (ricrea il container con il nuovo ambiente).
4. Prova (una domanda ad Alfred, o il servizio interessato), poi **cancella la chiave vecchia** nel servizio.
5. Permessi del file: `chmod 600 /opt/alfred_ai/.env` (leggibile solo da root).

## Chiave per chiave

| Chiave | Dove si cambia | Attenzione |
|---|---|---|
| `GROQ_API_KEY` | console.groq.com → API Keys → Create API Key; poi Delete sulla vecchia | nessuna |
| `GOOGLE_CLIENT_SECRET` | Google Cloud Console → API e servizi → Credenziali → il client OAuth → aggiungi un nuovo secret, aggiorna il `.env`, poi disattiva ed elimina quello vecchio | se Alfred perde l'accesso a Calendar/Gmail, ricollega Google dall'app |
| `QDRANT_API_KEY` | scegli un valore nuovo (`openssl rand -hex 32`) nel `.env`: il compose lo passa sia a Qdrant (`QDRANT__SERVICE__API_KEY`) sia ad Alfred; poi `docker compose up -d qdrant alfred` | i dati restano |
| `ALFRED_SECRET_KEY` | cifra i token Google e i dati dei documenti | **non cambiarla** se non è esposta: con una chiave nuova i token salvati non si leggono più (ricollegare Google) e numeri/note dei documenti vanno reinseriti |
| `ALFRED_USERS` | contiene solo gli hash dei token dei telefoni; per cambiare il token di un membro: `python -c "import secrets; print(secrets.token_urlsafe(32))"`, poi l'hash con `python -c "from alfred_agents.auth import token_hash; print(token_hash('NUOVO_TOKEN'))"` nel container, aggiorna la riga e metti il nuovo token nell'app | il telefono con il token vecchio non si collega più |
| `GITHUB_TOKEN` | github.com → Settings → Developer settings → Personal access tokens → genera (solo i permessi necessari, con scadenza) | |
| `TAVILY_API_KEY`, `GOOGLE_PLACES_API_KEY`, `TICKETMASTER_API_KEY`, `SPOONACULAR_API_KEY`, `USDA_API_KEY`, `SERPAPI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` | pannello del servizio → nuova chiave → elimina la vecchia | per Google Places limita la chiave all'IP del server e alla sola API Places |
| `LOCAL_LLM_KEY` | RunPod → Settings → API Keys | |
| `BODY_GPU_TOKEN` | lo scegli tu (`openssl rand -hex 32`): stesso valore in `WORKER_TOKEN` del worker e in Alfred | |
| account di servizio Firebase (`FIREBASE_SERVICE_ACCOUNT`) | Firebase Console → Impostazioni → Account di servizio → genera nuova chiave privata; sostituisci il file; in Google Cloud elimina la chiave vecchia dell'account | |

## Buone abitudini

- Il `.env` non va mai in git (è già in `.gitignore`) né in chat: per farmi vedere la configurazione usa
  `docker compose config` dopo aver tolto i valori, oppure mandami solo i nomi delle variabili.
- Una chiave finita nei log va trattata come esposta: Alfred la segnala da solo.
