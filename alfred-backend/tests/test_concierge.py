import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from alfred_concierge import (BookingManager, BookingRequest, ConciergeConfig, ConciergeHandler, ConciergeService,
                              ConsentError, HandoffProvider, RequestQueueProvider)
from alfred_concierge.geo import geohash
from alfred_concierge.web_events import validate_events

NOW = datetime.now(timezone.utc)


def place(pid, name, rating, count, ptype="Ristorante italiano", price="PRICE_LEVEL_MODERATE", status="OPERATIONAL", phone="06 123"):
    return {"id": pid, "displayName": {"text": name}, "formattedAddress": f"Via {name}, Roma",
            "location": {"latitude": 41.9, "longitude": 12.5}, "rating": rating, "userRatingCount": count,
            "primaryTypeDisplayName": {"text": ptype}, "priceLevel": price, "businessStatus": status,
            "nationalPhoneNumber": phone, "googleMapsUri": f"https://maps.google.com/?cid={pid}",
            "photos": [{"name": f"places/{pid}/photos/p1", "authorAttributions": [{"displayName": "Mario"}]}]}


def tm_event(eid, name, days):
    start = (NOW + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": eid, "name": name, "url": f"https://www.ticketmaster.it/{eid}",
            "dates": {"start": {"dateTime": start}},
            "images": [{"url": "https://img/s.jpg", "ratio": "3_2", "width": 300}, {"url": "https://img/w.jpg", "ratio": "16_9", "width": 1024}],
            "priceRanges": [{"min": 35.0, "currency": "EUR"}],
            "classifications": [{"genre": {"name": "Rock"}}],
            "_embedded": {"venues": [{"name": "Palazzetto", "address": {"line1": "Viale Tiziano"}, "city": {"name": "Roma"},
                                      "location": {"latitude": "41.93", "longitude": "12.47"}}]}}


def make_service(calls, extractor=None, keys=True):
    def route(req: httpx.Request):
        calls.append(req)
        host, path = req.url.host, req.url.path
        if host == "places.googleapis.com" and path.endswith(":searchText"):
            body = json.loads(req.content)
            if req.headers["X-Goog-FieldMask"].startswith("places.location"):
                return httpx.Response(200, json={"places": [{"location": {"latitude": 41.9, "longitude": 12.49},
                                                             "formattedAddress": "Roma RM, Italia"}]})
            if body.get("includedType") == "restaurant":
                return httpx.Response(200, json={"places": [
                    place("a", "Trattoria Da Enzo", 4.6, 5200),
                    place("b", "Nuovo Bistrot", 5.0, 3),            # 5 stelle ma 3 recensioni: va dopo
                    place("c", "Chiuso", 4.9, 900, status="CLOSED_PERMANENTLY"),
                ]})
            return httpx.Response(200, json={"places": [place("h", "Hotel Roma", 4.2, 800, "Hotel", "PRICE_LEVEL_EXPENSIVE")]})
        if host == "places.googleapis.com" and path.endswith("/media"):
            assert req.url.params["skipHttpRedirect"] == "true"
            return httpx.Response(200, json={"photoUri": "https://lh3.googleusercontent.com/foto"})
        if host == "app.ticketmaster.com":
            return httpx.Response(200, json={"_embedded": {"events": [tm_event("e1", "Concerto Rock", 5), tm_event("e2", "Jazz", 2)]}})
        if host == "api.tavily.com":
            return httpx.Response(200, json={"results": [
                {"title": "Mercatini di Natale a Roma", "url": "https://eventi.example.it/mercatini", "content": "Dal 6 dicembre…"},
            ]})
        return httpx.Response(404)

    cfg = ConciergeConfig(google_places_key="g" if keys else None, ticketmaster_key="t" if keys else None,
                          tavily_key="v" if keys else None)
    return ConciergeService(cfg, http=httpx.AsyncClient(transport=httpx.MockTransport(route)), extractor=extractor)


async def fake_extractor(prompt, schema):
    soon = (NOW + timedelta(days=8)).astimezone(timezone(timedelta(hours=1))).isoformat()
    past = (NOW - timedelta(days=3)).isoformat()
    return {"events": [
        {"title": "Mercatini di Natale", "starts_at": soon, "ends_at": None, "venue": "Piazza Navona", "address": None,
         "url": "https://eventi.example.it/mercatini", "description": "Bancarelle e luci", "price": "Gratis", "category": "Mercatino"},
        {"title": "Evento inventato", "starts_at": soon, "ends_at": None, "venue": None, "address": None,
         "url": "https://sito-inventato.it/x", "description": "", "price": None, "category": None},
        {"title": "Evento passato", "starts_at": past, "ends_at": None, "venue": None, "address": None,
         "url": "https://eventi.example.it/mercatini", "description": "", "price": None, "category": None},
    ]}


def test_geohash_roma():
    assert geohash(41.9028, 12.4964, 5) == "sr2yk"


def test_ristoranti_ordinati_filtrati_con_foto():
    calls = []
    svc = make_service(calls)
    res = asyncio.run(svc.search("restaurant", "Roma"))
    titles = [c["title"] for c in res["cards"]]
    assert titles == ["Trattoria Da Enzo", "Nuovo Bistrot"]           # chiuso escluso, recensioni pesate
    c = res["cards"][0]
    assert c["type"] == "restaurant" and c["price"] == "€€" and c["cuisine"] == "Ristorante italiano"
    assert c["imageUrl"] == "https://lh3.googleusercontent.com/foto"
    assert "key=" not in c["imageUrl"] and "_photo" not in c and c["bookable"] is True
    assert c["attribution"] == "Dati: Google · Foto: Mario"
    search_body = next(json.loads(r.content) for r in calls if r.url.path.endswith(":searchText") and b"includedType" in r.content)
    assert search_body["textQuery"] == "ristoranti a Roma" and "locationBias" in search_body


def test_eventi_ticketmaster_e_web_validati():
    calls = []
    svc = make_service(calls, extractor=fake_extractor)
    res = asyncio.run(svc.search("event", "Roma"))
    titles = [c["title"] for c in res["cards"]]
    assert titles == ["Jazz", "Concerto Rock", "Mercatini di Natale"]   # in ordine di data
    assert "Evento inventato" not in titles and "Evento passato" not in titles
    rock = next(c for c in res["cards"] if c["title"] == "Concerto Rock")
    assert rock["imageUrl"] == "https://img/w.jpg" and rock["price"] == "da 35 €" and rock["venue"] == "Palazzetto"
    tm_req = next(r for r in calls if r.url.host == "app.ticketmaster.com")
    assert tm_req.url.params["geoPoint"] == geohash(41.9, 12.49, 7)


def test_altra_citta_e_cache():
    calls = []
    svc = make_service(calls)
    asyncio.run(svc.search("hotel", "Milano"))
    n = len(calls)
    out = asyncio.run(svc.search("hotel", "Milano"))
    assert len(calls) == n and out["city"] == "Milano"                # seconda volta dalla cache


def test_senza_chiavi_nessuna_chiamata():
    calls = []
    svc = make_service(calls, keys=False)
    assert asyncio.run(svc.search(None, "Roma"))["cards"] == [] and calls == []


def test_validate_events_orizzonte():
    cfg = ConciergeConfig()
    far = (NOW + timedelta(days=200)).isoformat()
    assert validate_events([{"title": "X", "starts_at": far, "url": "u"}], {"u"}, cfg, NOW) == []
    naive = (NOW + timedelta(days=1)).replace(tzinfo=None).isoformat(timespec="minutes")
    ok = validate_events([{"title": "Y", "starts_at": naive, "url": "u"}], {"u"}, cfg, NOW)
    assert len(ok) == 1 and ok[0]["attribution"].startswith("Fonte:")


# ---------------- prenotazioni e consenso ----------------

class Clock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


CARD = {"id": "gp:a", "type": "restaurant", "title": "Trattoria Da Enzo", "phone": "06 123",
        "actionUrl": "https://daenzo.it"}


def test_consenso_obbligatorio_e_monouso():
    clock = Clock()
    mgr = BookingManager([HandoffProvider()], ttl_s=600, clock=clock)
    prop = asyncio.run(mgr.propose(CARD, BookingRequest(date="2026-12-05", time="20:30", party_size=4), owner="u1"))
    assert prop.to_payload()["requiresConsent"] is True and "4 persone" in prop.quote.summary

    with pytest.raises(ConsentError):
        asyncio.run(mgr.confirm(prop.id, "u1", consent=False))       # niente consenso
    with pytest.raises(ConsentError):
        asyncio.run(mgr.confirm(prop.id, "intruso", consent=True))   # altro utente
    _, res = asyncio.run(mgr.confirm(prop.id, "u1", consent=True))
    assert res.status == "handoff" and res.url == "https://daenzo.it"
    with pytest.raises(ConsentError):
        asyncio.run(mgr.confirm(prop.id, "u1", consent=True))        # già usata


def test_proposta_scaduta():
    clock = Clock()
    mgr = BookingManager([HandoffProvider()], ttl_s=600, clock=clock)
    prop = asyncio.run(mgr.propose(CARD, BookingRequest(date="2026-12-05"), owner="u1"))
    clock.t += 601
    with pytest.raises(ConsentError, match="scaduta"):
        asyncio.run(mgr.confirm(prop.id, "u1", consent=True))


def test_richiesta_al_locale_e_fallimento_fornitore():
    sent = []

    async def on_request(card, req, ref):
        sent.append((card["title"], req.party_size, ref))

    mgr = BookingManager([RequestQueueProvider(on_request), HandoffProvider()])
    prop = asyncio.run(mgr.propose(CARD, BookingRequest(date="2026-12-05", party_size=3), owner="u1"))
    assert prop.provider == "request"
    _, res = asyncio.run(mgr.confirm(prop.id, "u1", consent=True))
    assert res.status == "pending" and sent[0][:2] == ("Trattoria Da Enzo", 3) and res.reference.startswith("REQ-")

    async def broken(card, req, ref):
        raise RuntimeError("locale irraggiungibile")
    mgr = BookingManager([RequestQueueProvider(broken)])
    prop = asyncio.run(mgr.propose(CARD, BookingRequest(date="2026-12-05"), owner="u1"))
    _, res = asyncio.run(mgr.confirm(prop.id, "u1", consent=True))
    assert res.status == "failed" and "irraggiungibile" in res.message


def test_flusso_websocket_completo():
    calls = []
    svc = make_service(calls)
    h = ConciergeHandler(svc, BookingManager([HandoffProvider()]))
    cards = asyncio.run(h.handle({"type": "concierge.request", "payload": {"type": "restaurant"}}, owner="u1"))
    assert cards["type"] == "concierge.cards" and cards["payload"]["city"] == "Roma"
    card_id = cards["payload"]["cards"][0]["id"]

    no_date = asyncio.run(h.handle({"type": "concierge.book", "payload": {"cardId": card_id}}, "u1"))
    assert no_date["type"] == "error" and "giorno" in no_date["payload"]["message"]

    prop = asyncio.run(h.handle({"type": "concierge.book", "payload": {
        "cardId": card_id, "date": "2026-12-05", "time": "20:30", "partySize": 2}}, "u1"))
    assert prop["type"] == "concierge.booking.proposal"
    pid = prop["payload"]["proposalId"]

    denied = asyncio.run(h.handle({"type": "concierge.book.confirm", "payload": {"proposalId": pid}}, "u1"))
    assert denied["type"] == "error" and denied["payload"]["code"] == "consent"

    ok = asyncio.run(h.handle({"type": "concierge.book.confirm", "payload": {"proposalId": pid, "consent": True}}, "u1"))
    assert ok["type"] == "concierge.booking.result" and ok["payload"]["status"] == "handoff"

    unknown = asyncio.run(h.handle({"type": "concierge.book", "payload": {"cardId": "gp:inventata", "date": "2026-12-05"}}, "u1"))
    assert unknown["type"] == "error"                                  # il server non si fida di card non mostrate
