"""Pacchetto per il negozio di stampa 3D: tutto quello che serve a chi stampa, senza dover spiegare nulla.

- `stampa.zip`: un STL per pezzo già girato nell'orientamento consigliato (faccia giusta sul piano, appoggiato a
  z = 0), un 3MF con tutti i pezzi disposti sul piatto, la scheda PDF e un LEGGIMI;
- `scheda_stampa.pdf`: materiale, colori, misure, massa, orientamento, supporti, impostazioni consigliate e la
  tavola con le viste. È quello che si manda al negozio per il preventivo.
"""
from __future__ import annotations

import io
import logging
import zipfile
from datetime import datetime

import numpy as np

# direzione che va verso il piano (come in render.printability)
DOWN = {"così com'è": (0, 0, -1), "capovolto": (0, 0, 1), "su +X": (1, 0, 0), "su -X": (-1, 0, 0),
        "su +Y": (0, 1, 0), "su -Y": (0, -1, 0)}

# impostazioni tipiche (il negozio le adatta alla sua stampante)
SETTINGS = {
    "pla": {"ugello": "200–215 °C", "piano": "55–60 °C", "nota": "rigido e preciso; non al sole o in auto"},
    "petg": {"ugello": "230–245 °C", "piano": "75–85 °C", "nota": "resistente e un po' flessibile, va bene all'esterno"},
    "asa": {"ugello": "245–260 °C", "piano": "95–105 °C", "nota": "per esterno e calore (UV, fino a ~90 °C); serve camera chiusa"},
    "abs": {"ugello": "240–255 °C", "piano": "95–105 °C", "nota": "resiste al calore; serve camera chiusa"},
    "tpu": {"ugello": "220–235 °C", "piano": "40–50 °C", "nota": "flessibile (cinturini, guarnizioni): stampa lenta"},
    "pa": {"ugello": "250–270 °C", "piano": "70–90 °C", "nota": "nylon: tenace; filamento da tenere asciutto"},
}

log = logging.getLogger(__name__)


def _rotation_for(name: str) -> np.ndarray:
    """Matrice 4×4 che porta la direzione "verso il piano" su −Z."""
    import trimesh
    d = np.asarray(DOWN.get(name, (0, 0, -1)), float)
    target = np.array([0.0, 0.0, -1.0])
    if np.allclose(d, target):
        return np.eye(4)
    if np.allclose(d, -target):
        return trimesh.transformations.rotation_matrix(np.pi, [1, 0, 0])
    axis = np.cross(d, target)
    angle = np.arccos(np.clip(np.dot(d, target), -1, 1))
    return trimesh.transformations.rotation_matrix(angle, axis)


def oriented(mesh, orientation: str):
    """Copia del pezzo girata per la stampa, appoggiata a z = 0 e centrata in x, y."""
    m = mesh.copy()
    m.apply_transform(_rotation_for(orientation))
    lo, hi = m.bounds
    m.apply_translation([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])
    return m


def plate(parts: list, gap: float = 8.0, bed: float = 250.0):
    """Dispone i pezzi in righe sul piatto (per il 3MF)."""
    import trimesh
    scene = trimesh.Scene()
    x = y = row_h = 0.0
    for name, m in parts:
        w, d = m.extents[0], m.extents[1]
        if x > 0 and x + w > bed:
            x, y, row_h = 0.0, y + row_h + gap, 0.0
        mm = m.copy()
        mm.apply_translation([x + w / 2, y + d / 2, 0])
        scene.add_geometry(mm, node_name=name, geom_name=name)
        x += w + gap
        row_h = max(row_h, d)
    return scene


_NAMES = {"nero": (25, 25, 25), "grigio scuro": (70, 75, 82), "grigio": (140, 145, 150), "bianco": (240, 240, 240),
          "rosso": (200, 40, 40), "arancione": (235, 130, 40), "giallo": (240, 210, 50), "verde": (60, 160, 80),
          "verde salvia": (140, 160, 135), "blu": (40, 80, 190), "azzurro": (90, 170, 230), "viola": (130, 70, 170),
          "rosa": (235, 150, 180), "marrone": (120, 80, 50), "beige": (215, 195, 160)}


def color_name(hex_color: str) -> str:
    """'#3d4148' → 'grigio scuro (#3d4148)': il negozio sceglie il filamento più vicino."""
    try:
        h = hex_color.lstrip("#")
        rgb = np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], float)
    except ValueError:
        return hex_color
    name = min(_NAMES, key=lambda k: float(np.linalg.norm(rgb - np.array(_NAMES[k]))))
    return f"{name} ({hex_color})"


def _supports(p: dict) -> str:
    pct = (p.get("stampa") or {}).get("sbalzi_percento") or 0
    if pct <= 3:
        return "no"
    if pct <= 15:
        return "solo dove serve (pochi sbalzi)"
    return "sì"


def _fonts() -> tuple[str, str]:
    """DejaVu (accenti, ³, ×, °) se c'è, altrimenti Helvetica."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    base = "/usr/share/fonts/truetype/dejavu/"
    try:
        if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("DejaVu", base + "DejaVuSans.ttf"))
            pdfmetrics.registerFont(TTFont("DejaVu-Bold", base + "DejaVuSans-Bold.ttf"))
            from reportlab.lib.fonts import addMapping
            addMapping("DejaVu", 0, 0, "DejaVu")
            addMapping("DejaVu", 1, 0, "DejaVu-Bold")
            addMapping("DejaVu", 0, 1, "DejaVu")
            addMapping("DejaVu", 1, 1, "DejaVu-Bold")
        return "DejaVu", "DejaVu-Bold"
    except Exception:  # noqa: BLE001
        return "Helvetica", "Helvetica-Bold"


def pdf(title: str, subtitle: str, info: dict, sheet_png: bytes | None, colors: dict[str, str]) -> bytes:
    from reportlab.lib import colors as rl
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font, bold = _fonts()
    mat = (info.get("materiale") or "pla").lower()
    st = SETTINGS.get(mat, {"ugello": "secondo il filamento", "piano": "secondo il filamento", "nota": ""})
    ss = getSampleStyleSheet()
    for k in ("Normal", "Title", "Heading3"):
        ss[k].fontName = bold if k != "Normal" else font
    small = ParagraphStyle("small", parent=ss["Normal"], fontSize=8.5, leading=11, fontName=font)
    body = ParagraphStyle("body", parent=ss["Normal"], fontSize=10, leading=13, fontName=font)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=f"Scheda di stampa — {title}")
    story = [Paragraph(f"Scheda di stampa 3D — {title}", ss["Title"]),
             Paragraph(f"{subtitle} · {datetime.now():%d/%m/%Y}", small), Spacer(1, 4 * mm)]
    total_vol = sum(p.get("volume_mm3", 0) for p in info.get("pezzi", [])) / 1000
    story.append(Paragraph(
        f"<b>Materiale:</b> {mat.upper()} · <b>pezzi:</b> {len(info.get('pezzi', []))} · "
        f"<b>volume totale:</b> {total_vol:.1f} cm³ · <b>massa stimata:</b> {info.get('massa_totale_g', '?')} g "
        f"(pieno; con riempimento al 20–40 % pesa meno)", body))
    if st.get("nota"):
        story.append(Paragraph(f"<i>{mat.upper()}: {st['nota']}</i>", small))
    story.append(Spacer(1, 4 * mm))

    rows = [["Pezzo (file STL)", "N.", "Misure (mm)", "Massa", "Appoggio sul piano", "Supporti", "Colore"]]
    for p in info.get("pezzi", []):
        e = p.get("ingombro_mm") or ["?"] * 3
        rows.append([Paragraph(f"{p['nome']}<br/><font size=7>{p['file']}_stampa.stl</font>", small), "1",
                     f"{e[0]} × {e[1]} × {e[2]}", f"{p.get('massa_g', '?')} g",
                     (p.get("stampa") or {}).get("orientamento_consigliato", "così com'è"), _supports(p),
                     colors.get(p["nome"]) or colors.get(p.get("file", "")) or "a scelta"])
    head = ParagraphStyle("head", parent=small, textColor=rl.white, fontName=bold)
    rows = [[c if not isinstance(c, str) else Paragraph(c, head if i == 0 else small) for c in r]
            for i, r in enumerate(rows)]
    t = Table(rows, colWidths=[38 * mm, 10 * mm, 27 * mm, 15 * mm, 24 * mm, 26 * mm, 38 * mm], repeatRows=1)
    t.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), font),("BACKGROUND", (0, 0), (-1, 0), rl.HexColor("#1f2a36")),
                           ("TEXTCOLOR", (0, 0), (-1, 0), rl.white), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                           ("GRID", (0, 0), (-1, -1), 0.4, rl.HexColor("#c8ced6")),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl.white, rl.HexColor("#f3f5f8")])]))
    story += [t, Spacer(1, 5 * mm), Paragraph("Impostazioni consigliate", ss["Heading3"])]
    settings = [["Strato", "0,20 mm (0,12–0,16 mm per i pezzi piccoli o con testo)"],
                ["Pareti", "3 perimetri; 4 per i pezzi che lavorano (staffe, ganci, attacchi a vite)"],
                ["Riempimento", "20 % estetici · 40 % funzionali (gyroid o griglia)"],
                ["Temperature", f"ugello {st['ugello']} · piano {st['piano']}"],
                ["Orientamento", "come nei file *_stampa.stl: sono già girati con la faccia giusta sul piano"]]
    t2 = Table(settings, colWidths=[30 * mm, 148 * mm])
    t2.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), font),("FONTSIZE", (0, 0), (-1, -1), 9), ("GRID", (0, 0), (-1, -1), 0.4, rl.HexColor("#c8ced6")),
                            ("BACKGROUND", (0, 0), (0, -1), rl.HexColor("#f3f5f8"))]))
    story.append(t2)
    warn = [a for a in info.get("avvisi", [])] + [
        f"{it['pezzi'][0]} e {it['pezzi'][1]} si compenetrano ({it['volume_mm3']} mm³): verificare prima di stampare"
        for it in info.get("interferenze", [])]
    if warn:
        story += [Spacer(1, 4 * mm), Paragraph("Da controllare", ss["Heading3"])]
        story += [Paragraph("• " + w, small) for w in warn]
    story += [Spacer(1, 4 * mm), Paragraph(
        "File nel pacchetto: un STL per pezzo già orientato, <b>tutti_i_pezzi.3mf</b> con i pezzi disposti sul "
        "piatto, <b>assieme.step</b> per eventuali modifiche in CAD. Misure in millimetri.", small)]
    if sheet_png:
        from PIL import Image as PILImage
        w, h = PILImage.open(io.BytesIO(sheet_png)).size
        width = 178 * mm
        story += [PageBreak(), Paragraph("Viste del modello", ss["Heading3"]),
                  Image(io.BytesIO(sheet_png), width=width, height=width * h / w)]
    doc.build(story)
    return buf.getvalue()


def build(meshes, info: dict, title: str, subtitle: str, files: dict[str, bytes]) -> dict[str, bytes]:
    """Dai pezzi già analizzati al pacchetto: ritorna {"stampa.zip": …, "scheda_stampa.pdf": …}."""
    colors = {}
    parts = []
    for p, m, _ in meshes:
        orient = (p.get("stampa") or {}).get("orientamento_consigliato", "così com'è")
        parts.append((p["file"], oriented(m, orient)))
        if isinstance(p.get("colore"), str) and p["colore"].startswith("#"):
            colors[p["nome"]] = color_name(p["colore"])
    sheet = pdf(title, subtitle, info, files.get("tavola.png"), colors)
    readme = (f"{title}\n{subtitle}\n\n"
              "Pacchetto per la stampa 3D preparato da Alfred.\n"
              "- *_stampa.stl: un file per pezzo, già girato per la stampa (faccia giusta sul piano)\n"
              "- tutti_i_pezzi.3mf: tutti i pezzi disposti sul piatto\n"
              "- scheda_stampa.pdf: materiale, misure, supporti e impostazioni consigliate\n"
              "- assieme.step: il modello completo per modifiche in CAD\n"
              "Misure in millimetri.\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, m in parts:
            z.writestr(f"{name}_stampa.stl", m.export(file_type="stl"))
        try:   # il 3MF (trimesh) ha bisogno di lxml: se manca, il pacchetto resta valido senza
            z.writestr("tutti_i_pezzi.3mf", plate(parts).export(file_type="3mf"))
        except Exception:  # noqa: BLE001
            log.exception("3MF non creato: il pacchetto di stampa esce senza tutti_i_pezzi.3mf")
        z.writestr("scheda_stampa.pdf", sheet)
        if "assieme.step" in files:
            z.writestr("assieme.step", files["assieme.step"])
        z.writestr("LEGGIMI.txt", readme)
    return {"stampa.zip": buf.getvalue(), "scheda_stampa.pdf": sheet}
