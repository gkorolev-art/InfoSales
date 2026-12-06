from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import httpx
import pytest
from fastapi.testclient import TestClient
from app import config, store, search_budget as budget, research, analytics
from app.main import app


def usage(used=0, **changes):
    raw = {"account": {"current_plan": "Researcher", "plan_usage": used, "plan_limit": 1000, "paygo_usage": 0, "paygo_limit": 0},
           "key": {"usage": used, "limit": 1000}}
    for k, v in changes.items():
        section, field = k.split("__")
        raw[section][field] = v
    return raw


def reply(raw):
    return httpx.Response(200, json=raw, request=httpx.Request("GET", "https://api.tavily.com/usage"))


@pytest.fixture(autouse=True)
def budget_db(monkeypatch):
    store.init_db()
    for table in ("search_budget_halt", "search_reservations", "search_budget"):
        store.execute(f"DELETE FROM {table}", {})
    monkeypatch.setattr(config, "SEARCH_PROVIDER", "tavily")
    monkeypatch.setattr(config, "TAVILY_KEY", "test-not-a-real-key")
    monkeypatch.setattr(config, "TAVILY_CREDIT_LIMIT", 1000)
    monkeypatch.setattr(config, "TAVILY_SAFETY_CREDITS", 50)


def counters():
    return store.query("SELECT charged,reserved FROM search_budget")[0]


def test_safe_budget_reserves_entire_research_before_search():
    with patch("httpx.Client.get", return_value=reply(usage(947))), patch("httpx.Client.post") as post:
        with pytest.raises(budget.BudgetBlocked):
            budget.reserve("too-close")
    post.assert_not_called()
    assert counters()=={"charged":947,"reserved":0}


@pytest.mark.parametrize("raw", [
    usage(account__paygo_limit=10), usage(account__paygo_usage=1), usage(account__paygo_limit=False),
    usage(account__current_plan="Project"), usage(key__limit=None), usage(account__plan_usage=-1),
    usage(account__plan_usage="0"), {},
])
def test_unknown_or_paid_account_blocks_before_billable_post(raw):
    with patch("httpx.Client.get", return_value=reply(raw)), patch("httpx.Client.post") as post:
        with pytest.raises(budget.BudgetBlocked):
            budget.reserve("unsafe")
    post.assert_not_called()


def test_null_paygo_limit_uses_free_quota_and_still_stops_near_ceiling():
    with patch("httpx.Client.get", return_value=reply(usage(942, account__paygo_limit=None))):
        budget.reserve("null-safe")
        assert budget.status()["remaining"] == 4
    with patch("httpx.Client.get", return_value=reply(usage(947, account__paygo_limit=None))), patch("httpx.Client.post") as post:
        assert budget.status()["allowed"] is False
        with pytest.raises(budget.BudgetBlocked):
            budget.reserve("null-too-close")
    post.assert_not_called()


def test_missing_paygo_field_is_not_treated_as_explicit_null():
    raw = usage()
    del raw["account"]["paygo_limit"]
    with patch("httpx.Client.get", return_value=reply(raw)), patch("httpx.Client.post") as post:
        with pytest.raises(budget.BudgetBlocked):
            budget.reserve("missing-field")
    post.assert_not_called()


def test_usage_timeout_fails_closed():
    with patch("httpx.Client.get", side_effect=httpx.ReadTimeout("no response")), patch("httpx.Client.post") as post:
        with pytest.raises(budget.BudgetBlocked):
            budget.reserve("unknown")
    post.assert_not_called()


def test_parallel_reservations_cannot_oversubscribe_last_credits():
    def reserve(i):
        try:
            budget.reserve(f"parallel-{i}")
            return True
        except budget.BudgetBlocked:
            return False
    with patch("httpx.Client.get", return_value=reply(usage(942))):
        with ThreadPoolExecutor(max_workers=8) as pool:
            accepted=list(pool.map(reserve,range(8)))
    assert sum(accepted)==2
    assert counters()=={"charged":942,"reserved":8}


def test_timeout_after_dispatch_keeps_charge_and_releases_only_unsent():
    with patch("httpx.Client.get", return_value=reply(usage())):
        budget.reserve("timeout")
        with patch("httpx.Client.post", side_effect=httpx.ReadTimeout("ambiguous")) as post:
            with pytest.raises(httpx.ReadTimeout):
                research.tavily_search("query", "timeout")
            assert post.call_count==1
        budget.release("timeout")
        budget.release("timeout")
    assert counters()=={"charged":1,"reserved":0}


def test_each_search_checks_current_account_and_never_falls_back():
    with patch("httpx.Client.get", return_value=reply(usage(940))):
        budget.reserve("changed")
    with patch("httpx.Client.get", return_value=reply(usage(947))), patch("httpx.Client.post") as post, patch("app.research.brave_search") as brave:
        with pytest.raises(budget.BudgetBlocked):
            research.tavily_search("query", "changed")
    post.assert_not_called()
    brave.assert_not_called()
    assert counters()=={"charged":947,"reserved":4}


def test_actual_query_parameters_have_fixed_cost_and_no_extra_endpoints():
    with patch("httpx.Client.get", return_value=reply(usage())):
        budget.reserve("success")
        with patch("httpx.Client.post", return_value=reply({"usage":{"credits":1},"results":[{"url":"https://example.com","content":"source"}]})) as post:
            results=research.tavily_search("brand", "success")
        assert results[0]["snippet"]=="source"
        assert post.call_args.args[0]=="https://api.tavily.com/search"
        body=post.call_args.kwargs["json"]
        assert body["search_depth"]=="basic"
        assert body["auto_parameters"] is False
        assert body["include_raw_content"] is False
        assert body["include_usage"] is True
        budget.release("success")
    assert counters()=={"charged":1,"reserved":0}


@pytest.mark.parametrize("cost", [None, 2, "1"])
def test_unexpected_reported_cost_trips_durable_circuit_breaker(cost):
    with patch("httpx.Client.get", return_value=reply(usage())):
        budget.reserve("cost")
        budget.authorize_request("cost")
        with pytest.raises(budget.BudgetBlocked):
            budget.record_result({"usage":{"credits":cost}})
        budget.release("cost")
        store.init_db()
        with pytest.raises(budget.BudgetBlocked):
            budget.reserve("after-restart")


def test_stale_usage_and_restart_never_reset_local_charges():
    with patch("httpx.Client.get", return_value=reply(usage(946))):
        budget.reserve("all-four")
        for _ in range(4):
            budget.authorize_request("all-four")
        budget.release("all-four")
    assert counters()=={"charged":950,"reserved":0}
    store.init_db()
    with patch("httpx.Client.get", return_value=reply(usage(0))):
        assert budget.status()["allowed"] is False
        with pytest.raises(budget.BudgetBlocked):
            budget.reserve("stale-or-new-month")


def test_api_budget_block_does_not_enqueue_job():
    e=next(e for e in analytics.search("Бренд А") if e["kind"]=="brand")
    before=store.query("SELECT COUNT(*) AS n FROM jobs")[0]["n"]
    with TestClient(app) as client, patch("httpx.Client.get", return_value=reply(usage(949))), patch("app.research.submit") as submit:
        response=client.post(f"/api/entities/{e['id']}/research",json={})
        assert response.status_code==409
        assert response.headers["X-InfoSales-Error"]=="budget_blocked"
        assert "остатка" in response.json()["detail"]
    submit.assert_not_called()
    assert store.query("SELECT COUNT(*) AS n FROM jobs")[0]["n"]==before
