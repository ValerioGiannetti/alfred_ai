"""Correzioni dell'utente al riconoscimento del cibo: «riso» → «risotto ai funghi».

L'app le manda quando cambi il nome di un alimento riconosciuto (`food.correction {wrong, right}`). Le ultime 15
accompagnano ogni nuova foto (`learned` nella richiesta → prompt del modello): con il tempo sbaglia meno sui piatti
che mangi spesso. Restano sul server, per utente; niente foto.
"""
from __future__ import annotations

import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS food_corrections (
  user_id TEXT NOT NULL, wrong TEXT NOT NULL, right_name TEXT NOT NULL, ts INTEGER NOT NULL,
  PRIMARY KEY (user_id, wrong));
"""
KEEP = 50


class FoodCorrections:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def add(self, uid: str, wrong: str, right: str) -> bool:
        wrong, right = " ".join(str(wrong).split())[:80], " ".join(str(right).split())[:80]
        if not wrong or not right or wrong.lower() == right.lower():
            return False
        await self.db.execute("INSERT OR REPLACE INTO food_corrections VALUES (?,?,?,?)",
                              (uid, wrong.lower(), right, int(time.time() * 1000)))
        # se ne tengono al massimo KEEP per utente, le più recenti
        await self.db.execute("DELETE FROM food_corrections WHERE user_id=? AND wrong NOT IN (SELECT wrong FROM "
                              "food_corrections WHERE user_id=? ORDER BY ts DESC LIMIT ?)", (uid, uid, KEEP))
        await self.db.commit()
        return True

    async def recent(self, uid: str, n: int = 15) -> list[dict]:
        cur = await self.db.execute("SELECT wrong, right_name FROM food_corrections WHERE user_id=? ORDER BY ts DESC "
                                    "LIMIT ?", (uid, n))
        return [{"wrong": w, "right": r} for w, r in await cur.fetchall()]
