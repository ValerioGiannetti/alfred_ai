"""PDF di un piano di business (business_plans.py), generato al volo: niente file salvati sul server.

Copertina con titolo, versione, data e le tre cifre chiave (cassa necessaria, rientro, pareggio), poi la sintesi e
le tabelle (ipotesi, metriche, mese per mese, scenari) ricalcolate dal codice. Riusa font, stili e conversione del
markdown dei PDF dello Studio (study_pdf.py), così tabelle, grassetto e accenti escono uguali.
"""
from __future__ import annotations

import html
import io

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .business import _eur
from .business_plans import NOTE, assumptions_of, created_at, key_numbers, tables_md
from .study_pdf import GREY, LINE, ORANGE, SOFT, _fonts, _styles, markdown


def file_name(r: dict) -> str:
    from .project_files import slug
    return f"piano-{slug(r['title'], 'business')}-v{r['version']}.pdf"


def build(r: dict) -> bytes:
    f = _fonts()
    st = _styles(f)
    a = assumptions_of(r)
    k = key_numbers(a)
    when = created_at(r)
    title = r["title"]
    story: list = [Spacer(1, 50 * mm), Paragraph(html.escape(title), st["title"]),
                   Paragraph(f"Piano di business · versione {r['version']} · {when:%d/%m/%Y}", st["subtitle"]),
                   Spacer(1, 14 * mm)]
    unit = "clienti" if a.subscription else "unità"
    figures = [("Cassa necessaria", _eur(k["cassa_necessaria"])),
               ("Rientro", f"mese {k['mese_rientro']}" if k["mese_rientro"] else f"oltre {a.months} mesi"),
               ("Pareggio", f"{k['pareggio']:g} {unit}/mese" if k["pareggio"] is not None else "nessuno")]
    box = Table([[Paragraph(f'<font size="9" color="#6B6B6B">{html.escape(n)}</font>', st["cell"]) for n, _ in figures],
                 [Paragraph(f"<b>{html.escape(v)}</b>", st["h2"]) for _, v in figures]],
                colWidths=[56 * mm] * 3)
    box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT), ("LINEABOVE", (0, 0), (-1, 0), 3, ORANGE),
                             ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("TOPPADDING", (0, 0), (-1, -1), 6),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("GRID", (0, 0), (-1, -1), 0.5, LINE)]))
    story += [box, Spacer(1, 10 * mm), Paragraph(html.escape(NOTE), st["small"]), PageBreak(),
              Paragraph("Sintesi", st["h1"])]
    story += markdown(r["summary"], st)
    story += [Spacer(1, 4 * mm)] + markdown(tables_md(a), st)

    buf = io.BytesIO()

    def page(canvas, doc):
        canvas.saveState()
        canvas.setFont(f["body"], 8)
        canvas.setFillColor(GREY)
        canvas.drawString(20 * mm, 12 * mm, f"{title[:70]} · v{r['version']}")
        canvas.drawRightString(190 * mm, 12 * mm, f"{doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                            bottomMargin=20 * mm, title=f"Piano di business: {title}", author="Alfred",
                            subject=title, creator="Alfred · Business", producer="Alfred")
    doc.build(story, onFirstPage=lambda c, d: None, onLaterPages=page)
    return buf.getvalue()
