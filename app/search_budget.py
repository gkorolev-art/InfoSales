"""Conservative, durable Tavily guard. No search is sent without a reservation.

Counters deliberately never auto-reset: /usage does not expose a trusted cycle ID.
Provider and local ledgers are independent safeguards. Ambiguous charges are kept.
"""
from contextlib import contextmanager
import httpx
from sqlalchemy import text
from app import config, store

SCOPE = "tavily-free-v1"


class BudgetBlocked(Exception):
    pass


def integer(value, label, positive=False):
    if type(value) is not int or value < (1 if positive else 0):
        raise BudgetBlocked(f"Не удалось подтвердить лимиты Tavily ({label}). Поиск заблокирован.")
    return value


def provider_usage():
    if not config.TAVILY_KEY:
        raise BudgetBlocked("Ключ Tavily не настроен. Поиск заблокирован.")
    try:
        with httpx.Client(timeout=10, trust_env=False) as client:
            r = client.get("https://api.tavily.com/usage", headers={"Authorization": f"Bearer {config.TAVILY_KEY}"})
            r.raise_for_status()
            raw = r.json()
        account, key = raw["account"], raw["key"]
        if account.get("current_plan", "").casefold() != "researcher":
            raise BudgetBlocked("Разрешён только бесплатный план Researcher. Поиск заблокирован.")
        # /usage also returns null on this free account with PAYGO disabled.
        # Null is NOT evidence of a zero paid limit. Enforce the measured free
        # plan quota, mandatory key cap and our durable local ceiling instead.
        paygo_limit = account.get("paygo_limit")
        if "paygo_limit" not in account:
            raise BudgetBlocked("Tavily не вернул поле paygo_limit. Поиск заблокирован.")
        if integer(account.get("paygo_usage"), "paygo_usage") != 0 or (paygo_limit is not None and integer(paygo_limit, "paygo_limit") != 0):
            raise BudgetBlocked("Tavily не подтверждает нулевой платный перерасход. Отключите Pay as you go; поиск заблокирован.")
        plan_used = integer(account.get("plan_usage"), "plan_usage")
        plan_limit = integer(account.get("plan_limit"), "plan_limit", True)
        key_used = integer(key.get("usage"), "key.usage")
        key_limit = integer(key.get("limit"), "key.limit", True)
        cap = min(config.TAVILY_CREDIT_LIMIT, plan_limit) - config.TAVILY_SAFETY_CREDITS
        return {"plan_used": plan_used, "plan_limit": plan_limit, "key_used": key_used,
                "key_limit": key_limit, "ceiling": max(0, cap),
                "key_remaining": max(0, key_limit - key_used - config.TAVILY_SAFETY_CREDITS)}
    except BudgetBlocked:
        raise
    except Exception:
        # Never pass provider exception strings or request headers to logs/UI.
        raise BudgetBlocked("Не удалось проверить остаток Tavily. Запрос не отправлен; повторите позже.") from None


@contextmanager
def ledger():
    with store.engine.connect() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            conn.begin()
        try:
            conn.execute(text("INSERT INTO search_budget VALUES (:s,0,0,:t) ON CONFLICT(scope) DO NOTHING"), {"s": SCOPE, "t": store.now()})
            suffix = " FOR UPDATE" if conn.dialect.name != "sqlite" else ""
            row = dict(conn.execute(text("SELECT * FROM search_budget WHERE scope=:s" + suffix), {"s": SCOPE}).mappings().one())
            halt = conn.execute(text("SELECT reason FROM search_budget_halt WHERE scope=:s"), {"s": SCOPE}).first()
            row["halt_reason"] = halt[0] if halt else ""
            yield conn, row
            conn.commit()
        except BudgetBlocked:
            # Keep the highest observed account usage even when refusing a request.
            # A later stale /usage response must not re-open previously spent budget.
            save(conn, row)
            conn.commit()
            raise
        except Exception:
            conn.rollback()
            raise


def save(conn, row):
    conn.execute(text("UPDATE search_budget SET charged=:c,reserved=:r,updated_at=:t WHERE scope=:s"),
                 {"s": SCOPE, "c": row["charged"], "r": row["reserved"], "t": store.now()})


def check(row, usage, extra=0):
    if row.get("halt_reason"):
        raise BudgetBlocked(row["halt_reason"])
    row["charged"] = max(row["charged"], usage["plan_used"])
    if row["charged"] + row["reserved"] + extra > usage["ceiling"] or row["reserved"] + extra > usage["key_remaining"]:
        raise BudgetBlocked("Недостаточно безопасного остатка Tavily для исследования. Сохраняем минимум 50 кредитов до лимита; платные запросы запрещены.")


def reserve(job_id, credits=4):
    usage = provider_usage()
    with ledger() as (conn, row):
        if conn.execute(text("SELECT job_id FROM search_reservations WHERE job_id=:id"), {"id": job_id}).first():
            raise BudgetBlocked("Исследование уже зарезервировано.")
        check(row, usage, credits)
        row["reserved"] += credits
        conn.execute(text("INSERT INTO search_reservations VALUES (:id,:r,:t)"), {"id": job_id, "r": credits, "t": store.now()})
        save(conn, row)


def authorize_request(job_id):
    # Fresh account check before EACH search; the DB update precedes the HTTP POST.
    usage = provider_usage()
    with ledger() as (conn, row):
        hold = conn.execute(text("SELECT remaining FROM search_reservations WHERE job_id=:id"), {"id": job_id}).first()
        if not hold or hold[0] <= 0:
            raise BudgetBlocked("Нет резерва для поискового запроса Tavily.")
        check(row, usage)
        row["reserved"] -= 1
        row["charged"] += 1
        conn.execute(text("UPDATE search_reservations SET remaining=remaining-1 WHERE job_id=:id"), {"id": job_id})
        save(conn, row)


def release(job_id):
    # Release only requests that were never authorized. Sent/time-out requests stay charged.
    with ledger() as (conn, row):
        hold = conn.execute(text("SELECT remaining FROM search_reservations WHERE job_id=:id"), {"id": job_id}).first()
        if hold:
            row["reserved"] -= hold[0]
            conn.execute(text("UPDATE search_reservations SET remaining=0 WHERE job_id=:id"), {"id": job_id})
            save(conn, row)


def record_result(result):
    reported = result.get("usage") if isinstance(result, dict) else None
    actual = reported.get("credits") if isinstance(reported, dict) else None
    if type(actual) is int and actual == 1:
        return
    reason = "Tavily вернул неожиданную или неизвестную стоимость. Последующие поиски заблокированы до проверки учёта."
    with ledger() as (conn, row):
        if type(actual) is int and actual > 1:
            row["charged"] += actual - 1
            save(conn, row)
        conn.execute(text("INSERT INTO search_budget_halt VALUES (:s,:r) ON CONFLICT(scope) DO UPDATE SET reason=excluded.reason"), {"s": SCOPE, "r": reason})
    raise BudgetBlocked(reason)


def status():
    if not config.TAVILY_KEY:
        return {"allowed": False, "reason": "Ключ Tavily ещё не настроен", "ceiling": max(0, config.TAVILY_CREDIT_LIMIT-config.TAVILY_SAFETY_CREDITS)}
    try:
        usage = provider_usage()
        with ledger() as (conn, row):
            if row.get("halt_reason"):
                raise BudgetBlocked(row["halt_reason"])
            row["charged"] = max(row["charged"], usage["plan_used"])
            save(conn, row)
            remaining = max(0, min(usage["ceiling"]-row["charged"]-row["reserved"], usage["key_remaining"]-row["reserved"]))
        return {"allowed": remaining >= 4, "remaining": remaining, "charged": row["charged"], "reserved": row["reserved"], "ceiling": usage["ceiling"], "reason": "Доступен резерв на четыре basic-запроса в пределах бесплатной квоты" if remaining >= 4 else "Запрос невозможно выполнить из-за ограничений бюджета Tavily: недостаточно безопасного остатка на четыре запроса"}
    except BudgetBlocked as e:
        return {"allowed": False, "reason": str(e)}
