"""Motore proattivo: Alfred propone qualcosa da solo, al momento giusto.

Ogni 5 minuti, per ogni utente, controlla delle regole scritte in codice (zero token):
- allenamento di oggi non fatto, all'ora in cui di solito ti alleni (+90 min);
- cibi in dispensa che scadono oggi/domani → idea per cena;
- partenza tra 1-3 giorni con la valigia incompleta;
- schede di studio da ripassare la sera;
- pasti fatti sempre a un orario diverso dal piano → spostare orario e promemoria;
- giorno della settimana in cui si salta di più → alleggerirlo (proposto il giorno prima);
- voce del programma saltata quasi sempre → sostituirla;
- il Consigliere (advisor.py): incroci tra domini dal quadro della giornata (pioggia e corsa, impegno sopra
  l'allenamento, giornata piena, pioggia domani su un impegno fuori, pagamento in scadenza).

Ogni proposta arriva in chat (e come notifica) con un pulsante: "sì" invia all'agent la richiesta
già scritta; "no grazie" insegna ad Alfred. Due "no" di fila alla stessa regola → regola in pausa per 30 giorni.

Limiti: al massimo 2 proposte al giorno, almeno 3 ore tra una e l'altra, mai tra le 21:30 e le 8:30,
ogni proposta ha il suo periodo di silenzio. Si spegne dalle impostazioni dell'app ("Suggerimenti di Alfred").
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import protocol as P
from .habits import WEEKDAY_IT, _hm, _items, _norm, fmt_hm
from .household import household_of

log = logging.getLogger(__name__)

DAILY_CAP = 2
URGENT_EXTRA = 2                       # proposte urgenti in più al giorno (ora di uscire, treno)
URGENT_FROM, URGENT_TO = 6 * 60 + 30, 22 * 60 + 30
UNANSWERED_DAYS = 3                    # email importante senza risposta da tanti giorni → proposta di bozza
MIN_GAP_MIN = 180
QUIET_FROM, QUIET_TO = 21 * 60 + 30, 8 * 60 + 30
MUTE_AFTER_DISMISSALS = 2
MUTE_DAYS = 30
STUDY_MIN_CARDS = 5
DOMAIN_PLAN = {"nutrition": "alimentare", "training": "di allenamento"}


@dataclass
class Suggestion:
    rule: str
    key: str              # identifica l'occasione: non si ripropone prima di cooldown_days
    title: str            # titolo della notifica
    text: str
    accept: str           # richiesta inviata all'agent se si risponde sì
    accept_label: str = "Sì, fallo"
    agent: str = "alfred"
    cooldown_days: int = 1
    signal: object | None = None   # consiglio del Consigliere: il testo si rifinisce col modello solo all'invio
    overview: str = ""
    act: str | None = None         # con l'autorizzazione «proactive.act» Alfred lo fa da solo (richiesta già scritta)
    urgent: bool = False           # ora di uscire, treno in ritardo: niente attesa di 3 ore né silenzio serale


def _round15(minutes: float) -> str:
    return fmt_hm(15 * round(minutes / 15))


def _when(days: int) -> str:
    return "oggi" if days <= 0 else "domani" if days == 1 else f"tra {days} giorni"


class ProactiveEngine:
    def __init__(self, service, interval_s: float = 300):
        self.svc = service
        self.interval_s = interval_s
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        await asyncio.sleep(60)   # lascia partire il resto del server
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Motore proattivo")
            await asyncio.sleep(self.interval_s)

    # ------------------------------------------------------------------ ciclo
    async def tick(self, now_utc: datetime | None = None) -> list[tuple[str, str]]:
        sent = []
        store = self.svc.store
        for uid in await store.user_ids():
            try:
                settings = await store.settings(uid)
                if not (settings.get("proactive") or {}).get("enabled", True):
                    continue
                tz = await store.timezone(uid, self.svc.s.timezone)
                now = (now_utc or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo(tz))
                st = self._state(settings, now.date())
                if not self._may_send(st, now, urgent=True):
                    continue
                cands = await self.candidates(uid, now, tz, st)
                if not any(self._allowed(st, c, now.date()) and self._may_send(st, now, c.urgent) for c in cands):
                    if self._may_send(st, now) and (r := await self._reflection(uid, now, tz, st)) is not None:
                        cands = [r]
                for s in cands:
                    if self._allowed(st, s, now.date()) and self._may_send(st, now, s.urgent):
                        if s.act and await self._authorized(uid, s):
                            await self.act(uid, s, st, now)            # autorizzato: lo fa e poi lo dice
                        else:
                            if s.signal is not None:
                                from .advisor import polish
                                s.text = await polish(self.svc.brain, s.signal, s.text, s.overview)
                            await self.deliver(uid, s, st, now)
                        sent.append((uid, s.key))
                        break
            except Exception:
                log.exception("Proposte per %s", uid)
        return sent

    @staticmethod
    def _state(settings: dict, today: date) -> dict:
        st = dict(settings.get("proactive_state") or {})
        old = (today - timedelta(days=45)).isoformat()
        st["sent"] = {k: v for k, v in (st.get("sent") or {}).items() if v >= old}
        st["muted"] = {k: v for k, v in (st.get("muted") or {}).items() if v > today.isoformat()}
        st.setdefault("dismiss", {})
        st.setdefault("pending", {})
        if st.get("day") != today.isoformat():
            st["day"], st["count"] = today.isoformat(), 0
        return st

    @staticmethod
    def _may_send(st: dict, now: datetime, urgent: bool = False) -> bool:
        m = now.hour * 60 + now.minute
        if urgent:   # ora di uscire, treno: conta l'orario, non la pausa tra una proposta e l'altra
            return URGENT_FROM <= m < URGENT_TO and st.get("count", 0) < DAILY_CAP + URGENT_EXTRA
        if m >= QUIET_FROM or m < QUIET_TO:
            return False
        if st.get("count", 0) >= DAILY_CAP:
            return False
        last = st.get("last_ts")
        return not last or (now.timestamp() - last) / 60 >= MIN_GAP_MIN

    @staticmethod
    def _allowed(st: dict, s: Suggestion, today: date) -> bool:
        if s.rule in st["muted"]:
            return False
        last = st["sent"].get(s.key)
        return not last or (today - date.fromisoformat(last)).days >= s.cooldown_days

    # ------------------------------------------------------------------ regole
    async def candidates(self, uid: str, now: datetime, tz: str, st: dict | None = None) -> list[Suggestion]:
        """Proposte valide adesso, dalla più urgente; in fondo le email senza risposta. La riflessione del modello
        (reflection.py) la chiama `tick` solo se nessuna di queste parte: costa una chiamata."""
        out = await self._rules(uid, now, tz)
        st = st if st is not None else self._state(await self.svc.store.settings(uid), now.date())
        try:
            out += await self._unanswered(uid, now, st)
        except Exception:  # noqa: BLE001
            log.exception("Proposte: controllo delle email senza risposta non riuscito")
        return out

    async def _reflection(self, uid: str, now: datetime, tz: str, st: dict) -> Suggestion | None:
        try:
            from .reflection import reflect
            return await reflect(self, uid, now, tz, st)
        except Exception:  # noqa: BLE001
            log.exception("Proposte: riflessione non riuscita")
            return None

    async def _rules(self, uid: str, now: datetime, tz: str) -> list[Suggestion]:
        store, svc = self.svc.store, self.svc
        today, m = now.date(), now.hour * 60 + now.minute
        patterns = await store.habit_patterns(uid, tz, today)
        out: list[Suggestion] = await self._advice(uid, now, tz)   # i più legati all'ora: prima
        label = svc.registry.label

        # 1. allenamento di oggi non fatto, all'ora giusta per questa persona
        plan = await store.current_plan(uid, "training", "active")
        app = plan["app"] if plan else None
        started = app and (not app.get("startDate") or app["startDate"] <= today.isoformat())
        items = _items(app, today) if started else []
        if items:
            tp = patterns.get("training")
            trigger = 18 * 60 + 30
            if tp and tp.usual_start:
                trigger = min(max(_hm(tp.usual_start) + 90, 12 * 60), 21 * 60)
            if m >= trigger and not await self._trained_today(uid, today):
                out.append(Suggestion(
                    "training_today", f"training_today:{today}", "Allenamento di oggi",
                    f"Oggi c'era l'allenamento ({len(items)} esercizi) e non risulta fatto. "
                    "Vuoi una versione corta da 20 minuti da fare adesso?",
                    "Fammi una versione corta da 20 minuti dell'allenamento di oggi, da fare adesso. "
                    "Non cambiare il programma.", "Sì, versione corta", label("personal_trainer")))

        # 2. dispensa: cosa scade oggi o domani, nel pomeriggio
        hh = household_of(uid)
        if svc.household is not None and 16 * 60 + 30 <= m <= 20 * 60:
            exp = [p for p in await svc.household.pantry_expiring(hh, today, days=1)
                   if p["expires"] >= today.isoformat()]
            if exp:
                names = ", ".join(p["name"] for p in exp[:4])
                when = "oggi" if all(p["expires"] == today.isoformat() for p in exp) else "oggi e domani"
                out.append(Suggestion(
                    "pantry", f"pantry:{today}", "In dispensa sta per scadere qualcosa",
                    f"In dispensa scadono {when}: {names}. Vuoi un'idea per cena che li usi?",
                    f"Cosa posso cucinare stasera usando {names}, che stanno per scadere?", "Sì, dammi un'idea",
                    label("cuoco")))

        # 3. viaggio vicino con la valigia incompleta
        if svc.trips is not None and 18 * 60 <= m <= 21 * 60:
            for t in await svc.trips.upcoming(hh, today, within_days=3):
                if 1 <= t["days_left"] <= 3 and t["todo"]:
                    out.append(Suggestion(
                        "trip", f"trip:{t['id']}", f"Viaggio a {t['destination']}",
                        f"Partenza per {t['destination']} {_when(t['days_left'])}: nella checklist mancano ancora "
                        f"{t['todo']} cose. Vuoi vederle?",
                        f"Cosa manca ancora nella checklist del viaggio a {t['destination']}?", "Sì, mostrale",
                        label("viaggi"), cooldown_days=2))
                    break

        # 4. schede di studio, la sera
        if svc.study is not None and 18 * 60 <= m <= 21 * 60 + 30:
            b = await svc.study.briefing(uid, today)
            due = sum((b or {}).get("due", {}).values())
            if due >= STUDY_MIN_CARDS:
                subjects = ", ".join(list(b["due"])[:2])
                out.append(Suggestion(
                    "study", f"study:{today}", "Ripasso",
                    f"Hai {due} schede da ripassare ({subjects}). Cinque minuti adesso?",
                    "Fammi ripassare le schede di oggi, una domanda alla volta.", "Sì, ripassiamo",
                    label("istruzione")))

        # 5-7. abitudini: orari, giorni difficili, voci saltate (proposte "di regia", in orario diurno)
        if 10 * 60 <= m <= 20 * 60:
            np_ = patterns.get("nutrition")
            for t in (np_.timing if np_ else []):
                new = _round15(_hm(t.usual))
                if new == t.planned:
                    continue
                out.append(Suggestion(
                    "meal_time", f"meal_time:{t.planned}", "Orario dei pasti",
                    f"Ho notato che {t.title.lower()} di solito lo fai verso le {t.usual}, mentre il programma dice "
                    f"le {t.planned}. Sposto orario e promemoria alle {new}?",
                    f"Nel programma alimentare sposta «{t.title}» dalle {t.planned} alle {new} in tutti i giorni. "
                    "Cambia solo l'orario, il resto resta uguale.", f"Sì, alle {new}", label("nutritionist"),
                    cooldown_days=14))
            tp = patterns.get("training")
            if tp and tp.usual_start and tp.planned_start and abs(_hm(tp.usual_start) - _hm(tp.planned_start)) >= 90:
                new = _round15(_hm(tp.usual_start))
                out.append(Suggestion(
                    "training_time", "training_time", "Orario dell'allenamento",
                    f"Di solito ti alleni verso le {tp.usual_start}, il programma dice le {tp.planned_start}. "
                    f"Sposto orario e promemoria alle {new}?",
                    f"Nel programma di allenamento sposta l'orario alle {new} in tutti i giorni. "
                    "Cambia solo l'orario, gli esercizi restano uguali.", f"Sì, alle {new}",
                    label("personal_trainer"), cooldown_days=14))
            tomorrow = (today + timedelta(days=1)).weekday()
            for domain, dp in patterns.domains.items():
                for wd, r in dp.weak_days:
                    if wd != tomorrow or m < 17 * 60:
                        continue
                    day = WEEKDAY_IT[wd]
                    agent = "personal_trainer" if domain == "training" else "nutritionist"
                    out.append(Suggestion(
                        "weak_day", f"weak_day:{domain}:{wd}", f"Domani è {day}",
                        f"Il {day} è il giorno in cui segui meno il programma {DOMAIN_PLAN[domain]} "
                        f"({round(100 * r)}% contro {round(100 * dp.rate)}% degli altri giorni). "
                        "Vuoi che domani sia più leggero?",
                        f"Alleggerisci il {day} nel mio programma {DOMAIN_PLAN[domain]}: meno voci e più veloci. "
                        "Gli altri giorni restano uguali.", "Sì, alleggeriscilo", label(agent), cooldown_days=7))
            for domain, dp in patterns.domains.items():
                for title, dn, tot in dp.skipped_items:
                    agent = "personal_trainer" if domain == "training" else "nutritionist"
                    out.append(Suggestion(
                        "skipped_item", f"skip:{domain}:{_norm(title)}", "Una voce che salti spesso",
                        f"Nelle ultime settimane «{title}» l'hai fatto {dn} volte su {tot}. "
                        "Vuoi che lo sostituisca con qualcosa di più semplice?",
                        f"Nel mio programma {DOMAIN_PLAN[domain]} sostituisci «{title}» con un'alternativa più "
                        "semplice e veloce. Cambia solo quella voce.", "Sì, sostituiscilo", label(agent),
                        cooldown_days=14))
        return out

    async def _advice(self, uid: str, now: datetime, tz: str) -> list[Suggestion]:
        """Consigli tra domini dal quadro della giornata (nessun token finché non si invia)."""
        if getattr(self.svc, "overview", None) is None:
            return []
        from .advisor import advisable
        from .overview import overview_text, signals
        data = await self.svc.overview.get(uid, tz, now)
        label = self.svc.registry.label
        text = overview_text(data)
        skip = set()
        if getattr(self.svc, "leave_by", None) is not None:   # «esci adesso» acceso: niente doppione «leave»
            from .leave_by import LeaveBy
            if LeaveBy.prefs(await self.svc.store.settings(uid))["on"]:
                skip.add("leave")
        return [Suggestion(f"advisor:{s.kind}", f"advisor:{s.key}", a.title, a.text(s), a.accept(s),
                           a.accept_label, label(a.agent), signal=s, overview=text,
                           act=a.act(s) if a.act else None, urgent=s.kind in ("leave", "train"))
                for s, a in advisable([s for s in signals(data) if s.kind not in skip], now.hour * 60 + now.minute)]

    async def _unanswered(self, uid: str, now: datetime, st: dict) -> list[Suggestion]:
        """Email importante (già segnalata) senza una tua risposta da UNANSWERED_DAYS giorni: proposta di bozza.
        Solo mittente e oggetto: il contenuto lo legge Comunicazioni se rispondi sì."""
        g = getattr(self.svc, "google", None)
        m = now.hour * 60 + now.minute
        if g is None or not getattr(g, "enabled", False) or not 9 * 60 + 30 <= m <= 19 * 60:
            return []
        since = int((now - timedelta(days=10)).timestamp() * 1000)
        limit = int((now - timedelta(days=UNANSWERED_DAYS)).timestamp() * 1000)
        for e in reversed(await self.svc.store.events(uid, "mail.important", since)):
            key = f"mail_unanswered:{e.get('id')}"
            if e["ts"] > limit or key in st.get("sent", {}) or not e.get("from"):
                continue
            sent = await g.gmail.search(uid, f"in:sent to:{e['from']} after:{e['ts'] // 1000}", 1)
            if sent:
                continue
            who = e.get("name") or e["from"]
            days = (now - datetime.fromtimestamp(e["ts"] / 1000, now.tzinfo)).days
            return [Suggestion(
                "mail_unanswered", key, "Email senza risposta",
                f"{days} giorni fa le ha scritto {who} («{e.get('subject', '')}») e non risulta una risposta. "
                "Vuole che prepari una bozza?",
                f"Prepara una bozza di risposta all'email di {who} con oggetto «{e.get('subject', '')}»: leggila prima, "
                "poi mostrami la bozza da confermare.", "Sì, prepara la bozza", self.svc.registry.label("comunicazioni"),
                cooldown_days=30)]
        return []

    async def _authorized(self, uid: str, s: Suggestion) -> bool:
        auto = getattr(self.svc, "autonomy", None)
        if auto is None:
            return False
        return await auto.check(uid, "proactive.act", {"title": s.title}) is not None

    async def act(self, uid: str, s: Suggestion, st: dict, now: datetime) -> None:
        """Iniziativa autorizzata: Alfred lo fa da solo (turno in background), poi lo dice e lo scrive nel registro."""
        st["sent"][s.key] = now.date().isoformat()
        st["count"] = st.get("count", 0) + 1
        st["last_ts"] = int(now.timestamp())
        await self.svc.store.update_settings(uid, {"proactive_state": st})
        res = await self.svc.run_initiative(uid, s.title, s.act)
        auto = self.svc.autonomy
        rule = await auto.check(uid, "proactive.act", {"title": s.title})
        await auto.record(uid, "proactive.act", s.title, (res.get("reply") or "")[:300], "auto",
                          {"status": "failed" if res.get("error") else "done",
                           "message": (res.get("reply") or "")[:300]}, rule.id if rule else None)
        await self.svc.store.log_event(uid, "proactive.acted", {"rule": s.rule, "key": s.key})
        log.info("Iniziativa %s per %s: %s", s.key, uid, "fatta" if not res.get("error") else "non riuscita")

    async def _trained_today(self, uid: str, today: date) -> bool:
        since = int((datetime.combine(today, datetime.min.time()) - timedelta(days=1)).timestamp() * 1000)
        ds = today.isoformat()
        for e in await self.svc.store.events(uid, "plan.progress", since):
            if e.get("domain") == "training" and e.get("date") == ds and e.get("done", True):
                return True
        return any(w.get("date") == ds for w in await self.svc.store.events(uid, "workout.session", since))

    # ------------------------------------------------------------------ consegna e risposte
    async def deliver(self, uid: str, s: Suggestion, st: dict, now: datetime) -> None:
        from langchain_core.messages import AIMessage
        sid = uuid.uuid4().hex[:12]
        st["sent"][s.key] = now.date().isoformat()
        st["count"] = st.get("count", 0) + 1
        st["last_ts"] = int(now.timestamp())
        pending = dict(st["pending"])
        pending[sid] = {"rule": s.rule, "day": now.date().isoformat()}
        st["pending"] = dict(list(pending.items())[-10:])
        # prima lo stato (niente doppioni anche se l'invio è lento), poi push e chat
        await self.svc.store.update_settings(uid, {"proactive_state": st})
        pushed = await self.svc.push(uid, s.title, s.text, tag="proactive")
        env = P.envelope(P.CHAT_REPLY, {
            "text": s.text, "agent": s.agent, "pushed": pushed, "notify": True,
            "suggestion": {"id": sid, "rule": s.rule, "accept": s.accept, "acceptLabel": s.accept_label}})
        await self.svc.hub.broadcast(uid, env)
        try:   # in cronologia: "sì" scritto a mano viene capito
            await self.svc.graph.aupdate_state({"configurable": {"thread_id": uid}},
                                               {"messages": [AIMessage(content=s.text, name="proattivo", id=env["id"],
                                                                     additional_kwargs={"ts": env["ts"]})]},
                                               as_node="finish")
        except Exception:
            log.exception("Proposta non salvata nella cronologia")
        await self.svc.store.log_event(uid, "proactive.sent", {"rule": s.rule, "key": s.key, "id": sid})
        log.info("Proposta %s a %s (push %s)", s.key, uid, "inviata" if pushed else "NON inviata")

    async def feedback(self, uid: str, sid: str, accepted: bool) -> None:
        settings = await self.svc.store.settings(uid)
        st = dict(settings.get("proactive_state") or {})
        pending = dict(st.get("pending") or {})
        info = pending.pop(sid, None)
        if info is None:
            return
        rule = info["rule"]
        dismiss = dict(st.get("dismiss") or {})
        muted = dict(st.get("muted") or {})
        if accepted:
            dismiss[rule] = 0
        else:
            dismiss[rule] = dismiss.get(rule, 0) + 1
            if dismiss[rule] >= MUTE_AFTER_DISMISSALS:
                muted[rule] = (date.today() + timedelta(days=MUTE_DAYS)).isoformat()
                dismiss[rule] = 0
                log.info("Proposte %s in pausa per %s fino al %s", rule, uid, muted[rule])
        st.update(pending=pending, dismiss=dismiss, muted=muted)
        await self.svc.store.update_settings(uid, {"proactive_state": st})
        await self.svc.store.log_event(uid, "proactive.accepted" if accepted else "proactive.dismissed",
                                       {"rule": rule, "id": sid})
