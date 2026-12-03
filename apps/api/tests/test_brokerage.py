"""Brokerage connections (SnapTrade, read-only): dating synced positions, the endpoints, and cleanup.
A fake SnapTrade stands in for the real one; the fake market (tests/fakes.py) prices NVDA, which had
a 10-for-1 split on 2024-06-10."""
from datetime import date

import pytest

from datasources import snaptrade
from portfolio.broker_sync import build_lots

TODAY = date(2026, 12, 2)


def pos(ticker, units, kind="stock", tax_lots=None, cash=False):
    """A position in SnapTrade's current shape (GET /accounts/{id}/positions/all)."""
    return {"instrument": {"kind": kind, "symbol": ticker}, "units": units, "cost_basis": 100.0,
            "cash_equivalent": cash, "tax_lots": tax_lots}


def txn(ticker, kind, day, units):
    return {"type": kind, "date": f"{day}T00:00:00Z", "instrument": {"symbol": ticker}, "units": units}


def test_tax_lots_win_when_they_add_up():
    lots, needs, _ = build_lots([pos("AAPL", 15, tax_lots=[
        {"original_purchase_date": "2023-01-05", "quantity": 10},
        {"original_purchase_date": "2024-03-01", "quantity": 5}])], [], {}, TODAY)
    assert lots == [{"ticker": "AAPL", "purchase_date": "2023-01-05", "shares": 10},
                    {"ticker": "AAPL", "purchase_date": "2024-03-01", "shares": 5}] and needs == []


def test_history_is_replayed_fifo_and_the_rest_needs_a_date():
    history = [txn("AAPL", "BUY", "2022-01-03", 10), txn("AAPL", "BUY", "2023-06-01", 10),
               txn("AAPL", "SELL", "2024-01-10", 4), txn("MSFT", "BUY", "2022-01-03", 99)]
    lots, needs, _ = build_lots([pos("AAPL", 16)], history, {}, TODAY)
    assert lots == [{"ticker": "AAPL", "purchase_date": "2022-01-03", "shares": 6},     # the sale came from here
                    {"ticker": "AAPL", "purchase_date": "2023-06-01", "shares": 10}] and needs == []
    lots, needs, _ = build_lots([pos("AAPL", 20)], history, {}, TODAY)                 # 4 shares predate history
    assert sum(lot["shares"] for lot in lots) == 16 and needs == [{"ticker": "AAPL", "shares": 4}]
    lots, needs, _ = build_lots([pos("AAPL", 20)], history, {"AAPL": "2020-02-03"}, TODAY)
    assert {"ticker": "AAPL", "purchase_date": "2020-02-03", "shares": 4} in lots and needs == []


def test_more_history_than_shares_drops_the_oldest():
    lots, _, _ = build_lots([pos("AAPL", 5)], [txn("AAPL", "BUY", "2022-01-03", 10),
                                               txn("AAPL", "BUY", "2023-06-01", 3)], {}, TODAY)
    assert lots == [{"ticker": "AAPL", "purchase_date": "2022-01-03", "shares": 2},
                    {"ticker": "AAPL", "purchase_date": "2023-06-01", "shares": 3}]


def test_older_response_shape_still_reads():
    old = {"symbol": {"symbol": {"symbol": "VOO", "type": {"code": "et"}}}, "units": 2, "tax_lots": None}
    assert build_lots([old], [], {"VOO": "2024-01-02"}, TODAY)[0] == [
        {"ticker": "VOO", "purchase_date": "2024-01-02", "shares": 2}]


def test_options_crypto_cash_and_shorts_are_skipped():
    lots, needs, skipped = build_lots([pos("AAPL 250117C00200000", 1, kind="option"), pos("BTC", 0.5, kind="crypto"),
                                       pos("SPAXX", 900, cash=True), pos("TSLA", -5), pos("VOO", 2, kind="etf")],
                                      [], {"VOO": "2024-01-02"}, TODAY)
    assert [s["ticker"] for s in skipped] == ["AAPL 250117C00200000", "BTC", "SPAXX", "TSLA"]
    assert lots == [{"ticker": "VOO", "purchase_date": "2024-01-02", "shares": 2}] and needs == []


class FakeSnapTrade:
    def __init__(self):
        self.users, self.removed, self.deleted, self.urls = {}, [], [], []
        self.positions = [pos("NVDA", 100, tax_lots=[{"original_purchase_date": "2024-06-03", "quantity": 100}]),
                          pos("AAPL", 3)]
        self.conns = [{"id": "c1", "brokerage": {"name": "Fidelity"}, "disabled": False}]

    def register_user(self, user_id):
        self.users[user_id] = f"secret-{user_id}"
        return self.users[user_id]

    def connect_url(self, user_id, secret, redirect, reconnect=None):
        assert self.users[user_id] == secret
        self.urls.append(redirect)
        return "https://connect.snaptrade.example/portal"

    def connections(self, user_id, secret):
        return self.conns

    def accounts(self, user_id, secret):
        return [{"kind": "investment", "id": "a1", "connection_id": "c1", "display_name": "Individual",
                 "masked_account_number": "****1234"}] if self.conns else []

    def holdings(self, user_id, secret, account_id):
        return {"positions": self.positions}

    def transactions(self, user_id, secret, account_id):
        return []

    def remove_connection(self, user_id, secret, connection_id):
        self.removed.append(connection_id)
        self.conns = [c for c in self.conns if c["id"] != connection_id]

    def delete_user(self, user_id):
        self.deleted.append(user_id)


@pytest.fixture
def fake_snaptrade():
    fake = FakeSnapTrade()
    snaptrade.set_client(fake)
    yield fake
    snaptrade.set_client(None)


async def test_off_without_keys(client, signed_in):
    headers, _ = await signed_in()
    snaptrade.set_client(None)
    assert (await client.get("/brokerage", headers=headers)).json() == {
        "available": False, "connected": False, "last_synced_at": None, "connections": [], "accounts": [],
        "needs_date": [], "skipped": [], "synced_lots": 0}
    assert (await client.post("/brokerage/connect", headers=headers)).status_code == 503


async def test_connect_sync_date_disconnect(client, signed_in, fake_snaptrade):
    headers, repo = await signed_in()
    await client.post("/holdings", headers=headers, json={"ticker": "NVDA", "purchase_date": "2024-06-04",
                                                          "shares": 1})
    r = await client.post("/brokerage/connect", headers=headers)
    assert r.status_code == 200 and r.json()["url"].startswith("https://connect.snaptrade.example")
    sid = (await repo.get_brokerage_link())["snaptrade_user_id"]
    assert sid.startswith("fx-") and "@" not in sid                # never the email
    assert fake_snaptrade.urls[0].endswith("/settings?brokerage=connected#s-brokerage")
    await client.post("/brokerage/connect?return_to=welcome", headers=headers)
    assert fake_snaptrade.urls[1].endswith("/welcome?step=holdings&brokerage=connected")
    assert (await client.post("/brokerage/connect?return_to=https://evil.example", headers=headers)).status_code == 422

    out = (await client.post("/brokerage/sync", headers=headers)).json()
    assert out["connected"] and out["synced_lots"] == 1 and out["needs_date"] == [{"ticker": "AAPL", "shares": 3}]
    assert out["accounts"] == [{"id": "a1", "name": "Individual", "institution": "Fidelity", "positions": 2}]
    broker = [h for h in await repo.list_holdings() if h.source == "broker"]
    # 100 shares today were 10 before NVDA's 10-for-1 split, which Foxhood applies itself.
    assert [(h.ticker, str(h.purchase_date), h.shares) for h in broker] == [("NVDA", "2024-06-03", 10)]
    assert any(h.source == "manual" for h in await repo.list_holdings())    # manual holdings untouched
    view = (await client.get("/portfolio", headers=headers)).json()
    # 100 synced + the manual pre-split share, which is 10 today.
    assert next(p for p in view["positions"] if p["ticker"] == "NVDA")["shares"] == pytest.approx(110)

    fake_snaptrade.positions[1] = pos("NVDA", 0)        # AAPL sold; keeps the date flow on a priced ticker
    fake_snaptrade.positions.append(pos("NVDA", 5))
    out = (await client.post("/brokerage/dates", headers=headers,
                             json={"ticker": "nvda", "purchase_date": "2024-06-11"})).json()
    assert out["needs_date"] == [] and out["synced_lots"] == 2

    r = await client.delete("/brokerage/connections/c1", headers=headers)
    assert r.status_code == 200 and fake_snaptrade.removed == ["c1"] and r.json()["synced_lots"] == 0
    assert (await client.delete("/brokerage/connections/nope", headers=headers)).status_code == 404
    assert (await client.delete("/brokerage", headers=headers)).status_code == 204
    assert fake_snaptrade.deleted == [sid] and await repo.get_brokerage_link() is None
    assert all(h.source != "broker" for h in await repo.list_holdings())


async def test_deleting_the_account_deletes_the_snaptrade_user(client, signed_in, fake_snaptrade):
    headers, repo = await signed_in()
    await client.post("/brokerage/connect", headers=headers)
    sid = (await repo.get_brokerage_link())["snaptrade_user_id"]
    r = await client.request("DELETE", "/me", headers=headers, json={"confirm": "DELETE"})
    assert r.status_code == 204 and fake_snaptrade.deleted == [sid]


async def test_secret_is_encrypted_and_bound_to_its_user(signed_in, session, fake_snaptrade, client):
    from sqlalchemy import select

    from db.models import BrokerageLink

    headers, repo = await signed_in()
    await client.post("/brokerage/connect", headers=headers)
    row = (await session.execute(select(BrokerageLink).where(BrokerageLink.user_id == repo.user_id))).scalar_one()
    assert "secret-" not in row.secret_enc
    assert (await repo.get_brokerage_link())["secret"].startswith("secret-fx-")


async def test_nightly_job_syncs_linked_users(client, signed_in, fake_snaptrade):
    from jobs.broker_sync import run_broker_sync

    headers, repo = await signed_in()
    await client.post("/brokerage/connect", headers=headers)
    out = await run_broker_sync([repo.user_id])
    assert out == {"ran": True, "users": 1, "outcomes": {"synced": 1},
                   "banks": {"ran": False, "reason": "Plaid keys not set"}}
    assert (await repo.get_brokerage_link())["last_synced_at"] is not None
