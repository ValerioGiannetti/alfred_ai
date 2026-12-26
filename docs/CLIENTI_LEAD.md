# Clienti potenziali (lead): trovarli, contattarli nel modo giusto, seguirli

## Cosa fa

Chiedi ad Alfred, per esempio: «trovami ristoranti a Roma Nord a cui proporre le prenotazioni online». Lui:

1. **cerca le attività vere** su Google Places, con la stessa chiave del concierge. Per ognuna prende nome,
   indirizzo, telefono, sito, valutazione e numero di recensioni;
2. **guarda il loro sito**: se c'è e risponde, se ha https e la versione per telefono, se ha la prenotazione online
   o un negozio, a che anno è fermo il copyright, l'email e la pagina contatti;
3. **dà un punteggio da 0 a 100** su quanto hanno bisogno di quello che vendi, con i motivi. Per esempio:
   «niente prenotazione online · molto frequentato (820 recensioni) · sito fermo al 2015»;
4. **te li elenca in chat sempre con il numero di telefono** (☎) e il sito. Se Google non ha il numero, lo
   dice: «☎ non su Google»;
5. **li salva nella nuova sezione «Clienti» dell'app**, dove il numero è scritto sulla card e si chiama con un
   tocco. Da lì apri anche il sito, chiedi ad Alfred il messaggio, cambi lo stato oppure li segni come «non
   contattare».

## Le email: la regola

In Italia **le email promozionali senza consenso sono vietate** (art. 130 del Codice privacy), anche quando
l'indirizzo è pubblico (sito, registri, PEC). Il link per disiscriversi non basta: il Garante sanziona anche nel
B2B.

Per questo:
- **A freddo** (un'attività mai sentita) Alfred **non manda email**. Ti prepara invece una delle alternative:
  - una scaletta per la **telefonata**;
  - un **messaggio LinkedIn**;
  - il testo per il **modulo contatti** del loro sito;
  - cosa dire **di persona**.
- **Le email partono** solo se c'è una base: ti ha chiesto informazioni, è già tuo cliente, oppure rispondi a un suo
  messaggio. Anche in quel caso:
  - passano **dalla card di conferma, una per volta**, mai in blocco;
  - il tipo `lead.email` **non si può autorizzare in modo permanente**;
  - se il testo non ce l'ha, Alfred aggiunge una frase per dire «non mi interessa».
- **Chi dice no** va nella **lista «non contattare»** (sito, email e id di Google) e non ricompare più, nemmeno in
  una nuova ricerca.

Non sono un avvocato: se vuoi fare email a freddo in modo sistematico, chiedi un parere legale.

## Il ciclo di un lead

```
nuovo ──► da contattare ──► contattato ──► ha risposto ──► cliente
   │                           │  └── 7 giorni senza risposta → Alfred propone UN richiamo
   └──────────► scartato ◄─────┘       («non contattare» = scartato + lista nera)
```

- **Risposte.** Quando un lead contattato ti scrive, Alfred lo riconosce: legge solo mittente e oggetto, come fa già
  con la posta. Lo riconosce dalla stessa email, oppure dallo stesso dominio del sito, ma solo se non è un indirizzo
  gratuito come gmail o libero. A quel punto lo stato diventa «ha risposto» e ti arriva l'avviso con il pulsante
  «Leggi e rispondi».
- **Promemoria.** «Mi ha detto di richiamarlo tra due settimane» diventa una nota più un promemoria: quel giorno
  Alfred te lo ricorda.
- **Pulizia.** I lead mai contattati (nuovi o scartati) si cancellano dopo 30 giorni, perché le condizioni di
  Google non permettono di tenere a vita i dati presi dalla ricerca. Quelli che hai contattato restano: sono i tuoi
  contatti di lavoro.

## Il codice

### Backend: `alfred-backend/alfred_agents/leads.py`

| Parte | Cosa fa |
|---|---|
| `PlacesSearch.search` | Places API (New), Text Search: un'unica richiesta per ricerca (fino a 20 risultati); salta le attività chiuse |
| `analyze_site` / `site_signals` | scarica la home (solo indirizzi pubblici, `public_https`; al massimo 600 KB, 10 secondi) e ne ricava i segnali senza usare modelli |
| `pick_email` | sceglie l'indirizzo generico dello stesso dominio del sito (info@, contatti@…) e scarta le immagini e gli indirizzi finti |
| `score` | pesi diversi per offerta (`WEIGHTS`): sito, prenotazioni, ecommerce, automazione, app, altro |
| `line` | la riga di ogni lead in chat: numero, nome, categoria, punteggio, stato, ☎ telefono (o «non su Google»), sito, motivi |
| `LeadStore` | tabelle `leads`, `lead_log` (cronologia), `lead_blocklist`; doppioni riconosciuti dall'id di Google o dal sito; `by_sender` per le risposte; `due` per richiami e promemoria; `cleanup` |
| `Leads` | `on_email` (risposte), `tick` ogni ora (richiami, promemoria, pulizia) |
| Tool dell'esperto Business | `trova_lead`, `lead_elenco`, `lead_scheda`, `lead_aggiorna`, `lead_proponi_email`, `lead_non_contattare` |

### Altri file toccati

- **Backend**:
  - `service.py`: `on_leads`, `push_leads`;
  - `protocol.py`: `leads.request`, `leads.update`, `leads.list`;
  - `rest_new.py`: avvio del modulo e controllo delle risposte in `_on_new_mail`;
  - `tools.py`: `LEAD_TOOLS` a Business;
  - `routing_cues.py`: «lead», «trovami clienti», «clienti potenziali»…;
  - `skills/business/SKILL.md`: nuova sezione «Trovare clienti».
- **Android**:
  - `LeadsScreen.kt`: filtri per stato, card con punteggio e motivi, Chiama / Sito / Contatta, menu stato / non
    contattare / elimina, pulsante «Trova clienti»;
  - `Protocol.kt`: `LeadItem`, `LeadList`, `LeadOp`;
  - `AlfredRepository.kt` e `MainViewModel.kt`;
  - voce di menu «Clienti».

## Costi

Ogni ricerca è una sola chiamata a Places Text Search, con i campi di contatto (telefono, sito, valutazione). Google
la fattura nella fascia più alta, ma ogni mese c'è una soglia di chiamate gratuite. Per un uso personale, qualche
ricerca a settimana, di solito resta entro la soglia: controlla comunque la console di Google Cloud.

## Test

`tests/test_leads.py` verifica:
- segnali dei siti e scelta dell'email;
- punteggio diverso per offerta;
- ricerca finta di Google con salvataggio, ordine e niente doppioni;
- che la lista «non contattare» resti;
- email: rifiutata a freddo (con le alternative), mancante, oppure con base lecita (card, frase per il no, stato
  «contattato», `lead.email` non autorizzabile);
- risposte riconosciute (gmail escluso) e un solo richiamo;
- promemoria e pulizia;
- scheda, messaggi dell'app, routing e tool.
