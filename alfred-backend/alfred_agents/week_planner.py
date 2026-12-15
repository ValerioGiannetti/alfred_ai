"""Piano della settimana: la domenica sera Alfred propone la settimana che arriva, tu approvi con un tocco.

Cosa mette insieme (tutto calcolato dal CODICE, niente stime del modello):
- **Allenamenti**: per ogni sessione della scheda attiva controlla l'agenda Google di quel giorno. Se la sessione si
  sovrappone a un impegno cerca un altro orario libero lo stesso giorno, oppure un giorno di riposo libero, e
  propone lo spostamento «solo per questa settimana» (lo stesso meccanismo di «oggi non posso»: dopo la sessione
  la scheda torna com'era).
- **Pasti**: i pasti del programma alimentare per giorno e cosa in dispensa scade in settimana (da usare prima).
- **Spesa**: con l'approvazione aggiunge alla lista gli ingredienti dei pasti della settimana, meno la dispensa
  (household.shopping_from_plan).
- **Da tenere d'occhio**: giorni pieni di impegni, compleanni della rubrica.

Quando:
- da solo la domenica alle 18:30 (ora dell'utente; `WEEK_PLAN_TIME`, giorno `WEEK_PLAN_DAY` 0-6, 6 = domenica), una
  volta a settimana, come messaggio in chat con il pulsante «Approva»;
- quando chiedi «preparami la settimana» (tool `prepara_settimana`).

Approvare (`applica_piano_settimana`, o il pulsante) applica gli spostamenti e la spesa. Niente eventi in Google
Calendar.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from langchain_core.tools import tool

from .plans import DayOut, PlanOut, _training_minutes, norm_day, session_time

log = logging.getLogger(__name__)

DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
DAY_IT = {"MON": "lunedì", "TUE": "martedì", "WED": "mercoledì", "THU": "giovedì", "FRI": "venerdì",
          "SAT": "sabato", "SUN": "domenica"}
WINDOW = (dtime(7, 0), dtime(21, 30))     # orari in cui ha senso allenarsi
SLOTS = [dtime(7, 0), dtime(12, 30), dtime(18, 0), dtime(19, 0), dtime(20, 0), dtime(17, 0), dtime(9, 0)]
BUSY_DAY_MIN = 6 * 60                       # «giornata piena»: almeno 6 ore di impegni o 5 impegni
BUSY_DAY_EVENTS = 5


def _overlap(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> bool:
    return a0 < b1 and b0 < a1


def session_minutes(day: DayOut) -> int:
    m = sum(_training_minutes(i) for i in day.items)
    return int(min(max(m, 30), 150)) if m else 60


def free_at(events: list[tuple[datetime, datetime]], start: datetime, minutes: int, margin: int = 15) -> bool:
    end = start + timedelta(minutes=minutes)
    pad = timedelta(minutes=margin)
    return not any(_overlap(start - pad, end + pad, s, e) for s, e in events)


def find_slot(day: date, events: list[tuple[datetime, datetime]], minutes: int, z: ZoneInfo,
              prefer: dtime | None) -> dtime | None:
    """Un orario libero del giorno per una sessione di `minutes`: prima vicino a quello solito, poi gli altri."""
    order = sorted(SLOTS, key=lambda t: abs((t.hour * 60 + t.minute) - (prefer.hour * 60 + prefer.minute))
                   if prefer else 0)
    for t in order:
        st = datetime.combine(day, t, z)
        if t < WINDOW[0] or (st + timedelta(minutes=minutes)).time() > WINDOW[1]:
            continue
        if free_at(events, st, minutes):
            return t
    return None


def plan_training(plan: PlanOut | None, week: list[date], events_by_day: dict[date, list], z: ZoneInfo) -> dict:
    """Spostamenti proposti: {"moves": [{from, to, time, why}], "ok": [giorni senza conflitti], "stuck": [...]}."""
    out = {"moves": [], "ok": [], "stuck": []}
    if plan is None:
        return out
    by_day = {norm_day(d.day): d for d in plan.days}
    sessions = {k: d for k, d in by_day.items() if d and d.items}
    rest_days = [k for k in DAYS if k not in sessions]
    taken: set[str] = set(sessions)
    for d in week:
        key = DAYS[d.weekday()]
        day = sessions.get(key)
        if day is None:
            continue
        mins = session_minutes(day)
        t = session_time(day)
        prefer = dtime.fromisoformat(t) if t else dtime(18, 0)
        evs = events_by_day.get(d, [])
        if free_at(evs, datetime.combine(d, prefer, z), mins):
            out["ok"].append(key)
            continue
        same = find_slot(d, evs, mins, z, prefer)
        if same is not None:
            out["moves"].append({"from": key, "to": key, "time": same.strftime("%H:%M"),
                                 "why": f"{DAY_IT[key]} alle {prefer:%H:%M} hai un impegno"})
            continue
        moved = False
        for other in week:                       # un giorno di riposo libero, dopo la sessione se possibile
            ok_key = DAYS[other.weekday()]
            if ok_key not in rest_days or ok_key in taken or other < d - timedelta(days=1):
                continue
            slot = find_slot(other, events_by_day.get(other, []), mins, z, prefer)
            if slot is not None:
                out["moves"].append({"from": key, "to": ok_key, "time": slot.strftime("%H:%M"),
                                     "why": f"{DAY_IT[key]} è pieno di impegni"})
                taken.add(ok_key)
                moved = True
                break
        if not moved:
            out["stuck"].append(key)
    return out


def busy_days(week: list[date], events_by_day: dict[date, list]) -> list[str]:
    out = []
    for d in week:
        evs = events_by_day.get(d, [])
        mins = sum((e - s).total_seconds() / 60 for s, e in evs)
        if mins >= BUSY_DAY_MIN or len(evs) >= BUSY_DAY_EVENTS:
            out.append(f"{DAY_IT[DAYS[d.weekday()]]} ({len(evs)} impegni)")
    return out


def week_dates(now: datetime) -> list[date]:
    """La settimana che arriva: da domani se oggi è domenica (o sabato sera), altrimenti da oggi a domenica."""
    today = now.date()
    start = today + timedelta(days=1) if today.weekday() == 6 else today
    end = start + timedelta(days=6 - start.weekday()) if today.weekday() != 6 else start + timedelta(days=6)
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


class WeekPlanner:
    def __init__(self, svc):
        self.svc = svc
        self._task: asyncio.Task | None = None
        self.when = os.getenv("WEEK_PLAN_TIME", "18:30")
        self.weekday = int(os.getenv("WEEK_PLAN_DAY", "6"))

    async def _tz(self, uid: str) -> ZoneInfo:
        return ZoneInfo(await self.svc.store.timezone(uid, self.svc.s.timezone))

    async def _events(self, uid: str, week: list[date], z: ZoneInfo) -> dict[date, list]:
        google = getattr(self.svc, "google", None)
        out: dict[date, list] = {d: [] for d in week}
        if google is None or not getattr(google, "enabled", False) or not week:
            return out
        start = datetime.combine(week[0], dtime.min, z)
        try:
            events = await google.calendar.list_events(uid, start, start + timedelta(days=len(week)), str(z),
                                                       max_results=100)
        except Exception:  # noqa: BLE001 — Google non collegato: la settimana si prepara senza agenda
            log.info("Piano della settimana di %s senza agenda", uid)
            return out
        for e in events:
            if e.get("all_day") or e.get("free") or not e.get("start") or not e.get("end"):
                continue
            s = datetime.strptime(e["start"], "%Y-%m-%d %H:%M").replace(tzinfo=z)
            en = datetime.strptime(e["end"], "%Y-%m-%d %H:%M").replace(tzinfo=z)
            if s.date() in out:
                out[s.date()].append((s, en))
        return out

    async def build(self, uid: str, now: datetime | None = None) -> dict:
        z = await self._tz(uid)
        now = now or datetime.now(z)
        week = week_dates(now)
        events = await self._events(uid, week, z)
        tr = await self.svc.store.current_plan(uid, "training", "active")
        training = plan_training(PlanOut(**tr["source"]) if tr else None, week, events, z)
        nu = await self.svc.store.current_plan(uid, "nutrition", "active")
        meals = []
        if nu:
            by_day = {norm_day(d.day): d for d in PlanOut(**nu["source"]).days}
            for d in week:
                day = by_day.get(DAYS[d.weekday()])
                if day and day.items:
                    meals.append(f"{DAY_IT[DAYS[d.weekday()]]}: " + ", ".join(i.title for i in day.items[:5]))
        expiring = []
        household = getattr(self.svc, "household", None)
        if household is not None:
            fam = uid.split("_")[0]
            try:
                expiring = [f"{i['name']} (scade il {date.fromisoformat(i['expires']):%d/%m})"
                            for i in await household.pantry_expiring(fam, now.date(), days=len(week))
                            if i.get("expires")][:8]
            except Exception:  # noqa: BLE001
                log.exception("Dispensa non letta")
        birthdays = []
        contacts = getattr(self.svc, "contacts", None)
        if contacts is not None:
            try:
                birthdays = [f"{b['name']} ({date.fromisoformat(b['date']):%d/%m})"
                             for b in await contacts.upcoming(uid, week[0], len(week) - 1)]
            except Exception:  # noqa: BLE001
                birthdays = []
        return {"week": [d.isoformat() for d in week], "training": training, "meals": meals,
                "has_nutrition": bool(nu), "expiring": expiring, "busy": busy_days(week, events),
                "birthdays": birthdays, "has_calendar": any(events.values())}

    @staticmethod
    def text(p: dict) -> str:
        w = [date.fromisoformat(d) for d in p["week"]]
        lines = [f"**La settimana dal {w[0]:%d/%m} al {w[-1]:%d/%m}**"]
        tr = p["training"]
        if tr["moves"] or tr["ok"] or tr["stuck"]:
            lines.append("\n🏋️ **Allenamenti**")
            for m in tr["moves"]:
                where = f"alle {m['time']}" if m["from"] == m["to"] else f"a {DAY_IT[m['to']]} alle {m['time']}"
                lines.append(f"- {DAY_IT[m['from']].capitalize()} → {where} ({m['why']})")
            if tr["ok"]:
                lines.append("- Al solito orario: " + ", ".join(DAY_IT[k] for k in tr["ok"]))
            for k in tr["stuck"]:
                lines.append(f"- {DAY_IT[k].capitalize()}: nessuno spazio libero, valuta tu se saltarlo")
        if p["meals"]:
            lines.append("\n🍽️ **Pasti** (dal tuo programma)")
            lines += [f"- {m}" for m in p["meals"]]
        if p["expiring"]:
            lines.append("\n🥫 **Da usare prima** (scade in dispensa): " + ", ".join(p["expiring"]))
        if p["has_nutrition"]:
            lines.append("\n🛒 **Spesa**: approvando aggiungo alla lista gli ingredienti della settimana, meno quello "
                         "che c'è già in dispensa.")
        extra = []
        if p["busy"]:
            extra.append("giornate piene: " + ", ".join(p["busy"]))
        if p["birthdays"]:
            extra.append("compleanni: " + ", ".join(p["birthdays"]))
        if extra:
            lines.append("\n📌 **Da tenere d'occhio**: " + "; ".join(extra))
        if not p["has_calendar"]:
            lines.append("\n(Senza l'agenda Google non ho potuto controllare gli impegni.)")
        if not (tr["moves"] or p["has_nutrition"]):
            lines.append("\nNon c'è niente da cambiare: va bene così.")
        return "\n".join(lines)

    async def save_pending(self, uid: str, p: dict) -> None:
        await self.svc.store.update_settings(uid, {"week_plan_pending": p})

    async def apply(self, uid: str) -> str:
        """Applica la proposta in sospeso: spostamenti «solo questa settimana» e spesa."""
        st = await self.svc.store.settings(uid)
        p = st.get("week_plan_pending")
        if not p:
            return "Non c'è un piano della settimana da approvare: chiedi «preparami la settimana»."
        done = []
        moves = (p.get("training") or {}).get("moves") or []
        if moves:
            from .plans import DayMove, ExpertOut
            out = ExpertOut(message="Piano della settimana", plan_action="update", move_days=[
                DayMove(from_day=m["from"], to_day=m["to"], time=m["time"], only_this_week=True) for m in moves])
            env = await self.svc._apply_plan(uid, "training", out)
            if env is not None:
                await self.svc.hub.broadcast(uid, env)
                done.append(f"{len(moves)} allenament{'o spostato' if len(moves) == 1 else 'i spostati'} "
                            "(solo per questa settimana)")
        if p.get("has_nutrition") and getattr(self.svc, "household", None) is not None:
            plan = await self.svc.store.current_plan(uid, "nutrition", "active")
            if plan:
                start = date.fromisoformat(p["week"][0])
                res = await self.svc.household.shopping_from_plan(uid.split("_")[0], plan["app"], start,
                                                                  len(p["week"]), by=uid, replace_plan=True)
                done.append(f"{len(res['items'])} articoli aggiunti alla spesa" if res["items"]
                            else "per la spesa c'è già tutto in dispensa")
                fam = uid.split("_")[0]
                await self.svc.hub.broadcast_family(fam, await self.svc._shopping_env(fam))
        await self.svc.store.update_settings(uid, {"week_plan_pending": None})
        return ("Piano della settimana applicato: " + "; ".join(done) + ".") if done else \
            "Piano della settimana approvato: non c'era niente da cambiare."

    # ---------------------------------------------------------------- invio della domenica
    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Piano della settimana: giro non riuscito")
            await asyncio.sleep(300)

    async def tick(self) -> int:
        n = 0
        hh, mm = (int(x) for x in self.when.split(":"))
        for uid, st in (await self.svc.store.all_settings()).items():
            if st.get("week_plan") is False:
                continue
            z = await self._tz(uid)
            now = datetime.now(z)
            if now.weekday() != self.weekday or (now.hour, now.minute) < (hh, mm) or now.hour >= 23:
                continue
            tag = now.date().isoformat()
            if st.get("week_plan_sent") == tag:
                continue
            tr = await self.svc.store.current_plan(uid, "training", "active")
            nu = await self.svc.store.current_plan(uid, "nutrition", "active")
            if not tr and not nu:     # senza programmi c'è poco da pianificare: niente messaggio
                await self.svc.store.update_settings(uid, {"week_plan_sent": tag})
                continue
            await self.deliver(uid)
            await self.svc.store.update_settings(uid, {"week_plan_sent": tag})
            n += 1
        return n

    async def deliver(self, uid: str) -> None:
        from . import protocol as P
        p = await self.build(uid)
        await self.save_pending(uid, p)
        text = self.text(p)
        pushed = await self.svc.push(uid, "La tua settimana", "Ho preparato il piano della settimana: dai un'occhiata")
        payload = {"text": text, "agent": "Alfred", "pushed": pushed, "notify": True}
        if p["training"]["moves"] or p["has_nutrition"]:
            payload["suggestion"] = {"id": f"week-{p['week'][0]}", "rule": "week_plan",
                                     "accept": "Sì, applica il piano della settimana", "acceptLabel": "Approva"}
        env = P.envelope(P.CHAT_REPLY, payload)
        await self.svc.hub.broadcast(uid, env)
        try:   # in cronologia: così «sposta martedì alle 7» o «sì, applica» hanno il contesto
            from langchain_core.messages import AIMessage
            await self.svc.graph.aupdate_state({"configurable": {"thread_id": uid}},
                                               {"messages": [AIMessage(content=text, name="alfred", id=env["id"],
                                                                       additional_kwargs={"ts": env["ts"]})]},
                                               as_node="finish")
        except Exception:  # noqa: BLE001
            log.exception("Piano della settimana non salvato nella cronologia")


# =========================================================================== tool
_wp: WeekPlanner | None = None


def configure(wp: WeekPlanner | None) -> None:
    global _wp
    _wp = wp


@tool
async def prepara_settimana() -> str:
    """Prepara il piano della settimana che arriva: allenamenti negli spazi liberi dell'agenda, pasti del programma,
    cosa scade in dispensa, spesa, giornate piene e compleanni. Usala per «preparami la settimana», «com'è la mia
    settimana?». Dopo, l'utente approva con applica_piano_settimana."""
    from .tools import _turn
    if _wp is None:
        return "Il piano della settimana non è attivo su questo server."
    uid = _turn().user_id
    p = await _wp.build(uid)
    await _wp.save_pending(uid, p)
    txt = WeekPlanner.text(p)
    if p["training"]["moves"] or p["has_nutrition"]:
        txt += "\n\nRiporta il piano all'utente così com'è e chiedi se lo approva (applica_piano_settimana)."
    return txt


@tool
async def applica_piano_settimana() -> str:
    """Applica il piano della settimana preparato (spostamenti degli allenamenti solo per questa settimana e lista
    della spesa). SOLO quando l'utente approva («sì, applica il piano della settimana», «approva»)."""
    from .tools import _turn
    if _wp is None:
        return "Il piano della settimana non è attivo su questo server."
    t = _turn()
    msg = await _wp.apply(t.user_id)
    t.shopping_changed = True
    return "FATTO: " + msg


WEEK_TOOLS = [prepara_settimana, applica_piano_settimana]
