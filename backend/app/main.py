"""SolarCast web API (Application Runtime: R-12 and R-13).

Everything a user saves is in PostgreSQL (repo.py): accounts, sessions, the
profile, appliances, weekly selections, recommendations and decisions.
app/dummy.py gives the hourly consumption of the demo home and energy.py the
sun and what was used of it. The paths and the JSON shapes are the ones the
frontend uses.

Runs in the backend container (backend/Dockerfile, docker-compose.yml). For
development, from the repository root, with the backend container stopped
(it holds port 8000):

    uvicorn backend.app.main:app --reload

Interactive documentation: http://localhost:8000/docs
"""
import logging
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Literal

import psycopg

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from api.weather import solar_forecast as weather_pipeline

from . import dummy, energy, history as demo_history, metrics, repo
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


# ---------------------------------------------------------------- health

@app.get("/api/health")
def health():
    """Liveness check, public: used by the Docker healthcheck (docker-compose.yml).

    Answers 200 whenever the API process is serving, even with the database
    down: the API is built to run without it (its endpoints then answer 503),
    and an unhealthy API would stop the frontend container from starting.
    The database state is reported in the body, for the demo and for debugging.
    """
    return {"status": "ok", "database": "up" if metrics.database_up() else "down"}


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

def recs_by_day(conn, user_id: str, first_day: date, last_day: date) -> dict[date, list[dict]]:
    """The user's recommendations from ``first_day`` to ``last_day``, by day."""
    by_day = {}
    for rec in repo.get_recommendations(conn, user_id, first_day, last_day):
        by_day.setdefault(rec["date"], []).append(rec)
    return by_day


def usual_hours(recs: list[dict]) -> list[dict]:
    """The same cycles, none of them followed (a skipped one still did not run)."""
    return [{**rec, "status": "skipped" if rec["status"] == "skipped" else "rejected"} for rec in recs]


@app.get("/api/dashboard")
def dashboard(user_id: str = Depends(current_user), conn=Depends(get_conn)):
    week_hours = [(t.date(), t.hour) for t in dummy.last_hours(24 * 7)]
    recs = recs_by_day(conn, user_id, week_hours[0][0], week_hours[-1][0])
    days = {}
    for day, _hour in week_hours:
        if day not in days:
            day_recs = recs.get(day, [])
            total = [sum(pair) for pair in zip(*dummy.consumption_kwh(user_id, day, day_recs))]
            usual = [sum(pair) for pair in zip(*dummy.consumption_kwh(user_id, day, usual_hours(day_recs)))]
            days[day] = energy.solar_for_day(day, user_id)[0], total, usual
    used = [min(days[day][0][hour], days[day][1][hour]) for day, hour in week_hours]
    gain = sum(used) - sum(min(days[day][0][hour], days[day][2][hour]) for day, hour in week_hours)
    tariff = repo.tariff(conn, user_id)

    def euros(kwh):
        return None if tariff is None else round(kwh * tariff, 2)

    return {
        "savings_last_24h_eur": euros(sum(used[-24:])),
        "savings_last_week_eur": euros(sum(used)),
        "gain_last_week_kwh": round(gain, 2),
        "gain_last_week_eur": euros(gain),
        "num_appliances": len(repo.list_appliances(conn, user_id)),
        "hourly": [{"time": f"{day.isoformat()}T{hour:02d}:00:00Z",
                    "consumption_kwh": round(days[day][1][hour], 3),
                    "solar_kwh": days[day][0][hour]}
                   for day, hour in week_hours[-48:]],
    }


# ---------------------------------------------------------------- appliances

class ApplianceIn(BaseModel):
    registration_number: int
    name: str | None = Field(default=None, max_length=80)   # None or blank: not named


class ApplianceNameIn(BaseModel):
    name: str = Field(max_length=80)
    uses_per_week: int | None = Field(default=None, ge=1, le=7)  # null = no limit


@app.get("/api/appliances/search")
def search_appliances(q: str = "", appliance_type: str | None = None,
                      limit: int = Query(repo.SEARCH_LIMIT, ge=1, le=500),
                      user_id: str = Depends(current_user), conn=Depends(get_conn)):
    return repo.search_catalogue(conn, q, appliance_type, limit)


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
    if appliance is not None and "uses_per_week" in body.model_fields_set:
        appliance = repo.set_uses_per_week(conn, user_id, appliance_id, body.uses_per_week)
    if appliance is None:
        raise HTTPException(404, "Máquina não encontrada.")
    return appliance


@app.delete("/api/me/appliances/{appliance_id}", status_code=204)
def remove_my_appliance(appliance_id: int, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    today = dummy.today()
    if not repo.remove_appliance(conn, user_id, appliance_id, today, energy.first_open_hour(today)):
        raise HTTPException(404, "Máquina não encontrada.")


# ---------------------------------------------------------------- weekly forecast

class SelectionItem(BaseModel):
    user_appliance_id: int
    days: list[date]


class SelectionIn(BaseModel):
    items: list[SelectionItem]


class DecisionIn(BaseModel):
    decision: Literal["accepted", "rejected", "skipped"]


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
        limit = appliance["uses_per_week"]
        if limit is not None:
            # A day the machine was not used does not count.
            skipped = {r["date"] for r in repo.get_recommendations(conn, user_id, week[0], week[-1], "skipped")
                       if r["user_appliance_id"] == item.user_appliance_id}
            # Days already past count too: the machine ran on them.
            past = sum(1 for saved in repo.get_selection(conn, user_id, week[0], today - timedelta(days=1))
                       if saved["user_appliance_id"] == item.user_appliance_id
                       for d in saved["days"] if date.fromisoformat(d) not in skipped)
            if past + len(set(item.days) - skipped) > limit:
                raise HTTPException(400, f"{appliance['name']}: no máximo {limit} vezes por semana "
                                         f"({past} em dias já passados). Tira um dia ou muda o "
                                         "número em Máquinas.")
        items.append({"user_appliance_id": item.user_appliance_id, "days": sorted(set(item.days))})
    if today <= week[-1]:
        repo.set_selection(conn, user_id, max(today, week[0]), week[-1], items)
    return {"items": repo.get_selection(conn, user_id, week[0], week[-1])}


def recompute_day(conn, user_id: str, day: date, selection: list[dict], appliances: dict[int, dict]) -> None:
    """Optimize ``day`` and save its recommendations (none if nothing is selected for it).

    Raises HTTPException 503 without a solar forecast, 422 if the machines do not fit.
    """
    # On today, what has already started stays as it is.
    first_hour = energy.first_open_hour(day)
    kept = [r for r in repo.get_recommendations(conn, user_id, day, day)
            if r["start_hour"] < first_hour or r["status"] == "skipped"]
    done = {r["user_appliance_id"] for r in kept}
    washed_by = max((r["end_hour"] for r in kept
                     if r["appliance_type"] == "maq_lavar" and r["status"] != "skipped"), default=0)
    if not any(day.isoformat() in item["days"] for item in selection):
        repo.replace_day_recommendations(conn, user_id, day, [], first_hour=first_hour)
        return
    try:
        solar, forecast_run_at = solar_forecast_for_day(day, user_id)
        recommendations = optimize_day(appliances, day, selection, solar, first_hour, done, washed_by)
    except ForecastUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except ScheduleUnavailable as error:
        raise HTTPException(422, str(error)) from error
    repo.replace_day_recommendations(conn, user_id, day, recommendations, forecast_run_at, first_hour)


def with_locks(user_id: str, recs: list[dict]) -> list[dict]:
    """``recs`` as the screens show them: locked or not, and for those still open
    the sun share of their hours under the newest forecast."""
    shown = []
    for rec in recs:
        locked = energy.is_locked(rec)
        share = {} if locked else current_share(user_id, rec)
        shown.append({**rec, **share, "locked": locked})
    return shown


def current_share(user_id: str, rec: dict) -> dict:
    # shortcut: each cycle on its own, without what another machine takes in the
    # same hours; the optimizer's joint numbers come back on the next recompute.
    solar, source = energy.solar_for_day(rec["date"], user_id)
    base = dummy.baseline_kwh(rec["date"])
    if source is None or base is None:
        return {}
    power = rec["energy_kwh"] / (rec["end_hour"] - rec["start_hour"])
    covered = sum(min(power, max(solar[h] - base[h], 0.0)) for h in range(rec["start_hour"], rec["end_hour"]))
    return {"solar_share": round(min(covered / rec["energy_kwh"], 1.0), 2)}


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
    return with_locks(user_id, repo.get_recommendations(conn, user_id, week[0], week[-1]))


@app.post("/api/recommendations/{rec_id}/decision")
def decide(rec_id: int, body: DecisionIn, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    rec = repo.get_recommendation(conn, user_id, rec_id)
    if rec is None:
        raise HTTPException(404, "Recomendação não encontrada.")
    if energy.is_locked(rec):
        raise HTTPException(409, "Essa hora já passou: a decisão já não pode mudar.")
    # The dryer goes after the wash: without the wash at its new hour, it follows.
    same_day = repo.get_recommendations(conn, user_id, rec["date"], rec["date"])
    if rec["appliance_type"] == "maq_secar" and body.decision == "accepted" and any(
            r["appliance_type"] == "maq_lavar" and r["status"] == "rejected" for r in same_day):
        raise HTTPException(409, "A lavagem está à tua hora habitual: aceita primeiro a lavagem.")
    with conn.transaction():
        decided = repo.decide(conn, user_id, rec_id, body.decision)
        if rec["appliance_type"] == "maq_lavar" and body.decision != "accepted":
            for other in same_day:
                if other["appliance_type"] == "maq_secar" and not energy.is_locked(other):
                    repo.decide(conn, user_id, other["id"], body.decision)
    return {**decided, "locked": False}


# ---------------------------------------------------------------- newer forecast

MIN_GAIN_KWH = 0.05  # less extra sun than this is not worth changing plans


def suggestion(conn, user_id: str, day: date, recs: list[dict]) -> dict | None:
    """Better hours for the recommendations of ``day`` that can still change, or None.

    Only when a forecast newer than theirs is saved and following it would use
    more sun. Nothing changes until the client accepts it.
    """
    open_recs = [r for r in recs if r["status"] in ("pending", "accepted") and not energy.is_locked(r)]
    if not open_recs:
        return None
    try:
        solar, run_at = solar_forecast_for_day(day, user_id)
    except ForecastUnavailable:
        return None
    seen = [r["seen_forecast_run_at"] or r["forecast_run_at"] for r in open_recs]
    if all(at and at >= run_at for at in seen):
        return None
    open_ids = {r["user_appliance_id"] for r in open_recs}
    selection = [{"user_appliance_id": r["user_appliance_id"], "days": [day.isoformat()]} for r in recs]
    washed_by = max((r["end_hour"] for r in recs if r["user_appliance_id"] not in open_ids
                     and r["appliance_type"] == "maq_lavar" and r["status"] != "skipped"), default=0)
    try:
        planned = optimize_day(appliances_by_id(conn, user_id), day, selection, solar,
                               energy.first_open_hour(day), {r["user_appliance_id"] for r in recs} - open_ids,
                               washed_by)
    except (ForecastUnavailable, ScheduleUnavailable):
        return None
    new = {r["user_appliance_id"]: {key: r[key] for key in ("start_hour", "end_hour", "solar_share")}
           for r in planned}

    def sun_used(hours):
        cycles = [{**r, **hours.get(r["user_appliance_id"], {}), "status": "accepted"}
                  if r["user_appliance_id"] in open_ids else r for r in recs]
        total = [sum(pair) for pair in zip(*dummy.consumption_kwh(user_id, day, cycles, planned=True))]
        return energy.self_used(solar, total)

    gain = sun_used(new) - sun_used({})
    if gain < MIN_GAIN_KWH:
        return None
    return {
        "forecast_run_at": run_at,
        "gain_kwh": round(gain, 2),
        "changes": [{"id": r["id"], "appliance": r["appliance"],
                     "start_hour": r["start_hour"], "end_hour": r["end_hour"],
                     "new": new[r["user_appliance_id"]]}
                    for r in open_recs
                    if r["user_appliance_id"] in new and new[r["user_appliance_id"]]["start_hour"] != r["start_hour"]],
    }


class SuggestionIn(BaseModel):
    accept: bool


@app.post("/api/days/{day}/suggestion")
def answer_suggestion(day: date, body: SuggestionIn,
                      user_id: str = Depends(current_user), conn=Depends(get_conn)):
    """Move to the hours of the newer forecast, or keep the ones there were."""
    recs = repo.get_recommendations(conn, user_id, day, day)
    offer = suggestion(conn, user_id, day, recs)
    if offer is None:
        raise HTTPException(409, "Já não há sugestão para este dia.")
    new = {change["id"]: change["new"] for change in offer["changes"]}
    with conn.transaction():
        for rec in recs:
            if not energy.is_locked(rec):
                repo.follow_forecast(conn, rec["id"], offer["forecast_run_at"],
                                     new.get(rec["id"]) if body.accept else None)
    return day_view(day, user_id, conn)


# ---------------------------------------------------------------- daily view

@app.get("/api/days/{day}")
def day_view(day: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    is_past = day < dummy.today()
    recs = repo.get_recommendations(conn, user_id, day, day)
    consumed, usual = (
        [round(sum(pair), 3) for pair in zip(*dummy.consumption_kwh(user_id, day, each, planned=not is_past))]
        for each in (recs, usual_hours(recs))
    )
    solar, solar_source = energy.solar_for_day(day, user_id)
    usual_load = dummy.baseline_kwh(day) or [0.0] * 24
    shown = []
    for rec in with_locks(user_id, recs):
        # A cycle that is not followed is drawn at the hour it really runs.
        start, end = (dummy.usual_cycle(rec) if rec["status"] == "rejected"
                      else (rec["start_hour"], rec["end_hour"]))
        shown.append({**rec, "shown_start_hour": start, "shown_end_hour": end})
    return {
        "date": day.isoformat(),
        "is_past": is_past,
        "solar_source": solar_source,
        "forecast_made_at": energy.forecast_made_at(day, user_id),
        "summary": energy.day_summary(solar, consumed, usual, repo.tariff(conn, user_id)),
        "hourly": [
            {"hour": h, "solar_kwh": solar[h], "baseline_kwh": usual_load[h],
             "consumed_kwh": consumed[h]}
            for h in range(24)
        ],
        "recommendations": shown,
        "suggestion": None if is_past else suggestion(conn, user_id, day, recs),
    }


def fetch_forecast() -> None:
    """Run the weather pipeline once: a new forecast from tomorrow to Sunday (never today)."""
    message = "Não foi possível ir buscar a previsão. Tenta daqui a pouco."
    try:
        failed = weather_pipeline.main()
    except Exception as error:
        raise HTTPException(503, message) from error
    if failed:
        raise HTTPException(503, message)
    energy.forget_solar()


@app.post("/api/days/{day}/refresh")
def refresh_day(day: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    """Fetches a new forecast. Saved recommendations stay; day_view offers better hours, if any."""
    if day < dummy.today():
        raise HTTPException(409, "Só se pode atualizar a previsão de hoje ou de dias futuros.")
    fetch_forecast()
    if not repo.get_recommendations(conn, user_id, day, day):  # nothing planned yet: plan it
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
    recs = recs_by_day(conn, user_id, start, end)
    days = []
    day = start
    while day <= end:
        regular, scheduled = dummy.consumption_kwh(user_id, day, recs.get(day, []))
        days.append({"date": day.isoformat(),
                     "regular_kwh": round(sum(regular), 2),
                     "scheduled_kwh": round(sum(scheduled), 2)})
        day += timedelta(days=1)
    return {"days": days}


@app.get("/api/history/{day}")
def history_day(day: date, user_id: str = Depends(current_user), conn=Depends(get_conn)):
    recs = repo.get_recommendations(conn, user_id, day, day)
    regular, scheduled = dummy.consumption_kwh(user_id, day, recs)
    return {"date": day.isoformat(),
            "hourly": [{"hour": h, "regular_kwh": regular[h], "scheduled_kwh": scheduled[h]}
                       for h in range(24)]}
