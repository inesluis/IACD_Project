"""SolarCast web API (Application Runtime: R-12 and R-13).

Everything a user saves is in PostgreSQL (repo.py): accounts, sessions, the
profile, appliances, weekly selections, recommendations and decisions.
app/dummy.py still gives the demo solar curve for past days and the hourly
consumption of the demo home. The paths and the JSON shapes are the ones the
frontend uses.

Run from the repository root, with the database up (docker compose up -d db):

    uvicorn backend.app.main:app --reload

Interactive documentation: http://localhost:8000/docs
"""
import logging
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Literal

import psycopg

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import dummy, history as demo_history, metrics, repo
from .db import connect_dict, get_conn, init_database
from .optimizer import ForecastUnavailable, ScheduleUnavailable, optimize_day, solar_forecast_for_day

@asynccontextmanager
async def lifespan(_app):
    log = logging.getLogger("uvicorn.error")
    try:
        init_database()
        with connect_dict() as conn:
            added = demo_history.ensure_demo_appliances(conn, demo_history.DEMO_USER)
            if added:
                log.info("Demo account: %s appliance(s) added from the catalogue", added)
            log.info("Demo history: recommendations for %s day(s)", demo_history.seed(conn))
    except (ValueError, psycopg.Error) as error:
        # The API still starts; every endpoint that needs the database answers 503.
        log.warning("The database is not available: %s", error)
    yield


app = FastAPI(title="SolarCast API", version="0.1.0", lifespan=lifespan)
metrics.install(app)


# ---------------------------------------------------------------- auth

def bearer_token(authorization: str = Header(default="")) -> str:
    return authorization.removeprefix("Bearer ").strip()


def current_user(token: str = Depends(bearer_token), conn=Depends(get_conn)) -> str:
    """The user_id of the session in the Authorization header, or 401."""
    user_id = repo.session_user(conn, token) if token else None
    if user_id is None:
        raise HTTPException(401, "Sessão inválida ou expirada.")
    return user_id


class LoginIn(BaseModel):
    username: str
    password: str


class SignupIn(BaseModel):
    name: str = Field(min_length=1)
    username: str = Field(min_length=3)
    password: str = Field(min_length=4)


@app.post("/api/auth/login")
def login(body: LoginIn, conn=Depends(get_conn)):
    user_id = repo.authenticate(conn, body.username, body.password)
    if user_id is None:
        raise HTTPException(401, "Utilizador ou password errados.")
    return {"token": repo.create_session(conn, user_id), "user": repo.public_user(conn, user_id)}


@app.post("/api/auth/signup", status_code=201)
def signup(body: SignupIn, conn=Depends(get_conn)):
    try:
        user_id = repo.create_user(conn, body.username, body.password, body.name)
    except repo.UsernameTaken:
        raise HTTPException(409, "Esse utilizador já existe.") from None
    return {"token": repo.create_session(conn, user_id), "user": repo.public_user(conn, user_id)}


@app.post("/api/auth/logout", status_code=204)
def logout(token: str = Depends(bearer_token), conn=Depends(get_conn)):
    if token:
        repo.delete_session(conn, token)


# ---------------------------------------------------------------- profile

class ProfileIn(BaseModel):
    tariff_eur_kwh: float | None = Field(default=None, gt=0, lt=5)


@app.get("/api/me")
def me(user_id: str = Depends(current_user), conn=Depends(get_conn)):
    return repo.public_user(conn, user_id)


@app.put("/api/me")
def update_me(body: ProfileIn, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    repo.set_tariff(conn, user_id, body.tariff_eur_kwh)
    return repo.public_user(conn, user_id)


# ---------------------------------------------------------------- dashboard

def accepted_by_day(conn, user_id: str, first_day: date, last_day: date) -> dict[date, list[dict]]:
    """The user's accepted recommendations from ``first_day`` to ``last_day``, by day."""
    by_day = {}
    for rec in repo.get_recommendations(conn, user_id, first_day, last_day, status="accepted"):
        by_day.setdefault(rec["date"], []).append(rec)
    return by_day


@app.get("/api/dashboard")
def dashboard(user_id: str = Depends(current_user), conn=Depends(get_conn)):
    hours = [(t.date(), t.hour) for t in dummy.last_hours(48)]
    week_hours = [(t.date(), t.hour) for t in dummy.last_hours(24 * 7)]
    accepted = accepted_by_day(conn, user_id, week_hours[0][0], week_hours[-1][0])
    series = []
    for day, hour in hours:
        regular, scheduled = dummy.consumption_kwh(user_id, day, accepted.get(day, []))
        series.append({
            "time": f"{day.isoformat()}T{hour:02d}:00:00Z",
            "consumption_kwh": round(regular[hour] + scheduled[hour], 3),
            "solar_kwh": dummy.solar_kwh(day)[hour],
        })
    tariff = repo.tariff(conn, user_id)
    return {
        "savings_last_24h_eur": dummy.savings_eur(user_id, hours[-24:], tariff, accepted),
        "savings_last_week_eur": dummy.savings_eur(user_id, week_hours, tariff, accepted),
        "num_appliances": len(repo.list_appliances(conn, user_id)),
        "hourly": series,
    }


# ---------------------------------------------------------------- appliances

class ApplianceIn(BaseModel):
    registration_number: int
    name: str | None = Field(default=None, max_length=80)   # None or blank: not named


class ApplianceNameIn(BaseModel):
    name: str = Field(max_length=80)


@app.get("/api/appliances/search")
def search_appliances(q: str = "", user_id: str = Depends(current_user), conn=Depends(get_conn)):
    return repo.search_catalogue(conn, q)


@app.get("/api/me/appliances")
def my_appliances(user_id: str = Depends(current_user), conn=Depends(get_conn)):
    return repo.list_appliances(conn, user_id)


@app.post("/api/me/appliances", status_code=201)
def add_my_appliance(body: ApplianceIn, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    appliance = repo.add_appliance(conn, user_id, body.registration_number, body.name)
    if appliance is None:
        raise HTTPException(404, "Modelo não encontrado no catálogo.")
    return appliance


@app.put("/api/me/appliances/{appliance_id}")
def rename_my_appliance(appliance_id: int, body: ApplianceNameIn,
                        user_id: str = Depends(current_user), conn=Depends(get_conn)):
    if not body.name.strip():
        raise HTTPException(400, "O nome da máquina não pode ficar vazio.")
    appliance = repo.rename_appliance(conn, user_id, appliance_id, body.name)
    if appliance is None:
        raise HTTPException(404, "Máquina não encontrada.")
    return appliance


# ---------------------------------------------------------------- weekly forecast

class SelectionItem(BaseModel):
    user_appliance_id: int
    days: list[date]


class SelectionIn(BaseModel):
    items: list[SelectionItem]


class DecisionIn(BaseModel):
    decision: Literal["accepted", "rejected"]


def _check_week(week_start: date) -> date:
    if week_start.weekday() != 0:
        raise HTTPException(400, "A semana começa à segunda-feira.")
    return week_start


def appliances_by_id(conn, user_id: str) -> dict[int, dict]:
    """The user's appliances by id, as optimize_day takes them."""
    return {a["id"]: a for a in repo.list_appliances(conn, user_id)}


@app.get("/api/weeks/current")
def current_week(user_id: str = Depends(current_user)):
    today = dummy.today()
    start = dummy.week_start_of(today)
    return {
        "week_start": start.isoformat(),
        "week_end": (start + timedelta(days=6)).isoformat(),
        "today": today.isoformat(),
        "days": [d.isoformat() for d in dummy.week_days(start)],
    }


@app.get("/api/weeks/{week_start}/selection")
def get_selection(week_start: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    week = dummy.week_days(_check_week(week_start))
    return {"items": repo.get_selection(conn, user_id, week[0], week[-1])}


@app.put("/api/weeks/{week_start}/selection")
def put_selection(week_start: date, body: SelectionIn,
                  user_id: str = Depends(current_user), conn=Depends(get_conn)):
    """Replace the selection of the days still to come; the days already past are kept."""
    week = dummy.week_days(_check_week(week_start))
    today = dummy.today()
    items = []
    for item in body.items:
        appliance = repo.get_appliance(conn, user_id, item.user_appliance_id)
        if appliance is None or not appliance["schedulable"]:
            raise HTTPException(400, f"A máquina {item.user_appliance_id} não pode ser programada.")
        if any(d not in week for d in item.days):
            raise HTTPException(400, "Há dias fora desta semana.")
        if any(d < today for d in item.days):
            raise HTTPException(400, "Não se pode programar um dia que já passou.")
        items.append({"user_appliance_id": item.user_appliance_id, "days": sorted(set(item.days))})
    if today <= week[-1]:
        repo.set_selection(conn, user_id, max(today, week[0]), week[-1], items)
    return {"items": repo.get_selection(conn, user_id, week[0], week[-1])}


def recompute_day(conn, user_id: str, day: date, selection: list[dict], appliances: dict[int, dict]) -> None:
    """Optimize ``day`` and save its recommendations (none if nothing is selected for it).

    Raises HTTPException 503 without a solar forecast, 422 if the machines do not fit.
    """
    if not any(day.isoformat() in item["days"] for item in selection):
        repo.replace_day_recommendations(conn, user_id, day, [])
        return
    try:
        solar, forecast_run_at = solar_forecast_for_day(day, user_id)
        recommendations = optimize_day(appliances, day, selection, solar)
    except ForecastUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except ScheduleUnavailable as error:
        raise HTTPException(422, str(error)) from error
    repo.replace_day_recommendations(conn, user_id, day, recommendations, forecast_run_at)


@app.post("/api/weeks/{week_start}/recommendations")
def make_recommendations(week_start: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    """Optimize each selected day still to come, with the saved solar forecast and the user's appliances.

    All or nothing: if one day fails, no day of the week changes.
    """
    week = dummy.week_days(_check_week(week_start))
    selection = repo.get_selection(conn, user_id, week[0], week[-1])
    appliances = appliances_by_id(conn, user_id)
    with conn.transaction():
        for day in week:
            if day >= dummy.today():
                recompute_day(conn, user_id, day, selection, appliances)
    return week_recommendations(week_start, user_id, conn)


@app.get("/api/weeks/{week_start}/recommendations")
def week_recommendations(week_start: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    week = dummy.week_days(_check_week(week_start))
    return repo.get_recommendations(conn, user_id, week[0], week[-1])


@app.post("/api/recommendations/{rec_id}/decision")
def decide(rec_id: int, body: DecisionIn, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    rec = repo.decide(conn, user_id, rec_id, body.decision)
    if rec is None:
        raise HTTPException(404, "Recomendação não encontrada.")
    return rec


# ---------------------------------------------------------------- daily view

@app.get("/api/days/{day}")
def day_view(day: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    is_past = day < dummy.today()
    recommendations = repo.get_recommendations(conn, user_id, day, day)
    consumed = None
    if is_past:
        accepted = [r for r in recommendations if r["status"] == "accepted"]
        regular, scheduled = dummy.consumption_kwh(user_id, day, accepted)
        consumed = [round(r + s, 3) for r, s in zip(regular, scheduled)]
    solar = dummy.solar_kwh(day)
    if not is_past:
        try:
            solar, _run = solar_forecast_for_day(day, user_id)
        except ForecastUnavailable:
            # Keep the demo graph available before a forecast has been saved.
            pass
    usual_load = dummy.baseline_kwh(day) or [0.0] * 24
    return {
        "date": day.isoformat(),
        "is_past": is_past,
        "hourly": [
            {"hour": h, "solar_kwh": solar[h], "baseline_kwh": usual_load[h],
             "consumed_kwh": consumed[h] if consumed else None}
            for h in range(24)
        ],
        "recommendations": recommendations,
    }


@app.post("/api/days/{day}/refresh")
def refresh_day(day: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    """Updates the forecast of a day still to come and recomputes its schedule."""
    if day < dummy.today():
        raise HTTPException(409, "Só se pode atualizar a previsão de hoje ou de dias futuros.")
    selection = repo.get_selection(conn, user_id, day, day)
    recompute_day(conn, user_id, day, selection, appliances_by_id(conn, user_id))
    return day_view(day, user_id, conn)


# ---------------------------------------------------------------- history

@app.get("/api/history")
def history(start: date, end: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    end = min(end, dummy.today() - timedelta(days=1))
    if start > end:
        return {"days": []}
    if (end - start).days > 62:
        raise HTTPException(400, "Escolhe um intervalo de no máximo 2 meses.")
    accepted = accepted_by_day(conn, user_id, start, end)
    days = []
    day = start
    while day <= end:
        regular, scheduled = dummy.consumption_kwh(user_id, day, accepted.get(day, []))
        days.append({"date": day.isoformat(),
                     "regular_kwh": round(sum(regular), 2),
                     "scheduled_kwh": round(sum(scheduled), 2)})
        day += timedelta(days=1)
    return {"days": days}


@app.get("/api/history/{day}")
def history_day(day: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    accepted = accepted_by_day(conn, user_id, day, day).get(day, [])
    regular, scheduled = dummy.consumption_kwh(user_id, day, accepted)
    return {"date": day.isoformat(),
            "hourly": [{"hour": h, "regular_kwh": regular[h], "scheduled_kwh": scheduled[h]}
                       for h in range(24)]}
