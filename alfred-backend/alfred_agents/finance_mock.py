"""Server FINTO dell'app di finanza, con dati di esempio, per provare l'agent Finanze prima di avere l'API vera.

    uvicorn alfred_agents.finance_mock:app --port 8090
    .env di Alfred:  FINANCE_API_URL=http://localhost:8090/alfred/v1   FINANCE_API_TOKEN=demo

Implementa esattamente il contratto di docs/finance_api.yaml: è anche un esempio di come farlo nella tua app.
"""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import Depends, FastAPI, Header, HTTPException, Query

TOKEN = "demo"
app = FastAPI(title="Finanze finte per Alfred")


def auth(authorization: str = Header(default="")) -> None:
    if authorization != f"Bearer {TOKEN}":
        raise HTTPException(401, "token non valido")


def _tx() -> list[dict]:
    today = date.today()
    rows = [(1, -62.40, "Esselunga", "Spesa"), (2, -38.00, "Trattoria da Enzo", "Ristoranti"),
            (3, -12.99, "Netflix", "Abbonamenti"), (4, 2150.00, "Stipendio", "Entrate"),
            (5, -55.00, "Eni", "Trasporti"), (6, -84.30, "Conad", "Spesa"), (7, -29.90, "Decathlon", "Sport"),
            (8, -9.99, "Spotify", "Abbonamenti"), (9, -110.00, "Enel Energia", "Casa"), (10, -24.50, "Farmacia", "Salute"),
            (11, -46.00, "Pizzeria Bonci", "Ristoranti"), (12, -71.20, "Esselunga", "Spesa")]
    return [{"id": f"t{i}", "date": (today - timedelta(days=i * 2)).isoformat(), "amount": a, "currency": "EUR",
             "description": m, "merchant": m, "category": c, "account": "Conto principale"} for i, a, m, c in rows]


@app.get("/alfred/v1/summary", dependencies=[Depends(auth)])
def summary(month: str = Query(...)):
    # server finto: le transazioni sono "gli ultimi 24 giorni", quindi il riepilogo le usa tutte per qualunque mese
    # (filtrando per mese, all'inizio di un mese lo stipendio cadeva nel mese prima e i numeri cambiavano col giorno)
    items = _tx()
    income = sum(t["amount"] for t in items if t["amount"] > 0)
    expenses = sum(t["amount"] for t in items if t["amount"] < 0)
    cats: dict[str, float] = {}
    for t in items:
        if t["amount"] < 0:
            cats[t["category"]] = cats.get(t["category"], 0) + t["amount"]
    return {"month": month, "currency": "EUR", "income": round(income, 2), "expenses": round(expenses, 2),
            "balance": round(income + expenses, 2),
            "by_category": [{"category": k, "amount": round(v, 2)} for k, v in cats.items()],
            "budgets": [{"category": "Spesa", "limit": 400, "spent": round(-cats.get("Spesa", 0), 2)},
                        {"category": "Ristoranti", "limit": 150, "spent": round(-cats.get("Ristoranti", 0), 2)}]}


@app.get("/alfred/v1/transactions", dependencies=[Depends(auth)])
def transactions(from_: str = Query(..., alias="from"), to: str = Query(...), category: str | None = None,
                 q: str | None = None, limit: int = 50):
    items = [t for t in _tx() if from_ <= t["date"] <= to]
    if category:
        items = [t for t in items if t["category"].lower() == category.lower()]
    if q:
        items = [t for t in items if q.lower() in (t["description"] + t["merchant"]).lower()]
    return {"items": items[:min(limit, 100)]}


@app.get("/alfred/v1/subscriptions", dependencies=[Depends(auth)])
def subscriptions():
    today = date.today()
    return {"items": [
        {"id": "s1", "name": "Netflix", "amount": 12.99, "currency": "EUR", "period": "monthly",
         "next_charge": (today + timedelta(days=5)).isoformat(), "category": "Svago"},
        {"id": "s2", "name": "Spotify", "amount": 9.99, "currency": "EUR", "period": "monthly",
         "next_charge": (today + timedelta(days=12)).isoformat(), "category": "Svago"},
        {"id": "s3", "name": "Palestra", "amount": 360.0, "currency": "EUR", "period": "yearly",
         "next_charge": (today + timedelta(days=40)).isoformat(), "category": "Sport"}]}


@app.get("/alfred/v1/upcoming", dependencies=[Depends(auth)])
def upcoming(days: int = 30):
    today = date.today()
    items = [
        {"id": "u1", "title": "Bolletta gas", "due_date": (today + timedelta(days=2)).isoformat(), "amount": 86.0,
         "currency": "EUR", "kind": "bill", "paid": False},
        {"id": "u2", "title": "Rata auto", "due_date": (today + timedelta(days=9)).isoformat(), "amount": 245.0,
         "currency": "EUR", "kind": "installment", "paid": False},
        {"id": "u3", "title": "Netflix", "due_date": (today + timedelta(days=5)).isoformat(), "amount": 12.99,
         "currency": "EUR", "kind": "subscription", "paid": False}]
    return {"items": [i for i in items if i["due_date"] <= (today + timedelta(days=days)).isoformat()]}
