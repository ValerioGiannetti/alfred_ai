"""Casi di prova del router: frase dell'utente → esperti attesi (insieme vuoto = risponde Alfred).
`alt`: altre risposte accettabili (casi davvero ambigui)."""

CASES: list[dict] = [
    # --- Alfred da solo
    {"text": "Ciao Alfred!", "exp": []},
    {"text": "Grazie mille, perfetto", "exp": []},
    {"text": "Cosa sai fare?", "exp": []},
    {"text": "Cosa ricordi di me?", "exp": []},
    {"text": "Qual è la capitale dell'Australia?", "exp": []},
    {"text": "Che differenza c'è tra async e await in Python?", "exp": [], "alt": [["istruzione"]]},
    # --- concierge
    {"text": "Trovami un ristorante giapponese a Roma per stasera", "exp": ["concierge"]},
    {"text": "C'è qualche concerto jazz questo weekend in città?", "exp": ["concierge"]},
    {"text": "Prenotami un tavolo per due da Roscioli sabato alle 20", "exp": ["concierge"]},
    {"text": "Idee per una serata romantica per l'anniversario", "exp": ["concierge"]},
    {"text": "Un bar carino qui vicino per l'aperitivo?", "exp": ["concierge"]},
    # --- viaggi
    {"text": "Organizziamo un weekend a Firenze dal 12 al 14 dicembre", "exp": ["viaggi"]},
    {"text": "Cosa devo mettere in valigia per Amsterdam?", "exp": ["viaggi"]},
    {"text": "Cercami un volo Roma Barcellona per il 20 gennaio", "exp": ["viaggi"]},
    {"text": "Il mio Frecciarossa 9541 è in ritardo?", "exp": ["viaggi"]},
    {"text": "Sto tornando a casa, c'è traffico?", "exp": ["viaggi"]},
    {"text": "C'è traffico respinto sul server?", "exp": ["devops"]},
    {"text": "Fammi un itinerario di 3 giorni in Val d'Orcia", "exp": ["viaggi"]},
    {"text": "Il passaporto mi scade a marzo, posso andare a New York a febbraio?", "exp": ["viaggi"], "alt": [["pratiche"], ["viaggi", "pratiche"]]},
    # --- agenda
    {"text": "Cosa ho domani alle 10?", "exp": ["agenda"]},
    {"text": "Fissami il dentista giovedì alle 15", "exp": ["agenda"]},
    {"text": "Quando sono libero questa settimana per un'ora?", "exp": ["agenda"]},
    {"text": "Sposta la riunione di domani a venerdì", "exp": ["agenda"]},
    {"text": "Cancella l'appuntamento dal parrucchiere", "exp": ["agenda"]},
    # --- comunicazioni
    {"text": "Ho email importanti?", "exp": ["comunicazioni"]},
    {"text": "Rispondi a Marco che va bene per lunedì", "exp": ["comunicazioni"]},
    {"text": "Cosa c'è scritto nella fattura allegata all'ultima email di Enel?", "exp": ["comunicazioni"], "alt": [["pratiche"]]},
    {"text": "Quali newsletter non leggo mai?", "exp": ["comunicazioni"]},
    {"text": "Disiscrivimi dalle email di Zalando", "exp": ["comunicazioni"]},
    # --- briefing
    {"text": "Buongiorno Alfred, com'è la giornata?", "exp": ["briefing"]},
    {"text": "Dimmi le ultime notizie di oggi", "exp": ["briefing"]},
    {"text": "Com'è andata oggi?", "exp": ["briefing"]},
    {"text": "Cosa mi aspetta domani?", "exp": ["briefing"], "alt": [["agenda"]]},
    # --- nutrizionista
    {"text": "Cambia la cena di martedì, non mi piace il salmone", "exp": ["nutritionist"]},
    {"text": "Quante proteine dovrei mangiare al giorno?", "exp": ["nutritionist"]},
    {"text": "Elimina la dieta", "exp": ["nutritionist"]},
    {"text": "Come si prepara il porridge del mio piano?", "exp": ["nutritionist"]},
    {"text": "Sono intollerante al lattosio, aggiorna il piano", "exp": ["nutritionist"]},
    {"text": "Fammi un piano alimentare per perdere 3 kg", "exp": ["nutritionist"]},
    # --- personal trainer
    {"text": "Sposta l'allenamento di giovedì a venerdì", "exp": ["personal_trainer"]},
    {"text": "Come si fa lo stacco da terra?", "exp": ["personal_trainer"]},
    {"text": "Elimina il piano di allenamento", "exp": ["personal_trainer"]},
    {"text": "Ho male al ginocchio, cosa evito in palestra?", "exp": ["personal_trainer"]},
    {"text": "Fammi una scheda per la palestra 3 volte a settimana", "exp": ["personal_trainer"]},
    {"text": "Preparami dieta e allenamento: mi alleno lun mer ven alle 18", "exp": ["nutritionist", "personal_trainer"]},
    # --- cuoco
    {"text": "Cosa cucino stasera?", "exp": ["cuoco"]},
    {"text": "Ho zucchine, uova e mezza cipolla, che ci faccio?", "exp": ["cuoco"]},
    {"text": "Come uso la mozzarella che scade domani?", "exp": ["cuoco"]},
    # --- spesa
    {"text": "Aggiungi latte e uova alla spesa", "exp": ["spesa"]},
    {"text": "Cosa c'è in frigo?", "exp": ["spesa"]},
    {"text": "Fammi la spesa per la settimana dal piano", "exp": ["spesa"]},
    {"text": "Ho finito il caffè", "exp": ["spesa"]},
    # --- casa
    {"text": "Ricordami la revisione della caldaia a ottobre", "exp": ["casa"]},
    {"text": "Ho pulito i filtri del condizionatore", "exp": ["casa"]},
    {"text": "Cosa c'è da fare in casa questo mese?", "exp": ["casa"]},
    # --- finanze
    {"text": "Quanto ho speso questo mese?", "exp": ["finanze"]},
    {"text": "Che abbonamenti ho attivi?", "exp": ["finanze"]},
    {"text": "Quanto ho speso al ristorante a novembre?", "exp": ["finanze"]},
    {"text": "Cosa devo pagare questa settimana?", "exp": ["finanze"], "alt": [["finanze", "casa"]]},
    # --- business
    {"text": "Vorrei aprire un'attività di noleggio bici elettriche, secondo te funziona?", "exp": ["business"]},
    {"text": "Fammi un'analisi dei concorrenti per un'app di ricette per celiaci", "exp": ["business"]},
    {"text": "Quanto mi serve per partire con un e-commerce di caffè?", "exp": ["business"]},
    {"text": "Analizza il contratto d'affitto del locale che ho messo su Drive", "exp": ["pratiche"], "alt": [["pratiche", "business"]]},
    # --- pratiche
    {"text": "Come si disdice il contratto della palestra?", "exp": ["pratiche"]},
    {"text": "Che documenti servono per rinnovare la carta d'identità?", "exp": ["pratiche"]},
    {"text": "Scrivimi un reclamo per Vodafone, mi hanno addebitato 20 euro in più", "exp": ["pratiche"]},
    {"text": "Entro quando va pagato il bollo auto?", "exp": ["pratiche"]},
    {"text": "Ho diritto al rimborso se il volo è in ritardo di 4 ore?", "exp": ["pratiche"], "alt": [["viaggi"]]},
    {"text": "Spiegami questa bolletta del gas, è altissima", "exp": ["pratiche"], "alt": [["pratiche", "comunicazioni"]]},
    # --- istruzione
    {"text": "Voglio imparare Flutter, da dove parto?", "exp": ["istruzione"]},
    {"text": "Ripassiamo l'inglese", "exp": ["istruzione"]},
    {"text": "Mio figlio non capisce le frazioni, mi aiuti?", "exp": ["istruzione"]},
    {"text": "Spiegami le closure in Dart con un esempio", "exp": ["istruzione"], "alt": [[]]},
    {"text": "Fammi il quiz di oggi", "exp": ["istruzione"]},
    # --- ricerche approfondite (le avvia Alfred)
    {"text": "Fai una ricerca approfondita sulle pompe di calore e salvala sul server", "exp": [], "alt": [["istruzione"]]},
    {"text": "Preparami un rapporto dettagliato sui bonus per la casa del 2027", "exp": [], "alt": [["pratiche"]]},
    {"text": "Fai una ricerca approfondita nel deep web (banche dati e siti esplorati) su: integratori di magnesio", "exp": [], "alt": [["istruzione"]]},
    # --- meccanica
    {"text": "Quanto si inflette un tubo d'acciaio di 3 metri con 200 kg al centro?", "exp": ["meccanica"]},
    {"text": "Calcola la tensione tangenziale in un albero da 25 mm con 120 Nm", "exp": ["meccanica"]},
    # --- elettrica, informatica, biochimica
    {"text": "Che condensatore mi serve per un passa basso RC a 500 Hz con 10k?", "exp": ["elettrica"]},
    {"text": "Quanta corrente assorbe in media il sensore se dorme 59 secondi a 5 µA e lavora 1 secondo a 30 mA?",
     "exp": ["elettrica"]},
    {"text": "Ottimizza questa funzione Python che ordina i clienti per spesa", "exp": ["informatica"]},
    {"text": "Questa query su PostgreSQL ci mette 4 secondi: come la miglioro?", "exp": ["informatica"]},
    {"text": "Quanti mg di glucosio pesare per 250 mL a 5 mM?", "exp": ["biochimica"]},
    {"text": "Che pH ha un tampone fosfato con 60 mM di base e 40 mM di acido?", "exp": ["biochimica"]},
    {"text": "Avvia una missione di scoperta sulla staffa con un carico di 400 N", "exp": ["officina"]},
    # --- officina
    {"text": "Disegnami lo schema elettrico della stazione meteo", "exp": ["officina"]},
    {"text": "Voglio costruire un bracciale con sensori da collegare a Health Connect", "exp": ["officina"]},
    {"text": "Che sensore uso per misurare il battito con un ESP32?", "exp": ["officina"], "alt": [[]]},
    {"text": "Scrivimi il firmware del bracciale per mandare il battito via Bluetooth", "exp": ["officina"]},
    {"text": "Ho saldato il sensore, qual è il prossimo passo del progetto?", "exp": ["officina"]},
    {"text": "Spiegami la legge di Ohm, la devo studiare", "exp": ["istruzione"], "alt": [[]]},
    # --- devops
    {"text": "Com'è il server?", "exp": ["devops"]},
    {"text": "Ci sono PR da revisionare?", "exp": ["devops"]},
    {"text": "Perché practiko-api è giù?", "exp": ["devops"]},
    {"text": "Quanto spazio libero c'è sul disco?", "exp": ["devops"]},
    {"text": "Riavvia il container di practiko", "exp": ["devops"]},
    {"text": "Chi sta attaccando il server stanotte?", "exp": ["devops"]},
    # --- combinazioni
    {"text": "Prenota il ristorante per sabato e mettilo in agenda", "exp": ["concierge", "agenda"]},
    {"text": "Trova un'ora libera e scrivi a Luca per proporgliela", "exp": ["agenda", "comunicazioni"]},
    {"text": "Devo chiamare il tecnico della caldaia, quando sono libero?", "exp": ["casa", "agenda"], "alt": [["agenda"]]},
    {"text": "Domani pomeriggio lavoro al bracciale, mettilo in agenda", "exp": ["agenda"], "alt": [["officina", "agenda"]]},
    {"text": "Metti in agenda tre sessioni di studio di Flutter a settimana", "exp": ["istruzione"], "alt": [["agenda"], ["istruzione", "agenda"]]},
]
