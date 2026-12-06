"""Native Anthropic Messages API. Text-only, one paid call, no automatic retries."""
import json
import httpx
from app import config, llm_budget
from app.domain import public_url

API_ROOT = "https://api.anthropic.com/v1"
API_VERSION = "2026-10-21"
FACT_KINDS = ["website", "legal_entity", "executive", "executive_contact", "marketing_contact", "employee_contact", "contact", "positioning", "usp", "ambassador", "news", "industry", "company_overview", "audience", "competitor",
              "media_campaign", "media_spend", "finance_company", "finance_group", "strategy", "analysis"]
FACT_SCHEMA = {"type": "object", "properties": {"facts": {"type": "array", "items": {
    "type": "object", "properties": {"kind": {"type": "string", "enum": FACT_KINDS},
        **{k: {"type": "string"} for k in ("label", "value", "url", "evidence", "inn")}},
    "required": ["kind", "label", "value", "url", "evidence", "inn"], "additionalProperties": False}}},
    "required": ["facts"], "additionalProperties": False}


class ClaudeError(Exception):
    pass


def headers():
    h = {"Authorization": f"Bearer {config.ANTHROPIC_KEY}", "anthropic-version": API_VERSION, "Content-Type": "application/json"}
    if config.ANTHROPIC_WORKSPACE:
        h["anthropic-workspace-id"] = config.ANTHROPIC_WORKSPACE
    return h


def clip(value, size):
    return str(value or "").encode("utf-8")[:max(0, size)].decode("utf-8", errors="ignore")


def prepare_evidence(evidence):
    # Explicit whitelist: nothing from CRM, profiles, credentials or job logs.
    result, remaining = [], 40000
    for source in evidence[:8]:
        url = source.get("url", "")
        if not public_url(url) or len(url.encode("utf-8")) > 1500:
            continue
        clean = {"title": clip(source.get("title"), 300), "url": url,
                 "snippet": clip(source.get("snippet"), 1000), "text": clip(source.get("text"), min(6000, remaining))}
        if source.get("original_publication"):
            clean["original_publication"] = clip(source["original_publication"], 10)
        if source.get("published_at"):
            clean["published_at"] = clip(source["published_at"], 10)
        remaining -= len(json.dumps(clean, ensure_ascii=False).encode("utf-8"))
        if remaining < 0:
            break
        result.append(clean)
    return result


def request_body(name, evidence, instruction):
    if config.LLM_MODEL not in llm_budget.PRICES:
        raise llm_budget.LLMBudgetBlocked("Для этой модели Haiku не подтверждён тариф")
    body = {"model": config.LLM_MODEL, "max_tokens": config.CLAUDE_MAX_OUTPUT,
            "system": instruction + "\nВыдай не более 10 фактов. Для отсутствующего ИНН используй пустую строку. Не выводи чувствительные личные сведения.",
            "messages": [{"role": "user", "content": json.dumps({"brand": name, "sources": evidence}, ensure_ascii=False)}],
            "output_config": {"format": {"type": "json_schema", "schema": FACT_SCHEMA}},
            "speed": "standard", "service_tier": "standard_only", "inference_geo": "global"}
    if config.LLM_MODEL == "claude-haiku-5-5":
        body["output_config"]["effort"] = "low"
    return body


def extract(name, evidence, instruction, job_id):
    if not config.ANTHROPIC_KEY:
        raise ClaudeError("Ключ Claude не настроен")
    body = request_body(name, evidence, instruction)
    counted_body = {k: v for k, v in body.items() if k not in {"max_tokens", "service_tier", "inference_geo"}}
    try:
        with httpx.Client(timeout=15, trust_env=False) as client:
            r = client.post(API_ROOT + "/messages/count_tokens", headers=headers(), json=counted_body)
            r.raise_for_status()
            count = r.json()["input_tokens"]
        # Count endpoint is free. Keep a margin AND a byte-level ceiling for the
        # exact request body; no undocumented token estimate can spend the budget.
        if type(count) is not int or count < 0:
            raise ValueError("Unknown token count")
        upper = max(count + max(2048, count // 10), len(json.dumps(body, ensure_ascii=False).encode("utf-8")) + 4096)
        if upper > config.CLAUDE_MAX_INPUT:
            raise llm_budget.LLMBudgetBlocked("Материалы превышают безопасный размер входа Claude. Генерация не отправлена.")
    except llm_budget.LLMBudgetBlocked:
        raise
    except Exception:
        raise ClaudeError("Не удалось подтвердить модель, ключ или число токенов Claude. Платная генерация не отправлена.") from None

    llm_budget.dispatch(job_id, config.LLM_MODEL)
    try:
        with httpx.Client(timeout=60, trust_env=False) as client:
            r = client.post(API_ROOT + "/messages", headers=headers(), json=body)
            r.raise_for_status()
            response = r.json()
    except Exception:
        raise ClaudeError("Ответ Claude не получен. Максимальный расход сохранён в бюджете; автоматического повтора нет.") from None
    llm_budget.settle(job_id, response)
    if response.get("stop_reason") != "end_turn":
        raise ClaudeError("Ответ Claude обрезан или отклонён. Источники сохранены, повторного платного запроса нет.")
    try:
        result = json.loads("".join(b["text"] for b in response["content"] if b.get("type") == "text"))
        if not isinstance(result, dict) or not isinstance(result.get("facts"), list):
            raise ValueError("Invalid facts")
        return result
    except Exception:
        raise ClaudeError("Claude вернул непригодную структуру. Расход учтён, повторного платного запроса нет.") from None


def web_research(name, instruction, job_id, hints):
    body = {
        "model": config.LLM_MODEL,
        "max_tokens": llm_budget.WEB_MAX_OUTPUT,
        "system": instruction + """
Самостоятельно используй web_search по задаче выше. Используй точные URL и выдержки.
Верни только один JSON-объект по заданной схеме, без Markdown.
Ссылки API должны относиться к источникам фактов.""",
        "messages": [{"role": "user", "content": json.dumps(
            {"brand": name, "known_public_pages": hints}, ensure_ascii=False
        )}],
        "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": llm_budget.WEB_SEARCH_CALLS}],
        "output_config": {"effort": "low"},
        "speed": "standard",
        "service_tier": "standard_only",
        "inference_geo": "global",
    }
    llm_budget.dispatch(job_id, config.LLM_MODEL)
    try:
        with httpx.Client(timeout=120, trust_env=False) as client:
            response = client.post(API_ROOT + "/messages", headers=headers(), json=body)
            response.raise_for_status()
            result = response.json()
    except Exception:
        raise ClaudeError("Ответ веб-поиска Claude не получен. Резерв сохранён, повторного вызова нет.") from None
    llm_budget.settle(job_id, result)

    sources = {}
    chunks = []
    for block in result.get("content", []):
        if block.get("type") == "web_search_tool_result" and isinstance(block.get("content"), list):
            citations = block["content"]
        elif block.get("type") == "text":
            chunks.append(block.get("text", ""))
            citations = block.get("citations") or []
        else:
            continue
        for citation in citations:
            url = citation.get("url", "")
            if not public_url(url):
                continue
            source = sources.setdefault(url, {"url": url, "title": citation.get("title", ""), "snippet": ""})
            excerpt = citation.get("cited_text") or ""
            if excerpt and excerpt not in source["snippet"]:
                source["snippet"] = (source["snippet"] + "\n" + excerpt).strip()[:3000]
    facts = []
    warning = ""
    if result.get("stop_reason") == "end_turn":
        try:
            raw = "".join(chunks).strip()
            if raw.startswith("```"):
                raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
            facts = json.loads(raw)["facts"]
            if not isinstance(facts, list):
                raise ValueError()
        except (ValueError, KeyError, TypeError, IndexError):
            facts = []
            warning = "Claude не вернул структурированную справку. Ссылки сохранены."
    else:
        warning = "Claude не завершил справку за один вызов. Ссылки сохранены."
    if not sources:
        warning = "Claude не вернул проверяемых веб-источников."
    used = {fact.get("url") for fact in facts if isinstance(fact, dict) and isinstance(fact.get("url"), str)}
    ordered = sorted(sources.values(), key=lambda source: (source["url"] not in used, not source["snippet"]))
    return {"facts": facts}, ordered[:12], warning
