"""Durable Claude project budget, in integer nanodollars (USD / 1e-9).

This is a PROJECT cap, not a balance query for the entire Anthropic account.
Prices verified 2026-12-02. Unknown models/usages stop calls instead of guessing.
"""
import json
from contextlib import contextmanager
from sqlalchemy import text
from app import config, store

SCOPE = "claude-pilot-v1"
WEB_SEARCH_CALLS = 1
WEB_SEARCH_PRICE = 10_000_000  # $0.01 in nanodollars.
WEB_MAX_INPUT = (WEB_SEARCH_CALLS + 1) * 1_000_000
WEB_MAX_OUTPUT = 4096
WEB_MAX_BILLED_OUTPUT = (WEB_SEARCH_CALLS + 1) * WEB_MAX_OUTPUT
# Nanodollars per token. Long tier for Haiku 5.5 is reserved even though the
# adapter limits input to <60k tokens. Cache writes are bounded at 2x input.
PRICES = {
    "claude-haiku-5-5": {"input": 100, "output": 500, "upper_input": 500, "upper_output": 2500},
    "claude-haiku-4-5-20251001": {"input": 1000, "output": 5000, "upper_input": 1000, "upper_output": 5000},
}


class LLMBudgetBlocked(Exception):
    pass


def maximum_cost(model=None):
    model = model or config.LLM_MODEL
    if config.SEARCH_PROVIDER == "claude":
        if model != "claude-haiku-5-5":
            raise LLMBudgetBlocked("Веб-поиск пилота настроен на Claude Haiku 5.5.")
        price = PRICES[model]
        # Anthropic automatically writes the 5-minute cache for server search.
        return WEB_MAX_INPUT * price["upper_input"] * 5 // 4 + WEB_MAX_BILLED_OUTPUT * price["upper_output"] + WEB_SEARCH_CALLS * WEB_SEARCH_PRICE
    price = PRICES.get(model)
    if not price:
        raise LLMBudgetBlocked("Неизвестная модель Claude или её тариф. Разрешены только настроенные модели Haiku; автоматической замены нет.")
    return config.CLAUDE_MAX_INPUT * price["upper_input"] * 2 + config.CLAUDE_MAX_OUTPUT * price["upper_output"]


@contextmanager
def ledger():
    with store.engine.connect() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            conn.begin()
        try:
            conn.execute(text("INSERT INTO llm_budget VALUES (:s,0,0,'',:t) ON CONFLICT(scope) DO NOTHING"), {"s": SCOPE, "t": store.now()})
            suffix = " FOR UPDATE" if conn.dialect.name != "sqlite" else ""
            row = dict(conn.execute(text("SELECT * FROM llm_budget WHERE scope=:s" + suffix), {"s": SCOPE}).mappings().one())
            yield conn, row
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def save(conn, row):
    conn.execute(text("UPDATE llm_budget SET spent_nano=:spent,reserved_nano=:reserved,halt_reason=:halt,updated_at=:t WHERE scope=:s"),
                 {"s": SCOPE, "spent": row["spent_nano"], "reserved": row["reserved_nano"], "halt": row["halt_reason"], "t": store.now()})


def allowed(row, extra=0):
    if row["halt_reason"]:
        raise LLMBudgetBlocked(row["halt_reason"])
    if row["spent_nano"] + row["reserved_nano"] + extra > config.CLAUDE_BUDGET_NANO:
        raise LLMBudgetBlocked("Лимит расходов Claude достигнут: недостаточно резерва для ответа. Новый вызов модели заблокирован.")


def reserve(job_id):
    if not config.ANTHROPIC_KEY:
        raise LLMBudgetBlocked("Ключ Claude не настроен")
    amount = maximum_cost()
    with ledger() as (conn, row):
        if conn.execute(text("SELECT job_id FROM llm_reservations WHERE job_id=:id"), {"id": job_id}).first():
            raise LLMBudgetBlocked("Вызов Claude для этого исследования уже зарезервирован")
        allowed(row, amount)
        row["reserved_nano"] += amount
        conn.execute(text("INSERT INTO llm_reservations VALUES (:id,:m,:a,'reserved',:p,:t)"), {"id": job_id, "m": config.LLM_MODEL, "a": amount, "p": json.dumps({"web_search": config.SEARCH_PROVIDER == "claude"}), "t": store.now()})
        save(conn, row)


def dispatch(job_id, model):
    with ledger() as (conn, row):
        hold = conn.execute(text("SELECT * FROM llm_reservations WHERE job_id=:id"), {"id": job_id}).mappings().first()
        if not hold or hold["status"] != "reserved" or hold["model"] != model:
            raise LLMBudgetBlocked("Нет действующего резерва Claude для этого запроса")
        allowed(row)
        row["reserved_nano"] -= hold["amount_nano"]
        row["spent_nano"] += hold["amount_nano"]
        conn.execute(text("UPDATE llm_reservations SET status='sent',updated_at=:t WHERE job_id=:id"), {"id": job_id, "t": store.now()})
        save(conn, row)


def release(job_id):
    with ledger() as (conn, row):
        hold = conn.execute(text("SELECT * FROM llm_reservations WHERE job_id=:id"), {"id": job_id}).mappings().first()
        if hold and hold["status"] == "reserved":
            row["reserved_nano"] -= hold["amount_nano"]
            conn.execute(text("UPDATE llm_reservations SET status='released',updated_at=:t WHERE job_id=:id"), {"id": job_id, "t": store.now()})
            save(conn, row)


def nonnegative_int(value):
    if type(value) is not int or value < 0:
        raise ValueError("Unknown token count")
    return value


def settle(job_id, response):
    error = ""
    with ledger() as (conn, row):
        hold = conn.execute(text("SELECT * FROM llm_reservations WHERE job_id=:id"), {"id": job_id}).mappings().first()
        if not hold or hold["status"] != "sent":
            raise LLMBudgetBlocked("Результат Claude уже учтён или не имеет отправленного запроса")
        diagnostic = "response_model"
        measured = {}
        try:
            if response["model"] != hold["model"]:
                raise ValueError("Unexpected model")
            diagnostic = "token_usage"
            usage = response["usage"]
            inp, out = nonnegative_int(usage["input_tokens"]), nonnegative_int(usage["output_tokens"])
            cache_write = nonnegative_int(usage.get("cache_creation_input_tokens", 0))
            cache_read = nonnegative_int(usage.get("cache_read_input_tokens", 0))
            web = json.loads(hold["payload"]).get("web_search", False)
            diagnostic = "web_search_usage"
            server_tools = usage.get("server_tool_use") or {}
            searches = nonnegative_int(server_tools.get("web_search_requests", 0))
            if searches > (WEB_SEARCH_CALLS if web else 0) or any(
                nonnegative_int(count) for key, count in server_tools.items() if key != "web_search_requests"
            ):
                raise ValueError("Unexpected paid server tool")
            diagnostic = "cache_usage"
            cache_details = usage.get("cache_creation") or {}
            if web and nonnegative_int(cache_details.get("ephemeral_1h_input_tokens", 0)):
                raise ValueError("Unexpected one-hour cache")
            diagnostic = "price_modifier"
            if usage.get("inference_geo", "global") != "global" or usage.get("speed", "standard") != "standard":
                raise ValueError("Unexpected price modifier")
            price = PRICES[hold["model"]]
            # Cache reads/writes are conservatively charged at normal/2x rates.
            long_tier = hold["model"] == "claude-haiku-5-5" and inp + cache_write + cache_read > 100000
            input_rate = price["upper_input"] if long_tier else price["input"]
            output_rate = price["upper_output"] if long_tier else price["output"]
            if web:
                # The pricing tier is conservative if the input spans several rounds.
                actual = inp * input_rate + cache_read * input_rate // 10
                actual += (cache_write * input_rate * 5 + 3) // 4
            else:
                actual = (inp + cache_read + 2 * cache_write) * input_rate
            actual += out * output_rate + searches * WEB_SEARCH_PRICE
            max_input = WEB_MAX_INPUT if web else config.CLAUDE_MAX_INPUT
            max_output = WEB_MAX_BILLED_OUTPUT if web else config.CLAUDE_MAX_OUTPUT
            measured = {"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": cache_write,
                        "cache_read_input_tokens": cache_read, "web_search_requests": searches,
                        "estimated_cost_usd": actual / 1e9}
            # A server-side web turn reports totals across its internal steps.
            # If we can price the usage, book it even when it exceeds an
            # estimate. Admission for the next call uses the updated balance.
            if not web:
                diagnostic = "input_token_bound"
                if inp + cache_write + cache_read > max_input:
                    raise ValueError("Input exceeded preflight bound")
                diagnostic = "output_token_bound"
                if out > max_output:
                    raise ValueError("Output exceeded preflight bound")
                diagnostic = "cost_bound"
                if actual > hold["amount_nano"]:
                    raise ValueError("Cost exceeded preflight bound")
            payload = {"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": cache_write,
                       "cache_read_input_tokens": cache_read, "cost_usd": actual / 1e9, "web_search_requests": searches,
                       "pricing_note": "Поиск учтён; токены и автоматический кэш рассчитаны по данным API" if web else "Расчёт по тарифу; кэш учтён с запасом"}
            if web:
                payload["above_estimate"] = (
                    actual > hold["amount_nano"] or inp + cache_write + cache_read > max_input or out > max_output
                )
            diagnostic = "settlement_write"
            conn.execute(text("UPDATE llm_reservations SET status='settled',payload=:p,updated_at=:t WHERE job_id=:id"), {"id": job_id, "p": json.dumps(payload, ensure_ascii=False), "t": store.now()})
            row["spent_nano"] -= hold["amount_nano"] - actual
        except (ValueError, KeyError, TypeError, AttributeError):
            error = "Claude вернул неизвестный расход или модель. Максимальный резерв сохранён; новые вызовы заблокированы до проверки."
            row["halt_reason"] = error
            info = {**json.loads(hold["payload"]), "billing_check": diagnostic, "measured_usage": measured}
            conn.execute(text("UPDATE llm_reservations SET status='uncertain',payload=:p,updated_at=:t WHERE job_id=:id"),
                         {"id": job_id, "p": json.dumps(info), "t": store.now()})
        save(conn, row)
    if error:
        raise LLMBudgetBlocked(error)


def job_status(job_id):
    records = store.query("SELECT model,status,amount_nano,payload FROM llm_reservations WHERE job_id=:id", {"id": job_id})
    if not records:
        return None
    hold = records[0]
    return {"model": hold["model"], "status": hold["status"], "maximum_usd": hold["amount_nano"] / 1e9, **json.loads(hold["payload"])}


def status():
    with ledger() as (conn, row):
        try:
            maximum = maximum_cost()
            allowed(row, maximum)
            ready = bool(config.ANTHROPIC_KEY)
            reason = "Резерв на один вызов доступен" if ready else "Ключ Claude ещё не настроен"
        except LLMBudgetBlocked as e:
            ready, reason, maximum = False, str(e), None
        uncertain = conn.execute(text("SELECT COUNT(*) FROM llm_reservations WHERE status IN ('sent','uncertain')")).scalar_one()
    return {"allowed": ready, "reason": reason, "model": config.LLM_MODEL,
            "limit_usd": config.CLAUDE_BUDGET_NANO / 1e9, "spent_usd": row["spent_nano"] / 1e9,
            "reserved_usd": row["reserved_nano"] / 1e9,
            "remaining_usd": max(0, config.CLAUDE_BUDGET_NANO-row["spent_nano"]-row["reserved_nano"]) / 1e9,
            "maximum_call_usd": None if maximum is None else maximum / 1e9, "uncertain_calls": uncertain,
            "scope": "Только расходы этого проекта; не баланс аккаунта Claude"}
