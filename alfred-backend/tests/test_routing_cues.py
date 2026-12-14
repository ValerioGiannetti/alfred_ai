"""Rete di sicurezza del router per ogni dominio (routing_cues.py) e smistamento per significato (semantic_router.py).

Le parole chiave valgono solo quando il router non ha scelto nessuno: ogni esperto ha frasi che DEVONO arrivargli
e frasi che NON devono (falsi allarmi).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest

from alfred_agents.brain import Assignment, Route
from alfred_agents.routing_cues import CUES, domain_guard, matches
from alfred_agents.semantic_router import NONE, Example, SemanticRouter, decide, skill_examples
from alfred_agents.skills import SkillRegistry

ROOT = Path(__file__).resolve().parent.parent
REG = SkillRegistry(ROOT / "skills")
EXPERTS = set(REG.experts)

POSITIVE = {
    "agenda": ["cosa ho in calendario domani?", "fissami un appuntamento dal dentista giovedì",
               "quando sono libera questa settimana?"],
    "comunicazioni": ["ho mail nuove?", "cosa dice l'allegato del preventivo?", "rispondi a Marco che va bene"],
    "briefing": ["ultime notizie di economia", "com'è la giornata?"],
    "nutritionist": ["ho mangiato una pizza ieri sera", "quante proteine mi servono?", "cambia la dieta"],
    "personal_trainer": ["oggi niente palestra", "come si fa lo squat?", "esercizi per gambe a casa"],
    "cuoco": ["cosa cucino stasera?", "ho zucchine e uova, che ci faccio con le zucchine?"],
    "spesa": ["aggiungi il latte alla lista della spesa", "cosa c'è in frigo?"],
    "casa": ["ricordami la revisione della caldaia", "ho pulito i filtri del condizionatore"],
    "finanze": ["quanto ho speso questo mese?", "che abbonamenti ho attivi?", "cosa devo pagare?"],
    "pratiche": ["come si disdice il contratto della palestra?", "spiegami questa bolletta", "mi serve l'ISEE"],
    "concierge": ["trovami un ristorante giapponese", "prenota un tavolo per due", "cosa facciamo stasera?"],
    "viaggi": ["organizziamo un weekend a Firenze", "cercami un volo per Barcellona", "cosa metto in valigia?"],
    "istruzione": ["ripassiamo l'inglese", "mio figlio ha i compiti di matematica", "insegnami le closure"],
    "meccanica": ["quanto si inflette questa trave?", "verifica dei bulloni della staffa"],
    "elettrica": ["che resistenza metto per un LED a 5 V?", "quanto dura una batteria da 300 mAh?"],
    "informatica": ["rivedi questa funzione Python", "qual è l'algoritmo migliore per i duplicati?"],
    "biochimica": ["preparami un tampone Tris a pH 7,5", "calcola la Tm di questo primer"],
    "devops": ["Quali container si sono fermati?", "il backend è giù?", "guarda i log di caddy",
               "com'è il server?", "quanto spazio su disco resta?", "ci sono pull request da revisionare?",
               "il deploy è andato?", "quando scade il certificato https?"],
}

NEGATIVE = [
    "che tempo fa domani?", "ciao Alfred", "grazie mille", "chi era Garibaldi?", "cos'è un mosfet?",
    "fammi un rapporto sui bonus casa e salvalo sul server", "fai una ricerca approfondita sulle auto elettriche",
    "leggi https://example.com/articolo", "cercami su github una libreria per i grafici",
    "mi serve il certificato medico",
    "devo fare gli esami del sangue", "facciamo l'albero di Natale",
]


@pytest.mark.parametrize("expert", sorted(POSITIVE))
def test_ogni_dominio_ha_le_sue_parole(expert):
    for q in POSITIVE[expert]:
        got = matches(q, EXPERTS)
        assert expert in got, f"{q!r} → {got} (atteso {expert})"


def test_tutti_gli_esperti_hanno_una_voce_nella_tabella():
    # l'Officina ha già la sua rete (project_guard) con PROJECT_CUE / BUILD_CUE
    assert EXPERTS - {"officina"} <= set(CUES), sorted(EXPERTS - set(CUES) - {"officina"})


@pytest.mark.parametrize("q", NEGATIVE)
def test_niente_falsi_allarmi(q):
    assert matches(q, EXPERTS) == [], q


def _r(*names):
    return Route(assignments=[Assignment(expert=n, task="x") for n in names])


def test_si_applica_solo_se_il_router_non_ha_scelto_nessuno():
    out = domain_guard("quanto ho speso questo mese?", _r(), EXPERTS)
    assert [a.expert for a in out.assignments] == ["finanze"]
    assert out.assignments[0].task == "quanto ho speso questo mese?"
    # il router ha scelto: resta la sua decisione
    assert [a.expert for a in domain_guard("quanto ho speso al ristorante?", _r("finanze"), EXPERTS).assignments] \
        == ["finanze"]


def test_due_domini_nella_stessa_frase_in_ordine():
    out = domain_guard("prenota un tavolo al ristorante e mettilo in agenda", _r(), EXPERTS)
    assert [a.expert for a in out.assignments] == ["concierge", "agenda"]


def test_incidente_sul_server_aggiunge_devops_accanto_agli_altri():
    out = domain_guard("il container di alfred si è fermato, avvisa via email", _r("comunicazioni"), EXPERTS)
    assert [a.expert for a in out.assignments] == ["comunicazioni", "devops"]
    assert len(domain_guard("docker fermato?", _r("agenda", "comunicazioni", "casa"), EXPERTS).assignments) == 3
    # un docker compose per un progetto resta all'Officina
    assert [a.expert for a in domain_guard("scrivimi un docker compose per il progetto", _r("officina"),
                                           EXPERTS).assignments] == ["officina"]


def test_esperto_non_registrato_ignorato():
    assert domain_guard("container fermati?", _r(), {"officina"}).assignments == []


# --------------------------------------------------------------------------- per significato
def _bag(texts):
    """Embedding finto: parole (radici di 5 lettere) → vettore; basta per provare la logica di decisione."""
    out = []
    for t in texts:
        v = np.zeros(512, dtype=np.float32)
        for w in re.findall(r"[a-zà-ù]+", t.lower()):
            v[hash(w[:5]) % 512] += 1
        out.append(v.tolist())
    return out


async def _embed(texts):
    return _bag(texts)


def test_esempi_della_skill_di_alfred():
    ex = skill_examples(ROOT / "skills" / "alfred" / "SKILL.md", EXPERTS)
    names = {e.expert for e in ex}
    assert {"devops", "agenda", "finanze", "comunicazioni"} <= names
    assert NONE in names        # "nessuno (rispondi tu…)"
    assert any(e.expert == "devops" and "server" in e.text for e in ex)


def test_decisione_soglia_e_margine():
    ex = [Example("il sito non si apre", "devops"), Example("ciao come stai", NONE),
          Example("quanto ho speso", "finanze")]
    assert decide(ex, np.array([0.80, 0.30, 0.20]), 0.62, 0.06).experts == ["devops"]
    assert decide(ex, np.array([0.55, 0.30, 0.20]), 0.62, 0.06) is None          # troppo lontano
    assert decide(ex, np.array([0.70, 0.67, 0.20]), 0.62, 0.06) is None          # somiglia anche a un saluto
    two = decide(ex, np.array([0.80, 0.10, 0.79]), 0.62, 0.06)
    assert two.experts == ["devops", "finanze"]                                   # quasi alla pari: entrambi


async def test_router_per_significato_impara_subito(tmp_path):
    skill = tmp_path / "SKILL.md"
    skill.write_text('  - devops: "com\'è il server?", "perché il backend è giù?"\n'
                     '  - nessuno (rispondi tu): "ciao come stai", "che giorno è oggi"\n', encoding="utf-8")
    seed, learned = tmp_path / "seed.jsonl", tmp_path / "learned.jsonl"
    seed.write_text(json.dumps({"text": "grazie mille davvero", "experts": []}) + "\n", encoding="utf-8")
    sr = SemanticRouter(_embed, {"devops", "finanze"}, skill, seed, learned, threshold=0.6, margin=0.05)
    m = await sr.match("perché il backend è giù stamattina?")
    assert m is not None and m.experts == ["devops"]
    assert await sr.match("ciao come stai oggi") is None
    assert await sr.match("le uscite del conto") is None
    # un ingaggio di Alfred scrive l'esempio: il file cambia e la frase vale già dal messaggio dopo
    learned.write_text(json.dumps({"text": "le uscite del conto di novembre", "experts": ["finanze"]}) + "\n",
                       encoding="utf-8")
    m = await sr.match("le uscite del conto")
    assert m is not None and m.experts == ["finanze"]


async def test_embedding_che_fallisce_non_blocca(tmp_path):
    async def broken(texts):
        raise RuntimeError("modello non scaricato")
    sr = SemanticRouter(broken, {"devops"}, tmp_path / "x.md", tmp_path / "s", tmp_path / "l")
    assert await sr.match("il server è giù") is None
