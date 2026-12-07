"""Tool dell'agent Viaggi. Viaggi, itinerario, bagagli e documenti sono dati di Alfred, condivisi in famiglia:
modificarli non costa nulla e si annulla facilmente, quindi niente conferma. Prenotazioni ed eventi in calendario
passano invece dai tool del concierge e dell'agenda, che chiedono sempre il consenso nell'app."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .tools import _turn
from .trips import packing_template, doc_problems

_trips = None     # Trips
_weather = None   # Weather

Style = Literal["città", "mare", "montagna", "neve", "lavoro", "campeggio", "bambini", "relax"]


def configure(trips=None, weather=None) -> None:
    global _trips, _weather
    _trips, _weather = trips, weather


def _hh() -> str:
    return _turn().household


def _changed() -> None:
    _turn().trips_changed = True


def _today() -> date:
    return datetime.now(ZoneInfo(_turn().tz)).date()


def _fmt(d: str) -> str:
    return f"{date.fromisoformat(d):%d/%m}"


def _summary(t: dict, today: date) -> str:
    left = (date.fromisoformat(t["start_date"]) - today).days
    when = "in corso" if left <= 0 else "domani" if left == 1 else f"tra {left} giorni"
    who = f" · con {', '.join(t['travelers'])}" if t["travelers"] else ""
    return (f"id={t['id']} · {t['title']} · {t['destination']} · {_fmt(t['start_date'])}→{_fmt(t['end_date'])} "
            f"({t['nights']} notti, {when}){who}")


@tool
async def trips_list() -> str:
    """Elenca i viaggi in programma (con id, date e destinazione)."""
    if _trips is None:
        return "Viaggi non disponibili."
    trips = await _trips.list_trips(_hh(), today=_today())
    if not trips:
        return "Nessun viaggio in programma."
    today = _today()
    return "\n".join(_summary(t, today) for t in trips)


class TripInput(BaseModel):
    title: str = Field(description="Nome breve, es. 'Weekend a Firenze', 'Ponte in Val d'Orcia'")
    destination: str = Field(description="Destinazione principale (città o zona)")
    start_date: str = Field(description="Partenza yyyy-MM-dd")
    end_date: str = Field(description="Ritorno yyyy-MM-dd")
    travelers: list[str] = Field(default_factory=list, description="Chi parte, se detto (nomi)")
    style: list[Style] = Field(default_factory=list, description="Tipo di viaggio: serve per la lista bagagli")
    abroad: bool = Field(default=False, description="True se fuori dall'Italia")
    transport: str | None = Field(default=None, description="es. 'auto', 'treno Frecciarossa', 'volo FCO-BCN'")
    lodging: str | None = Field(default=None, description="Dove si dorme, se noto")
    notes: str | None = None


@tool(args_schema=TripInput)
async def trip_create(title: str, destination: str, start_date: str, end_date: str, travelers: list[str] | None = None,
                      style: list[str] | None = None, abroad: bool = False, transport: str | None = None,
                      lodging: str | None = None, notes: str | None = None) -> str:
    """Crea un viaggio. Poi di solito: trip_packing per la lista bagagli e trip_add_items per l'itinerario."""
    if _trips is None:
        return "Viaggi non disponibili."
    if start_date < _today().isoformat():
        return f"La partenza {start_date} è nel passato: chiedi la data giusta."
    try:
        tid = await _trips.create(_hh(), title, destination, start_date, end_date, travelers=travelers, style=style,
                                  abroad=abroad, transport=transport, lodging=lodging, notes=notes)
    except ValueError as e:
        return f"Date non valide: {e}."
    _changed()
    t = await _trips.get(_hh(), tid, full=False)
    probs = doc_problems(await _trips.docs(_hh()), t)
    return (f"Viaggio creato: {_summary(t, _today())}."
            + (" ATTENZIONE documenti: " + "; ".join(probs) + "." if probs else ""))


class TripUpdateInput(BaseModel):
    trip_id: int
    title: str | None = None
    destination: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    travelers: list[str] | None = None
    style: list[Style] | None = None
    abroad: bool | None = None
    transport: str | None = None
    lodging: str | None = None
    notes: str | None = None
    status: Literal["planned", "done", "cancelled"] | None = Field(default=None, description="cancelled = annullato")


@tool(args_schema=TripUpdateInput)
async def trip_update(trip_id: int, **fields) -> str:
    """Modifica un viaggio (date, alloggio, trasporto, chi parte…) o lo annulla (status=cancelled)."""
    if _trips is None:
        return "Viaggi non disponibili."
    try:
        ok = await _trips.update(_hh(), trip_id, **fields)
    except ValueError:
        return "Data non valida: usa yyyy-MM-dd."
    if not ok:
        return "Viaggio non trovato o niente da cambiare."
    _changed()
    return "Viaggio aggiornato."


@tool
async def trip_view(trip_id: int) -> str:
    """Dettaglio di un viaggio: itinerario giorno per giorno, cose ancora da fare/mettere in valigia, documenti."""
    if _trips is None:
        return "Viaggi non disponibili."
    t = await _trips.get(_hh(), trip_id)
    if not t:
        return "Viaggio non trovato."
    lines = [_summary(t, _today())]
    for k, label in (("transport", "Trasporto"), ("lodging", "Alloggio"), ("notes", "Note")):
        if t.get(k):
            lines.append(f"{label}: {t[k]}")
    if t["items"]:
        lines.append("Itinerario:")
        for i in t["items"]:
            lines.append(f"- id={i['id']} · {_fmt(i['day'])} {i['time'] or ''} · [{i['kind']}] {i['title']}"
                         + (f" · {i['place']}" if i["place"] else "") + (f" · {i['notes']}" if i["notes"] else ""))
    else:
        lines.append("Itinerario: ancora vuoto.")
    todo = [c for c in t["checklist"] if not c["checked"]]
    lines.append(f"Lista: {len(t['checklist']) - len(todo)}/{len(t['checklist'])} fatte"
                 + (" · mancano: " + ", ".join(c["text"] for c in todo[:15]) + (f" e altre {len(todo) - 15}" if len(todo) > 15 else "")
                    if todo else ""))
    probs = doc_problems(await _trips.docs(_hh()), t)
    if probs:
        lines.append("Documenti: " + "; ".join(probs))
    return "\n".join(lines)


class ItineraryItem(BaseModel):
    day: str = Field(description="Giorno yyyy-MM-dd, dentro le date del viaggio")
    time: str | None = Field(default=None, description="HH:mm, se c'è un orario")
    title: str = Field(description="es. 'Visita a Pienza', 'Treno per Firenze', 'Cena da …'")
    kind: Literal["trasporto", "alloggio", "attività", "cibo", "altro"] = "attività"
    place: str | None = Field(default=None, description="Luogo o indirizzo")
    notes: str | None = Field(default=None, description="Consigli, durata, costo indicativo")
    booking_ref: str | None = Field(default=None, description="Codice di prenotazione, se l'utente lo dà")
    link: str | None = Field(default=None, description="Link https utile (prenotazione, sito del museo)")


class ItineraryInput(BaseModel):
    trip_id: int
    items: list[ItineraryItem]
    replace_days: bool = Field(default=False, description="True = sostituisce le tappe già presenti in quei giorni")


@tool(args_schema=ItineraryInput)
async def trip_add_items(trip_id: int, items: list[ItineraryItem], replace_days: bool = False) -> str:
    """Aggiunge tappe all'itinerario (o rifà interi giorni con replace_days)."""
    if _trips is None:
        return "Viaggi non disponibili."
    data = [i.model_dump() if hasattr(i, "model_dump") else dict(i) for i in items]
    try:
        n = await _trips.add_items(_hh(), trip_id, data, replace_days)
    except KeyError:
        return "Viaggio non trovato."
    except ValueError as e:
        return f"Non aggiunto: {e}."
    _changed()
    return f"Itinerario aggiornato: {n} tappe."


@tool
async def trip_remove_item(trip_id: int, item_id: int) -> str:
    """Toglie una tappa dall'itinerario (id da trip_view)."""
    if _trips is None:
        return "Viaggi non disponibili."
    ok = await _trips.remove_item(_hh(), trip_id, item_id)
    if ok:
        _changed()
    return "Tappa tolta." if ok else "Tappa non trovata."


@tool
async def trip_weather(trip_id: int) -> str:
    """Previsioni meteo a destinazione per le date del viaggio (disponibili solo nei 16 giorni prima)."""
    if _trips is None or _weather is None:
        return "Meteo non disponibile."
    t = await _trips.get(_hh(), trip_id, full=False)
    if not t:
        return "Viaggio non trovato."
    place, days = await _weather.between(t["destination"], _turn().tz, t["start_date"], t["end_date"])
    if not days:
        return (f"Previsioni per {t['destination']} non ancora disponibili: escono circa 2 settimane prima. "
                "Dai consigli in base alla stagione e al clima tipico del posto, dicendo che sono indicativi.")
    return f"Meteo a {place}:\n" + "\n".join(
        f"- {_fmt(d['date'])}: {d['desc']}, {d['tmin']}–{d['tmax']}°C"
        + (f", pioggia {d['rain_prob']}%" if d.get("rain_prob") is not None else "") for d in days)


class PackingInput(BaseModel):
    trip_id: int
    extra: list[str] = Field(default_factory=list, description="Voci in più chieste dall'utente o adatte al viaggio")
    category: Literal["Documenti", "Prima di partire", "Bagaglio", "Bagaglio a mano"] = Field(
        default="Bagaglio", description="Categoria delle voci in `extra`")
    template: bool = Field(default=True, description="True = genera anche la lista standard (durata, tipo, meteo)")


@tool(args_schema=PackingInput)
async def trip_packing(trip_id: int, extra: list[str] | None = None, category: str = "Bagaglio",
                       template: bool = True) -> str:
    """Crea/arricchisce la lista bagagli e cose da fare prima di partire. La lista standard tiene conto di notti,
    tipo di viaggio, estero, volo e meteo previsto; non duplica le voci già presenti."""
    if _trips is None:
        return "Viaggi non disponibili."
    t = await _trips.get(_hh(), trip_id, full=False)
    if not t:
        return "Viaggio non trovato."
    entries: list[tuple[str, str]] = []
    note = ""
    if template:
        tmin = tmax = None
        rain = False
        if _weather is not None:
            _, days = await _weather.between(t["destination"], _turn().tz, t["start_date"], t["end_date"])
            if days:
                tmin, tmax = min(d["tmin"] for d in days), max(d["tmax"] for d in days)
                rain = any((d.get("rain_prob") or 0) >= 40 for d in days)
                note = f" (meteo previsto {tmin}–{tmax}°C{', possibile pioggia' if rain else ''})"
        flight = "volo" in (t.get("transport") or "").lower() or "aereo" in (t.get("transport") or "").lower()
        entries += packing_template(t["nights"], t["style"], t["abroad"], tmin, tmax, rain, flight)
    entries += [(category, e) for e in extra or []]
    n = await _trips.checklist_add(_hh(), trip_id, entries)
    _changed()
    return f"Lista aggiornata: {n} voci nuove{note}. È nell'app, sezione Viaggi, da spuntare."


# I documenti personali (passaporto, carta d'identità…) NON passano dai modelli: stanno nella sezione Documenti
# dell'app (documents.py). Il controllo "scade prima del rientro" lo fa il server in codice nella scheda del viaggio.


TRAVEL_TOOLS = [trips_list, trip_create, trip_update, trip_view, trip_add_items, trip_remove_item, trip_weather,
                trip_packing]


# ===========================================================================
# Voli (SerpApi / Google Flights) e treni (link + ViaggiaTreno)
# ===========================================================================
_flights = None   # transport.Flights
_trains = None    # transport.TrainStatus
_last: dict[str, dict] = {}   # ultima ricerca voli per utente: {"options", "url", "params", "ts"}


def configure_transport(flights=None, trains=None) -> None:
    global _flights, _trains
    _flights, _trains = flights, trains


class FlightSearchInput(BaseModel):
    origin: str = Field(description="Codice IATA dell'aeroporto di partenza, o più codici separati da virgola "
                                    "(Roma: 'FCO,CIA'; Milano: 'MXP,LIN,BGY')")
    destination: str = Field(description="Codice IATA di arrivo, anche più codici separati da virgola")
    outbound_date: str = Field(description="Andata yyyy-MM-dd")
    return_date: str | None = Field(default=None, description="Ritorno yyyy-MM-dd; null = solo andata")
    adults: int = Field(default=1, ge=1, le=9)
    children: int = Field(default=0, ge=0, le=8)
    travel_class: Literal["economy", "premium", "business", "first"] = "economy"
    nonstop: bool = Field(default=False, description="True = solo voli diretti")


@tool(args_schema=FlightSearchInput)
async def search_flights(origin: str, destination: str, outbound_date: str, return_date: str | None = None,
                         adults: int = 1, children: int = 0, travel_class: str = "economy",
                         nonstop: bool = False) -> str:
    """Cerca voli reali (Google Flights) con orari e prezzi in euro. Con return_date mostra le andate con il prezzo
    di andata e ritorno: per vedere i ritorni di un'opzione usa flight_return_options. Ogni ricerca consuma quota:
    non ripeterla senza motivo."""
    from .transport import TransportError, describe_option
    if _flights is None or not _flights.enabled:
        return ("Ricerca voli non configurata (manca SERPAPI_API_KEY). Indica all'utente di cercare su Google Flights "
                "o sul sito della compagnia; poi salva il volo scelto con trip_add_items.")
    try:
        res = await _flights.search(origin, destination, outbound_date, return_date, adults=adults, children=children,
                                    travel_class=travel_class, nonstop=nonstop)
    except (TransportError, ValueError) as e:
        return f"Ricerca voli non riuscita: {e}."
    if not res["options"]:
        return "Nessun volo trovato per quella tratta e data. Prova altri aeroporti vicini o date diverse."
    _last[_turn().user_id] = {**res, "params": {"origin": origin, "destination": destination, "outbound_date":
                              outbound_date, "return_date": return_date, "adults": adults, "children": children,
                              "travel_class": travel_class, "nonstop": nonstop}, "returns": None}
    head = (f"Voli {'andata e ritorno (prezzo A/R)' if res['round_trip'] else 'solo andata'}, "
            f"{adults + children} passeggeri, ★ = consigliati da Google:")
    lines = [head] + [describe_option(i, o) for i, o in enumerate(res["options"], 1)]
    if res.get("url"):
        lines.append(f"Prenotazione e altre opzioni: {res['url']}")
    lines.append("Per salvarne uno nell'itinerario: trip_add_flight con il numero [n].")
    return "\n".join(lines)


@tool
async def flight_return_options(option: int) -> str:
    """Voli di ritorno compatibili con l'andata [option] dell'ultima ricerca andata/ritorno."""
    from .transport import TransportError, describe_option
    last = _last.get(_turn().user_id)
    if not last or not last["round_trip"]:
        return "Prima serve una ricerca andata e ritorno con search_flights."
    try:
        out = last["options"][option - 1]
    except IndexError:
        return "Numero di opzione non valido."
    if not out.get("departure_token"):
        return "Per questa opzione i ritorni si vedono solo su Google Flights: " + (last.get("url") or "")
    p = last["params"]
    try:
        res = await _flights.search(p["origin"], p["destination"], p["outbound_date"], p["return_date"],
                                    adults=p["adults"], children=p["children"], travel_class=p["travel_class"],
                                    nonstop=p["nonstop"], departure_token=out["departure_token"])
    except TransportError as e:
        return f"Ricerca ritorni non riuscita: {e}."
    last["returns"] = {"outbound": option, "options": res["options"]}
    return "\n".join([f"Ritorni per l'andata [{option}] (prezzo totale A/R):"] +
                     [describe_option(i, o) for i, o in enumerate(res["options"], 1)])


class AddFlightInput(BaseModel):
    trip_id: int
    option: int = Field(description="Numero [n] dell'ultima ricerca (andata o solo andata)")
    return_option: int | None = Field(default=None, description="Numero [n] da flight_return_options, se scelto")
    booking_ref: str | None = Field(default=None, description="Codice di prenotazione, se già prenotato")


@tool(args_schema=AddFlightInput)
async def trip_add_flight(trip_id: int, option: int, return_option: int | None = None,
                          booking_ref: str | None = None) -> str:
    """Salva nell'itinerario del viaggio il volo scelto (e il ritorno), con orari, numero di volo, prezzo e link per
    prenotare. NON prenota: dillo all'utente."""
    from .transport import _dur
    last = _last.get(_turn().user_id)
    if not last:
        return "Non ho una ricerca voli recente: prima search_flights."
    chosen = []
    try:
        chosen.append(("Andata" if last["round_trip"] else "Volo", last["options"][option - 1]))
        if return_option is not None:
            ret = last.get("returns")
            if not ret or ret["outbound"] != option:
                return "Prima chiedi i ritorni di questa andata con flight_return_options."
            chosen.append(("Ritorno", ret["options"][return_option - 1]))
    except IndexError:
        return "Numero di opzione non valido."
    items = []
    for label, o in chosen:
        for leg in o["legs"]:
            items.append({
                "day": (leg["dep"] or "")[:10], "time": (leg["dep"] or "")[-5:], "kind": "trasporto",
                "title": f"{label}: volo {leg['flight'] or ''} {leg['from']}→{leg['to']}".replace("  ", " "),
                "place": f"{leg['from_name']} → {leg['to_name']}, arrivo {(leg['arr'] or '')[-5:]}",
                "notes": "; ".join(x for x in (leg["airline"], _dur(leg["duration"]),
                                               f"prezzo visto {o['price']} € (da verificare)" if o["price"] else None,
                                               "da prenotare" if not booking_ref else None) if x),
                "booking_ref": booking_ref, "link": last.get("url")})
    try:
        n = await _trips.add_items(_hh(), trip_id, items, allow_outside=True)
    except KeyError:
        return "Viaggio non trovato."
    except ValueError as e:
        return f"Non salvato: {e}."
    _changed()
    return f"Salvati {n} voli nell'itinerario" + ("" if booking_ref else " (non ancora prenotati: il link è nella tappa).")


class TrainLinksInput(BaseModel):
    origin: str = Field(description="Città o stazione di partenza")
    destination: str = Field(description="Città o stazione di arrivo")
    day: str = Field(description="yyyy-MM-dd")
    time: str | None = Field(default=None, description="HH:mm indicativo")


@tool(args_schema=TrainLinksInput)
async def train_options(origin: str, destination: str, day: str, time: str | None = None) -> str:
    """Link per vedere orari e comprare i biglietti del treno (Trenitalia, Italo). Alfred NON conosce orari e prezzi
    dei treni: non inventarli. Quando l'utente sceglie un treno, salvalo con trip_add_items (kind 'trasporto',
    titolo con categoria e numero, es. 'Frecciarossa 9541 Roma→Firenze'): così il giorno del viaggio controllo i ritardi."""
    from .transport import train_links
    links = train_links(origin, destination, day, time)
    return "Treni " + f"{origin} → {destination} il {day}:\n" + "\n".join(f"- {k}: {v}" for k, v in links.items())


@tool
async def train_status(train_number: str) -> str:
    """Stato in tempo reale di un treno italiano (rete RFI, soprattutto Trenitalia) dal numero: ritardo, ultima
    stazione, binario, soppressione. Fonte ViaggiaTreno, non ufficiale."""
    from .transport import describe_status
    if _trains is None or not _trains.enabled:
        return "Controllo treni non attivo."
    s = await _trains.status(re.sub(r"\D", "", train_number), _turn().tz)
    if not s:
        return ("Non trovo questo treno su ViaggiaTreno: il numero potrebbe essere sbagliato, il treno non viaggia "
                "oggi o il servizio non risponde. Per Italo controlla l'app Italo.")
    return describe_status(s)


TRAVEL_TOOLS += [search_flights, flight_return_options, trip_add_flight, train_options, train_status]
