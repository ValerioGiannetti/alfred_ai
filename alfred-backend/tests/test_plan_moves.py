"""Spostare un allenamento sulla scheda (non in calendario), anche solo per questa settimana; tono del briefing."""
from __future__ import annotations

from datetime import date

from alfred_agents.brain import Assignment, Route, training_guard
from alfred_agents.briefing import briefing_text
from alfred_agents.plans import DayMove, DayOut, ExpertOut, PlanItemOut, PlanOut, apply_update, move_day, next_date
from alfred_agents.skills import address_line

EXPERTS = {"agenda", "personal_trainer", "officina", "nutritionist"}


def plan() -> PlanOut:
    def day(key, title, t=None):
        items = [] if t is None else [PlanItemOut(time=t, title="Riscaldamento", duration_min=10),
                                      PlanItemOut(title="Squat", sets=4, reps=8)]
        return DayOut(day=key, title=title, items=items)
    return PlanOut(title="Forza", days=[day("MON", "Gambe", "18:00"), day("TUE", "Riposo"),
                                        day("WED", "Upper", "19:00"), day("THU", "Riposo"), day("FRI", "Full", "07:00"),
                                        day("SAT", "Riposo"), day("SUN", "Riposo")])


def by(p: PlanOut) -> dict:
    return {d.day: d for d in p.days}


def test_sposta_su_un_giorno_di_riposo():
    out = apply_update(plan(), ExpertOut(message="", plan_action="update",
                                         move_days=[DayMove(from_day="MON", to_day="TUE")]))
    d = by(out)
    assert d["TUE"].title == "Gambe" and d["TUE"].items[0].time == "18:00"
    assert d["MON"].title == "Riposo" and not d["MON"].items


def test_scambio_e_cambio_orario():
    d = by(plan())
    assert move_day(d, "MON", "WED", "17:30")
    assert d["WED"].title == "Gambe" and d["WED"].items[0].time == "17:30" and d["WED"].items[1].time is None
    assert d["MON"].title == "Upper" and d["MON"].items[0].time == "19:00"
    assert move_day(d, "FRI", "FRI", "08:15") and d["FRI"].items[0].time == "08:15"
    assert not move_day(d, "TUE", "THU")              # niente da spostare da un giorno di riposo
    assert not move_day(d, "FRI", "FRI")              # stesso giorno senza orario


def test_prossima_data():
    thu = date(2026, 12, 10)
    assert next_date("THU", thu) == thu and next_date("SAT", thu) == date(2026, 12, 12)
    assert next_date("MON", thu) == date(2026, 12, 14)


def test_spostare_un_allenamento_va_al_trainer():
    agenda = Route(assignments=[Assignment(expert="agenda", task="x")])
    for text in ("Sposta l'allenamento di oggi a domani", "giovedì non posso andare in palestra",
                 "anticipa la sessione alle 18"):
        assert [a.expert for a in training_guard(text, agenda, EXPERTS).assignments] == ["personal_trainer"]
    assert training_guard("sposta la riunione a domani", agenda, EXPERTS) is agenda
    both = Route(assignments=[Assignment(expert="agenda", task="x"), Assignment(expert="nutritionist", task="y")])
    assert training_guard("sposta l'allenamento", both, EXPERTS) is both


def test_come_rivolgersi():
    assert "«signore»" in address_line({"name": "Valerio", "age": 35, "sex": "M"})
    assert "Valerio" not in address_line({"name": "Valerio", "age": 35})
    assert "«signora»" in address_line({"name": "Anna", "sex": "F"})
    assert "per nome" in address_line({"name": "Luca", "age": 12}) and "tu" in address_line({"name": "Luca", "age": 12})
    text = briefing_text({"kind": "mattino", "now": "2026-12-11 07:30", "tz": "Europe/Rome", "target": "2026-12-11",
                          "name": "Valerio", "address": address_line({"name": "Valerio", "age": 35})})
    assert "Come rivolgerti" in text and "Nome dell'utente" not in text


async def test_spostamento_solo_per_questa_settimana(tmp_path):
    from alfred_agents.config import Settings
    from alfred_agents.memory import NullMemory
    from alfred_agents.service import AlfredService
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.store import Store
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    settings = Settings(db_path=str(tmp_path / "a.db"), checkpoint_db=str(tmp_path / "c.db"),
                        skills_dir=root / "skills", users="")
    store = await Store(settings.db_path).open()
    svc = AlfredService(settings, store, NullMemory(), SkillRegistry(settings.skills_dir), None, None, None, None)
    try:
        await store.save_plan("fam_v", "training", "tr1", "active", plan().model_dump(), {})
        env = await svc._apply_plan("fam_v", "training", ExpertOut(
            message="", plan_action="update",
            move_days=[DayMove(from_day="MON", to_day="WED", time="17:00", only_this_week=True)]))
        assert env["payload"]["days"][2]["title"] == "Gambe"
        saved = await store.current_plan("fam_v", "training", "active")
        mv = saved["source"]["_temp_moves"][0]
        assert mv["from"] == "WED" and mv["to"] == "MON" and mv["time"] == "18:00" and mv["time_back"] == "19:00"
        # prima della data: nulla cambia; dopo: la scheda torna com'era, orari compresi
        assert not await svc.revert_temp_moves("fam_v", date.fromisoformat(mv["revert_on"]).replace(year=2000))
        assert await svc.revert_temp_moves("fam_v", date.fromisoformat(mv["revert_on"]))
        back = by(PlanOut(**(await store.current_plan("fam_v", "training", "active"))["source"]))
        assert back["MON"].title == "Gambe" and back["MON"].items[0].time == "18:00"
        assert back["WED"].title == "Upper" and back["WED"].items[0].time == "19:00"
        assert "_temp_moves" not in (await store.current_plan("fam_v", "training", "active"))["source"]
        # per sempre: nessun ripristino
        await svc._apply_plan("fam_v", "training", ExpertOut(message="", plan_action="update",
                                                             move_days=[DayMove(from_day="FRI", to_day="SAT")]))
        assert "_temp_moves" not in (await store.current_plan("fam_v", "training", "active"))["source"]
        assert await svc.revert_all_temp_moves() == 0
    finally:
        await store.close()
