"""SolarCast web API (Application Runtime: R-12 and R-13).

For now every endpoint answers with dummy data from app/dummy.py. The paths
and the JSON shapes are the ones the frontend uses, so the real version only
has to change what happens inside each function.

Run from the repository root:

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

from . import dummy, history as demo_history, metrics
from .optimizer import ForecastUnavailable, ScheduleUnavailable, optimize_day, solar_forecast_for_day

@asynccontextmanager
async def lifespan(_app):
    log = logging.getLogger("uvicorn.error")
    try:
        log.info("Demo history: recommendations for %s day(s)", demo_history.seed())
    except psycopg.Error as error:
        log.warning("No demo history, the database failed: %s", error)
    yield


app = FastAPI(title="SolarCast API", version="0.1.0", lifespan=lifespan)
metrics.install(app)


# ---------------------------------------------------------------- auth

def current_user(authorization: str = Header(default="")) -> str:
    token = authorization.removeprefix("Bearer ").strip()
    username = dummy.TOKENS.get(token)
    if username is None:
        raise HTTPException(401, "Sessão inválida ou expirada.")
    return username


class LoginIn(BaseModel):
    username: str
    password: str


class SignupIn(BaseModel):
    name: str = Field(min_length=1)
    username: str = Field(min_length=3)
    password: str = Field(min_length=4)


@app.post("/api/auth/login")
def login(body: LoginIn):
    token = dummy.login(body.username, body.password)
    if token is None:
        raise HTTPException(401, "Utilizador ou password errados.")
    return {"token": token, "user": dummy.public_user(body.username)}


@app.post("/api/auth/signup", status_code=201)
def signup(body: SignupIn):
    if body.username in dummy.USERS:
        raise HTTPException(409, "Esse utilizador já existe.")
    dummy.create_user(body.username, body.password, body.name)
    token = dummy.login(body.username, body.password)
    return {"token": token, "user": dummy.public_user(body.username)}


@app.post("/api/auth/logout", status_code=204)
def logout(authorization: str = Header(default="")):
    dummy.TOKENS.pop(authorization.removeprefix("Bearer ").strip(), None)


# ---------------------------------------------------------------- profile

class ProfileIn(BaseModel):
    tariff_eur_kwh: float | None = Field(default=None, gt=0, lt=5)


@app.get("/api/me")
def me(username: str = Depends(current_user)):
    return dummy.public_user(username)


@app.put("/api/me")
def update_me(body: ProfileIn, username: str = Depends(current_user)):
    dummy.USERS[username]["tariff_eur_kwh"] = body.tariff_eur_kwh
    return dummy.public_user(username)


# ---------------------------------------------------------------- dashboard

@app.get("/api/dashboard")
def dashboard(username: str = Depends(current_user)):
    hours = [(t.date(), t.hour) for t in dummy.last_hours(48)]
    series = []
    for day, hour in hours:
        regular, scheduled = dummy.consumption_kwh(username, day)
        series.append({
            "time": f"{day.isoformat()}T{hour:02d}:00:00Z",
            "consumption_kwh": round(regular[hour] + scheduled[hour], 3),
            "solar_kwh": dummy.solar_kwh(day)[hour],
        })
    return {
        "savings_last_24h_eur": dummy.savings_eur(username, hours[-24:]),
        "savings_last_week_eur": dummy.savings_eur(
            username, [(t.date(), t.hour) for t in dummy.last_hours(24 * 7)]),
        "num_appliances": len(dummy.appliances_of(username)),
        "hourly": series,
    }


# ---------------------------------------------------------------- appliances

class ApplianceIn(BaseModel):
    registration_number: int
    name: str | None = None


class ApplianceNameIn(BaseModel):
    name: str


@app.get("/api/appliances/search")
def search_appliances(q: str = "", username: str = Depends(current_user)):
    return dummy.search_catalogue(q)


@app.get("/api/me/appliances")
def my_appliances(username: str = Depends(current_user)):
    return dummy.appliances_of(username)


@app.post("/api/me/appliances", status_code=201)
def add_my_appliance(body: ApplianceIn, username: str = Depends(current_user)):
    if dummy.find_model(body.registration_number) is None:
        raise HTTPException(404, "Modelo não encontrado no catálogo.")
    return dummy.add_appliance(username, body.registration_number, body.name)


@app.put("/api/me/appliances/{appliance_id}")
def rename_my_appliance(appliance_id: int, body: ApplianceNameIn, username: str = Depends(current_user)):
    if not body.name.strip():
        raise HTTPException(400, "O nome da máquina não pode ficar vazio.")
    appliance = dummy.rename_appliance(username, appliance_id, body.name)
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


@app.get("/api/weeks/current")
def current_week(username: str = Depends(current_user)):
    today = dummy.today()
    start = dummy.week_start_of(today)
    return {
        "week_start": start.isoformat(),
        "week_end": (start + timedelta(days=6)).isoformat(),
        "today": today.isoformat(),
        "days": [d.isoformat() for d in dummy.week_days(start)],
    }


@app.get("/api/weeks/{week_start}/selection")
def get_selection(week_start: date, username: str = Depends(current_user)):
    return {"items": dummy.SELECTIONS.get((username, _check_week(week_start)), [])}


@app.put("/api/weeks/{week_start}/selection")
def put_selection(week_start: date, body: SelectionIn, username: str = Depends(current_user)):
    week = dummy.week_days(_check_week(week_start))
    items = []
    for item in body.items:
        appliance = dummy.appliance_by_id(username, item.user_appliance_id)
        if appliance is None or not appliance["schedulable"]:
            raise HTTPException(400, f"A máquina {item.user_appliance_id} não pode ser programada.")
        if any(d not in week for d in item.days):
            raise HTTPException(400, "Há dias fora desta semana.")
        if any(d < dummy.today() for d in item.days):
            raise HTTPException(400, "Não se pode programar um dia que já passou.")
        items.append({"user_appliance_id": item.user_appliance_id,
                      "days": sorted({d.isoformat() for d in item.days})})
    dummy.SELECTIONS[(username, week_start)] = items
    return {"items": items}


@app.post("/api/weeks/{week_start}/recommendations")
def make_recommendations(week_start: date, username: str = Depends(current_user)):
    """Optimize each selected day using the saved solar forecast and user appliances."""
    week_start = _check_week(week_start)
    selection = dummy.SELECTIONS.get((username, week_start), [])
    generated = {}
    for day in dummy.week_days(week_start):
        if day >= dummy.today():
            day_selection = [item for item in selection if day.isoformat() in item["days"]]
            if not day_selection:
                generated[day] = []
                continue
            try:
                solar, _source = solar_forecast_for_day(day, dummy.INSTALLATION["user_id"])
                generated[day] = optimize_day(username, day, day_selection, solar)
            except ForecastUnavailable as error:
                raise HTTPException(503, str(error)) from error
            except ScheduleUnavailable as error:
                raise HTTPException(422, str(error)) from error
    for day, recommendations in generated.items():
        dummy.replace_day_recommendations(username, day, recommendations)
    return week_recommendations(week_start, username)


@app.get("/api/weeks/{week_start}/recommendations")
def week_recommendations(week_start: date, username: str = Depends(current_user)):
    return [dummy.public_recommendation(r)
            for day in dummy.week_days(_check_week(week_start))
            for r in dummy.recommendations_for(username, day)]


@app.post("/api/recommendations/{rec_id}/decision")
def decide(rec_id: int, body: DecisionIn, username: str = Depends(current_user)):
    rec = dummy.RECOMMENDATIONS.get(rec_id)
    if rec is None or rec["username"] != username:
        raise HTTPException(404, "Recomendação não encontrada.")
    rec["status"] = body.decision
    return dummy.public_recommendation(rec)


# ---------------------------------------------------------------- daily view

@app.get("/api/days/{day}")
def day_view(day: date, username: str = Depends(current_user)):
    is_past = day < dummy.today()
    consumed = None
    if is_past:
        regular, scheduled = dummy.consumption_kwh(username, day)
        consumed = [round(r + s, 3) for r, s in zip(regular, scheduled)]
    solar = dummy.solar_kwh(day)
    if not is_past:
        try:
            solar, _source = solar_forecast_for_day(day, dummy.INSTALLATION["user_id"])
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
        "recommendations": [dummy.public_recommendation(r) for r in dummy.recommendations_for(username, day)],
    }


@app.post("/api/days/{day}/refresh")
def refresh_day(day: date, username: str = Depends(current_user)):
    """Updates the forecast of a day still to come and recomputes its schedule."""
    if day < dummy.today():
        raise HTTPException(409, "Só se pode atualizar a previsão de hoje ou de dias futuros.")
    selection = dummy.SELECTIONS.get((username, dummy.week_start_of(day)), [])
    day_selection = [item for item in selection if day.isoformat() in item["days"]]
    if not day_selection:
        dummy.replace_day_recommendations(username, day, [])
        return day_view(day, username)
    try:
        solar, _source = solar_forecast_for_day(day, dummy.INSTALLATION["user_id"])
        recommendations = optimize_day(username, day, day_selection, solar)
    except ForecastUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except ScheduleUnavailable as error:
        raise HTTPException(422, str(error)) from error
    dummy.replace_day_recommendations(username, day, recommendations)
    return day_view(day, username)


# ---------------------------------------------------------------- history

@app.get("/api/history")
def history(start: date, end: date, username: str = Depends(current_user)):
    end = min(end, dummy.today() - timedelta(days=1))
    if start > end:
        return {"days": []}
    if (end - start).days > 62:
        raise HTTPException(400, "Escolhe um intervalo de no máximo 2 meses.")
    days = []
    day = start
    while day <= end:
        regular, scheduled = dummy.consumption_kwh(username, day)
        days.append({"date": day.isoformat(),
                     "regular_kwh": round(sum(regular), 2),
                     "scheduled_kwh": round(sum(scheduled), 2)})
        day += timedelta(days=1)
    return {"days": days}


@app.get("/api/history/{day}")
def history_day(day: date, username: str = Depends(current_user)):
    regular, scheduled = dummy.consumption_kwh(username, day)
    return {"date": day.isoformat(),
            "hourly": [{"hour": h, "regular_kwh": regular[h], "scheduled_kwh": scheduled[h]}
                       for h in range(24)]}
