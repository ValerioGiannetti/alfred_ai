"""Argomenti dei tool scritti "alla Python" (True, '3', '["a"]'): accettati e riconvertiti."""
from __future__ import annotations

from langchain_core.utils.function_calling import convert_to_openai_tool

from alfred_agents import travel_tools as tt
from alfred_agents.lenient import coerce, lenient_tools
from alfred_agents.tools import Turn, current_turn
from alfred_agents.trips import Trips
from alfred_agents.store import Store


def test_coerce():
    assert coerce("True") is True and coerce("false") is False and coerce("None") is None
    assert coerce('["relax", "città"]') == ["relax", "città"] and coerce("['a', 'b']") == ["a", "b"]
    assert coerce("3") == 3 and coerce("2.5") == 2.5 and coerce("Amsterdam") == "Amsterdam"
    assert coerce(True) is True


def test_schema_accetta_stringhe_solo_dove_serve():
    tool = lenient_tools([tt.trip_create])[0]
    props = convert_to_openai_tool(tool)["function"]["parameters"]["properties"]
    assert {"type": "string"} in props["abroad"]["anyOf"]
    assert {"type": "string"} in props["style"]["anyOf"]
    assert props["title"]["type"] == "string"                 # i campi testuali non cambiano
    assert props["abroad"]["description"]
    assert tt.trip_create.args_schema is not tool.args_schema   # l'originale resta com'era


async def test_chiamata_alla_python_funziona(tmp_path):
    from datetime import date, timedelta
    store = await Store(str(tmp_path / "l.db")).open()
    trips = Trips(store.db)
    await trips.setup()
    tt.configure(trips=trips)
    tok = current_turn.set(Turn(user_id="fam_v", profile={}, household="fam", tz="Europe/Rome"))
    try:
        tool = lenient_tools([tt.trip_create])[0]
        d1, d2 = (date.today() + timedelta(days=7)).isoformat(), (date.today() + timedelta(days=9)).isoformat()
        # esattamente quello che aveva mandato Qwen nel log
        out = await tool.ainvoke({"title": "Weekend di relax ad Amsterdam", "destination": "Amsterdam",
                                  "start_date": d1, "end_date": d2, "abroad": "True",
                                  "style": '["relax", "città"]', "travelers": '["Valerio", "Moglie"]'})
        assert "Viaggio creato" in out
        t = (await trips.list_trips("fam"))[0]
        assert t["abroad"] is True and t["style"] == ["relax", "città"] and t["travelers"] == ["Valerio", "Moglie"]
    finally:
        current_turn.reset(tok)
        await store.close()
