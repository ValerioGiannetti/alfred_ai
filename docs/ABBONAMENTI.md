# Abbonamenti e bollette

Alfred sa:
- quanti abbonamenti hai e **quanto spendi al mese**;
- quali **bollette** arrivano e ogni quanto;
- **cosa si rinnova** e quando.

Ti avvisa prima del rinnovo:
- **7 giorni prima** per i rinnovi mensili, o più frequenti;
- **30 giorni prima** per quelli annuali.

Nell'avviso c'è il pulsante **Disdici**: Pratiche prepara la disdetta, che parte solo con la tua conferma.

## Le fonti, e la privacy

| Fonte | Quando | Cosa va al modello |
|---|---|---|
| **Email di ricevute e fatture** (Gmail) | **solo se accendi «lettura delle ricevute»**, spenta di default: «Alfred, accendi la lettura delle ricevute» | solo **mittente, oggetto, data e anteprima** (~240 caratteri) delle email trovate con parole come fattura, ricevuta, rinnovo, abbonamento, addebito, bolletta, receipt, invoice, negli ultimi 13 mesi. **Mai** il testo completo né gli allegati |
| **App di finanza** (`FINANCE_API_URL`) | se è collegata | niente al modello: i dati arrivano già pronti |

Spegnendo la lettura («spegni la lettura delle ricevute») le email non vengono più lette. Gli abbonamenti già trovati
restano finché non li togli con «ignora …».

## Come funziona (`alfred_agents/subscriptions.py`)

```
scan (subito quando accendi, poi una volta a settimana di notte, o «ricontrolla gli abbonamenti»)
  1. Gmail: ricerca delle ricevute (al massimo 200 email)
  2. modello veloce (brain.structured → ReceiptBatch), 25 email alla volta:
       per ogni email servizio, importo se scritto, tipo (abbonamento | bolletta | acquisto | altro)
  3. CODICE: group_receipts
       - raggruppa per servizio, solo abbonamenti e bollette
       - cadence_of: mediana degli intervalli tra i pagamenti → settimanale / mensile / bimestrale /
         trimestrale / semestrale / annuale (servono almeno 2 pagamenti)
       - prossimo rinnovo = ultimo pagamento + cadenza; monthly_cost = costo al mese
  4. + gli abbonamenti dell'app di finanza
  5. tabella subscriptions (lo stato «da disdire» o «ignorato» si conserva)
tick (ogni ora): di notte la rilettura settimanale; tra le 9 e le 20 gli avvisi, una volta per rinnovo
```

## Cosa puoi dire

| Frase | Tool |
|---|---|
| «quanto spendo in abbonamenti?», «che bollette ho?», «cosa si rinnova questo mese?» | `abbonamenti` |
| «accendi / spegni la lettura delle ricevute» | `lettura_ricevute` |
| «ricontrolla gli abbonamenti» | `aggiorna_abbonamenti` |
| «Netflix lo voglio disdire», «questo non è un abbonamento» | `segna_abbonamento` (da disdire / ignorato) |
| «disdici Netflix» o il pulsante **Disdici** | Pratiche prepara la disdetta (email o PEC) con `propose_email`, che parte solo con la conferma |

**Chi usa questi tool:**
- l'esperto **Finanze** li ha tutti;
- **Pratiche** ha `abbonamenti` e `segna_abbonamento`, per le disdette.

## File e test

**Backend**
- `alfred_agents/subscriptions.py`.
- `brain.py`: `GroqBrain.structured`.
- `tools.py`: i tool per Finanze e Pratiche.
- `routing_cues.py`: «ricevute», «quanto spendo», «cosa si rinnova».
- `skills/finanze/SKILL.md`: la procedura.
- `rest_new.py`: crea e avvia `Subscriptions`.

**Test** (`tests/test_subscriptions.py`):
- cadenze e costo al mese;
- raggruppamento delle ricevute, in cui un solo pagamento non conta come abbonamento;
- con la lettura spenta nessuna email viene letta; accesa trova l'abbonamento;
- avviso di rinnovo una volta sola, con il pulsante Disdici;
- stati «da disdire» e «ignorato».
