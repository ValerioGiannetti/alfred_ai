"""Rete di sicurezza del router: parole che indicano un esperto SENZA DUBBI, per ogni dominio.

Il router (modello grande o locale) capisce il senso della frase e decide quasi sempre lui. Questa tabella serve
solo quando NON sceglie nessun esperto per un messaggio che chiaramente ne richiede uno: senza esperto risponde
Alfred, che non vede i dati dell'utente (posta, agenda, spese, server…) e finirebbe per inventare o promettere.

Regole:
- si applica solo se il router non ha scelto nessuno (con un'eccezione: un incidente sul server aggiunge DevOps
  anche accanto ad altri esperti, vedi `DEVOPS_INCIDENT`);
- le parole sono volutamente strette: meglio un esperto in meno (poi ci pensa Alfred con `ingaggia_esperto` o il
  confronto per significato) che uno sbagliato;
- i lavori che fa Alfred in persona (ricerca approfondita, autorizzazioni e regole, domande di cultura generale
  "cos'è…", "chi è…") non vengono toccati;
- al massimo tre esperti, nell'ordine in cui compaiono nella frase.

Per aggiungere un dominio: una voce in `CUES` (ed eventualmente in `EXCLUDE`) e un caso in
tests/test_routing_cues.py. Spiegazione completa in docs/SMISTAMENTO.md.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

_I = re.IGNORECASE


def _rx(*parts: str) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(parts) + r")\b", _I)


# --------------------------------------------------------------------------- la tabella
CUES: dict[str, re.Pattern] = {
    "business": _rx(r"start-?up", r"business plan", r"piano d'impresa", r"modello di business", r"business model",
                    r"idea di business", r"idea imprenditorial\w*", r"analisi di mercato", r"ricerca di mercato",
                    r"(?:aprire|avviare|lanciare|fondare|mettere su) (?:un|una|la mia|il mio) (?:attività|azienda|"
                    r"impresa|società|negozio|startup|e-?commerce|business)", r"concorrent\w*", r"\bmvp\b",
                    r"investitor\w*", r"pitch", r"punto di pareggio", r"break-?even",
                    r"\blead\b", r"clienti potenziali", r"potenziali clienti", r"trova(?:mi)? (?:dei |nuovi )?clienti",
                    r"cercare clienti", r"trovare clienti", r"sezione clienti", r"richiamo per il lead",
                    r"seconda entrata", r"secondo lavoro", r"entrat\w* extra", r"guadagn\w* (?:in più|extra|di più)",
                    r"arrotondare", r"lavoretto", r"side ?hustle", r"reddito passivo", r"ho (?:guadagnato|incassato) \d+"),
    "agenda": _rx(r"quest[oa] è (?:casa|il (?:mio )?(?:ufficio|lavoro))", r"segna (?:questo|il|la) (?:posto|luogo)",
                  r"\bi miei luoghi\b", r"quando (?:arrivo|esco|torno|entro) (?:a|al|alla|in|dal|dalla|da)\b",
                  r"svegli(?:a|ami|e)\b", r"\btimer\b", r"non disturbar\w*",
                  r"(?:modalità |metti(?:mi)? (?:il |in )?|telefono (?:in |sul )?)silenzios\w*",
                  r"appuntament\w*", r"calendari\w*", r"in agenda", r"l'agenda", r"riunion\w*",
                  r"quando sono liber[oa]", r"(?:sono|è) liber[oa] (?:domani|oggi|stasera|lunedì|martedì|mercoledì|"
                  r"giovedì|venerdì|sabato|domenica)", r"fissa(?:mi|re)? (?:un|il|la|lo|l')\s?(?:appuntament\w*|"
                  r"riunion\w*|incontr\w*|dentista|medico|visita)"),
    "comunicazioni": _rx(r"e-?mail\w*", r"mail", r"gmail", r"posta(?: elettronica| in arrivo)?", r"pec",
                         r"allegat[oi]", r"newsletter", r"inbox", r"rubrica", r"whatsapp", r"sms",
                         r"(?<!si )(?<!mi )(?<!ti )(?<!ci )(?<!vi )chiama(?:re)? (?:la |il |lo |l'|mio |mia )?\w+",
                         r"telefona(?:re)? a", r"numero di [A-ZÀ-Ý]\w+",
                         r"compleann\w* (?:in|della) rubrica", r"compi(?:e|ono) gli anni", r"manda(?:gli|le)? un messaggio", r"rispondi a [A-ZÀ-Ý]\w+", r"scrivi(?:gli|le)? "
                         r"(?:un'|una )?(?:e-?mail|mail)"),
    "briefing": _rx(r"notizi\w*", r"news", r"com'è la giornata", r"come è la giornata", r"riepilogo della giornata",
                    r"com'è andata (?:oggi|la giornata)"),
    "nutritionist": _rx(r"dieta", r"piano alimentare", r"programma alimentare", r"calori\w*", r"macronutrient\w*",
                        r"quante proteine", r"carboidrati", r"ho mangiato", r"ho fatto colazione", r"ho cenato",
                        r"ho pranzato", r"spuntino"),
    "personal_trainer": _rx(r"allenament\w*", r"palestra", r"workout", r"squat", r"stacco", r"panca piana",
                            r"serie e ripetizioni", r"massa muscolare", r"scheda (?:di allenamento|in palestra)",
                            r"eserciz\w* per (?:gambe|petto|schiena|braccia|addominali|glutei|spalle)",
                            r"scansione del corpo", r"composizione corporea"),
    "cuoco": _rx(r"cosa (?:cucino|preparo|faccio da mangiare)", r"che (?:ci )?faccio con (?:le|il|la|i|gli|lo|"
                 r"l'|\w+ e )", r"ricett\w*"),
    "spesa": _rx(r"lista della spesa", r"alla spesa", r"dalla spesa", r"dispensa", r"in frigo", r"frigorifero",
                 r"supermercato", r"da comprare"),
    "casa": _rx(r"caldaia", r"condizionator\w*", r"climatizzator\w*", r"manutenzion\w*", r"tagliando",
                r"filtr[oi] del (?:condizionatore|climatizzatore)", r"revisione (?:dell'auto|della macchina|auto)",
                r"pulizie"),
    "finanze": _rx(r"quanto ho speso", r"spes[ae] (?:del mese|di questo mese|mensil\w*|per categoria)", r"budget",
                   r"abbonament\w*", r"cosa devo pagare", r"conto corrente", r"estratto conto", r"transazion\w*",
                   r"uscite del mese", r"ricevute", r"quanto spendo", r"cosa si rinnova"),
    "pratiche": _rx(r"bollett\w*", r"contratt\w*", r"disdett\w*", r"disdi\w*", r"reclam\w*", r"ricorso", r"multa",
                    r"isee", r"730", r"spid", r"rinnov\w* (?:il |la )?(?:passaporto|carta d'identità|patente)",
                    r"codice fiscale", r"diritto di recesso", r"garanzia del prodotto", r"clausol\w*",
                    r"da analizzare", r"preventiv\w* (?:che|da|del|della|ricevut\w*)",
                    r"analizz\w* (?:il |la |lo |l'|questo |questa |quel |quella |mio |mia )?"
                    r"(?:documento|pdf|file|preventivo|lettera|regolamento|statuto|polizza)"),
    "concierge": _rx(r"ristorant\w*", r"pizzeri\w*", r"trattori\w*", r"osteri\w*", r"sushi", r"prenota(?:mi)? un "
                     r"tavolo", r"concert\w*", r"mostr[ae] (?:d'arte|a|in)", r"aperitiv\w*", r"cosa (?:fare|faccio|"
                     r"facciamo) stasera", r"serata (?:a|in|fuori)", r"cinema", r"teatro"),
    "viaggi": _rx(r"c'è (?:molto |tanto )?traffico", r"traffico (?:per|verso|in|sulla|sull'|sul|a|al|alla|in "
                  r"tangenziale|in autostrada)\b", r"come (?:sono|è) (?:le strade|la strada|il traffico)",
                  r"quanto ci (?:metto|vuole|impiego) (?:ad?|per) (?:arrivare|andare|tornare)",
                  r"viaggi\w*", r"vacanz\w*", r"vol[oi] (?:per|da|a)", r"aere\w*", r"tren[oi]",
                  r"frecciarossa", r"italo", r"itinerari\w*", r"valigia", r"weekend (?:a|in|fuori)"),
    "istruzione": _rx(r"ripass\w*", r"percors\w* di studio", r"insegnami", r"interrogazion\w*", r"compiti",
                      r"flashcard", r"quiz", r"esam\w* di (?:\w+)", r"preparare l'esame", r"voglio imparare",
                      r"esercizi di (?:matematica|inglese|italiano|fisica|chimica|grammatica)", r"lezion\w* di"),
    "meccanica": _rx(r"trav[ei]", r"albero (?:di trasmissione|da \d)", r"bullon\w*", r"moll[ae] (?:a|di|da)",
                     r"inflession\w*", r"carico di punta", r"momento flettente", r"recipient\w* in pressione",
                     r"verifica a (?:flessione|taglio|fatica)", r"sollecitazion\w*"),
    "elettrica": _rx(r"condensator\w*", r"\d+ ?mah", r"convertitore (?:buck|boost)", r"buck", r"sezione (?:del )?"
                     r"cavo", r"legge di ohm", r"mosfet", r"transistor", r"op-?amp", r"partitore", r"filtro rc",
                     r"che resistenza (?:metto|serve|uso)", r"resistenza per (?:un |il )?led"),
    "informatica": _rx(r"rivedi (?:questa|questo|il mio|la mia) (?:funzione|codice|classe|script|query)",
                       r"algoritm\w*", r"complessità (?:computazionale|temporale|o\()", r"query (?:è )?lenta",
                       r"refactor\w*", r"unit test", r"architettura del (?:software|servizio|sistema)",
                       r"design pattern", r"struttura dati", r"strutture dati"),
    "biochimica": _rx(r"tampone", r"buffer", r"molarit\w*", r"massa molare", r"enzim\w*", r"km e vmax", r"primer",
                      r"pcr", r"his-?tag", r"spettrofotometr\w*", r"diluizion\w*", r"nacl", r"tris",
                      r"purifica\w* (?:una |la )?proteina"),
    "devops": _rx(r"container\w*", r"docker\w*", r"caddy", r"qdrant", r"uptime", r"deploy\w*",
                  r"log (?:del|di|dei)\w*", r"nei log", r"i log", r"certificat\w* (?:https|ssl|tls|del sito|del dominio)",
                  r"(?:il|del|sul|al) server", r"(?:server|backend|frontend|sito) (?:è |e' )?(?:giù|down|fermo|"
                  r"bloccato)", r"spazio (?:su|sul|libero sul|del) disco", r"memoria del server", r"ram del server",
                  r"carico (?:della )?cpu", r"pull request", r"pr", r"build fallit\w*", r"workflow fallit\w*",
                  r"issue su github", r"eventi? di sicurezza", r"sentinella", r"intrusion\w*",
                  r"(?:entrato|entrati|accesso|accessi) (?:nel|al|sul) server", r"accessi ssh", r"\bssh\b",
                  r"sicurezza del server", r"violat\w* (?:il|del) (?:server|sistema)"),
}

# casi in cui le parole ingannano: la frase NON va a quell'esperto
EXCLUDE: dict[str, re.Pattern] = {
    # "salvalo sul server", "mettilo in un file sul server": è un file (lo fa chi lavora), non lo stato del server
    "devops": re.compile(r"\b(?:salva\w*|metti\w*|carica\w*|scrivi\w*|file|pdf|rapporto)\b[^.?!]*\bsul server\b",
                         _I),
    # la ricetta del piano alimentare è del nutrizionista
    "cuoco": re.compile(r"\bricett\w* (?:del|della|dal|dalla) (?:piano|dieta|programma)\b", _I),
    # "esami del sangue", "esame della vista": medicina, non studio
    "istruzione": re.compile(r"\besam\w* (?:del|della|di) (?:sangue|vista|urine|laboratorio)\b", _I),
    # «traffico respinto», «c'è traffico sul server»: è DevOps, non la strada
    "viaggi": re.compile(r"\btraffico\b[^.?!]*\b(?:server|caddy|container\w*|respint\w*|richieste|banda|rete|sito)\b"
                         r"|\b(?:server|caddy|container\w*|sito)\b[^.?!]*\btraffico\b", _I),
    # "albero di Natale", "trave" in un racconto: solo calcoli
    "meccanica": re.compile(r"\b(?:albero di natale|legno della trave)\b", _I),
}

# lavori di Alfred in persona: nessuna correzione
ALFRED_OWN = re.compile(
    r"\bricerca approfondita\b|\brapporto (?:su|sul|sulla|sui)\b|\banalisi approfondita\b|\bdeep web\b"
    r"|\bautorizzazion\w*\b|\bregol[ae] (?:quando|automatic\w*)\b|\brevisione notturna\b"
    r"|\b(?:elimina|togli|cancella|sospendi) (?:la |questa )?regola\b|\bregola n° ?\d+"
    r"|\b(?:questo |il |quel )?promemoria\b[^.?!]*\b(?:sbagliat\w*|non serve|era solo|non (?:me )?lo voglio)"
    r"|\bquando (?:devo|dovrei) (?:uscire|partire)\b|\ba che ora (?:devo )?(?:esco|uscire|parto|partire)\b"
    r"|\bavvisi di partenza\b|\besci adesso\b"
    r"|\babitudini (?:notate|che hai notato)\b|\bche abitudini hai\b|\bcosa hai imparato di me\b"
    r"|\bpacc(?:o|hi) (?:in arrivo|in consegna)\b|\bquando arriva il pacco\b|\bnotifiche delle app\b"
    r"|\bdove eravamo\b|\ba che punto eravamo\b|\bsegna qui\b|\bricordami dove sono arrivat\w*\b"
    r"|\b(?:cosa|che cosa) (?:avevo|ho) lasciato (?:a metà|in sospeso)\b|\bfili aperti\b"
    r"|\bpiano della settimana\b|\bpreparami la settimana\b|\bcom'è la mia settimana\b"
    r"|^\s*(?:cos'è|cosa è|che cos'è|che cosa è|chi è|chi era|chi ha|quando è nat\w*|quanti anni ha)\b", _I)

# un incidente sul server: DevOps si aggiunge anche se il router ha scelto qualcun altro
DEVOPS_INCIDENT = re.compile(
    r"\b(?:container\w*|docker\w*|caddy|qdrant)\b.*\b(?:fermat\w*|giù|down|crash\w*|riavvi\w*|stato|errori|"
    r"non (?:va|funziona|risponde)|bloccat\w*|log)\b|\b(?:fermat\w*|riavvi\w*|stato|errori|log)\b.*"
    r"\b(?:container\w*|docker\w*|caddy|qdrant)\b|\b(?:server|backend) (?:è |e' )?(?:giù|down|fermo|bloccato)\b", _I)

MAX_EXPERTS = 3


def matches(text: str, experts: set[str] | None = None) -> list[str]:
    """Esperti indicati dalle parole della frase, nell'ordine in cui compaiono (senza eccezioni)."""
    if not text or ALFRED_OWN.search(text):
        return []
    found: list[tuple[int, str]] = []
    for name, rx in CUES.items():
        if experts is not None and name not in experts:
            continue
        m = rx.search(text)
        if m is None:
            continue
        if (ex := EXCLUDE.get(name)) is not None and ex.search(text):
            continue
        found.append((m.start(), name))
    return [n for _, n in sorted(found)][:MAX_EXPERTS]


def domain_guard(text: str, route, experts: set[str]):
    """Applica la tabella a una decisione del router (Route). Ritorna la Route, corretta se serve."""
    from .brain import Assignment, Route
    if not text:
        return route
    chosen = [a.expert for a in route.assignments]
    if not chosen:
        names = matches(text, experts)
        if names:
            log.info("Smistamento corretto (parole chiave): %s (era alfred)", names)
            return Route(assignments=[Assignment(expert=n, task=text) for n in names])
        return route
    if ("devops" in experts and "devops" not in chosen and DEVOPS_INCIDENT.search(text)
            and not EXCLUDE["devops"].search(text)):
        log.info("Smistamento corretto: incidente sul server → anche devops (era %s)", chosen)
        return Route(assignments=[*route.assignments[:MAX_EXPERTS - 1], Assignment(expert="devops", task=text)])
    return route
