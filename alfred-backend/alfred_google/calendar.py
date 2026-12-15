"""Google Calendar v3 (calendario principale dell'utente)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

BASE = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def _parse(value: dict) -> tuple[datetime | date | None, bool]:
    if not value:
        return None, False
    if "dateTime" in value:
        return datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00")), False
    if "date" in value:
        return date.fromisoformat(value["date"]), True
    return None, False


def compact_event(ev: dict, tz: ZoneInfo) -> dict[str, Any]:
    start, all_day = _parse(ev.get("start") or {})
    end, _ = _parse(ev.get("end") or {})
    out: dict[str, Any] = {"id": ev.get("id"), "title": ev.get("summary") or "(senza titolo)", "all_day": all_day}
    if isinstance(start, datetime):
        out["start"] = start.astimezone(tz).strftime("%Y-%m-%d %H:%M")
    elif start:
        out["start"] = start.isoformat()
    if isinstance(end, datetime):
        out["end"] = end.astimezone(tz).strftime("%Y-%m-%d %H:%M")
    elif end:
        out["end"] = (end - timedelta(days=1)).isoformat()  # per gli eventi di tutto il giorno "end" è esclusivo
    for k_src, k_dst in (("location", "location"), ("htmlLink", "link")):
        if ev.get(k_src):
            out[k_dst] = ev[k_src]
    if ev.get("attendees"):
        out["attendees"] = len(ev["attendees"])
    if ev.get("transparency") == "transparent":   # segnato «libero» in Google Calendar
        out["free"] = True
    if ev.get("description"):
        out["description"] = ev["description"][:300]
    return out


def event_body(title: str, start: datetime | date, end: datetime | date, tz: str, location: str | None = None,
               description: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"summary": title}
    if isinstance(start, datetime):
        body["start"] = {"dateTime": start.isoformat(), "timeZone": tz}
        body["end"] = {"dateTime": end.isoformat(), "timeZone": tz}
    else:  # tutto il giorno: la fine è esclusiva
        body["start"] = {"date": start.isoformat()}
        body["end"] = {"date": (end + timedelta(days=1)).isoformat()}
    if location:
        body["location"] = location
    if description:
        body["description"] = description
    return body


class Calendar:
    def __init__(self, auth):
        self.auth = auth

    async def list_events(self, user_id: str, start: datetime, end: datetime, tz: str, max_results: int = 50,
                          query: str | None = None) -> list[dict]:
        params = {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true",
                  "orderBy": "startTime", "maxResults": max_results, "timeZone": tz}
        if query:
            params["q"] = query
        r = await self.auth.request(user_id, "GET", BASE, params=params)
        z = ZoneInfo(tz)
        return [compact_event(e, z) for e in r.json().get("items", []) if e.get("status") != "cancelled"]

    async def get(self, user_id: str, event_id: str) -> dict:
        return (await self.auth.request(user_id, "GET", f"{BASE}/{event_id}")).json()

    async def create(self, user_id: str, body: dict) -> dict:
        return (await self.auth.request(user_id, "POST", BASE, json=body)).json()

    async def patch(self, user_id: str, event_id: str, body: dict) -> dict:
        return (await self.auth.request(user_id, "PATCH", f"{BASE}/{event_id}", json=body)).json()

    async def delete(self, user_id: str, event_id: str) -> None:
        await self.auth.request(user_id, "DELETE", f"{BASE}/{event_id}")
