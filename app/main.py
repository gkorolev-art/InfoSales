import base64
import csv
import io
import json
import os
import secrets
import uuid
from threading import Lock
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from app import analytics, claude, config, research, seed, store, search_budget, llm_budget
from app.domain import entity_id, fresh_publication, public_url, valid_inn

try:
    USERS = json.loads(config.AUTH_USERS) if config.AUTH_USERS else {}
    if not isinstance(USERS, dict) or any(not isinstance(v, str) or len(v) < 12 for v in USERS.values()):
        raise ValueError("AUTH_USERS: нужен JSON-объект с паролями от 12 символов")
except json.JSONDecodeError as e:
    raise RuntimeError("AUTH_USERS должен быть JSON-объектом") from e

if os.getenv("ENVIRONMENT") == "production" and not USERS:
    raise RuntimeError("Для серверного запуска настройте AUTH_USERS")


@asynccontextmanager
async def lifespan(app):
    store.init_db()
    seed.seed()
    yield
    research.pool.shutdown(wait=False)


app = FastAPI(title="InfoSales", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
research_start_lock = Lock()


@app.middleware("http")
async def access(request, call_next):
    if request.url.path == "/health":
        return await call_next(request)
    actor = None
    if USERS:
        try:
            scheme, token = request.headers.get("authorization", "").split(" ", 1)
            username, password = base64.b64decode(token, validate=True).decode().split(":", 1)
            expected = USERS.get(username, secrets.token_hex(24))
            if scheme.casefold() == "basic" and secrets.compare_digest(password.encode(), expected.encode()) and username in USERS:
                actor = username
        except (ValueError, UnicodeError):
            pass
        if not actor:
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="InfoSales UX"'})
    else:
        host = request.client.host if request.client else ""
        if host not in {"127.0.0.1", "::1", "testclient"} and not config.ALLOW_REMOTE_WITHOUT_AUTH:
            return JSONResponse({"detail": "Для сетевого доступа задайте AUTH_USERS на сервере."}, status_code=403)
        actor = "local"
    request.state.actor = actor
    if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
        origin = request.headers.get("origin")
        if origin and origin not in {str(request.base_url).rstrip("/"), os.getenv("PUBLIC_ORIGIN", "").rstrip("/")}:
            return JSONResponse({"detail": "Недопустимый источник запроса"}, status_code=403)
        try:
            if int(request.headers.get("content-length", "0")) > 24000:
                return JSONResponse({"detail": "Запрос слишком большой"}, status_code=413)
        except ValueError:
            return Response(status_code=400)
        if "application/json" not in request.headers.get("content-type", ""):
            return JSONResponse({"detail": "Ожидается JSON"}, status_code=415)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    return response


def get_entity(eid):
    e = analytics.entity(eid)
    if not e:
        rows = store.query("SELECT id,name,kind FROM profiles WHERE id=:e", {"e": eid})
        e = rows[0] if rows else None
    if not e:
        raise HTTPException(404, "Бренд не найден")
    return e


def period(p):
    if not 2000 <= p // 100 <= 2100 or not 1 <= p % 100 <= 12:
        raise HTTPException(422, "Некорректный период")


def check_period(start, end):
    period(start)
    period(end)
    if start > end:
        raise HTTPException(422, "Начало периода позже окончания")


def admin(request):
    allowed = os.getenv("ADMIN_USERS", "admin").split(",")
    if USERS and request.state.actor not in allowed:
        raise HTTPException(403, "Экспорт доступен организатору теста")


@app.get("/health")
def health():
    return {"status": "ok", "analytics_ready": config.ANALYTICS_PATH.exists()}


@app.get("/api/meta")
def meta(request: Request):
    return {**analytics.metadata(), "search_enabled": config.search_enabled(), "search_provider": config.SEARCH_PROVIDER, "llm_enabled": config.llm_enabled(), "llm_provider": config.LLM_PROVIDER, "llm_model": config.LLM_MODEL, "dadata_enabled": bool(config.DADATA_KEY), "actor": request.state.actor, "can_export": not USERS or request.state.actor in os.getenv("ADMIN_USERS", "admin").split(",")}


@app.get("/api/search-budget")
def budget_status():
    return search_budget.status() if config.SEARCH_PROVIDER == "tavily" else {"allowed": False, "reason": "Защита бесплатной квоты настроена для Tavily; этот провайдер не выбран"}


@app.get("/api/llm-budget")
def claude_budget_status():
    return llm_budget.status() if config.LLM_PROVIDER == "anthropic" else {"allowed": False, "reason": "Бюджет Claude не используется для другого LLM-провайдера"}


@app.get("/api/search")
def search(q: str = Query(min_length=1, max_length=120)):
    return {"results": analytics.search(q)}


@app.get("/api/recent")
def recent():
    return store.query("""SELECT p.id,p.name,p.kind,MAX(e.created_at) AS updated_at
        FROM events e JOIN profiles p ON e.entity_id=p.id
        WHERE e.name='card_opened' GROUP BY p.id,p.name,p.kind
        ORDER BY updated_at DESC,p.id LIMIT 25""")


@app.get("/api/competitor-options")
def competitor_options(category: str | None = Query(default=None, max_length=160)):
    return analytics.competitor_options(category)


class Draft(BaseModel):
    name: str = Field(min_length=2, max_length=120)


@app.post("/api/profiles")
def draft(body: Draft, request: Request):
    name = body.name.strip()
    if len(name) < 2:
        raise HTTPException(422, "Укажите название бренда")
    e = {"id": entity_id("research", name), "name": name, "kind": "research"}
    store.ensure_profile(e)
    store.event(request.state.actor, "draft_created", e["id"])
    return e


@app.get("/api/entities/{eid}")
def card(eid: str, request: Request, start: int = 202501, end: int = 202512):
    check_period(start, end)
    e = get_entity(eid)
    store.ensure_profile(e)
    store.event(request.state.actor, "card_opened", eid, {"start": start, "end": end})
    return {"entity": e, "facts": store.get_facts(eid), "report": analytics.report(e, start, end), "jobs": store.query("SELECT id,status,stage,updated_at,payload FROM jobs WHERE entity_id=:e ORDER BY created_at DESC LIMIT 3", {"e": eid})}


@app.get("/api/entities/{eid}/competitors")
def competitors(eid: str, start: int = 202501, end: int = 202512, ids: str = "", manual: bool = False):
    check_period(start, end)
    return analytics.competitors(get_entity(eid), start, end, [i for i in ids.split(",") if i][:10] if manual else None)


class Fact(BaseModel):
    kind: str
    label: str = Field(min_length=1, max_length=160)
    value: str = Field(min_length=1, max_length=2000)
    url: str = Field(min_length=8, max_length=2000)
    evidence: str = Field(default="", max_length=500)
    inn: str = Field(default="", max_length=12)
    published_at: str = Field(default="", max_length=10)

    @field_validator("kind")
    @classmethod
    def kind_ok(cls, v):
        if v not in {*claude.FACT_KINDS, "note"}:
            raise ValueError("Неизвестный тип сведений")
        return v

    @field_validator("url")
    @classmethod
    def url_ok(cls, v):
        if not public_url(v):
            raise ValueError("Укажите http(s)-ссылку на источник")
        return v

    @field_validator("inn")
    @classmethod
    def inn_ok(cls, v):
        if v and not valid_inn(v):
            raise ValueError("Проверьте контрольные цифры ИНН")
        return v


@app.post("/api/entities/{eid}/facts")
def add_fact(eid: str, body: Fact, request: Request):
    if (body.kind in {"news", "strategy", "analysis"} or body.published_at) and not fresh_publication(body.published_at):
        raise HTTPException(422, "Укажите дату публикации за последние два года.")
    store.ensure_profile(get_entity(eid))
    fact = store.add_fact(eid, {**body.model_dump(), "status": "manual", "origin": "participant", "author": request.state.actor})
    store.event(request.state.actor, "fact_added", eid, {"kind": body.kind})
    return fact


class Review(BaseModel):
    status: str


@app.post("/api/entities/{eid}/facts/{fid}/review")
def review(eid: str, fid: str, body: Review, request: Request):
    if body.status not in {"reviewed", "rejected"}:
        raise HTTPException(422, "Недопустимый статус")
    rows = store.query("SELECT payload FROM facts WHERE id=:id AND entity_id=:e", {"id": fid, "e": eid})
    if not rows:
        raise HTTPException(404, "Сведения не найдены")
    payload = {**json.loads(rows[0]["payload"]), "status": body.status, "reviewed_by": request.state.actor, "reviewed_at": store.now()}
    store.execute("UPDATE facts SET payload=:p WHERE id=:id", {"p": json.dumps(payload, ensure_ascii=False), "id": fid})
    store.event(request.state.actor, "fact_reviewed", eid, {"status": body.status, "fact_id": fid})
    return payload


@app.post("/api/entities/{eid}/research")
def research_start(eid: str, request: Request):
    with research_start_lock:
        return start_research_once(eid, request)


def start_research_once(eid, request):
    e = get_entity(eid)
    if not config.search_enabled():
        raise HTTPException(503, "Веб-поиск не подключён. Можно открыть поиск вручную и сохранить сведения с источником.")
    pending = store.query("SELECT id FROM jobs WHERE entity_id=:e AND status IN ('queued','running')", {"e": eid})
    if pending:
        return {"id": pending[0]["id"], "reused": True}
    recent = store.query("SELECT COUNT(*) AS n FROM jobs WHERE created_at>:t", {"t": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()})[0]["n"]
    if recent >= 10:
        raise HTTPException(429, "Достигнут лимит пилота: 10 исследований в час. Повторите позже.")
    jid, t = uuid.uuid4().hex, store.now()
    if config.LLM_PROVIDER == "anthropic" and config.llm_enabled():
        try:
            llm_budget.reserve(jid)
        except llm_budget.LLMBudgetBlocked as exc:
            store.event(request.state.actor, "research_llm_budget_blocked", eid)
            raise HTTPException(409, str(exc), headers={"X-InfoSales-Error": "budget_blocked"}) from None
    if config.SEARCH_PROVIDER == "tavily":
        try:
            search_budget.reserve(jid)
        except search_budget.BudgetBlocked as exc:
            llm_budget.release(jid)
            store.event(request.state.actor, "research_budget_blocked", eid)
            raise HTTPException(409, str(exc), headers={"X-InfoSales-Error": "budget_blocked"}) from None
    try:
        store.execute("INSERT INTO jobs VALUES (:id,:e,'queued','Ожидает запуска','{}',:t,:t)", {"id": jid, "e": eid, "t": t})
        store.event(request.state.actor, "research_started", eid)
        research.submit(jid, e)
    except Exception:
        if config.SEARCH_PROVIDER == "tavily":
            search_budget.release(jid)
        llm_budget.release(jid)
        store.job_update(jid, "failed", "Не удалось запустить исследование")
        raise HTTPException(503, "Исследование не запущено") from None
    return {"id": jid}


@app.get("/api/jobs/{jid}")
def job(jid: str):
    rows = store.query("SELECT id,status,stage,payload,updated_at FROM jobs WHERE id=:id", {"id": jid})
    if not rows:
        raise HTTPException(404)
    return rows[0]


class Feedback(BaseModel):
    entity_id: str | None = Field(default=None, max_length=40)
    task: str = Field(default="", max_length=200)
    rating: int = Field(ge=1, le=5)
    success: str = Field(default="partial", pattern="^(yes|partial|no)$")
    comment: str = Field(default="", max_length=3000)
    duration_seconds: int = Field(default=0, ge=0, le=86400)


@app.post("/api/feedback")
def feedback(body: Feedback, request: Request):
    store.execute("INSERT INTO feedback VALUES (:id,:a,:e,:p,:t)", {"id": uuid.uuid4().hex, "a": request.state.actor, "e": body.entity_id, "p": body.model_dump_json(), "t": store.now()})
    return {"saved": True}


class Event(BaseModel):
    name: str = Field(pattern="^(tab_opened|period_changed|search_submitted|source_opened|export_clicked|competitors_changed|session_started)$")
    entity_id: str | None = Field(default=None, max_length=40)
    value: str = Field(default="", max_length=200)


@app.post("/api/events")
def event(body: Event, request: Request):
    store.event(request.state.actor, body.name, body.entity_id, {"value": body.value})
    return {"saved": True}


def safe_csv(rows):
    output = io.StringIO()
    if rows:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v) for k, v in row.items()})
    return output.getvalue().encode("utf-8-sig")


@app.get("/api/admin/export/{table}")
def export_test(table: str, request: Request):
    admin(request)
    if table not in {"events", "feedback"}:
        raise HTTPException(404)
    return Response(safe_csv(store.query(f"SELECT * FROM {table} ORDER BY created_at")), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{table}.csv"'})


@app.get("/api/entities/{eid}/export")
def export_card(eid: str, request: Request, start: int = 202501, end: int = 202512):
    check_period(start, end)
    e = get_entity(eid)
    result = {"entity": e, "facts": store.get_facts(eid), "report": analytics.report(e, start, end), "period": {"start": start, "end": end}, "exported_at": store.now(), "notes": ["CRM: суммы собственной выгрузки, статус факта/плана требует проверки.", "Рейтинги не являются бюджетом или уникальным охватом.", "Digital-источник не загружен."]}
    store.event(request.state.actor, "export_clicked", eid)
    return Response(json.dumps(result, ensure_ascii=False, indent=2), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="infosales-{eid}.json"'})


STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
