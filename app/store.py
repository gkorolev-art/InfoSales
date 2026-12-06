import json
import uuid
from datetime import datetime, timezone
from sqlalchemy import create_engine, text
from app.config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args={"check_same_thread": False, "timeout": 30} if DATABASE_URL.startswith("sqlite") else {})


def now():
    return datetime.now(timezone.utc).isoformat()


def init_db():
    with engine.begin() as conn:
        for sql in [
            "CREATE TABLE IF NOT EXISTS profiles (id VARCHAR(40) PRIMARY KEY, name TEXT NOT NULL, kind VARCHAR(30) NOT NULL, updated_at TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS facts (id VARCHAR(40) PRIMARY KEY, entity_id VARCHAR(40) NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS jobs (id VARCHAR(40) PRIMARY KEY, entity_id VARCHAR(40) NOT NULL, status VARCHAR(30) NOT NULL, stage TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS events (id VARCHAR(40) PRIMARY KEY, actor TEXT NOT NULL, name TEXT NOT NULL, entity_id TEXT, payload TEXT NOT NULL, created_at TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS feedback (id VARCHAR(40) PRIMARY KEY, actor TEXT NOT NULL, entity_id TEXT, payload TEXT NOT NULL, created_at TEXT NOT NULL)",
            "CREATE INDEX IF NOT EXISTS facts_entity ON facts(entity_id)",
            "CREATE INDEX IF NOT EXISTS jobs_entity ON jobs(entity_id)",
            "CREATE TABLE IF NOT EXISTS search_budget (scope VARCHAR(40) PRIMARY KEY, charged INTEGER NOT NULL, reserved INTEGER NOT NULL, updated_at TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS search_reservations (job_id VARCHAR(40) PRIMARY KEY, remaining INTEGER NOT NULL, created_at TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS search_budget_halt (scope VARCHAR(40) PRIMARY KEY, reason TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS llm_budget (scope VARCHAR(40) PRIMARY KEY, spent_nano BIGINT NOT NULL, reserved_nano BIGINT NOT NULL, halt_reason TEXT NOT NULL, updated_at TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS llm_reservations (job_id VARCHAR(40) PRIMARY KEY, model TEXT NOT NULL, amount_nano BIGINT NOT NULL, status VARCHAR(30) NOT NULL, payload TEXT NOT NULL, updated_at TEXT NOT NULL)",
        ]:
            conn.execute(text(sql))
        conn.execute(text("UPDATE jobs SET status='interrupted', stage='Сервер перезапущен. Запустите исследование повторно.' WHERE status IN ('queued','running')"))


def query(sql, params=None):
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text(sql), params or {}).mappings()]


def execute(sql, params):
    with engine.begin() as conn:
        conn.execute(text(sql), params)


def ensure_profile(entity):
    execute("INSERT INTO profiles(id,name,kind,updated_at) VALUES (:id,:name,:kind,:t) ON CONFLICT(id) DO UPDATE SET name=excluded.name, updated_at=excluded.updated_at", {"id": entity["id"], "name": entity["name"], "kind": entity["kind"], "t": now()})


def get_facts(eid):
    from app.domain import fresh_publication

    facts = [json.loads(r["payload"]) for r in query("SELECT payload FROM facts WHERE entity_id=:e ORDER BY created_at DESC", {"e": eid})]
    return [
        fact for fact in facts
        if not (fact["kind"] in {"news", "strategy", "analysis"} or fact.get("published_at"))
        or fresh_publication(fact.get("published_at"))
    ]


def add_fact(eid, payload, fid=None):
    fid = fid or uuid.uuid4().hex
    payload = {**payload, "id": fid, "checked_at": payload.get("checked_at") or now()}
    execute("INSERT INTO facts(id,entity_id,payload,created_at) VALUES (:id,:e,:p,:t) ON CONFLICT(id) DO NOTHING", {"id": fid, "e": eid, "p": json.dumps(payload, ensure_ascii=False), "t": now()})
    return payload


def event(actor, name, eid=None, payload=None):
    execute("INSERT INTO events VALUES (:id,:actor,:name,:eid,:p,:t)", {"id": uuid.uuid4().hex, "actor": actor, "name": name, "eid": eid, "p": json.dumps(payload or {}, ensure_ascii=False), "t": now()})


def job_update(jid, status, stage, payload=None):
    execute("UPDATE jobs SET status=:s,stage=:stage,payload=:p,updated_at=:t WHERE id=:id", {"s": status, "stage": stage, "p": json.dumps(payload or {}, ensure_ascii=False), "t": now(), "id": jid})
