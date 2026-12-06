import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import httpx
import pytest
from fastapi.testclient import TestClient
from app import config, store, claude, llm_budget as budget, search_budget, research, analytics
from app.main import app


def reply(body):
    return httpx.Response(200, json=body, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))


def response(facts=None, **changes):
    raw = {"model": "claude-haiku-5-5", "stop_reason": "end_turn",
           "usage": {"input_tokens": 10000, "output_tokens": 1000, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
           "content": [{"type": "text", "text": json.dumps({"facts": facts or []}, ensure_ascii=False)}]}
    raw.update(changes)
    return raw


@pytest.fixture(autouse=True)
def claude_config(monkeypatch):
    store.init_db()
    for table in ("llm_reservations", "llm_budget", "search_budget_halt", "search_reservations", "search_budget"):
        store.execute(f"DELETE FROM {table}", {})
    monkeypatch.setattr(config, "LLM_PROVIDER", "anthropic")
    monkeypatch.setattr(config, "ANTHROPIC_KEY", "fake-claude-key")
    monkeypatch.setattr(config, "ANTHROPIC_WORKSPACE", "")
    monkeypatch.setattr(config, "LLM_MODEL", "claude-haiku-5-5")
    monkeypatch.setattr(config, "CLAUDE_BUDGET_NANO", 4_000_000_000)
    monkeypatch.setattr(config, "CLAUDE_MAX_INPUT", 60000)
    monkeypatch.setattr(config, "CLAUDE_MAX_OUTPUT", 2400)
    monkeypatch.setattr(config, "LLM_KEY", "")


def counters():
    return store.query("SELECT * FROM llm_budget")[0]


def test_native_messages_schema_and_actual_cost():
    budget.reserve("native")
    with patch("httpx.Client.post", side_effect=[reply({"input_tokens":1000}),reply(response())]) as post:
        assert claude.extract("Бренд",[],"Извлеки JSON","native")=={"facts":[]}
    assert post.call_count==2
    assert post.call_args_list[0].args[0].endswith("/messages/count_tokens")
    body=post.call_args_list[1].kwargs["json"]
    assert body["model"]=="claude-haiku-5-5"
    assert body["output_config"]["format"]["type"]=="json_schema"
    assert body["output_config"]["effort"]=="low"
    assert "response_format" not in body and "tools" not in body
    assert body["max_tokens"]==2400
    assert post.call_args.kwargs["headers"]["Authorization"]=="Bearer fake-claude-key"
    assert counters()["spent_nano"]==1_500_000
    assert counters()["reserved_nano"]==0
    assert budget.job_status("native")["cost_usd"]==0.0015


def test_parallel_reservations_and_restart_never_reuse_budget(monkeypatch):
    monkeypatch.setattr(config,"CLAUDE_BUDGET_NANO",budget.maximum_cost()*2)
    def reserve(i):
        try:
            budget.reserve("parallel-"+str(i))
            return True
        except budget.LLMBudgetBlocked:
            return False
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(reserve,range(8)))
    assert sum(results)==2
    assert budget.status()["allowed"] is False
    store.init_db()
    assert budget.status()["allowed"] is False


def test_no_generation_if_count_fails_or_input_exceeds_limit():
    for i, count in enumerate([None, 60000, "1000"]):
        jid=f"count-{i}"
        budget.reserve(jid)
        with patch("httpx.Client.post", return_value=reply({"input_tokens":count})) as post:
            with pytest.raises((claude.ClaudeError,budget.LLMBudgetBlocked)):
                claude.extract("Бренд",[],"JSON",jid)
        assert post.call_count==1
        assert counters()["spent_nano"]==0
        budget.release(jid)
    assert counters()["reserved_nano"]==0


def test_timeout_after_dispatch_keeps_maximum_and_never_retries():
    budget.reserve("timeout")
    with patch("httpx.Client.post", side_effect=[reply({"input_tokens":1000}),httpx.ReadTimeout("unknown")]) as post:
        with pytest.raises(claude.ClaudeError):
            claude.extract("Бренд",[],"JSON","timeout")
    assert post.call_count==2
    budget.release("timeout")
    store.init_db()
    assert counters()["spent_nano"]==budget.maximum_cost()
    assert budget.status()["uncertain_calls"]==1


@pytest.mark.parametrize("bad", [
    {"usage":{}}, {"model":"claude-sonnet-5-5"},
    {"usage":{"input_tokens":1000,"output_tokens":True}},
    {"usage":{"input_tokens":1000,"output_tokens":3000}},
    {"usage":{"input_tokens":1000,"output_tokens":100,"server_tool_use":{"web_search_requests":1}}},
])
def test_unknown_billing_halts_future_calls(bad):
    budget.reserve("unexpected")
    budget.dispatch("unexpected",config.LLM_MODEL)
    with pytest.raises(budget.LLMBudgetBlocked):
        budget.settle("unexpected",response(**bad))
    assert counters()["spent_nano"]==budget.maximum_cost()
    store.init_db()
    with pytest.raises(budget.LLMBudgetBlocked):
        budget.reserve("after-halt")


def test_unknown_model_is_not_substituted(monkeypatch):
    monkeypatch.setattr(config,"LLM_MODEL","claude-opus-anything")
    with patch("httpx.Client.post") as post:
        with pytest.raises(budget.LLMBudgetBlocked):
            budget.reserve("unknown-model")
    post.assert_not_called()


def test_unsent_reserve_release_and_no_duplicate_settlement():
    budget.reserve("not-sent")
    budget.release("not-sent")
    budget.release("not-sent")
    assert counters()["spent_nano"]==0 and counters()["reserved_nano"]==0
    budget.reserve("settle-once")
    budget.dispatch("settle-once",config.LLM_MODEL)
    budget.settle("settle-once",response())
    with pytest.raises(budget.LLMBudgetBlocked):
        budget.settle("settle-once",response())
    assert counters()["spent_nano"]==1_500_000


def test_evidence_whitelist_and_size_excludes_internal_data():
    raw=[{"title":"Статья","url":"https://example.com","snippet":"Источник","text":"Я"*100000,
          "crm":{"secret_amount":900000},"api_key":"must-not-leak"} for _ in range(20)]
    result=claude.prepare_evidence(raw)
    assert len(result)<=8
    encoded=json.dumps(result,ensure_ascii=False).encode()
    assert len(encoded)<41000
    assert b"secret_amount" not in encoded and b"must-not-leak" not in encoded
    assert set(result[0])=={"title","url","text","snippet"}


def test_refusal_or_truncation_cost_is_counted_without_paid_retry():
    budget.reserve("truncated")
    with patch("httpx.Client.post", side_effect=[reply({"input_tokens":1000}),reply(response(stop_reason="max_tokens"))]) as post:
        with pytest.raises(claude.ClaudeError):
            claude.extract("Бренд",[],"JSON","truncated")
    assert post.call_count==2
    assert budget.job_status("truncated")["status"]=="settled"


def test_full_tavily_claude_pipeline_preserves_sources_and_usage(monkeypatch):
    monkeypatch.setattr(config,"SEARCH_PROVIDER","tavily")
    monkeypatch.setattr(config,"TAVILY_KEY","fake-tavily-key")
    e=next(e for e in analytics.search("Бренд А") if e["kind"]=="brand")
    facts=[{"kind":"positioning","label":"Позиционирование","value":"Публичный факт","url":"https://example.com/brand","evidence":"Публичный факт","inn":""}]
    quota={"account":{"current_plan":"Researcher","plan_usage":0,"plan_limit":1000,"paygo_usage":0,"paygo_limit":0},"key":{"usage":0,"limit":1000}}
    def post(url, **kwargs):
        if url.endswith("/search"):
            return reply({"usage":{"credits":1},"results":[{"url":"https://example.com/brand","title":"Источник","content":"Публичный факт"}]})
        if url.endswith("/count_tokens"):
            return reply({"input_tokens":1000})
        assert url=="https://api.anthropic.com/v1/messages"
        return reply(response(facts))
    with TestClient(app) as client, patch("httpx.Client.get",return_value=reply(quota)), patch("httpx.Client.post",side_effect=post) as requests, patch("app.research.fetch_page",return_value="Публичный факт"), patch("app.research.time.sleep"), patch("app.research.submit",side_effect=lambda jid,entity:research.run(jid,entity)):
        r=client.request("POST", f"/api/entities/{e['id']}/research",json={})
        assert r.status_code==200
        job=client.request("GET", "/api/jobs/"+r.json()["id"]).json()
        assert job["status"]=="completed"
        payload=json.loads(job["payload"])
        assert payload["llm"]["cost_usd"]==0.0015
        assert payload["llm"]["model"]=="claude-haiku-5-5"
    assert len([r for r in requests.call_args_list if r.args[0].endswith("/messages")])==1
    assert len([r for r in requests.call_args_list if r.args[0].endswith("/search")])==4
    assert any(f.get("origin")=="claude" and f["status"]=="candidate" for f in store.get_facts(e["id"]))
    assert counters()["reserved_nano"]==0


def test_llm_cap_blocks_before_search_or_enqueue(monkeypatch):
    monkeypatch.setattr(config,"CLAUDE_BUDGET_NANO",0)
    monkeypatch.setattr(config,"SEARCH_PROVIDER","tavily")
    monkeypatch.setattr(config,"TAVILY_KEY","fake-tavily-key")
    e=next(e for e in analytics.search("Бренд А") if e["kind"]=="brand")
    with TestClient(app) as client, patch("app.search_budget.reserve") as search_reserve, patch("app.research.submit") as submit:
        r=client.post(f"/api/entities/{e['id']}/research",json={})
        assert r.status_code==409
    search_reserve.assert_not_called()
    submit.assert_not_called()


def test_news_requires_original_publication_and_keeps_employee_profile(monkeypatch):
    from app.domain import news_window

    cutoff, today = news_window()
    sources = []
    facts = []
    for key, original in (
        ("current", cutoff.isoformat()),
        ("republished", "2013-04-02"),
        ("undated", ""),
    ):
        url = f"https://example.com/{key}"
        sources.append({"url": url, "snippet": key, "published_at": today.isoformat(),
                        "original_publication": original})
        facts.append({"kind": "news", "value": key, "evidence": key, "url": url})
    profile = "https://vk.com/example-profile"
    sources.append({"url": profile, "snippet": "Должность в компании"})
    facts.append({"kind": "employee_contact", "value": profile, "evidence": "Должность в компании", "url": profile})
    monkeypatch.setattr(claude, "extract", lambda *args: {"facts": facts})

    result = research.extract_with_llm("Бренд", sources, "job")

    assert [(fact["kind"], fact["url"]) for fact in result] == [
        ("news", "https://example.com/current"),
        ("employee_contact", profile),
    ]


def test_claude_web_search_retains_citations_and_bills_searches(monkeypatch):
    monkeypatch.setattr(config, "SEARCH_PROVIDER", "claude")
    url = "https://example.com/contacts"
    extracted = {"kind": "contact", "url": url, "value": "Общий телефон", "evidence": "Общий телефон"}
    citation = {"type": "web_search_result_location", "url": url, "title": "Контакты",
                "cited_text": "Общий телефон"}
    body = response([])
    body["content"] = [{"type": "text", "text": json.dumps({"facts": [extracted]}), "citations": [citation]}]
    body["usage"]["server_tool_use"] = {"web_search_requests": 1}
    body["usage"]["cache_creation_input_tokens"] = 1000
    budget.reserve("web-research")
    with patch("httpx.Client.post", return_value=reply(body)) as post:
        result, sources, warning = claude.web_research("Бренд", "Инструкция", "web-research", [])
    assert post.call_count == 1
    assert post.call_args.kwargs["json"]["tools"][0]["max_uses"] == 1
    assert not warning
    assert research.grounded_facts(result, sources)[0]["url"] == url
    accounted = budget.job_status("web-research")
    assert accounted["web_search_requests"] == 1
    assert accounted["cost_usd"] == pytest.approx(0.011625)


def test_claude_runs_contacts_as_separate_budgeted_pass(monkeypatch):
    monkeypatch.setattr(config, "SEARCH_PROVIDER", "claude")
    company = {"name": "Проверка двух этапов", "id": "test-two-passes"}
    budget.reserve("two-pass-job")
    calls = []

    def web_research(name, prompt, call_id, hints):
        calls.append((prompt, call_id))
        budget.dispatch(call_id, config.LLM_MODEL)
        budget.settle(call_id, response([]))
        kind = "company_overview" if len(calls) == 1 else "contact"
        return {"facts": [{"kind": kind}]}, [], ""

    monkeypatch.setattr(claude, "web_research", web_research)
    errors, blocked, passes = [], [], []
    result, _ = research.claude_research_passes("two-pass-job", company, errors, blocked, passes)

    assert [entry["stage"] for entry in passes] == ["context", "contacts"]
    assert calls[0][1] != calls[1][1] and calls[0][0] != calls[1][0]
    assert [fact["kind"] for fact in result["facts"]] == ["company_overview", "contact"]
    assert all(entry["usage"]["status"] == "settled" for entry in passes)
    assert not errors and not blocked and counters()["reserved_nano"] == 0


def test_known_web_usage_above_token_estimate_does_not_halt_next_request(monkeypatch):
    monkeypatch.setattr(config, "SEARCH_PROVIDER", "claude")
    aggregate = response([])
    aggregate["usage"]["output_tokens"] = budget.WEB_MAX_BILLED_OUTPUT + 1
    aggregate["usage"]["server_tool_use"] = {"web_search_requests": 1}

    budget.reserve("aggregate-output")
    budget.dispatch("aggregate-output", config.LLM_MODEL)
    budget.settle("aggregate-output", aggregate)

    status = budget.job_status("aggregate-output")
    assert status["status"] == "settled"
    assert status["above_estimate"] is True
    assert status["cost_usd"] == pytest.approx(0.011 + (budget.WEB_MAX_BILLED_OUTPUT + 1) * 0.0000005)
    assert budget.status()["allowed"] is True


def test_known_web_cost_above_reserve_counts_in_full_and_stops_at_project_limit(monkeypatch):
    monkeypatch.setattr(config, "SEARCH_PROVIDER", "claude")
    monkeypatch.setattr(config, "CLAUDE_BUDGET_NANO", budget.maximum_cost())
    aggregate = response([])
    aggregate["usage"]["input_tokens"] = budget.WEB_MAX_INPUT + 600_000
    aggregate["usage"]["server_tool_use"] = {"web_search_requests": 1}
    budget.reserve("expensive-web")
    budget.dispatch("expensive-web", config.LLM_MODEL)
    budget.settle("expensive-web", aggregate)

    status = budget.job_status("expensive-web")
    assert status["cost_usd"] > status["maximum_usd"]
    assert budget.status()["remaining_usd"] == 0
    with pytest.raises(budget.LLMBudgetBlocked, match="Лимит расходов"):
        budget.reserve("after-project-limit")
