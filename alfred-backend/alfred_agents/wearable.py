"""Design del prodotto per i dispositivi da polso a capsula (bracciale senza schermo, fascia sportiva).

Il modello non disegna forme a mano: dà le misure (capsula, cinturino, sensori) e la pila dei componenti; qui si
generano le viste (al polso, fronte, profilo, retro) e si controlla che i componenti ci stiano davvero.
Le viste escono come normali forme del disegno "prodotto" (drawings.render_product).

    {"template": "bracciale",
     "pod": {"length": 40, "width": 22, "thickness": 10.5, "radius": 8, "hidden": true},
     "strap": {"width": 24, "material": "tessuto", "clasp": "passante"},
     "sensors": {"led": 2, "photodiode": 2}, "charging": "pogo", "status_led": true, "logo": "",
     "stack": [{"part": "PCB", "mm": 0.8}, {"part": "nRF52840", "mm": 2.4, "w": 21, "l": 17.5}, ...]}
"""
from __future__ import annotations

import math

K = 0.5523  # approssimazione di un quarto di ellisse con una cubica

STRAP_MATERIALS = {"tessuto": "fabric", "silicone": "matte", "pelle": "matte", "metallo": "metal"}
CLASPS = ("passante", "fibbia", "velcro", "magnetica")
CHARGING = ("pogo", "usb-c", "induzione")


def _f(x: float) -> str:
    return f"{x:.2f}"


def _arc(a: float, b: float, cy: float, upper: bool, reverse: bool = False) -> str:
    """Metà ellisse (sopra o sotto) da sinistra a destra (o al contrario) come due cubiche: solo C."""
    s = -1 if upper else 1
    pts = [(-a, cy), (-a, cy + s * K * b), (-K * a, cy + s * b), (0, cy + s * b),
           (K * a, cy + s * b), (a, cy + s * K * b), (a, cy)]
    if reverse:
        pts = pts[::-1]
    p = [f"{_f(x)},{_f(y)}" for x, y in pts]
    return f"C{p[1]} {p[2]} {p[3]} C{p[4]} {p[5]} {p[6]}"


def _num(d: dict, key: str, default: float, lo: float, hi: float, where: str, problems: list[str]) -> float:
    v = d.get(key, default)
    try:
        v = float(v)
    except (TypeError, ValueError):
        problems.append(f"{where}.{key}: serve un numero in mm")
        return default
    if not lo <= v <= hi:
        problems.append(f"{where}.{key} = {v:g} mm fuori misura (tra {lo:g} e {hi:g})")
    return v


def expand_band(spec: dict) -> tuple[dict, list[str]]:
    problems: list[str] = []
    pod = spec.get("pod") if isinstance(spec.get("pod"), dict) else {}
    strap = spec.get("strap") if isinstance(spec.get("strap"), dict) else {}
    sensors = spec.get("sensors") if isinstance(spec.get("sensors"), dict) else {}
    walls = spec.get("walls") if isinstance(spec.get("walls"), dict) else {}
    L = _num(pod, "length", 38, 15, 70, "pod", problems)
    W = _num(pod, "width", 26, 10, 50, "pod", problems)
    T = _num(pod, "thickness", 9, 3, 25, "pod", problems)
    R = _num(pod, "radius", min(L, W) * 0.35, 0, 25, "pod", problems)
    SW = _num(strap, "width", min(W - 2, 24), 8, 40, "strap", problems)
    wrist = _num(spec, "wrist", 170, 120, 240, "", problems)
    top_w = _num(walls, "top", 1.0, 0.4, 4, "walls", problems)
    bot_w = _num(walls, "bottom", 0.8, 0.4, 4, "walls", problems)
    side_w = _num(walls, "side", 1.2, 0.6, 4, "walls", problems)
    material = str(strap.get("material") or "tessuto").lower()
    if material not in STRAP_MATERIALS:
        problems.append(f"strap.material '{material}': usa {', '.join(STRAP_MATERIALS)}")
        material = "tessuto"
    clasp = str(strap.get("clasp") or "passante").lower()
    if clasp not in CLASPS:
        problems.append(f"strap.clasp '{clasp}': usa {', '.join(CLASPS)}")
        clasp = "passante"
    charging = str(spec.get("charging") or "pogo").lower()
    if charging not in CHARGING:
        problems.append(f"charging '{charging}': usa {', '.join(CHARGING)}")
        charging = "pogo"
    n_led = int(max(0, min(4, sensors.get("led", 2) or 0)))
    n_pd = int(max(0, min(4, sensors.get("photodiode", 2) or 0)))
    R = min(R, W / 2, L / 2)
    hidden = bool(pod.get("hidden", True))   # capsula nascosta dentro il cinturino: fuori si vede solo il tessuto
    if hidden and W > SW - 1:
        problems.append(f"capsula nascosta larga {W:g} mm in un cinturino da {SW:g} mm: deve essere almeno 1 mm più "
                        f"stretta del cinturino (pod.width ≤ {SW - 1:g} o strap.width ≥ {W + 1:g})")
    if not hidden and SW > W + 6:
        problems.append(f"strap.width {SW:g} mm è molto più largo della capsula ({W:g} mm): il cinturino di "
                        f"solito è largo quanto la capsula o poco meno")

    # la pila dei componenti deve stare nello spessore, e ogni componente nell'impronta della capsula
    stack = [s for s in (spec.get("stack") or []) if isinstance(s, dict)]
    if not stack:
        problems.append('manca "stack": i componenti uno sopra l\'altro con lo spessore in mm (dalla scheda tecnica), '
                        'es. [{"part": "PCB", "mm": 0.8}, {"part": "MAX30102", "mm": 1.6}, '
                        '{"part": "LiPo 401730", "mm": 4.0, "w": 17, "l": 30}]')
    total = 0.0
    lines = []
    for i, s in enumerate(stack[:12]):
        mm = _num(s, "mm", 0, 0.05, 20, f"stack[{i}]", problems)
        total += mm
        lines.append(f"{str(s.get('part') or '?')[:24]} {mm:g}")
        if "w" in s and "l" in s:
            w = _num(s, "w", 0, 0.5, 80, f"stack[{i}]", problems)
            ll = _num(s, "l", 0, 0.5, 80, f"stack[{i}]", problems)
            iw, il = W - 2 * side_w, L - 2 * side_w
            if not ((w <= iw and ll <= il) or (w <= il and ll <= iw)):
                problems.append(f"{s.get('part') or 'componente'} {w:g} × {ll:g} mm non entra nella capsula "
                                f"(spazio interno {il:g} × {iw:g} mm): capsula più grande o componente più piccolo")
    need = total + top_w + bot_w
    if stack and need > T + 0.05:
        problems.append(f"spessore {T:g} mm troppo sottile: componenti {total:.1f} mm + pareti {top_w + bot_w:.1f} mm "
                        f"= {need:.1f} mm. Aumenta pod.thickness ad almeno {math.ceil(need * 2) / 2:g} o scegli "
                        f"componenti più sottili (batteria più piatta, modulo senza connettori…)")
    if problems:
        return {}, problems

    strap_finish = STRAP_MATERIALS[material]
    shapes_wrist, shapes_front, shapes_side, shapes_back = [], [], [], []

    def knit(xs, y_top, y_bot, out, opacity=0.13):
        if material != "tessuto":
            return
        for x in xs:
            out.append({"type": "polyline", "points": [[x, y_top(x)], [x, y_bot(x)]], "width": 0.35,
                        "color": "#000000", "opacity": opacity})

    def pod_face(x0, y0, out, logo=True):
        out.append({"type": "rect", "x": x0, "y": y0, "w": L, "h": W, "r": R, "color": "body", "finish": "matte"})
        inset = min(3.0, W * 0.12)
        out.append({"type": "rect", "x": x0 + inset, "y": y0 + inset, "w": L - 2 * inset, "h": W - 2 * inset,
                    "r": max(R - inset, 0.5), "color": "body", "finish": "gloss", "opacity": 0.35, "outline": False})
        out.append({"type": "rect", "x": x0 + L / 2 - L * 0.16, "y": y0 + W - inset - 1.2, "w": L * 0.32, "h": 1.0,
                    "r": 0.5, "color": "accent", "finish": "gloss"})
        if spec.get("status_led", True):
            out.append({"type": "circle", "cx": x0 + L / 2, "cy": y0 + inset + 1.6, "d": 1.3, "color": "led",
                        "finish": "gloss"})
        text = str(spec.get("logo") or "")[:12]
        if logo and text:
            out.append({"type": "text", "x": x0 + L / 2, "y": y0 + W / 2 + 1.2, "text": text, "size": min(3.4, W / 7),
                        "color": "accent", "bold": True})

    # --- al polso (tre quarti): anello del cinturino con la capsula davanti ---
    a = wrist / (2 * math.pi) + 1.5
    b = a * 0.36
    front = f"M{_f(-a)},0 {_arc(a, b, 0, False)} L{_f(a)},{_f(SW)} {_arc(a, b, SW, False, reverse=True)} Z"
    rim = 2.2   # spessore del cinturino visto dall'alto: l'orlo dell'anello
    shapes_wrist += [{"type": "ellipse", "cx": 0, "cy": 0, "rx": a, "ry": b, "color": "strap",
                      "finish": strap_finish},
                     {"type": "ellipse", "cx": 0, "cy": 0.35, "rx": a - rim, "ry": b - rim * 0.45, "color": "strap",
                      "finish": "flat", "outline": False},
                     {"type": "ellipse", "cx": 0, "cy": 0.35, "rx": a - rim, "ry": b - rim * 0.45,
                      "color": "#000000", "finish": "flat", "opacity": 0.45},
                     {"type": "path", "d": front, "color": "strap", "finish": strap_finish}]
    low = lambda x, y0: y0 + b * math.sqrt(max(0.0, 1 - (x / a) ** 2))   # noqa: E731
    knit([a * (i / 14) for i in range(-13, 14)], lambda x: low(x, 0) + 0.4, lambda x: low(x, SW) - 0.4,
         shapes_wrist, 0.1)
    cy = b + SW / 2

    def pocket(x0, y0, h, out):
        """La tasca del cinturino con la capsula dentro: stesso tessuto, appena in rilievo, due cuciture."""
        out.append({"type": "rect", "x": x0, "y": y0, "w": L + 4, "h": h, "r": min(R, h / 2), "color": "strap",
                    "finish": strap_finish, "outline": False})
        knit([x0 + 1.8 + 2.2 * i for i in range(int((L + 0.4) / 2.2) + 1)], lambda x: y0 + 0.8,
             lambda x: y0 + h - 0.8, out, 0.1)
        out += [
                {"type": "rect", "x": x0 + 1.5, "y": y0 + h * 0.12, "w": L + 1, "h": h * 0.4, "r": min(R, h / 4),
                 "color": "#ffffff", "finish": "flat", "opacity": 0.07, "outline": False}]
        for x in (x0 + 1.2, x0 + L + 2.8):
            out.append({"type": "polyline", "points": [[x, y0 + 1], [x, y0 + h - 1]], "width": 0.3,
                        "color": "#000000", "opacity": 0.3})
        if spec.get("status_led", True):
            out.append({"type": "circle", "cx": x0 + L / 2 + 2, "cy": y0 + h * 0.3, "d": 0.9, "color": "led",
                        "finish": "flat", "outline": False})
        text = str(spec.get("logo") or "")[:12]
        if text:
            out.append({"type": "text", "x": x0 + L / 2 + 2, "y": y0 + h * 0.62, "text": text,
                        "size": min(2.6, h / 8), "color": "accent", "bold": True})

    depth = min(T * 0.22, W * 0.15)
    if hidden:
        # sul cinturino curvo: solo le cuciture della tasca (seguono la curva), il rilievo e il LED
        for x in (-L / 2 - 0.8, L / 2 + 0.8):
            shapes_wrist.append({"type": "polyline", "points": [[x, low(x, 0) + 0.6], [x, low(x, SW) - 0.6]],
                                 "width": 0.3, "color": "#000000", "opacity": 0.3})
        shapes_wrist.append({"type": "rect", "x": -L / 2 + 1, "y": b + SW * 0.12, "w": L - 2, "h": SW * 0.38,
                             "r": min(R, SW / 5), "color": "#ffffff", "finish": "flat", "opacity": 0.07,
                             "outline": False})
        if spec.get("status_led", True):
            shapes_wrist.append({"type": "circle", "cx": 0, "cy": b + SW * 0.3, "d": 0.9, "color": "led",
                                 "finish": "flat", "outline": False})
        if spec.get("logo"):
            shapes_wrist.append({"type": "text", "x": 0, "y": b + SW * 0.62, "text": str(spec["logo"])[:12],
                                 "size": min(2.6, SW / 8), "color": "accent", "bold": True})
    else:
        shapes_wrist += [{"type": "rect", "x": -L / 2, "y": cy - W / 2 + depth, "w": L, "h": W, "r": R,
                          "color": "body", "finish": "matte"},
                         {"type": "rect", "x": -L / 2, "y": cy - W / 2 + depth, "w": L, "h": W, "r": R,
                          "color": "#000000", "finish": "flat", "opacity": 0.35, "outline": False}]
        pod_face(-L / 2, cy - W / 2, shapes_wrist)

    # --- fronte: cinturino disteso (tagliato ai lati) con la capsula ---
    arm = max(28.0, L * 0.9)
    sx0, sx1 = -L / 2 - arm, L / 2 + arm
    sy = (W - SW) / 2
    shapes_front.append({"type": "rect", "x": sx0, "y": sy, "w": sx1 - sx0, "h": SW, "r": min(4, SW / 3),
                         "color": "strap", "finish": strap_finish})
    knit([sx0 + 2 + 2.2 * i for i in range(int((sx1 - sx0 - 4) / 2.2) + 1)], lambda x: sy + 0.6,
         lambda x: sy + SW - 0.6, shapes_front)
    if clasp == "fibbia":
        shapes_front += [{"type": "rect", "x": sx1 - 10, "y": sy - 1.5, "w": 8, "h": SW + 3, "r": 2.5,
                          "color": "metal", "finish": "metal"},
                         {"type": "rect", "x": sx1 - 8, "y": sy + 0.8, "w": 4, "h": SW - 1.6, "r": 1.5,
                          "color": "strap", "finish": strap_finish}]
    elif clasp == "passante":
        shapes_front.append({"type": "rect", "x": sx1 - 7, "y": sy - 1, "w": 5, "h": SW + 2, "r": 1.5,
                             "color": "metal", "finish": "metal"})
    elif clasp == "magnetica":
        shapes_front.append({"type": "rect", "x": sx1 - 9, "y": sy + 1, "w": 7, "h": SW - 2, "r": 2,
                             "color": "body", "finish": "gloss"})
    else:   # velcro: la parte ripiegata, più scura
        shapes_front += [{"type": "rect", "x": sx1 - 22, "y": sy, "w": 22, "h": SW, "r": min(4, SW / 3),
                          "color": "#000000", "finish": "flat", "opacity": 0.18, "outline": False}]
    if hidden:
        pocket(-L / 2 - 2, sy - 0.5, SW + 1, shapes_front)
    else:
        pod_face(-L / 2, 0, shapes_front)

    # --- profilo: capsula bombata, fondo che segue il polso, cinturino che scende ---
    d = min(1.6, T * 0.2)
    shapes_side += [
        {"type": "path", "d": f"M{_f(-L / 2 + 1)},{_f(T * 0.55)} C{_f(-L / 2 - 8)},{_f(T * 0.55)} "
                              f"{_f(-L / 2 - 15)},{_f(T + 5)} {_f(-L / 2 - 19)},{_f(T + 17)}",
         "color": "strap", "width": 2.2},
        {"type": "path", "d": f"M{_f(L / 2 - 1)},{_f(T * 0.55)} C{_f(L / 2 + 8)},{_f(T * 0.55)} "
                              f"{_f(L / 2 + 15)},{_f(T + 5)} {_f(L / 2 + 19)},{_f(T + 17)}",
         "color": "strap", "width": 2.2},
        {"type": "path", "d": f"M{_f(-L / 2)},{_f(d)} Q0,{_f(-d)} {_f(L / 2)},{_f(d)} L{_f(L / 2)},{_f(T - 0.7)} "
                              f"Q0,{_f(T + 0.7)} {_f(-L / 2)},{_f(T - 0.7)} Z",
         "color": "strap" if hidden else "body", "finish": strap_finish if hidden else "matte"},
        {"type": "ellipse", "cx": 0, "cy": T - 0.1, "rx": L * 0.2, "ry": 0.7, "color": "dark", "finish": "glass"},
    ]
    if charging == "usb-c":
        shapes_side.append({"type": "rect", "x": L / 2 - 0.6, "y": T / 2 - 1.6, "w": 1.2, "h": 3.2, "r": 0.6,
                            "color": "dark", "finish": "flat"})

    # --- retro: finestra dei sensori e contatti di ricarica ---
    if hidden:   # sotto: il tessuto della tasca, con l'apertura per i sensori
        shapes_back.append({"type": "rect", "x": -2, "y": (W - SW) / 2, "w": L + 4, "h": SW, "r": min(R, SW / 2),
                            "color": "strap", "finish": strap_finish})
    else:
        shapes_back.append({"type": "rect", "x": 0, "y": 0, "w": L, "h": W, "r": R, "color": "body",
                            "finish": "matte"})
    ww, wh = min(L * 0.5, 20), min(W * 0.6, 16)
    wx, wy = (L - ww) / 2, (W - wh) / 2
    shapes_back.append({"type": "rect", "x": wx, "y": wy, "w": ww, "h": wh, "r": min(wh / 2, 7), "color": "dark",
                        "finish": "glass"})
    for i in range(n_led):
        x = L / 2 + (i - (n_led - 1) / 2) * min(5, ww / max(n_led, 1))
        shapes_back.append({"type": "circle", "cx": x, "cy": W / 2 - (wh * 0.18 if n_pd else 0), "d": 2,
                            "color": "led", "finish": "gloss"})
    for i in range(n_pd):
        x = L / 2 + (i - (n_pd - 1) / 2) * min(5, ww / max(n_pd, 1)) - 1.2
        shapes_back.append({"type": "rect", "x": x, "y": W / 2 + wh * 0.12, "w": 2.4, "h": 2, "r": 0.3,
                            "color": "#2b3b4f", "finish": "glass"})
    if charging == "pogo":
        for x in (side_w + 2.6, L - side_w - 2.6):
            shapes_back.append({"type": "circle", "cx": x, "cy": W / 2, "d": 2.4, "color": "metal",
                                "finish": "metal"})
    elif charging == "induzione":
        shapes_back.append({"type": "circle", "cx": L / 2, "cy": W / 2, "d": min(L, W) - 2 * side_w,
                            "color": "metal", "finish": "flat", "opacity": 0.12, "outline": True})

    out = {k: v for k, v in spec.items() if k not in ("template", "pod", "strap", "sensors", "walls", "stack",
                                                       "charging", "status_led", "logo", "wrist", "views")}
    out["views"] = [{"name": "Al polso", "shapes": shapes_wrist}, {"name": "Fronte", "shapes": shapes_front},
                    {"name": "Profilo", "shapes": shapes_side}, {"name": "Retro", "shapes": shapes_back}]
    out.setdefault("size", f"{L:g} × {W:g} × {T:g} mm (capsula{' nascosta nel cinturino' if hidden else ''})")
    out.setdefault("colorways", [{"name": "Grafite", "colors": {"body": "#2a2d31", "strap": "#3b4046",
                                                                "accent": "#c9a46a"}}])
    notes = [str(n) for n in (spec.get("notes") or [])][:6]
    notes.insert(0, f"Spessore {T:g} mm = " + " + ".join(lines) + f" + pareti {top_w + bot_w:g} mm "
                    f"(margine {T - need:.1f} mm)")
    out["notes"] = notes
    return out, []


def band_cad_script(spec: dict) -> str:
    """Script build123d (per cad_build) dal design del bracciale: capsula cava, fondo con le finestre dei sensori e
    cinturino che gira attorno al polso. Stesse misure e stessi valori predefiniti del disegno."""
    def num(d, k, default, lo, hi):
        try:
            v = float((d or {}).get(k, default))
        except (TypeError, ValueError):
            v = default
        return max(lo, min(hi, v))
    pod = spec.get("pod") if isinstance(spec.get("pod"), dict) else {}
    strap = spec.get("strap") if isinstance(spec.get("strap"), dict) else {}
    walls = spec.get("walls") if isinstance(spec.get("walls"), dict) else {}
    sensors = spec.get("sensors") if isinstance(spec.get("sensors"), dict) else {}
    L = num(pod, "length", 38, 15, 70)
    W = num(pod, "width", 26, 10, 50)
    T = num(pod, "thickness", 9, 3, 25)
    R = min(num(pod, "radius", min(L, W) * 0.35, 0, 25), W / 2 - 0.2, L / 2 - 0.2)
    SW = num(strap, "width", min(W - 2, 24), 8, 40)
    wrist = num(spec, "wrist", 170, 120, 240)
    side = num(walls, "side", 1.2, 0.6, 4)
    bot = num(walls, "bottom", 0.8, 0.4, 4)
    n_win = int(max(1, min(4, (sensors.get("led", 2) or 0) + (sensors.get("photodiode", 2) or 0))))
    col = {"tessuto": "#4a5560", "silicone": "#2f3a44", "pelle": "#6b4a32", "metallo": "#9aa3ab"}.get(
        str(strap.get("material") or "tessuto").lower(), "#4a5560")
    return f'''# Bracciale dal design del prodotto (misure in mm)
L, W, T, R = {L:g}, {W:g}, {T:g}, {R:.2f}       # capsula: lunghezza, larghezza, spessore, raggio degli angoli
parete, fondo_sp = {side:g}, {bot:g}
SW, polso = {SW:g}, {wrist:g}                   # cinturino: larghezza; circonferenza del polso
finestre = {n_win}                               # LED e fotodiodi del sensore sul fondo
r_in = polso / (2 * 3.14159)
r_out = r_in + 1.6

with BuildPart() as capsula:
    Box(L, W, T)
    fillet(capsula.edges().filter_by(Axis.Z), radius=R)
    offset(amount=-parete, openings=capsula.faces().sort_by(Axis.Z)[0])

with BuildPart() as fondo:
    with Locations((0, 0, -T / 2 - fondo_sp / 2)):
        Box(L - 0.4, W - 0.4, fondo_sp)
    fillet(fondo.edges().filter_by(Axis.Z), radius=max(0.5, R - 0.2))
    with Locations((0, 0, -T / 2 - fondo_sp / 2)):
        with GridLocations(3.2, 0, finestre, 1):
            Cylinder(1.1, fondo_sp * 3, mode=Mode.SUBTRACT)

# il cinturino gira attorno al polso, sotto la capsula (asse del polso lungo Y, come la larghezza)
zc = -T / 2 - fondo_sp - r_out
with BuildPart() as cinturino:
    with Locations(Location((0, 0, zc), (90, 0, 0))):
        Cylinder(r_out, SW)
        Cylinder(r_in, SW, mode=Mode.SUBTRACT)

result = {{"capsula": capsula, "fondo": fondo, "cinturino": cinturino}}
colors = {{"capsula": "#3d4148", "fondo": "#8ea08a", "cinturino": "{col}"}}
'''
