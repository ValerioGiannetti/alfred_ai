"""Card da confermare: rimandate quando l'app si collega, ricreate per le lezioni dopo un riavvio,
approvabili dalle Impostazioni (docs/CARD_DA_CONFERMARE.md)."""
import asyncio
import types

from alfred_agents.actions import ActionManager


async def _ok():
    return {"status": "done", "message": "ok"}


def test_open_for_returns_only_my_valid_cards_in_order():
    now = [1000.0]
    am = ActionManager(clock=lambda: now[0])
    a = am.propose("u1", "skill.lesson", "A", "a", _ok, ttl_s=100)
    b = am.propose("u1", "email.send", "B", "b", _ok, ttl_s=50)
    am.propose("u2", "email.send", "C", "c", _ok)
    assert [x.id for x in am.open_for("u1")] == [b.id, a.id]   # prima quella che scade prima
    now[0] += 60                                                # b è scaduta
    assert [x.id for x in am.open_for("u1")] == [a.id]


def test_drop_ref_removes_only_that_card():
    am = ActionManager()
    a = am.propose("u1", "skill.lesson", "A", "a", _ok, ref="lesson:1")
    am.propose("u1", "skill.lesson", "B", "b", _ok, ref="lesson:2")
    assert am.drop_ref("u1", "lesson:1") == [a.id]
    assert [x.ref for x in am.open_for("u1")] == ["lesson:2"]
    assert am.drop_ref("u2", "lesson:2") == []


class _Conn:
    def __init__(self, uid):
        self.user = types.SimpleNamespace(id=uid)
        self.sent = []

    async def send(self, msg):
        self.sent.append(msg)


def _service(am, review=None):
    from alfred_agents.service import AlfredService
    svc = AlfredService.__new__(AlfredService)
    svc.actions = am
    svc.review = review
    svc.s = types.SimpleNamespace(default_city="Roma", timezone="Europe/Rome")
    return svc


def test_restore_cards_resends_open_proposals():
    am = ActionManager()
    am.propose("fam_u1", "email.send", "Mail", "s", _ok)
    svc = _service(am)
    conn = _Conn("fam_u1")
    assert asyncio.run(svc.restore_cards(conn)) == 1
    assert '"proposalId"' in str(conn.sent[0]) or "proposalId" in str(conn.sent[0])


def test_restore_cards_recreates_lost_lesson_cards(monkeypatch):
    am = ActionManager()
    am.propose("fam_u1", "skill.lesson", "Già aperta", "s", _ok, ref="lesson:1")
    made = []

    async def fake_propose(le):
        made.append(le["id"])
        am.propose("fam_u1", "skill.lesson", "Nuova", "s", _ok, ref=f"lesson:{le['id']}")

    import alfred_agents.review as review_mod
    monkeypatch.setattr(review_mod, "propose_lesson", fake_propose)

    async def lessons(status):
        return [{"id": 1, "status": "proposed"}, {"id": 2, "status": "proposed"}]

    review = types.SimpleNamespace(admins=set(), lessons=lessons)
    svc = _service(am, review)
    conn = _Conn("fam_u1")
    assert asyncio.run(svc.restore_cards(conn)) == 2
    assert made == [2]   # la lezione 1 aveva già la sua card


def test_restore_cards_skips_lessons_for_non_admin(monkeypatch):
    am = ActionManager()
    called = []

    async def lessons(status):
        called.append(status)
        return [{"id": 3, "status": "proposed"}]

    svc = _service(am, types.SimpleNamespace(admins={"fam_admin"}, lessons=lessons))
    assert asyncio.run(svc.restore_cards(_Conn("fam_u1"))) == 0
    assert called == []
