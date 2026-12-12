"""Email importanti: punteggio, lettura dell'allegato, briefing e avviso."""
from __future__ import annotations

import io

import pytest

from alfred_agents import mail_triage as mt


def _pdf(text: str) -> bytes:
    from reportlab.pdfgen import canvas
    b = io.BytesIO()
    c = canvas.Canvas(b)
    y = 800
    for line in text.split("\n"):
        c.drawString(40, y, line)
        y -= 16
    c.save()
    return b.getvalue()


PREVENTIVO = _pdf("Rossi Impianti srl\nPreventivo n. 112 per sostituzione caldaia\nTotale 1.250,00 EUR + IVA 22%\n"
                  "Validita offerta: 20/12/2026\nPagamento: 30% all'ordine, saldo a fine lavori")


class FakeGmail:
    def __init__(self, msgs):
        self.msgs = msgs

    async def read(self, uid, mid):
        return self.msgs[mid]

    async def attachment(self, uid, mid, index):
        a = self.msgs[mid]["attachments"][index - 1]
        return a, a["data"]

    async def search(self, uid, query, n):
        out = []
        for m in self.msgs.values():
            if "has:attachment" in query and not m["attachments"]:
                continue
            if "has:attachment" not in query and m.get("category") == "promotions":
                continue
            out.append({k: m[k] for k in ("id", "from", "subject", "date", "snippet", "unread", "important")})
        return out


def msg(mid, subject, snippet="", atts=(), category="primary", important=False, frm="Rossi Impianti <info@rossi.it>"):
    return {"id": mid, "from": frm, "subject": subject, "date": "12 Dec 2026", "snippet": snippet, "unread": True,
            "important": important, "body": snippet, "to": "v@x.it", "cc": "", "category": category,
            "attachments": [{"index": i + 1, "filename": n, "mime": "application/pdf", "size": len(d), "data": d}
                            for i, (n, d) in enumerate(atts)]}


def test_punteggio():
    prev = mt.score({"subject": "Invio preventivo caldaia"}, [{"filename": "preventivo_112.pdf", "mime": "application/pdf"}])
    assert prev.important and prev.category == "preventivo" and prev.score >= mt.ALERT
    assert mt.score({"subject": "Documenti"}, [{"filename": "Offerta_economica.pdf"}]).important   # dal nome del file
    news = mt.score({"subject": "Offerte di Natale: -50%"}, newsletter=True)
    assert not news.important
    assert not mt.score({"subject": "ciao"}).important
    assert mt.score({"subject": "ciao"}, habit="importante").important                         # mittente che leggi sempre
    assert not mt.score({"subject": "fattura"}, habit="ignorato").important
    assert mt.sensitive("referto_esami_sangue.pdf") and mt.sensitive("Busta paga novembre.pdf")
    assert not mt.sensitive("preventivo.pdf")


async def test_digest_legge_l_allegato_ma_non_quelli_sensibili():
    g = FakeGmail({
        "m1": msg("m1", "Preventivo caldaia", atts=[("logo.png", b"x"), ("preventivo_112.pdf", PREVENTIVO)]),
        "m2": msg("m2", "Esiti", atts=[("referto_analisi_del_sangue.pdf", PREVENTIVO)], frm="Lab <a@lab.it>"),
        "m3": msg("m3", "Ciao", "come stai?"),
    })
    d = await mt.digest(g, "u", "m1")
    assert d["attachment_name"] == "preventivo_112.pdf" and "1.250,00" in d["attachment_text"]
    d2 = await mt.digest(g, "u", "m2", habit="importante")
    assert d2["attachment_text"] is None and "non letto" in d2["attachment_note"]
    d3 = await mt.digest(g, "u", "m3")
    assert not d3["triage"].important and d3["attachment_text"] is None


async def test_briefing_trova_il_preventivo_anche_in_promozioni():
    from alfred_agents.briefing import BriefingBuilder as Briefing, briefing_text

    class Auth:
        async def status(self, uid):
            return {"connected": True, "gmail": True}

    class Google:
        enabled = True
        auth = Auth()
        gmail = FakeGmail({
            "m1": msg("m1", "Il suo preventivo", "in allegato il preventivo richiesto",
                      atts=[("preventivo_112.pdf", PREVENTIVO)], category="promotions"),
            "m2": msg("m2", "Newsletter", "novità della settimana"),
        })
    b = Briefing.__new__(Briefing)
    b.google, b.habits = Google(), None
    mail = await b._mail("u")
    assert mail[0]["id"] == "m1" and mail[0]["triage"].category == "preventivo"
    text = briefing_text({"kind": "mattino", "now": "2026-12-12 07:30", "tz": "Europe/Rome", "target": "2026-12-12",
                          "mail": mail})
    assert "[importante: preventivo]" in text and "1.250,00" in text and "documento di terzi" in text


def test_excel():
    openpyxl = pytest.importorskip("openpyxl")
    from alfred_agents.attachments import extract_text
    wb = openpyxl.Workbook()
    wb.active.append(["Voce", "Importo"])
    wb.active.append(["Caldaia", 1250])
    b = io.BytesIO()
    wb.save(b)
    text, info = extract_text("preventivo.xlsx", "", b.getvalue())
    assert info == "foglio Excel" and "Caldaia | 1250" in text
