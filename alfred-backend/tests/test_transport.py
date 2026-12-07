"""Voli (SerpApi simulato) e treni (ViaggiaTreno simulato): nessuna chiamata di rete vera."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from alfred_agents import travel_tools as tt
from alfred_agents.briefing import BriefingBuilder, briefing_text
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn
from alfred_agents.transport import Flights, TrainStatus, train_links, train_number_in
from alfred_agents.trips import Trips

D = lambda n: (date.today() + timedelta(days=n)).isoformat()  # noqa: E731


def leg(dep, arr, t1, t2, num, airline="ITA Airways", minutes=130):
    return {"departure_airport": {"name": f"Aeroporto {dep}", "id": dep, "time": t1},
            "arrival_airport": {"name": f"Aeroporto {arr}", "id": arr, "time": t2},
            "duration": minutes, "airline": airline, "flight_number": num}


class SerpMock:
    def __init__(self):
        self.calls = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        q = dict(req.url.params)
        self.calls.append(q)
        assert q["engine"] == "google_flights" and q["currency"] == "EUR" and q["api_key"] == "k"
        if q.get("departure_token") == "tok-1":
            return httpx.Response(200, json={"other_flights": [
                {"flights": [leg("BCN", "FCO", f"{D(13)} 19:10", f"{D(13)} 21:00", "AZ 77")], "total_duration": 110,
                 "price": 189}]})
        return httpx.Response(200, json={
            "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights?x=1"},
            "best_flights": [{"flights": [leg("FCO", "BCN", f"{D(10)} 08:30", f"{D(10)} 10:20", "AZ 76")],
                              "total_duration": 110, "price": 189, "departure_token": "tok-1"}],
            "other_flights": [{"flights": [leg("CIA", "MXP", f"{D(10)} 06:00", f"{D(10)} 07:10", "FR 1", "Ryanair", 70),
                                           leg("MXP", "BCN", f"{D(10)} 09:00", f"{D(10)} 10:40", "FR 2", "Ryanair", 100)],
                               "layovers": [{"id": "MXP", "duration": 110}], "total_duration": 280, "price": 95}]})


@pytest.fixture
async def env(tmp_path):
    store = await Store(str(tmp_path / "x.db")).open()
    trips = Trips(store.db)
    await trips.setup()
    mock = SerpMock()
    flights = Flights("k", store=store, http=httpx.AsyncClient(transport=httpx.MockTransport(mock)))
    tt.configure(trips=trips)
    tt.configure_transport(flights=flights, trains=None)
    tok = current_turn.set(Turn(user_id="fam_marco", profile={}, household="fam", tz="Europe/Rome"))
    yield trips, mock
    current_turn.reset(tok)
    tt.configure_transport(None, None)
    await store.close()


async def test_voli_ricerca_ritorno_e_itinerario(env):
    trips, mock = env
    tid = await trips.create("fam", "Barcellona", "Barcellona", D(10), D(13), abroad=True)
    out = await tt.search_flights.ainvoke({"origin": "fco,cia", "destination": "BCN", "outbound_date": D(10),
                                           "return_date": D(13), "adults": 2})
    assert "[1]" in out and "08:30 FCO → 10:20 BCN" in out and "diretto" in out and "189 €" in out and "★" in out
    assert "1 scalo (MXP)" in out and "google.com/travel" in out
    assert mock.calls[0]["departure_id"] == "FCO,CIA" and mock.calls[0]["type"] == "1"
    # stessa ricerca: dalla cache, nessuna nuova chiamata
    await tt.search_flights.ainvoke({"origin": "FCO,CIA", "destination": "BCN", "outbound_date": D(10),
                                     "return_date": D(13), "adults": 2})
    assert len(mock.calls) == 1
    ret = await tt.flight_return_options.ainvoke({"option": 1})
    assert "19:10 BCN → 21:00 FCO" in ret
    out = await tt.trip_add_flight.ainvoke({"trip_id": tid, "option": 1, "return_option": 1})
    assert "Salvati 2 voli" in out and "non ancora prenotati" in out
    items = (await trips.get("fam", tid))["items"]
    assert items[0]["title"] == "Andata: volo AZ 76 FCO→BCN" and items[0]["time"] == "08:30"
    assert items[0]["link"].startswith("https://www.google.com/travel") and "da verificare" in items[0]["notes"]
    assert items[-1]["title"].startswith("Ritorno")


async def test_voli_errori(env):
    assert "IATA" in await tt.search_flights.ainvoke({"origin": "Roma", "destination": "BCN", "outbound_date": D(3)})
    tt.configure_transport(flights=Flights(""), trains=None)
    assert "non configurata" in await tt.search_flights.ainvoke({"origin": "FCO", "destination": "BCN",
                                                                 "outbound_date": D(3)})


def test_link_e_numero_treno():
    links = train_links("Roma Termini", "Firenze SMN", D(5))
    assert all(v.startswith("https://") for v in links.values())
    assert "travelmode=transit" in links["Orari (Google Maps, mezzi pubblici)"]
    assert train_number_in("Frecciarossa 9541 Roma→Firenze") == "9541"
    assert train_number_in("FR9541") == "9541" and train_number_in("Cena alle 20") is None


def vt_mock():
    today = datetime.now(ZoneInfo("Europe/Rome"))
    ms = int(today.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if "cercaNumeroTrenoTrenoAutocomplete/9541" in p:
            return httpx.Response(200, text=f"9541 - NAPOLI CENTRALE - {today:%d/%m/%y}|9541-S09218-{ms}\n")
        if "cercaNumeroTrenoTrenoAutocomplete" in p:
            return httpx.Response(200, text="")
        if f"andamentoTreno/S09218/9541/{ms}" in p:
            return httpx.Response(200, json={
                "categoria": "FR", "origine": "NAPOLI CENTRALE", "destinazione": "MILANO CENTRALE", "ritardo": 12,
                "stazioneUltimoRilevamento": "ROMA TERMINI", "oraUltimoRilevamento": ms + 9 * 3600_000,
                "provvedimento": 0, "fermate": [{"stazione": "NAPOLI CENTRALE", "programmata": ms + 8 * 3600_000,
                                                  "binarioProgrammatoPartenzaDescrizione": "12"}]})
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_stato_treno_e_briefing(env):
    trips, _ = env
    trains = TrainStatus(http=vt_mock(), enabled=True)
    tt.configure_transport(flights=None, trains=trains)
    out = await tt.train_status.ainvoke({"train_number": "FR 9541"})
    assert "ritardo 12 min" in out and "ROMA TERMINI alle 09:00" in out and "binario 12" in out
    assert "Non trovo" in await tt.train_status.ainvoke({"train_number": "1"})
    tid = await trips.create("fam", "Milano", "Milano", D(0), D(2))
    await trips.add_items("fam", tid, [{"day": D(0), "time": "08:00", "title": "Frecciarossa 9541 Napoli→Milano",
                                        "kind": "trasporto"}])
    b = BriefingBuilder(env_store(trips), None, None, "Roma", trips=trips, trains=trains)
    text = briefing_text(await b.build("fam_marco", "oggi", "Europe/Rome"))
    assert "Treno: FR 9541" in text and "ritardo 12 min" in text


def env_store(trips):
    class S:  # lo Store serve al briefing solo per profilo/impostazioni: qui basta un finto minimo
        async def profile(self, uid): return {}
        async def current_plan(self, *a): return None
        async def events(self, *a): return []
        async def settings(self, uid): return {}
    return S()


async def test_viaggiatreno_che_non_risponde():
    def boom(req):
        raise httpx.ConnectError("giù")
    t = TrainStatus(http=httpx.AsyncClient(transport=httpx.MockTransport(boom)), enabled=True)
    assert await t.status("9541") is None
