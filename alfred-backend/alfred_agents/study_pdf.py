"""PDF dello Studio: la dispensa del corso e le schede di esercizi da stampare.

Due documenti, generati al volo dai dati di study.py (niente file salvati sul server):
- `kind="corso"`: copertina, indice delle tappe, per ogni tappa la lezione con i punti chiave, le schede di ripasso
  e gli esercizi; in fondo le soluzioni (se `solutions`) e le fonti.
- `kind="esercizi"`: una scheda da stampare e fare a penna: quiz con le caselle, esercizi aperti con le righe per
  rispondere; le soluzioni su pagine separate in fondo (o niente soluzioni, per un compito).

Le lezioni sono in markdown semplice: titoli (#), elenchi (- e 1.), **grassetto**, *corsivo*, `codice`,
blocchi ``` di codice e tabelle con le barre |. Font DejaVu per accenti e simboli.
"""
from __future__ import annotations

import html
import io
import re
import time
from datetime import date

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (CondPageBreak, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

ORANGE = colors.HexColor("#E8772E")
SOFT = colors.HexColor("#FDF1E8")
GREY = colors.HexColor("#6B6B6B")
LINE = colors.HexColor("#D9D9D9")
LETTERS = "ABCDEF"


def _fonts() -> dict[str, str]:
    """DejaVu (accenti, simboli, codice) se c'è, altrimenti i font base del PDF."""
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    base = "/usr/share/fonts/truetype/dejavu/"
    try:
        have = pdfmetrics.getRegisteredFontNames()
        if "DejaVu" not in have:
            pdfmetrics.registerFont(TTFont("DejaVu", base + "DejaVuSans.ttf"))
            pdfmetrics.registerFont(TTFont("DejaVu-Bold", base + "DejaVuSans-Bold.ttf"))
        if "DejaVuMono" not in have:
            pdfmetrics.registerFont(TTFont("DejaVuMono", base + "DejaVuSansMono.ttf"))
        italic = "DejaVu"
        try:   # il corsivo c'è solo con fonts-dejavu-extra: senza, si usa il normale
            if "DejaVu-Oblique" not in have:
                pdfmetrics.registerFont(TTFont("DejaVu-Oblique", base + "DejaVuSans-Oblique.ttf"))
            italic = "DejaVu-Oblique"
        except Exception:  # noqa: BLE001
            pass
        addMapping("DejaVu", 0, 0, "DejaVu")
        addMapping("DejaVu", 1, 0, "DejaVu-Bold")
        addMapping("DejaVu", 0, 1, italic)
        addMapping("DejaVu", 1, 1, "DejaVu-Bold")
        return {"body": "DejaVu", "bold": "DejaVu-Bold", "mono": "DejaVuMono"}
    except Exception:  # noqa: BLE001
        return {"body": "Helvetica", "bold": "Helvetica-Bold", "mono": "Courier"}


def _styles(f: dict[str, str]) -> dict[str, ParagraphStyle]:
    b = ParagraphStyle("b", fontName=f["body"], fontSize=10.5, leading=14.5, spaceAfter=5)
    return {
        "body": b,
        "small": ParagraphStyle("s", parent=b, fontSize=9, leading=12, textColor=GREY),
        "title": ParagraphStyle("t", parent=b, fontName=f["bold"], fontSize=26, leading=31, alignment=TA_CENTER,
                                spaceAfter=10),
        "subtitle": ParagraphStyle("st", parent=b, fontSize=13, leading=18, alignment=TA_CENTER, textColor=GREY),
        "h1": ParagraphStyle("h1", parent=b, fontName=f["bold"], fontSize=17, leading=22, spaceBefore=4,
                             spaceAfter=8, textColor=ORANGE),
        "h2": ParagraphStyle("h2", parent=b, fontName=f["bold"], fontSize=13, leading=17, spaceBefore=8, spaceAfter=4),
        "h3": ParagraphStyle("h3", parent=b, fontName=f["bold"], fontSize=11, leading=15, spaceBefore=6, spaceAfter=3),
        "bullet": ParagraphStyle("bl", parent=b, leftIndent=14, bulletIndent=4, spaceAfter=2),
        "code": ParagraphStyle("c", parent=b, fontName=f["mono"], fontSize=8.8, leading=11.5, backColor=SOFT,
                               borderPadding=5, leftIndent=4, rightIndent=4, spaceBefore=3, spaceAfter=7),
        "cell": ParagraphStyle("cl", parent=b, fontSize=9.5, leading=12.5, spaceAfter=0),
        "cellb": ParagraphStyle("cb", parent=b, fontName=f["bold"], fontSize=9.5, leading=12.5, spaceAfter=0),
        "mono": f["mono"],
    }


def inline(text: str, mono: str) -> str:
    """Markdown in linea → markup di reportlab (dopo aver protetto <, >, &)."""
    t = html.escape(text, quote=False)
    t = re.sub(r"`([^`]+)`", lambda m: f'<font name="{mono}">{m.group(1)}</font>', t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?!\w)", r"<i>\1</i>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<link href="\2" color="#E8772E">\1</link>', t)
    return t


def markdown(md: str, st: dict) -> list:
    """Markdown della lezione → elementi del PDF."""
    out: list = []
    lines = (md or "").replace("\r", "").split("\n")
    i, para = 0, []

    def flush():
        if para:
            out.append(Paragraph(inline(" ".join(para), st["mono"]), st["body"]))
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if s.startswith("```"):
            flush()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            out.append(Preformatted("\n".join(code)[:6000], st["code"], maxLineLength=95))
        elif s.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not re.match(r"^\s*\|?\s*:?-{2,}", lines[i]):
                    rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            i -= 1
            out.append(_table(rows, st))
        elif m := re.match(r"^(#{1,3})\s+(.*)", s):
            flush()
            out.append(Paragraph(inline(m.group(2), st["mono"]), st[{1: "h2", 2: "h2", 3: "h3"}[len(m.group(1))]]))
        elif m := re.match(r"^[-*•]\s+(.*)", s):
            flush()
            out.append(Paragraph(inline(m.group(1), st["mono"]), st["bullet"], bulletText="•"))
        elif m := re.match(r"^(\d+)[.)]\s+(.*)", s):
            flush()
            out.append(Paragraph(inline(m.group(2), st["mono"]), st["bullet"], bulletText=f"{m.group(1)}."))
        elif not s:
            flush()
        else:
            para.append(s)
        i += 1
    flush()
    return out


def _table(rows: list[list[str]], st: dict) -> Table:
    width = max(len(r) for r in rows)
    data = [[Paragraph(inline(c, st["mono"]), st["cellb" if ri == 0 else "cell"]) for c in r + [""] * (width - len(r))]
            for ri, r in enumerate(rows)]
    t = Table(data, colWidths=[170 * mm / width] * width, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _box(title: str, items: list[str], st: dict) -> Table:
    """Riquadro colorato (punti chiave)."""
    rows = [[Paragraph(f"<b>{html.escape(title)}</b>", st["cell"])]] + [
        [Paragraph("• " + inline(x, st["mono"]), st["cell"])] for x in items]
    t = Table(rows, colWidths=[170 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SOFT), ("LINEBEFORE", (0, 0), (0, -1), 3, ORANGE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 2),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _answer_lines(n: int) -> Table:
    t = Table([[""] for _ in range(n)], colWidths=[165 * mm], rowHeights=[8 * mm] * n)
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE)]))
    return t


def _exercise(num: int, e: dict, st: dict, with_space: bool) -> list:
    """Un esercizio: domanda, risposte (quiz) con le caselle oppure righe per rispondere."""
    diff = {1: "facile", 2: "medio", 3: "difficile"}.get(e.get("difficulty") or 2, "")
    head = Paragraph(f"<b>{num}.</b> " + inline(e["question"], st["mono"]) +
                     f' <font size="8" color="#6B6B6B">({"quiz" if e["kind"] == "quiz" else "esercizio"}, {diff})</font>',
                     st["body"])
    parts: list = [head]
    if e["kind"] == "quiz":
        for j, o in enumerate(e.get("options") or []):
            parts.append(Paragraph(f"☐ <b>{LETTERS[j]}</b>&nbsp;&nbsp;" + inline(o, st["mono"]), st["bullet"]))
    elif with_space:
        parts.append(_answer_lines(4 if (e.get("difficulty") or 2) < 3 else 7))
    parts.append(Spacer(1, 5))
    return [KeepTogether(parts)]


def _solution(num: int, e: dict, st: dict) -> list:
    if e["kind"] == "quiz":
        k = e.get("answer_index") or 0
        opts = e.get("options") or [""]
        txt = f"<b>{num}.</b> Risposta <b>{LETTERS[k]}</b>: " + inline(opts[k] if k < len(opts) else "", st["mono"])
        out = [Paragraph(txt, st["body"])]
        if e.get("explanation"):
            out.append(Paragraph(inline(e["explanation"], st["mono"]), st["small"]))
        return out
    out = [Paragraph(f"<b>{num}.</b>", st["body"])] + markdown(e["solution"], st)
    if e.get("explanation"):
        out.append(Paragraph(inline(e["explanation"], st["mono"]), st["small"]))
    return out


def build(path: dict, lessons: dict[int, dict], cards: list[dict], exercises: list[dict], kind: str = "corso",
          solutions: bool = True, topics: list[int] | None = None, today: date | None = None) -> bytes:
    """Il PDF in byte. `path` come Study.paths (con le tappe); `topics` = solo quelle tappe."""
    f = _fonts()
    st = _styles(f)
    today = today or date.today()
    chosen = [t for t in path["topics"] if not topics or t["idx"] in topics]
    idxs = {t["idx"] for t in chosen}
    sel_ex = [e for e in exercises if (not topics) or e.get("topic_idx") in idxs]
    numbered = []   # (numero, esercizio) per le soluzioni
    story: list = []
    title = path["subject"]
    doc_title = ("Corso: " if kind == "corso" else "Scheda di esercizi: ") + title

    # ------------------------------------------------------------------ copertina / intestazione
    if kind == "corso":
        story += [Spacer(1, 60 * mm), Paragraph(html.escape(title), st["title"])]
        sub = [x for x in (path.get("goal"), path.get("level") and f"livello {path['level']}",
                           path.get("learner") and f"per {path['learner']}") if x]
        if sub:
            story.append(Paragraph(html.escape(" · ".join(sub)), st["subtitle"]))
        done = sum(1 for t in path["topics"] if t["status"] == "done")
        nq = sum(1 for e in sel_ex if e["kind"] == "quiz")
        no = sum(1 for e in sel_ex if e["kind"] == "open")
        story += [Spacer(1, 8 * mm), Paragraph(
            f"{_n(len(path['topics']), 'tappa', 'tappe')} ({done} completate) · {_n(len(cards), 'scheda', 'schede')} · "
            f"{nq} quiz · {_n(no, 'esercizio', 'esercizi')}", st["subtitle"]),
            Paragraph(f"Dispensa preparata da Alfred il {today:%d/%m/%Y}", st["subtitle"]), PageBreak(),
            Paragraph("Indice", st["h1"])]
        mark = {"done": "✓", "doing": "▶", "todo": "·"}
        for t in path["topics"]:
            story.append(Paragraph(f"{mark.get(t['status'], '·')}&nbsp;&nbsp;{t['idx']}. " + html.escape(t["title"]) +
                                   ("" if t["idx"] in lessons else ' <font size="8" color="#6B6B6B">(lezione da scrivere)'
                                                                    '</font>'), st["body"]))
        story.append(PageBreak())
    else:
        story += [Paragraph(html.escape(doc_title), st["h1"]),
                  Paragraph("Nome ______________________________&nbsp;&nbsp;&nbsp;&nbsp;Data ______________", st["body"]),
                  Paragraph("Quiz: segna una sola risposta. Esercizi: scrivi il procedimento, non solo il risultato.",
                            st["small"]), Spacer(1, 4 * mm)]

    # ------------------------------------------------------------------ contenuto per tappa
    num = 0
    for t in chosen:
        exs = [e for e in sel_ex if e.get("topic_idx") == t["idx"]]
        if kind == "esercizi" and not exs:
            continue
        story += [CondPageBreak(60 * mm), Paragraph(f"{t['idx']}. " + html.escape(t["title"]),
                                                    st["h1"] if kind == "corso" else st["h2"])]
        if kind == "corso":
            les = lessons.get(t["idx"])
            if les:
                story += markdown(les["body"], st)
                if les.get("key_points"):
                    story += [Spacer(1, 3), _box("Punti chiave", les["key_points"], st), Spacer(1, 6)]
            else:
                story.append(Paragraph("La lezione di questa tappa non è ancora scritta: chiedi al Tutor di "
                                       "prepararla e rigenera il PDF.", st["small"]))
            tc = [c for c in cards if c.get("topic_idx") == t["idx"]]
            if tc:
                story.append(Paragraph("Schede di ripasso", st["h3"]))
                story.append(_qa_table(tc, st))
            if exs:
                story.append(Paragraph("Esercizi", st["h3"]))
        for e in exs:
            num += 1
            numbered.append((num, e))
            story += _exercise(num, e, st, with_space=kind == "esercizi")
    # schede ed esercizi senza tappa
    if not topics:
        loose_c = [c for c in cards if c.get("topic_idx") is None]
        loose_e = [e for e in sel_ex if e.get("topic_idx") is None]
        if (kind == "corso" and loose_c) or loose_e:
            story += [CondPageBreak(60 * mm), Paragraph("Altro", st["h1"] if kind == "corso" else st["h2"])]
            if kind == "corso" and loose_c:
                story += [Paragraph("Schede di ripasso", st["h3"]), _qa_table(loose_c, st)]
            for e in loose_e:
                num += 1
                numbered.append((num, e))
                story += _exercise(num, e, st, with_space=kind == "esercizi")
    if kind == "esercizi" and not numbered:
        story.append(Paragraph("Nessun esercizio per queste tappe: chiedi al Tutor di prepararne.", st["body"]))

    # ------------------------------------------------------------------ soluzioni e fonti
    if solutions and numbered:
        story += [PageBreak(), Paragraph("Soluzioni", st["h1"])]
        for n, e in numbered:
            story += _solution(n, e, st)
    sources = sorted({s for i in idxs for s in (lessons.get(i) or {}).get("sources", [])})
    if kind == "corso" and sources:
        story += [CondPageBreak(40 * mm), Paragraph("Fonti", st["h1"])]
        story += [Paragraph(inline(s if not s.startswith("http") else f"[{s}]({s})", st["mono"]), st["bullet"],
                            bulletText="•") for s in sources]

    buf = io.BytesIO()

    def page(canvas, doc):
        canvas.saveState()
        canvas.setFont(f["body"], 8)
        canvas.setFillColor(GREY)
        canvas.drawString(20 * mm, 12 * mm, doc_title[:90])
        canvas.drawRightString(190 * mm, 12 * mm, f"{doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                            bottomMargin=20 * mm, title=doc_title, author="Alfred", subject=title,
                            creator="Alfred · Studio", producer="Alfred")
    doc.build(story, onFirstPage=page if kind != "corso" else (lambda c, d: None), onLaterPages=page)
    return buf.getvalue()


def _n(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _qa_table(cards: list[dict], st: dict) -> Table:
    rows = [[Paragraph("<b>Domanda</b>", st["cell"]), Paragraph("<b>Risposta</b>", st["cell"])]] + [
        [Paragraph(inline(c["front"], st["mono"]), st["cell"]), Paragraph(inline(c["back"], st["mono"]), st["cell"])]
        for c in cards]
    t = Table(rows, colWidths=[72 * mm, 98 * mm], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def filename(subject: str, kind: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", subject).strip("-")[:40] or "studio"
    return f"{'corso' if kind == 'corso' else 'esercizi'}-{slug}-{time.strftime('%Y%m%d')}.pdf"
