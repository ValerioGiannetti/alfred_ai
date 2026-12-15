"""Il quadro della giornata: tutto quello che Alfred sa di oggi (e di domani), raccolto in codice.

È quello che rende Alfred "JARVIS": ogni esperto riceve lo stesso quadro compatto e può collegare i domini
(il meteo per l'allenamento, l'agenda per la cena, la dispensa per la dieta). Nessun LLM qui: solo dati.

- `DayOverview.get()` raccoglie con i metodi del BriefingBuilder (meteo, agenda, programmi, casa, viaggi, studio,
  server, pagamenti) e tiene il risultato in cache qualche minuto: il contesto si costruisce a ogni messaggio.
- `overview_text()` lo scrive in poche righe per il contesto del turno.
- `signals()` trova in codice gli incroci notevoli tra domini (pioggia e corsa, giornata piena e allenamento,
  scadenze in dispensa con una dieta in corso…): sono i semi del Consigliere.

Esclusi per scelta: posta (contenuto di terzi, la legge solo chi serve) e documenti personali (mai ai modelli).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .briefing import long_day

log = logging.getLogger(__name__)

OUTDOOR = re.compile(r"\b(?:corsa|correre|run|jogging|camminata|passeggiata|bici|cicl|trekking|escursion|"
                     r"all'aperto|outdoor|parco|nuoto al mare)\w*", re.I)


@dataclass
class Signal:
    kind: str         # tipo di incrocio (rain-training, clash-training…): "no grazie" ripetuti lo mettono in pausa
    key: str          # stabile per giorno: lo stesso consiglio non si ripete
    domains: tuple[str, ...]
    fact: str         # i dati, in chiaro: il consiglio deve citarli
    meta: dict = field(default_factory=dict)   # i pezzi per scrivere la richiesta all'esperto


class DayOverview:
    def __init__(self, builder, ttl_s: float = 600, health=None, projects=None, contacts=None):
        self.b = builder
        self.contacts = contacts     # compleanni dalla rubrica del telefono (contacts.py)
        self.places = None           # dove sei adesso (places.py), collegato in rest_new
        self.health = health
        self.projects = projects
        self.ttl_s = ttl_s
        self._cache: dict[str, tuple[float, str, dict]] = {}

    def invalidate(self, user_id: str) -> None:
        self._cache.pop(user_id, None)

    async def get(self, user_id: str, tz: str, now: datetime | None = None) -> dict[str, Any]:
        z = ZoneInfo(tz)
        now = now or datetime.now(z)
        today = now.date()
        hit = self._cache.get(user_id)
        if hit and hit[1] == today.isoformat() and time.monotonic() - hit[0] < self.ttl_s:
            return hit[2]
        tomorrow = today + timedelta(days=1)
        profile = await self.b.store.profile(user_id)
        none = self.b._none
        tasks = {
            "weather": self.b._weather(user_id, profile, tz, today),
            "weather_tomorrow": self.b._weather(user_id, profile, tz, tomorrow),
            "events": self.b._events(user_id, today, z),
            "events_tomorrow": self.b._events(user_id, tomorrow, z),
            "plans": self.b._plans(user_id, today),
            "plans_tomorrow": self.b._plans(user_id, tomorrow),
            "progress": self.b._progress(user_id, today),
            "home": self.b._home(user_id, today),
            "trips": self.b._trips(user_id, today, tz),
            "study": self.b.study.briefing(user_id, today) if self.b.study else none(),
            "devops": self.b.devops.briefing(user_id) if self.b.devops else none(),
            "money": self.b._money(user_id),
            "health": self.health.overview(user_id, today) if self.health is not None else none(),
            "projects": self.projects.overview(user_id) if self.projects is not None else none(),
            "birthdays": self.contacts.overview(user_id, today) if self.contacts is not None else none(),
            "place": self.places.overview(user_id) if self.places is not None else none(),
        }
        results = await asyncio.gather(*tasks.values(), return_exceptions=True)
        data: dict[str, Any] = {"now": now.strftime("%Y-%m-%d %H:%M"), "tz": tz}
        for key, res in zip(tasks, results):
            if isinstance(res, BaseException):
                log.info("Quadro %s: %s non disponibile (%s)", user_id, key, res)
                res = None
            data[key] = res
        self._cache[user_id] = (time.monotonic(), today.isoformat(), data)
        return data


# --------------------------------------------------------------------------- testo per il contesto
def _events(ev, limit: int = 6) -> list[str]:
    if not isinstance(ev, list):
        return []
    out = []
    for e in ev[:limit]:
        when = "tutto il giorno" if e.get("all_day") else f"{str(e.get('start', ''))[-5:]}–{str(e.get('end', ''))[-5:]}"
        out.append(f"{when} {e.get('title', '?')}" + (f" @ {e['location']}" if e.get("location") else ""))
    if len(ev) > limit:
        out.append(f"+{len(ev) - limit} altri")
    return out


def _weather(w) -> str | None:
    if not w:
        return None
    rain = f", pioggia {w['rain_prob']}%" if w.get("rain_prob") is not None else ""
    return f"{w.get('desc')}, {w.get('tmin')}–{w.get('tmax')} °C{rain} ({w.get('city')})"


def _plan_items(items) -> str:
    return "; ".join(" ".join(str(x) for x in (i.get("time"), i.get("title")) if x) for i in items or [])


def overview_text(data: dict[str, Any]) -> str:
    """Poche righe, solo quello che c'è. Le sezioni vuote spariscono: niente rumore nel contesto."""
    today_ = date.fromisoformat(str(data["now"])[:10])
    lines: list[str] = []
    ev = data.get("events")
    if isinstance(ev, dict):
        lines.append(f"Agenda: {ev.get('status')}")
    elif ev is not None:
        lines.append("Agenda di oggi: " + ("; ".join(_events(ev)) if ev else "libera"))
    evt = data.get("events_tomorrow")
    if isinstance(evt, list) and evt:
        lines.append(f"Agenda di domani ({long_day(today_ + timedelta(days=1))}): " + "; ".join(_events(evt, 4)))
    w, wt = _weather(data.get("weather")), _weather(data.get("weather_tomorrow"))
    if w:
        lines.append(f"Meteo oggi: {w}" + (f" · domani: {wt}" if wt else ""))
    plans = data.get("plans") or {}
    if plans.get("training"):
        lines.append("Allenamento di oggi: " + _plan_items(plans["training"]))
    if plans.get("nutrition"):
        lines.append("Pasti di oggi: " + _plan_items(plans["nutrition"]))
    pt = (data.get("plans_tomorrow") or {}).get("training")
    if pt:
        lines.append("Allenamento di domani: " + _plan_items(pt))
    pr = data.get("progress") or {}
    done = [f"{lab} {c['done']}/{c['total']}" for dom, lab in (("nutrition", "pasti"), ("training", "esercizi"))
            if (c := (pr.get("checks") or {}).get(dom))]
    if pr.get("meals_logged"):
        done.append(f"{pr['meals_logged']} pasti registrati ({pr['meals_kcal']} kcal)")
    if done:
        lines.append("Fatto finora: " + ", ".join(done))
    for t in data.get("trips") or []:
        left = t["days_left"]
        lines.append(f"Viaggio in corso: {t['title']} ({t['destination']})" if left <= 0 else
                     f"Viaggio: {t['title']} ({t['destination']}) " + ("domani" if left == 1 else f"tra {left} giorni")
                     + (f", {t['todo']} cose da fare" if t.get("todo") else ""))
    home = data.get("home") or {}
    for t in (home.get("due") or [])[:3]:
        lines.append(f"Scadenza casa: {t['title']} " + ("SCADUTA" if t["days_left"] < 0 else
                                                       "oggi" if t["days_left"] == 0 else f"tra {t['days_left']} giorni"))
    if home.get("expiring"):
        lines.append("Dispensa, da usare presto: " + ", ".join(p["name"] for p in home["expiring"][:6]))
    st = data.get("study") or {}
    if st.get("due"):
        lines.append("Ripasso: " + ", ".join(f"{n} schede di {s}" for s, n in st["due"].items()))
    dv = data.get("devops") or {}
    if dv.get("problems"):
        lines.append("Server con problemi: " + "; ".join(dv["problems"][:3]))
    for m in (data.get("money") or [])[:3]:
        lines.append(f"Pagamento: {m.get('title')} il {m.get('due_date')}")
    h = data.get("health")
    if h:
        from .health import health_text
        ht = health_text(h)
        if ht:
            lines.append(f"Salute da Health Connect (valori indicativi, non diagnosi): {ht}")
    if isinstance(data.get("place"), dict):
        pl = data["place"]
        since = datetime.fromtimestamp(pl["since"] / 1000, ZoneInfo(data.get("tz") or "Europe/Rome")).strftime("%H:%M")
        lines.append(f"Dove sei: {pl['name']} (dalle {since})")
    for b in (data.get("birthdays") or [])[:4]:
        lines.append(f"Compleanno {'oggi' if b['in_days'] == 0 else 'domani'}: {b['name']}"
                     + (f" ({b['age']} anni)" if b.get("age") else "") + " (dalla rubrica)")
    for p in (data.get("projects") or [])[:3]:
        lines.append(f"Progetto {p['title']}: passi {p['done']}/{p['total']}"
                     + (f", prossimo: {p['next']}" if p.get("next") else "")
                     + (f", {p['ordered']} componenti in arrivo" if p.get("ordered") else ""))
    return "\n".join(lines)


# --------------------------------------------------------------------------- incroci tra domini
def _minutes(hhmm: str | None) -> int | None:
    m = re.match(r"^(\d{1,2}):(\d{2})", hhmm or "")
    return int(m[1]) * 60 + int(m[2]) if m else None


def _busy(ev) -> list[tuple[int, int, str]]:
    out = []
    for e in ev if isinstance(ev, list) else []:
        if e.get("all_day"):
            continue
        s, f = _minutes(str(e.get("start", ""))[-5:]), _minutes(str(e.get("end", ""))[-5:])
        if s is not None and f is not None and f > s:
            out.append((s, f, e.get("title", "impegno")))
    return out


def signals(data: dict[str, Any]) -> list[Signal]:
    """Incroci notevoli, calcolati con regole semplici. Ogni segnale porta i dati da citare."""
    today_ = str(data["now"])[:10]
    now_min = _minutes(str(data["now"])[11:16]) or 0
    out: list[Signal] = []
    plans = data.get("plans") or {}
    training = plans.get("training") or []
    w = data.get("weather") or {}
    busy = _busy(data.get("events"))

    # 1. pioggia e allenamento all'aperto
    outdoor = [i for i in training if OUTDOOR.search(f"{i.get('title', '')} {i.get('tag', '')}")]
    if outdoor and (w.get("rain_prob") or 0) >= 60:
        out.append(Signal("rain-training", f"{today_}:rain-training", ("training", "meteo"),
                          f"Oggi pioggia al {w['rain_prob']}% a {w.get('city')} e in programma "
                          f"\"{outdoor[0].get('title')}\" all'aperto",
                          {"title": outdoor[0].get("title"), "rain": w["rain_prob"]}))
    # 2. impegno sovrapposto all'allenamento
    for i in training:
        t = _minutes(i.get("time"))
        if t is None or t < now_min:
            continue
        clash = next((b for b in busy if b[0] <= t < b[1]), None)
        if clash:
            out.append(Signal("clash-training", f"{today_}:clash-training", ("training", "agenda"),
                              f"Allenamento \"{i.get('title')}\" alle {i.get('time')} ma in agenda c'è "
                              f"\"{clash[2]}\" dalle {clash[0] // 60:02d}:{clash[0] % 60:02d}",
                              {"title": i.get("title"), "time": i.get("time"), "event": clash[2]}))
            break
    # 3. giornata piena e allenamento ancora da fare
    busy_h = sum(f - s for s, f, _ in busy) / 60
    if busy_h >= 6 and training and not any(s.key.endswith("clash-training") for s in out):
        out.append(Signal("busy-training", f"{today_}:busy-training", ("training", "agenda"),
                          f"Oggi {busy_h:.0f} ore di impegni in agenda e allenamento in programma",
                          {"hours": round(busy_h)}))
    # 4. dispensa in scadenza con una dieta in corso (o senza: niente sprechi)
    expiring = (data.get("home") or {}).get("expiring") or []
    if expiring:
        names = ", ".join(p["name"] for p in expiring[:4])
        out.append(Signal("pantry", f"{today_}:pantry", ("cucina", "nutrizione" if plans.get("nutrition") else "casa"),
                          f"In dispensa da usare entro domani: {names}"
                          + (" — c'è un piano alimentare in corso" if plans.get("nutrition") else "")))
    # 5. viaggio vicino con cose da fare
    for t in data.get("trips") or []:
        if 1 <= t["days_left"] <= 3 and t.get("todo"):
            out.append(Signal("trip", f"{today_}:trip-{t['title']}", ("viaggi",),
                              f"Partenza per {t['destination']} tra {t['days_left']} giorni, ancora {t['todo']} "
                              "cose da fare o mettere in valigia"))
            break
    # 6. ripasso e serata libera
    st = data.get("study") or {}
    evening_busy = any(f > 18 * 60 for _, f, _ in busy)
    if st.get("due") and not evening_busy and now_min < 20 * 60:
        n = sum(st["due"].values())
        out.append(Signal("study", f"{today_}:study", ("istruzione", "agenda"),
                          f"{n} schede da ripassare oggi e stasera l'agenda è libera"))
    # 7. pioggia domani e impegno fuori casa domani
    wt = data.get("weather_tomorrow") or {}
    out_tomorrow = [e for e in data.get("events_tomorrow") or [] if isinstance(e, dict) and e.get("location")]
    if (wt.get("rain_prob") or 0) >= 70 and out_tomorrow:
        e = out_tomorrow[0]
        out.append(Signal("rain-tomorrow", f"{today_}:rain-tomorrow", ("meteo", "agenda"),
                          f"Domani pioggia al {wt['rain_prob']}% e alle {str(e.get('start', ''))[-5:]} "
                          f"\"{e.get('title')}\" a {e['location']}",
                          {"event": e.get("title"), "time": str(e.get("start", ""))[-5:], "where": e["location"],
                           "rain": wt["rain_prob"]}))
    # 8. notte corta e allenamento ancora da fare
    h = data.get("health") or {}
    upcoming = [i for i in training if (_minutes(i.get("time")) or 24 * 60) >= now_min]
    if h.get("sleep_min") and h["sleep_min"] < 6 * 60 and upcoming:
        out.append(Signal("sleep-training", f"{today_}:sleep-training", ("salute", "training"),
                          f"Stanotte {h['sleep_min'] // 60}h{h['sleep_min'] % 60:02d} di sonno (Health Connect) "
                          f"e oggi allenamento \"{upcoming[0].get('title')}\"",
                          {"sleep": f"{h['sleep_min'] // 60}h{h['sleep_min'] % 60:02d}",
                           "title": upcoming[0].get("title")}))
    # 9. pochi passi a fine giornata, rispetto al solito, in un giorno senza allenamento
    if (h.get("steps_today") is not None and (h.get("avg_steps") or 0) >= 5000 and not training
            and now_min >= 17 * 60 and h["steps_today"] < min(3000, h["avg_steps"] // 2)):
        out.append(Signal("low-steps", f"{today_}:low-steps", ("salute",),
                          f"Oggi {h['steps_today']} passi (Health Connect), di solito {h['avg_steps']}",
                          {"steps": h["steps_today"], "avg": h["avg_steps"]}))
    # 10. pagamento entro 3 giorni
    for m in data.get("money") or []:
        due = str(m.get("due_date") or "")
        try:
            left = (date.fromisoformat(due[:10]) - date.fromisoformat(today_)).days
        except ValueError:
            continue
        if 0 <= left <= 3:
            out.append(Signal("pay", f"{today_}:pay-{m.get('title')}", ("finanze",),
                              f"Pagamento \"{m.get('title')}\" in scadenza il {due[:10]}",
                              {"title": m.get("title"), "due": due[:10], "days": left}))
            break
    # 11. ora di uscire: impegno fuori casa tra 45 e 90 minuti
    for e in data.get("events") or [] if isinstance(data.get("events"), list) else []:
        if not isinstance(e, dict) or e.get("all_day") or not e.get("location"):
            continue
        t = _minutes(str(e.get("start", ""))[-5:])
        if t is not None and 45 <= t - now_min <= 90:
            out.append(Signal("leave", f"{today_}:leave-{e.get('title')}", ("agenda", "viaggi"),
                              f"Alle {str(e.get('start'))[-5:]} \"{e.get('title')}\" a {e['location']}, "
                              f"tra {t - now_min} minuti",
                              {"event": e.get("title"), "time": str(e.get("start"))[-5:], "where": e["location"],
                               "mins": t - now_min}))
            break
    # 12. treno di oggi in ritardo (≥ 15 minuti) o soppresso (ViaggiaTreno, viaggi con il numero del treno)
    for t in data.get("trips") or []:
        for st_ in t.get("train_status") or []:
            m = re.search(r"ritardo (\d+) min", st_)
            if "SOPPRESSO" in st_ or (m and int(m.group(1)) >= 15):
                out.append(Signal("train", f"{today_}:train-{st_[:30]}", ("viaggi",), st_,
                                  {"status": st_, "trip": t.get("destination")}))
                break
    # 13. compleanno oggi o domani (in agenda)
    for when, evs in (("oggi", data.get("events")), ("domani", data.get("events_tomorrow"))):
        bd = next((e for e in evs or [] if isinstance(evs, list) and isinstance(e, dict)
                   and re.search(r"compleann|birthday", str(e.get("title", "")), re.I)), None)
        if bd:
            out.append(Signal("birthday", f"{today_}:birthday-{bd.get('title')}", ("agenda",),
                              f"{when.capitalize()} in agenda: \"{bd.get('title')}\"",
                              {"title": bd.get("title"), "when": when}))
            break
    else:   # niente in agenda: i compleanni salvati nella rubrica del telefono
        bds = sorted(data.get("birthdays") or [], key=lambda b: b.get("in_days", 9))
        if bds:
            b = bds[0]
            when = "oggi" if b.get("in_days") == 0 else "domani"
            title = f"Compleanno di {b['name']}" + (f" ({b['age']} anni)" if b.get("age") else "")
            out.append(Signal("birthday", f"{today_}:birthday-{b['name']}", ("rubrica",),
                              f"{when.capitalize()} compie gli anni {b['name']}", {"title": title, "when": when}))
    # 14. meteo estremo domani (temporali, neve, grandine, caldo o gelo forte)
    wt = data.get("weather_tomorrow") or {}
    desc = str(wt.get("desc") or "")
    if (re.search(r"temporal|neve|nevicat|grandin|tempesta", desc, re.I) or (wt.get("tmax") or 0) >= 35
            or (wt.get("tmin") is not None and wt["tmin"] <= -3)):
        out.append(Signal("weather-alert", f"{today_}:weather-alert", ("meteo",),
                          f"Domani {desc or 'tempo estremo'}, minime {wt.get('tmin')}°, massime {wt.get('tmax')}°",
                          {"desc": desc or "tempo estremo", "tmin": wt.get("tmin"), "tmax": wt.get("tmax")}))
    return out
