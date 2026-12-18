"""Conti di una startup per l'esperto Business: numeri calcolati dal codice, mai stimati «a occhio» dal modello.

`conti_startup` prende le ipotesi (prezzo, costi, vendite, crescita…) e restituisce:
- margine di contribuzione per unità e in percentuale;
- punto di pareggio (unità al mese);
- i primi N mesi: ricavi, costi, utile, cassa cumulata;
- la cassa necessaria (il punto più basso della cassa, contando le spese iniziali) e il mese di pareggio;
- per gli abbonamenti: durata media del cliente, valore del cliente (LTV) e rapporto LTV/CAC;
- tre scenari peggiori: prezzo -10%, vendite -30%, costi +20%.

Le ipotesi vanno dette all'utente: i risultati valgono quanto loro. Non è consulenza finanziaria.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from langchain_core.tools import tool
from pydantic import BaseModel, Field


@dataclass
class Assumptions:
    price: float                    # prezzo per unità (o canone mensile per gli abbonamenti), IVA esclusa
    unit_cost: float                # costo variabile per unità (o per cliente al mese)
    fixed_monthly: float            # costi fissi al mese (affitto, stipendi, software…)
    startup_cost: float = 0.0       # spese iniziali una tantum
    units_month1: float = 0.0       # vendite (o nuovi clienti) del primo mese
    growth_pct: float = 0.0         # crescita mensile delle vendite / dei nuovi clienti, in %
    cac: float = 0.0                # costo per acquisire un cliente (marketing)
    churn_pct: float = 0.0          # abbonamenti: clienti persi ogni mese, in %
    subscription: bool = False
    months: int = 12


def _round(v: float) -> float:
    return round(v, 2)


def simulate(a: Assumptions) -> dict:
    margin = a.price - a.unit_cost
    rows, cash, customers = [], -a.startup_cost, 0.0
    lowest, lowest_month, payback = cash, 0, None
    for m in range(1, a.months + 1):
        new = a.units_month1 * (1 + a.growth_pct / 100) ** (m - 1)
        if a.subscription:
            customers = customers * (1 - a.churn_pct / 100) + new
            units = customers
        else:
            units = new
        revenue = units * a.price
        costs = units * a.unit_cost + a.fixed_monthly + new * a.cac
        profit = revenue - costs
        cash += profit
        if cash < lowest:
            lowest, lowest_month = cash, m
        if payback is None and cash >= 0 and m > 0 and (a.startup_cost > 0 or profit > 0):
            payback = m
        rows.append({"mese": m, "unita": round(units, 1), "ricavi": _round(revenue), "costi": _round(costs),
                     "utile": _round(profit), "cassa": _round(cash)})
    out = {
        "margine_unita": _round(margin),
        "margine_pct": _round(margin / a.price * 100) if a.price else 0.0,
        "pareggio_unita_mese": (round(a.fixed_monthly / margin, 1) if margin > 0 else None),
        "cassa_necessaria": _round(max(0.0, -lowest)),
        "mese_cassa_minima": lowest_month,
        "mese_rientro": payback,
        "mesi": rows,
    }
    if a.subscription and a.churn_pct > 0:
        life = 100 / a.churn_pct
        ltv = margin * life
        out.update({"durata_cliente_mesi": round(life, 1), "ltv": _round(ltv),
                    "ltv_su_cac": round(ltv / a.cac, 2) if a.cac else None})
    return out


def scenarios(a: Assumptions) -> dict[str, dict]:
    return {
        "base": simulate(a),
        "prezzo -10%": simulate(replace(a, price=a.price * 0.9)),
        "vendite -30%": simulate(replace(a, units_month1=a.units_month1 * 0.7)),
        "costi +20%": simulate(replace(a, unit_cost=a.unit_cost * 1.2, fixed_monthly=a.fixed_monthly * 1.2,
                                       startup_cost=a.startup_cost * 1.2)),
    }


def _eur(v) -> str:
    if v is None:
        return "—"
    return f"{v:,.0f} €".replace(",", ".")


def report(a: Assumptions) -> str:
    sc = scenarios(a)
    b = sc["base"]
    unit = "cliente/mese" if a.subscription else "unità"
    lines = [
        "Conti calcolati (ipotesi dell'utente o tue: dichiarale nella risposta).",
        f"- Margine per {unit}: {_eur(b['margine_unita'])} ({b['margine_pct']}% del prezzo)",
        "- Pareggio dei costi fissi: " + (f"{b['pareggio_unita_mese']} {'clienti attivi' if a.subscription else 'unità'}"
                                         " al mese" if b["pareggio_unita_mese"] is not None else
                                         "MAI: il prezzo non copre il costo variabile"),
        f"- Cassa necessaria nei primi {a.months} mesi: {_eur(b['cassa_necessaria'])} (punto più basso al mese "
        f"{b['mese_cassa_minima']})",
        "- Rientro dell'investimento: " + (f"mese {b['mese_rientro']}" if b["mese_rientro"] else
                                           f"non entro {a.months} mesi"),
    ]
    if "ltv" in b:
        lines.append(f"- Durata media del cliente {b['durata_cliente_mesi']} mesi, valore del cliente (LTV) "
                     f"{_eur(b['ltv'])}" + (f", LTV/CAC {b['ltv_su_cac']} (sano se ≥ 3)" if b.get("ltv_su_cac") else ""))
    lines.append("\nMese | " + ("clienti" if a.subscription else "unità") + " | ricavi | costi | utile | cassa")
    for r in b["mesi"]:
        lines.append(f"{r['mese']} | {r['unita']} | {_eur(r['ricavi'])} | {_eur(r['costi'])} | {_eur(r['utile'])} | "
                     f"{_eur(r['cassa'])}")
    lines.append("\nSe va peggio:")
    for name in ("prezzo -10%", "vendite -30%", "costi +20%"):
        s = sc[name]
        lines.append(f"- {name}: cassa necessaria {_eur(s['cassa_necessaria'])}, rientro "
                     + (f"al mese {s['mese_rientro']}" if s["mese_rientro"] else f"non entro {a.months} mesi")
                     + (f", pareggio a {s['pareggio_unita_mese']} al mese" if s["pareggio_unita_mese"] else
                        ", nessun pareggio"))
    return "\n".join(lines)


class StartupInput(BaseModel):
    prezzo: float = Field(gt=0, description="Prezzo per unità, o canone mensile se abbonamento (IVA esclusa), in €")
    costo_variabile: float = Field(ge=0, description="Costo variabile per unità (o per cliente al mese), in €")
    costi_fissi_mese: float = Field(ge=0, description="Costi fissi al mese (affitto, stipendi, software…), in €")
    spese_iniziali: float = Field(default=0, ge=0, description="Spese iniziali una tantum (attrezzature, sito…), in €")
    vendite_primo_mese: float = Field(default=0, ge=0, description="Unità vendute (o nuovi clienti) nel primo mese")
    crescita_mensile_pct: float = Field(default=0, ge=-50, le=100, description="Crescita mensile delle vendite, in %")
    costo_acquisizione_cliente: float = Field(default=0, ge=0, description="Costo marketing per ogni nuovo cliente, €")
    abbandono_mensile_pct: float = Field(default=0, ge=0, le=100,
                                         description="Solo abbonamenti: clienti persi ogni mese, in %")
    abbonamento: bool = Field(default=False, description="True se si vende un abbonamento mensile")
    mesi: int = Field(default=12, ge=1, le=60, description="Quanti mesi simulare")


@tool(args_schema=StartupInput)
async def conti_startup(prezzo: float, costo_variabile: float, costi_fissi_mese: float, spese_iniziali: float = 0,
                        vendite_primo_mese: float = 0, crescita_mensile_pct: float = 0,
                        costo_acquisizione_cliente: float = 0, abbandono_mensile_pct: float = 0,
                        abbonamento: bool = False, mesi: int = 12) -> str:
    """Calcola i conti di un'idea di business: margine, pareggio, cassa necessaria, mese di rientro, mese per mese,
    LTV/CAC per gli abbonamenti, e tre scenari peggiori. Usalo SEMPRE per i numeri: mai stimarli a mente."""
    a = Assumptions(prezzo, costo_variabile, costi_fissi_mese, spese_iniziali, vendite_primo_mese,
                    crescita_mensile_pct, costo_acquisizione_cliente, abbandono_mensile_pct, abbonamento, mesi)
    from dataclasses import asdict

    from .tools import current_turn
    t = current_turn.get()
    if t is not None:          # per salva_piano_business: le tabelle del piano vengono da QUESTO calcolo
        t.business_calc = asdict(a)
    return report(a)
