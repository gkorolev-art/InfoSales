"""Readiness checks only: no Tavily search and no Claude generation/charges."""
import sys
import httpx
from app import config, claude, llm_budget, search_budget


def check():
    ok = True
    print("Проверка настроек без поисковых запросов и платной генерации.")
    if config.SEARCH_PROVIDER == "claude":
        print("Веб-поиск: выбран Claude. Tavily отключён.")
    elif config.SEARCH_PROVIDER != "tavily":
        print("Tavily: выберите SEARCH_PROVIDER=tavily")
        ok = False
    else:
        try:
            quota = search_budget.provider_usage()
            print(f"Tavily: ключ и бесплатная квота подтверждены, платный расход отсутствует; использовано {quota['plan_used']}/{quota['plan_limit']}, порог проекта {quota['ceiling']} кредитов.")
        except search_budget.BudgetBlocked as e:
            print("Tavily: " + str(e))
            ok = False
    if config.LLM_PROVIDER != "anthropic" or not config.ANTHROPIC_KEY:
        print("Claude: задайте LLM_PROVIDER=anthropic и ANTHROPIC_API_KEY")
        ok = False
    else:
        try:
            maximum = llm_budget.maximum_cost()
            with httpx.Client(timeout=15, trust_env=False) as client:
                r = client.get(claude.API_ROOT + "/models/" + config.LLM_MODEL, headers=claude.headers())
                r.raise_for_status()
                body = claude.request_body("Проверка подключения", [], "Верни JSON с пустым массивом facts.")
                count_body = {k: v for k, v in body.items() if k not in {"max_tokens", "service_tier", "inference_geo"}}
                r = client.post(claude.API_ROOT + "/messages/count_tokens", headers=claude.headers(), json=count_body)
                r.raise_for_status()
                if type(r.json()["input_tokens"]) is not int:
                    raise ValueError()
            print(f"Claude: {config.LLM_MODEL} доступна, бесплатный подсчёт токенов работает. Бюджет проекта ${config.CLAUDE_BUDGET_NANO/1e9:.2f}, максимальный резерв на вызов ${maximum/1e9:.4f}.")
        except Exception:
            print("Claude: проверка не пройдена. Проверьте ключ, workspace, доступность модели и сеть. Платная генерация не запускалась.")
            ok = False
    return ok


if __name__ == "__main__":
    sys.exit(0 if check() else 1)
