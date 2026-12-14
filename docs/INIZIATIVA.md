# Iniziativa: Alfred vede più situazioni, riflette due volte al giorno e, se autorizzato, agisce

Prima Alfred proponeva solo nelle situazioni scritte nel codice, e si fermava sempre alla proposta. Ora:
- **riconosce più situazioni**: ora di uscire, treno in ritardo, compleanni, meteo estremo, email senza risposta;
- **riflette** due volte al giorno sul quadro intero, per quello che le regole non vedono;
- **agisce da solo** sulle proposte che toccano solo i tuoi programmi, se gliel'hai permesso.

Tutto passa dal motore proattivo che c'era già (`proactive.py`), con le stesse regole:
- al massimo 2 proposte al giorno, almeno 3 ore tra una e l'altra, niente tra le 21:30 e le 8:30;
- due «no grazie» di fila alla stessa regola la mettono in pausa per 30 giorni;
- si spegne dalle impostazioni («Suggerimenti di Alfred»).

## 1. Situazioni nuove
Nel codice, senza chiamate al modello finché la proposta non parte.

**In `overview.signals`**, con il consiglio in `advisor.ADVICE`:

| Segnale | Quando | Proposta | Esperto |
|---|---|---|---|
| `leave` | un impegno con luogo tra 45 e 90 minuti | «Controllo quanto ci vuole ad arrivare?» | Viaggi |
| `train` | un treno di oggi (viaggi con il numero del treno, ViaggiaTreno) in ritardo di almeno 15 minuti o soppresso | «Cerco un'alternativa?» | Viaggi |
| `birthday` | «compleanno» in agenda oggi o domani | «Preparo gli auguri (da confermare) e qualche idea regalo?» | Comunicazioni |
| `weather-alert` | domani temporali, neve, grandine, oltre 35° o sotto −3° | «Guardo gli impegni fuori casa di domani?» | Agenda |

**`leave` e `train` sono urgenti**: contano l'orario, non la pausa di 3 ore. Possono arrivare dalle 6:30 alle
22:30, fino a 2 in più al giorno.

**Email senza risposta** (`ProactiveEngine._unanswered`):
- quando arriva un'email importante, l'avviso che c'era già la registra (`mail.important`: solo mittente e
  oggetto);
- dopo 3 giorni (entro 10), tra le 9:30 e le 19, Alfred cerca in Gmail se hai scritto a quel mittente
  (`in:sent to:… after:…`). Se no, propone di preparare una bozza da confermare;
- il contenuto dell'email lo legge Comunicazioni solo se rispondi sì.

## 2. Riflessione — `alfred_agents/reflection.py`
**Quando**: nelle finestre 8:40–9:40 e 17:20–18:20, una volta per finestra al giorno, e **solo se nessuna regola
ha già una proposta pronta** (così costa una chiamata solo quando serve).

**Cosa vede il modello**:
- il quadro della giornata (agenda, meteo di oggi e domani, programmi, casa, viaggi, studio, server, salute se
  l'hai attivata, progetti);
- gli obiettivi aperti;
- le regole già usate oggi e quelle in pausa.

Non vede il contenuto delle email né i documenti.

**La domanda**: c'è UNA cosa concreta e utile adesso, collegando i dati, che non è già stata proposta? La
risposta giusta il più delle volte è «niente».

**I controlli**: la risposta del modello è un JSON. Diventa una proposta come le altre (testo, pulsante «sì» con
la richiesta già scritta, «no grazie») solo se:
- l'esperto esiste;
- il testo è breve e finisce con una domanda;
- la richiesta è completa.

Regola `riflessione`: due «no grazie» la mettono in pausa come le altre.

## 3. Dal proporre al fare — autorizzazione `proactive.act`
- **Cosa copre**: un nuovo tipo di autorizzazione in `autonomy.KINDS`, «fare da solo le proposte che toccano solo
  i tuoi programmi». Si concede a voce («quando c'è un imprevisto sistemalo tu»), con la card di conferma come
  tutte le autorizzazioni.
- **Quali consigli**: solo quelli con un'azione `act` in `advisor.ADVICE`:
  - pioggia e corsa all'aperto: alternativa al chiuso;
  - allenamento sovrapposto a un impegno: lo sposta al primo orario libero;
  - giornata piena: versione da 25 minuti;
  - notte corta: versione più leggera.

  Sempre **solo per quel giorno**: il programma resta uguale.
- **Cosa succede**: con l'autorizzazione, invece della proposta Alfred lavora in background
  (`AlfredService.run_initiative`) e scrive in chat **«Ho preso l'iniziativa: …»** con cosa ha fatto, più una
  push. L'azione va nel registro dell'autonomia (Impostazioni → Autonomia).
- **Limiti**: il turno gira come una regola (`from_trigger`), quindi email, eventi e prenotazioni restano card da
  confermare, salvo autorizzazioni date anche «per le regole».

## File
| File | Cosa cambia |
|---|---|
| `alfred_agents/overview.py` | segnali `leave`, `train`, `birthday`, `weather-alert` |
| `alfred_agents/advisor.py` | consigli per i nuovi segnali; campo `act` per quelli che si possono fare da soli |
| `alfred_agents/proactive.py` | proposte urgenti; email senza risposta; riflessione se nessuna regola parte; `act()` con l'autorizzazione |
| `alfred_agents/reflection.py` | finestre, contesto, istruzione, controllo della risposta |
| `alfred_agents/autonomy.py` | nuovo tipo `proactive.act` |
| `alfred_agents/service.py` | `run_initiative`; `mail_alert` registra le email importanti |
| `skills/alfred/SKILL.md` | come concedere `proactive.act` |

## Test
- `tests/test_initiative.py`:
  - **situazioni**: ora di uscire (con i suoi limiti di tempo), treno in ritardo o soppresso, compleanno, meteo
    estremo; solo i consigli sui programmi si possono fare da soli;
  - **proposte urgenti**: l'ora di uscire anche alle 8;
  - **autorizzazione**: con l'autorizzazione lo fa e lo scrive nel registro; senza, resta la proposta;
  - **email senza risposta**: proposta solo dopo 3 giorni e se non risulta una risposta;
  - **riflessione**: controllo della risposta del modello; una chiamata per finestra; niente quando non c'è
    niente da dire.
- `tests/test_initiative_e2e.py`: iniziativa autorizzata con il protocollo dell'app («Ho preso l'iniziativa…»).
