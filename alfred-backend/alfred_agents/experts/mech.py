"""Meccanica deterministica: formule verificate per l'esperto di meccanica.

Servono a due cose:
1. sono gli **strumenti** dell'esperto: un numero che l'esperto scrive deve venire da qui o dal calcolatore,
   non dalla memoria del modello;
2. sono la **verità** per i problemi di addestramento (training/mech_problems.py): la risposta giusta la calcola
   il codice, non un modello.

Unità: tutto in SI (N, m, Pa, kg, s, K). Le funzioni che prendono misure di sezioni in mm lo dicono nel nome.
Convenzioni delle travi: carichi verso il basso positivi; momento flettente positivo se tende le fibre in basso
(trave "a sorriso"); coppie applicate positive in senso antiorario; spostamento verticale v positivo verso l'alto
(una freccia verso il basso è negativa).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

G0 = 9.80665          # accelerazione di gravità standard, m/s²


# ====================================================================== sezioni
@dataclass
class Section:
    shape: str
    A: float            # area, mm²
    Ix: float           # momento d'inerzia rispetto all'asse x baricentrico (flessione "forte"), mm⁴
    Iy: float           # mm⁴
    Wx: float           # modulo di resistenza elastico a flessione attorno a x, mm³
    Wy: float           # mm³
    J: float | None     # momento d'inerzia polare (solo sezioni circolari), mm⁴
    h: float            # altezza (distanza tra le fibre estreme lungo y), mm

    @property
    def ix(self) -> float:
        """Raggio d'inerzia attorno a x, mm."""
        return math.sqrt(self.Ix / self.A)

    @property
    def iy(self) -> float:
        return math.sqrt(self.Iy / self.A)

    def as_dict(self) -> dict:
        return {"forma": self.shape, "A_mm2": self.A, "Ix_mm4": self.Ix, "Iy_mm4": self.Iy, "Wx_mm3": self.Wx,
                "Wy_mm3": self.Wy, "J_mm4": self.J, "ix_mm": self.ix, "iy_mm": self.iy}


def section_mm(shape: str, **d: float) -> Section:
    """Proprietà geometriche. Forme e misure (mm):
    rect(b, h) · circle(d) · tube(D, t) · rect_tube(B, H, t) · I(h, b, tw, tf) (doppio T simmetrico, senza raccordi)
    · T(h, b, tw, tf) (T con l'ala in alto: inerzia rispetto al baricentro)."""
    s = shape.lower()
    if s in ("rect", "rettangolo"):
        b, h = d["b"], d["h"]
        A, Ix, Iy = b * h, b * h ** 3 / 12, h * b ** 3 / 12
        return Section("rettangolo", A, Ix, Iy, Ix / (h / 2), Iy / (b / 2), None, h)
    if s in ("circle", "cerchio", "tondo"):
        D = d["d"]
        A, I = math.pi * D ** 2 / 4, math.pi * D ** 4 / 64
        return Section("tondo pieno", A, I, I, I / (D / 2), I / (D / 2), 2 * I, D)
    if s in ("tube", "tubo"):
        D, t = d["D"], d["t"]
        di = D - 2 * t
        if di < 0:
            raise ValueError("spessore troppo grande per il diametro")
        A = math.pi * (D ** 2 - di ** 2) / 4
        I = math.pi * (D ** 4 - di ** 4) / 64
        return Section("tubo tondo", A, I, I, I / (D / 2), I / (D / 2), 2 * I, D)
    if s in ("rect_tube", "tubolare"):
        B, H, t = d["B"], d["H"], d["t"]
        bi, hi = B - 2 * t, H - 2 * t
        if bi <= 0 or hi <= 0:
            raise ValueError("spessore troppo grande per il tubolare")
        A = B * H - bi * hi
        Ix = (B * H ** 3 - bi * hi ** 3) / 12
        Iy = (H * B ** 3 - hi * bi ** 3) / 12
        return Section("tubolare rettangolare", A, Ix, Iy, Ix / (H / 2), Iy / (B / 2), None, H)
    if s in ("i", "doppio_t", "ipe", "hea"):
        h, b, tw, tf = d["h"], d["b"], d["tw"], d["tf"]
        hw = h - 2 * tf
        if hw <= 0:
            raise ValueError("ali più spesse di metà altezza")
        A = 2 * b * tf + hw * tw
        Ix = (b * h ** 3 - (b - tw) * hw ** 3) / 12
        Iy = (2 * tf * b ** 3 + hw * tw ** 3) / 12
        return Section("doppio T", A, Ix, Iy, Ix / (h / 2), Iy / (b / 2), None, h)
    if s in ("t", "ti"):
        h, b, tw, tf = d["h"], d["b"], d["tw"], d["tf"]
        hw = h - tf
        A1, A2 = b * tf, hw * tw
        y1, y2 = h - tf / 2, hw / 2                       # dal basso
        yc = (A1 * y1 + A2 * y2) / (A1 + A2)
        Ix = b * tf ** 3 / 12 + A1 * (y1 - yc) ** 2 + tw * hw ** 3 / 12 + A2 * (y2 - yc) ** 2
        Iy = tf * b ** 3 / 12 + hw * tw ** 3 / 12
        return Section("T", A1 + A2, Ix, Iy, Ix / max(yc, h - yc), Iy / (b / 2), None, h)
    raise ValueError(f"forma '{shape}' sconosciuta: rect, circle, tube, rect_tube, I, T")


# ====================================================================== travi
@dataclass
class Load:
    kind: str          # "point" (P, a) · "uniform" (q, a, b) · "moment" (M, a)
    value: float       # N, N/m, N·m
    a: float = 0.0     # m dall'estremo sinistro
    b: float | None = None   # fine del carico distribuito (None = fino alla fine della trave)


@dataclass
class BeamResult:
    support: str
    L: float
    reactions: dict              # N e N·m
    M_max: float                 # |M| massimo, N·m
    x_M_max: float
    V_max: float                 # |V| massimo, N
    deflection_max: float | None   # freccia massima (valore positivo, verso il basso se carichi verso il basso), m
    x_deflection_max: float | None
    rotation_end: float | None = None    # rotazione all'estremo libero o all'appoggio sinistro, rad
    diagram: list[tuple[float, float, float, float | None]] = field(default_factory=list)   # x, V, M, v

    def as_dict(self, points: int = 0) -> dict:
        d = {"vincoli": self.support, "L_m": self.L, "reazioni": self.reactions, "M_max_Nm": self.M_max,
             "x_M_max_m": self.x_M_max, "V_max_N": self.V_max, "freccia_max_m": self.deflection_max,
             "x_freccia_max_m": self.x_deflection_max, "rotazione_rad": self.rotation_end}
        if points:
            step = max(1, len(self.diagram) // points)
            d["diagramma"] = [{"x": round(x, 4), "V": round(V, 3), "M": round(M, 3),
                               "v_mm": None if v is None else round(v * 1000, 4)}
                              for x, V, M, v in self.diagram[::step]]
        return d


def _span(ld: Load, L: float) -> tuple[float, float]:
    b = L if ld.b is None else ld.b
    return ld.a, b


def beam(support: str, L: float, loads: list[Load], E: float | None = None, I: float | None = None,
         n: int = 4000) -> BeamResult:
    """Trave isostatica: "appoggiata" (appoggio-carrello agli estremi) o "mensola" (incastro a sinistra, x = 0).
    E in Pa e I in m⁴ servono per freccia e rotazioni (facoltativi)."""
    sup = support.lower()
    if sup in ("appoggiata", "semplicemente appoggiata", "simply_supported", "ss"):
        sup = "appoggiata"
    elif sup in ("mensola", "cantilever", "incastro"):
        sup = "mensola"
    else:
        raise ValueError("vincoli: 'appoggiata' o 'mensola'")
    if L <= 0:
        raise ValueError("la luce L deve essere positiva")
    for ld in loads:
        a, b = _span(ld, L)
        if not (0 <= a <= L) or (ld.kind == "uniform" and not (a <= b <= L)):
            raise ValueError(f"carico fuori dalla trave: {ld}")

    # risultanti
    def resultants():
        F, Mo = 0.0, 0.0        # forza totale verso il basso, momento rispetto a x=0 (orario positivo)
        couples = 0.0
        for ld in loads:
            if ld.kind == "point":
                F += ld.value
                Mo += ld.value * ld.a
            elif ld.kind == "uniform":
                a, b = _span(ld, L)
                W = ld.value * (b - a)
                F += W
                Mo += W * (a + b) / 2
            elif ld.kind == "moment":
                couples += ld.value
            else:
                raise ValueError(f"tipo di carico '{ld.kind}' sconosciuto: point, uniform, moment")
        return F, Mo, couples

    F, Mo, C = resultants()
    if sup == "appoggiata":
        RB = (Mo - C) / L
        RA = F - RB
        reactions = {"RA_N": RA, "RB_N": RB}
    else:
        RA = F
        MA = Mo - C       # momento d'incastro (antiorario positivo) che equilibra i carichi
        reactions = {"RA_N": RA, "MA_Nm": MA}

    def internal(x: float) -> tuple[float, float]:
        """Taglio V e momento M nella sezione x (forze a sinistra)."""
        V = RA
        M = RA * x
        if sup == "mensola":
            M -= reactions["MA_Nm"]
        for ld in loads:
            if ld.kind == "point" and ld.a < x:
                V -= ld.value
                M -= ld.value * (x - ld.a)
            elif ld.kind == "uniform":
                a, b = _span(ld, L)
                if x > a:
                    e = min(x, b)
                    W = ld.value * (e - a)
                    V -= W
                    M -= W * (x - (a + e) / 2)
            elif ld.kind == "moment" and ld.a < x:
                M -= ld.value
        return V, M

    xs = [L * i / n for i in range(n + 1)]
    VM = [internal(x) for x in xs]
    # agli estremi esatti (carichi concentrati proprio lì) conta il valore appena dentro la trave
    VM[0] = internal(1e-12 * L)
    Ms = [m for _, m in VM]
    iM = max(range(len(Ms)), key=lambda i: abs(Ms[i]))
    V_max = max(abs(v) for v, _ in VM)

    defl, xdef, rot, vs = None, None, None, [None] * len(xs)
    if E and I:
        EI = E * I
        h = L / n
        theta = [0.0]
        for i in range(1, len(xs)):
            theta.append(theta[-1] + (Ms[i - 1] + Ms[i]) / 2 * h / EI)
        v = [0.0]
        for i in range(1, len(xs)):
            v.append(v[-1] + (theta[i - 1] + theta[i]) / 2 * h)
        if sup == "appoggiata":
            c1 = -v[-1] / L          # v(L) = 0
            v = [vi + c1 * x for vi, x in zip(v, xs)]
            theta = [t + c1 for t in theta]
            rot = theta[0]
        else:
            rot = theta[-1]
        vs = v
        iv = max(range(len(v)), key=lambda i: abs(v[i]))
        defl, xdef = abs(v[iv]), xs[iv]

    diagram = [(x, V, M, vv) for x, (V, M), vv in zip(xs, VM, vs)]
    return BeamResult(sup, L, reactions, abs(Ms[iM]), xs[iM], V_max, defl, xdef, rot, diagram)


# ====================================================================== formule
def axial_stress(F: float, A: float) -> float:
    """σ = F/A (Pa, con F in N e A in m²)."""
    return F / A


def axial_elongation(F: float, L: float, E: float, A: float) -> float:
    """ΔL = F L / (E A), m."""
    return F * L / (E * A)


def thermal_elongation(alpha: float, L: float, dT: float) -> float:
    """ΔL = α L ΔT, m."""
    return alpha * L * dT


def thermal_stress_restrained(E: float, alpha: float, dT: float) -> float:
    """Barra impedita di dilatarsi: σ = E α ΔT (Pa, compressione se ΔT > 0)."""
    return E * alpha * dT


def torsion_solid(T: float, d: float, L: float | None = None, G: float | None = None) -> dict:
    """Albero pieno: τ_max = 16 T / (π d³); angolo φ = T L / (G J), J = π d⁴/32. Unità SI."""
    J = math.pi * d ** 4 / 32
    out = {"tau_max_Pa": 16 * T / (math.pi * d ** 3), "J_m4": J}
    if L is not None and G:
        out["phi_rad"] = T * L / (G * J)
    return out


def torsion_hollow(T: float, D: float, d: float, L: float | None = None, G: float | None = None) -> dict:
    J = math.pi * (D ** 4 - d ** 4) / 32
    out = {"tau_max_Pa": T * (D / 2) / J, "J_m4": J}
    if L is not None and G:
        out["phi_rad"] = T * L / (G * J)
    return out


def shaft_power_torque(P: float, rpm: float) -> float:
    """Coppia trasmessa da un albero: T = P / ω, con ω = 2π n / 60. P in W → T in N·m."""
    return P / (2 * math.pi * rpm / 60)


def euler_buckling(E: float, I: float, L: float, K: float = 1.0) -> float:
    """Carico critico di Eulero P_cr = π² E I / (K L)². K: 1 cerniera-cerniera, 2 mensola, 0.7 incastro-cerniera,
    0.5 incastro-incastro."""
    return math.pi ** 2 * E * I / (K * L) ** 2


def thin_vessel(p: float, r: float, t: float) -> dict:
    """Recipiente cilindrico a parete sottile: σ_circonferenziale = p r / t, σ_longitudinale = p r / (2 t)."""
    return {"sigma_hoop_Pa": p * r / t, "sigma_long_Pa": p * r / (2 * t)}


def thin_sphere(p: float, r: float, t: float) -> float:
    return p * r / (2 * t)


def hydrostatic_pressure(rho: float, h: float, g: float = G0) -> float:
    """p = ρ g h (pressura relativa), Pa."""
    return rho * g * h


def conduction_heat_flow(k: float, A: float, dT: float, L: float) -> float:
    """Legge di Fourier in parete piana: Q = k A ΔT / L, W."""
    return k * A * dT / L


def von_mises(sx: float, sy: float = 0.0, txy: float = 0.0) -> float:
    """Tensione equivalente di von Mises nello stato piano: √(σx² − σx σy + σy² + 3 τxy²)."""
    return math.sqrt(sx ** 2 - sx * sy + sy ** 2 + 3 * txy ** 2)


def principal_stresses(sx: float, sy: float, txy: float) -> tuple[float, float, float]:
    """σ1, σ2 e angolo θp (rad) del piano principale."""
    c = (sx + sy) / 2
    r = math.sqrt(((sx - sy) / 2) ** 2 + txy ** 2)
    return c + r, c - r, 0.5 * math.atan2(2 * txy, sx - sy)


def kinetic_energy(m: float, v: float) -> float:
    return 0.5 * m * v ** 2


def spring_energy(k: float, x: float) -> float:
    return 0.5 * k * x ** 2


def projectile(v0: float, angle_deg: float, g: float = G0) -> dict:
    """Moto parabolico da terra a terra: gittata, quota massima, tempo di volo."""
    a = math.radians(angle_deg)
    return {"gittata_m": v0 ** 2 * math.sin(2 * a) / g, "h_max_m": (v0 * math.sin(a)) ** 2 / (2 * g),
            "tempo_s": 2 * v0 * math.sin(a) / g}


def bolt_shear_stress(F: float, d: float, n_planes: int = 1, n_bolts: int = 1) -> float:
    """τ = F / (n_bulloni · n_piani · π d²/4) sul gambo, Pa."""
    return F / (n_bolts * n_planes * math.pi * d ** 2 / 4)


def spring_rate_helical(G: float, d: float, D: float, n: float) -> float:
    """Molla elicoidale di compressione: k = G d⁴ / (8 D³ n), N/m (d filo, D diametro medio, n spire attive)."""
    return G * d ** 4 / (8 * D ** 3 * n)


def gear_ratio_speed(n_in: float, z_in: int, z_out: int) -> float:
    """Velocità della ruota condotta: n_out = n_in · z_in / z_out."""
    return n_in * z_in / z_out


# ====================================================================== materiali
# Valori minimi da norma dove indicato (EN, ASTM); per plastiche e legno valori caratteristici o tipici.
# Per un progetto vero vanno sempre presi dal certificato o dalla scheda del fornitore.
MATERIALS: dict[str, dict] = {
    "S235": {"nome": "Acciaio S235", "E": 210e9, "G": 81e9, "nu": 0.3, "fy": 235e6, "fu": 360e6, "rho": 7850,
             "alpha": 12e-6, "fonte": "EN 10025-2, spessore ≤ 16 mm (fy) e 3-100 mm (fu minima); E, G da EN 1993-1-1"},
    "S275": {"nome": "Acciaio S275", "E": 210e9, "G": 81e9, "nu": 0.3, "fy": 275e6, "fu": 410e6, "rho": 7850,
             "alpha": 12e-6, "fonte": "EN 10025-2, spessore ≤ 16 mm (fy) e 3-100 mm (fu minima)"},
    "S355": {"nome": "Acciaio S355", "E": 210e9, "G": 81e9, "nu": 0.3, "fy": 355e6, "fu": 470e6, "rho": 7850,
             "alpha": 12e-6, "fonte": "EN 10025-2, spessore ≤ 16 mm (fy) e 3-100 mm (fu minima)"},
    "AISI304": {"nome": "Inox AISI 304 (1.4301)", "E": 193e9, "G": 77e9, "nu": 0.29, "fy": 205e6, "fu": 515e6,
                "rho": 8000, "alpha": 17.3e-6, "fonte": "ASTM A240 (valori minimi, ricotto)"},
    "Al6061T6": {"nome": "Alluminio 6061-T6", "E": 68.9e9, "G": 26e9, "nu": 0.33, "fy": 276e6, "fu": 310e6,
                 "rho": 2700, "alpha": 23.6e-6, "fonte": "valori tipici ASM"},
    "C24": {"nome": "Legno strutturale C24", "E": 11.0e9, "G": 0.69e9, "nu": None, "fm_k": 24e6, "rho": 420,
            "alpha": 5e-6, "fonte": "EN 338 (E0,mean, fm,k, ρmean)"},
    "C25/30": {"nome": "Calcestruzzo C25/30", "E": 31e9, "fck": 25e6, "rho": 2500, "alpha": 10e-6,
               "fonte": "EN 1992-1-1 (Ecm, fck)"},
    "PLA": {"nome": "PLA (stampa 3D)", "E": 3.5e9, "fu": 50e6, "rho": 1240, "alpha": 68e-6,
            "fonte": "valori tipici: variano molto con stampa e riempimento"},
    "PETG": {"nome": "PETG (stampa 3D)", "E": 2.1e9, "fu": 50e6, "rho": 1270, "alpha": 68e-6,
             "fonte": "valori tipici: variano molto con stampa e riempimento"},
}


def material(name: str) -> dict:
    key = name.replace(" ", "").replace("-", "").upper()
    for k, v in MATERIALS.items():
        if k.replace("/", "").replace("-", "").upper() == key.replace("/", ""):
            return {"id": k, **v}
    raise KeyError(f"materiale '{name}' non in tabella: {', '.join(MATERIALS)}")
