# Esperto Business: creare un'attività o una startup

Il nuovo esperto **Business** (`alfred-backend/skills/business/SKILL.md`) aiuta a capire se un'idea regge
**prima** di spendere soldi, poi a partire a piccoli passi. Esempi di richieste:
- «vorrei aprire un noleggio di bici elettriche, regge?»
- «fammi un'analisi di mercato per un'app di ricette per celiaci»
- «quanto mi serve per partire con un e-commerce di caffè?»
- «fammi il business plan»

## Il metodo (dal suo SKILL.md)

1. **Capire l'idea.** Al massimo tre domande, una volta sola: problema e cliente, cosa vendere e a quale prezzo,
   tempo e soldi disponibili. Il resto lo assume e lo dice.
2. **Il mercato, con le fonti.** Usa `web_search`, oppure `deep_research` per un'analisi completa.
   - I concorrenti in una tabella: cosa vendono, prezzi, lamentele dei clienti nelle recensioni.
   - La dimensione del mercato stimata dal basso (clienti raggiungibili × spesa), con i passaggi del calcolo.
   - Sempre il link alla fonte.
3. **Il modello di business in una pagina:** cliente, problema, soluzione, perché sceglierti, canali, prezzo e
   ricavi, costi, risorse.
4. **I numeri, solo con il tool `conti_startup`.** Il modello non li stima a mente, e dichiara le ipotesi.
5. **Verificare prima di spendere.** Interviste ai clienti, una pagina con la lista d'attesa, preordini, un
   servizio fatto a mano. Per ciascuno indica il numero che decide se andare avanti.
6. **Cosa serve per aprire in Italia.** Forma societaria, partita IVA e regime, contributi, startup innovativa,
   bandi.
   - Usa solo fonti ufficiali, con `official_search`/`official_read` (gli stessi di Pratiche).
   - Chiude con «da confermare con un commercialista».
7. **Avviare il progetto.**
   - Crea un progetto con `project_create` e i passi con `project_steps_add`. Lo trovi nella sezione Officina
     dell'app.
   - Salva il **Business plan** e le fonti come note del progetto, con `project_note_save`.
   - Se vuoi che Alfred lo segua nei giorni, propone un obiettivo con `goal_create`, da confermare con un tocco.

Le regole: onestà anche quando l'idea non regge, niente gergo senza spiegarlo, e un professionista quando ci sono
di mezzo soldi veri, soci o firme. Non è consulenza finanziaria né legale.

## I conti: `alfred_agents/business.py`

**Il tool.** `conti_startup(prezzo, costo_variabile, costi_fissi_mese, spese_iniziali, vendite_primo_mese,
crescita_mensile_pct, costo_acquisizione_cliente, abbandono_mensile_pct, abbonamento, mesi)` restituisce:

| Risultato | Come si calcola |
|---|---|
| Margine per unità (e %) | prezzo − costo variabile |
| Pareggio dei costi fissi | costi fissi ÷ margine (unità, o clienti attivi, al mese); «mai» se il margine è ≤ 0 |
| Mese per mese | vendite = primo mese × (1 + crescita)^(mese − 1). Per gli abbonamenti: clienti = clienti × (1 − abbandono) + nuovi. Ricavi, costi (variabili + fissi + acquisizione dei nuovi clienti), utile, cassa cumulata (partendo da − spese iniziali) |
| Cassa necessaria | il punto più basso della cassa cumulata: quanto serve avere per non restare a secco |
| Rientro | primo mese in cui la cassa cumulata torna ≥ 0 |
| Abbonamenti | durata media del cliente = 1 ÷ abbandono; LTV = margine × durata; LTV/CAC (sano se ≥ 3) |
| Se va peggio | stessi conti con prezzo −10%, vendite −30%, costi +20% |

**Come è fatto il codice.** `simulate(Assumptions)` fa i conti puri, `scenarios` produce i quattro casi e `report`
scrive il testo per l'esperto.

## Gli strumenti dell'esperto (`tools.py · build_tools`, voce `"business"`)

| Area | Tool |
|---|---|
| Conti | `conti_startup` |
| Calcoli liberi | `calc` (lo stesso degli ingegneri) |
| Ricerca | `web_search`, `wiki_lookup`, `deep_research`, `site_crawl` |
| Fonti ufficiali | `official_search`, `official_read` |
| Progetto | `projects_list`, `project_show`, `project_create`, `project_steps_add`, `project_step_done`, `project_note_save`, `project_note_read`, `project_status`. Niente `project_delete` |
| Obiettivi | `goal_create`, `goal_list`, `goal_status`, `goal_update`, `goal_step_edit`, `goal_step_add`, più `goal_wait`/`goal_complete` come tutti gli esperti |
| Documenti dell'utente | `cerca_nei_miei_documenti` (Biblioteca su Drive, come tutti) |

I contratti da analizzare (soci, affitto del locale, fornitori) restano a **Pratiche**.

## Smistamento

- **Parole chiave** (`routing_cues.py`, voce `business`): startup, business plan, piano d'impresa, modello di
  business, idea di business, analisi o ricerca di mercato, «aprire/avviare/lanciare un'attività, azienda,
  negozio, e-commerce…», concorrenti, MVP, investitori, pitch, punto di pareggio.
- **Esempi per il router:**
  - `skills/alfred/SKILL.md`, negli esempi per esperto;
  - `alfred_agents/data/router_seed.jsonl`, per il router semantico;
  - `scripts/router_cases.py`, per il collaudo con il modello vero.

## Test (`tests/test_business.py`)

- Margine, pareggio, cassa necessaria e utile mensile su un caso fatto a mano.
- Crescita e rientro.
- Abbonamento: clienti che si accumulano, durata, LTV, LTV/CAC.
- Prezzo sotto il costo: nessun pareggio.
- Il tool con i tre scenari.
- La skill viene caricata, è nel catalogo e lo smistamento funziona (business contro pratiche).
- Gli strumenti dell'esperto, senza `project_delete`.

`tests/test_units.py` ora conta anche `business` tra gli esperti.
