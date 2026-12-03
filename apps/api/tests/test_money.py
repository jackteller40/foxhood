"""Bank and card accounts (Plaid, owner-only): connecting, syncing with cursors, login repair, the
numbers built from it, and cleanup. A fake Plaid stands in for the real one."""
import uuid
from datetime import date

import pytest

from datasources import plaid_client
from datasources.plaid_client import PlaidError
from db.repo import AdminRepo
from money import analysis


def txn(tid, day, amount, category, merchant=None, pending=False, account="chk"):
    return {"transaction_id": tid, "date": day, "amount": amount, "name": merchant or tid, "merchant_name": merchant,
            "personal_finance_category": {"primary": category, "detailed": f"{category}_X"}, "account_id": account,
            "pending": pending, "iso_currency_code": "USD"}


class FakePlaid:
    def __init__(self):
        self.removed, self.link_calls, self.fail_next = [], [], None
        self.item_id = f"item-{uuid.uuid4()}"          # Plaid ids are globally unique
        self.accounts_data = [
            {"account_id": "chk", "name": "Checking", "official_name": "Everyday Checking", "mask": "1111",
             "type": "depository", "subtype": "checking", "balances": {"current": 2500.0, "available": 2400.0}},
            {"account_id": "card", "name": "Card", "official_name": "Rewards Visa", "mask": "9999", "type": "credit",
             "subtype": "credit card", "balances": {"current": 800.0, "limit": 5000.0}},
            {"account_id": "ira", "name": "IRA", "mask": "7777", "type": "investment", "subtype": "ira",
             "balances": {"current": 12000.0}},
        ]
        # Two pages of history the first time, then one change set (an edit and a removal).
        self.pages = {None: {"added": [txn("t1", "2026-11-03", 54.20, "FOOD_AND_DRINK", "Chipotle"),
                                       txn("t2", "2026-11-10", 1200.00, "RENT_AND_UTILITIES", "Landlord"),
                                       txn("t3", "2026-11-12", -3000.00, "INCOME", "Employer"),
                                       txn("t4", "2026-11-15", 500.00, "LOAN_PAYMENTS", "Card payment"),
                                       txn("t5", "2026-12-01", 30.00, "FOOD_AND_DRINK", "Chipotle", account="card"),
                                       txn("t6", "2026-12-02", -12.00, "FOOD_AND_DRINK", "Chipotle refund",
                                           account="card")],
                             "modified": [], "removed": [], "next_cursor": "c1"},
                      "c1": {"added": [], "modified": [txn("t1", "2026-11-03", 60.00, "FOOD_AND_DRINK", "Chipotle")],
                             "removed": [{"transaction_id": "t2"}], "next_cursor": "c2"}}
        self.cursors_seen = []

    def link_token(self, client_user_id, redirect_uri, access_token=None):
        self.link_calls.append(access_token)
        return "link-sandbox-123"

    def exchange(self, public_token):
        return {"access_token": "access-prod-abc", "item_id": self.item_id}

    def item(self, access_token):
        return {"item_id": self.item_id, "institution_name": "Chase"}

    def accounts(self, access_token):
        if self.fail_next:
            code, self.fail_next = self.fail_next, None
            raise PlaidError("Your bank needs you to sign in again.", code)
        return self.accounts_data

    def liabilities(self, access_token):
        return {"credit": [{"account_id": "card", "aprs": [{"apr_type": "purchase_apr", "apr_percentage": 24.99,
                                                            "balance_subject_to_apr": 800.0}],
                            "minimum_payment_amount": 35.0, "next_payment_due_date": "2026-12-20",
                            "is_overdue": False, "last_statement_balance": 760.0}]}

    def transactions_sync(self, access_token, cursor):
        self.cursors_seen.append(cursor)
        return self.pages.get(cursor, {"added": [], "modified": [], "removed": [], "next_cursor": cursor})

    def remove(self, access_token):
        self.removed.append(access_token)


@pytest.fixture
def fake_plaid():
    fake = FakePlaid()
    plaid_client.set_client(fake)
    yield fake
    plaid_client.set_client(None)


@pytest.fixture
def owner(signed_in, session):
    async def _make():
        headers, repo = await signed_in()
        await AdminRepo(session).set_admin((await repo.get_profile())["email"])
        return headers, repo
    return _make


async def test_friends_never_see_banking(client, signed_in, owner, fake_plaid):
    headers, _ = await signed_in()
    assert (await client.get("/me", headers=headers)).json()["is_admin"] is False
    owner_headers, _ = await owner()
    assert (await client.get("/me", headers=owner_headers)).json()["is_admin"] is True
    for method, path in [("GET", "/money/status"), ("POST", "/money/sync"), ("GET", "/money/overview"),
                         ("GET", "/money/transactions")]:
        assert (await client.request(method, path, headers=headers)).status_code == 403


async def test_connect_sync_and_cursor(client, owner, fake_plaid, session):
    headers, repo = await owner()
    assert (await client.post("/money/link-token", headers=headers, json={})).json() == {"link_token": "link-sandbox-123"}
    status = (await client.post("/money/items", headers=headers, json={"public_token": "public-prod-xyz"})).json()
    item = status["items"][0]
    assert item["institution"] == "Chase" and item["status"] == "ok" and status["connections_used"] == 1
    assert len(await repo.list_transactions()) == 6

    await client.post("/money/sync", headers=headers)                 # the next sync starts from the saved cursor
    assert fake_plaid.cursors_seen == [None, "c1"]
    txns = {t["name"]: t for t in await repo.list_transactions()}
    assert "Landlord" not in txns and txns["Chipotle"]["amount"] == 60.0   # removed, and modified in place

    # The access token never sits in the database in the clear.
    from sqlalchemy import select

    from db.models import PlaidItem
    row = (await session.execute(select(PlaidItem))).scalar_one()
    assert "access-prod-abc" not in row.access_token_enc and "Chase" not in row.payload_enc

    # Connecting the same Item again doesn't create a second one.
    await client.post("/money/items", headers=headers, json={"public_token": "public-prod-xyz"})
    assert len(await repo.list_plaid_items()) == 1


async def test_login_problem_uses_update_mode(client, owner, fake_plaid):
    headers, repo = await owner()
    await client.post("/money/items", headers=headers, json={"public_token": "public-prod-xyz"})
    fake_plaid.fail_next = "ITEM_LOGIN_REQUIRED"
    status = (await client.post("/money/sync", headers=headers)).json()
    item = status["items"][0]
    assert item["status"] == "login_required" and item["error_code"] == "ITEM_LOGIN_REQUIRED"
    await client.post("/money/link-token", headers=headers, json={"item_id": item["id"]})
    assert fake_plaid.link_calls[-1] == "access-prod-abc"            # update mode: the same Item, no new slot
    status = (await client.post(f"/money/items/{item['id']}/repaired", headers=headers)).json()
    assert status["items"][0]["status"] == "ok"


async def test_overview_numbers(client, owner, fake_plaid):
    headers, repo = await owner()
    await client.post("/money/items", headers=headers, json={"public_token": "public-prod-xyz"})
    b = (await client.get("/money/overview", headers=headers)).json()["balances"]
    assert b["total_cash"] == 2500.0 and b["total_debt"] == 800.0 and b["investments"] == 0
    assert b["net_worth"] == 1700.0                                   # the IRA isn't double counted
    assert [a["name"] for a in b["not_counted"]] == ["IRA"]
    card = b["cards"][0]
    assert card["purchase_apr"] == 24.99 and card["utilization_pct"] == 16.0 and card["minimum_payment"] == 35.0


def test_spending_leaves_out_transfers_card_payments_and_income():
    txns = [{"date": date.fromisoformat(t["date"]), "amount": t["amount"], "name": t["name"],
             "merchant": t["merchant_name"], "category": t["personal_finance_category"]["primary"], "pending": False}
            for t in FakePlaid().pages[None]["added"]]
    nov = analysis.spending(txns, date(2026, 11, 1), date(2026, 11, 30))
    assert nov["total_spent"] == 1254.20 and nov["income"] == 3000.0
    assert [g["group"] for g in nov["groups"]] == ["Rent and utilities", "Food and drink"]
    dec = analysis.spending(txns, date(2026, 12, 1), date(2026, 12, 31), "merchant")
    assert dec["total_spent"] == 18.0                                 # the refund nets against its category
    found = analysis.search(txns, "chipotle", None, None)
    assert found["matches"] == 3 and found["net_amount"] == 72.20


async def test_disconnect_and_account_deletion(client, owner, fake_plaid):
    headers, repo = await owner()
    status = (await client.post("/money/items", headers=headers, json={"public_token": "public-prod-xyz"})).json()
    r = await client.delete(f"/money/items/{status['items'][0]['id']}", headers=headers)
    assert r.json()["items"] == [] and fake_plaid.removed == ["access-prod-abc"]
    assert await repo.list_transactions() == []

    fake_plaid.item_id = f"item-{uuid.uuid4()}"     # a new Item (a deleted one's id is never reused)
    await client.post("/money/items", headers=headers, json={"public_token": "public-prod-xyz"})
    r = await client.request("DELETE", "/me", headers=headers, json={"confirm": "DELETE"})
    assert r.status_code == 204 and fake_plaid.removed == ["access-prod-abc", "access-prod-abc"]


async def test_off_without_keys(client, owner):
    headers, _ = await owner()
    plaid_client.set_client(None)
    assert (await client.get("/money/status", headers=headers)).json()["available"] is False
    assert (await client.post("/money/sync", headers=headers)).status_code == 503


# ---- the owner's agent tools ----
async def _tools(client, owner):
    from agent.money_tools import make_money_tools

    headers, repo = await owner()
    await client.post("/money/items", headers=headers, json={"public_token": "public-prod-xyz"})
    return {t.name: t for t in make_money_tools(repo.user_id)}, repo


async def test_agent_cash_and_debt(client, owner, fake_plaid):
    import json

    tools, _ = await _tools(client, owner)
    out = json.loads(await tools["get_cash_and_debt"].ainvoke({}))
    card = out["cards"][0]
    assert out["total_cash"] == 2500.0 and out["total_debt"] == 800.0
    assert card["purchase_apr"] == 24.99 and card["est_monthly_interest_usd"] == round(800 * 24.99 / 100 / 12, 2)
    assert [r["name"] for r in out["not_counted"]] == ["IRA"]            # never double-counted with holdings
    assert out["connected_institutions"] == ["Chase"] and out["needs_attention"] is None


async def test_agent_spending_and_search(client, owner, fake_plaid):
    import json

    tools, _ = await _tools(client, owner)
    nov = json.loads(await tools["get_spending"].ainvoke({"start": "2026-11-01", "end": "2026-11-30"}))
    assert nov["total_spent"] == 1254.20 and nov["income"] == 3000.0       # card payment and income left out
    by_merchant = json.loads(await tools["get_spending"].ainvoke(
        {"start": "2026-11-01", "end": "2026-11-30", "group_by": "merchant"}))
    assert by_merchant["groups"][0]["group"] == "Landlord"
    bad = json.loads(await tools["get_spending"].ainvoke({"group_by": "vibes"}))
    assert "error" in bad
    assert "error" in json.loads(await tools["get_spending"].ainvoke({"start": "last tuesday"}))

    found = json.loads(await tools["search_transactions"].ainvoke({"query": "chipotle"}))
    # Signs are spelled out: purchases are spent_usd, the refund is received_usd, totals cover every match.
    assert found["matches"] == 3 and found["total_spent_usd"] == 84.20 and found["total_received_usd"] == 12.0
    assert {"received_usd": 12.0}.items() <= next(t for t in found["transactions"] if "received_usd" in t).items()
    assert all("amount" not in t for t in found["transactions"])


async def test_agent_tools_without_banks(owner):
    import json

    from agent.money_tools import make_money_tools

    _, repo = await owner()
    for name, args in [("get_cash_and_debt", {}), ("get_spending", {}), ("search_transactions", {"query": "x"})]:
        tool = next(t for t in make_money_tools(repo.user_id) if t.name == name)
        assert "Settings" in json.loads(await tool.ainvoke(args))["note"]


def test_money_tools_are_allowed_and_prompted():
    from agent.permissions import Policy
    from agent.prompts import build_system_prompt

    policy = Policy.load()
    for name in ("get_cash_and_debt", "get_spending", "search_transactions"):
        assert policy.check(name, {}).action == "allow"
    profile = {"name": "Jack"}
    assert "get_cash_and_debt" in build_system_prompt(profile, "", money=True)
    assert "get_cash_and_debt" not in build_system_prompt(profile, "")


def test_real_client_builds_valid_requests():
    """The fake above can't catch SDK mistakes (a wrong model name once made Connect a bare 500), so build every
    request with the real plaid-python models and stop just short of the network."""
    from datasources.plaid_client import PlaidClient

    c = PlaidClient("id", "secret", "sandbox")
    seen = {}

    class Resp:
        def __init__(self, d):
            self.d = d

        def to_dict(self):
            return self.d

    def fake(name, resp):
        def call(req):
            seen[name] = req.to_dict()
            return Resp(resp)
        setattr(c._api, name, call)

    fake("link_token_create", {"link_token": "link-1"})
    fake("item_public_token_exchange", {"access_token": "a", "item_id": "i"})
    fake("item_get", {"item": {"item_id": "i"}})
    fake("accounts_get", {"accounts": []})
    fake("liabilities_get", {"liabilities": {}})
    fake("transactions_sync", {"added": [], "modified": [], "removed": [], "next_cursor": "c", "has_more": False})
    fake("item_remove", {})

    assert c.link_token("u", "https://foxhood.app/plaid-oauth") == "link-1"
    new = seen["link_token_create"]
    assert new["products"] == ["transactions"] and new["optional_products"] == ["liabilities"]
    assert new["transactions"] == {"days_requested": 730}
    c.link_token("u", None, access_token="access-x")
    assert seen["link_token_create"]["access_token"] == "access-x" and "products" not in seen["link_token_create"]
    c.exchange("p"), c.item("a"), c.accounts("a"), c.liabilities("a"), c.transactions_sync("a", "c0"), c.remove("a")
    assert len(seen) == 7


def test_sdk_errors_become_plaid_errors():
    from datasources.plaid_client import PlaidClient

    c = PlaidClient("id", "secret", "sandbox")
    with pytest.raises(PlaidError):
        c._call("start the connection", lambda r: r, lambda: (_ for _ in ()).throw(TypeError("bad field")))
