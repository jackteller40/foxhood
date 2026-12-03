"""SnapTrade, for read-only brokerage connections. A thin wrapper so the rest of the app (and the tests)
deal in plain dicts, never the SDK's generated types.

Commercial API key model: Foxhood registers one SnapTrade user per Foxhood user (with a random id,
never an email), keeps that user's secret encrypted, and opens SnapTrade's Connection Portal for them
with connection_type="read", so no connection can ever place a trade.

Switched off unless SNAPTRADE_CLIENT_ID and SNAPTRADE_CONSUMER_KEY are both set."""
from __future__ import annotations

import decimal
import logging
from collections.abc import Mapping
from datetime import date
from typing import Any, Protocol

log = logging.getLogger("foxhood.snaptrade")


class BrokerageError(RuntimeError):
    """A SnapTrade call failed; the message is safe to show the user."""


class Brokerage(Protocol):
    def register_user(self, user_id: str) -> str: ...
    def connect_url(self, user_id: str, secret: str, redirect: str, reconnect: str | None = None) -> str: ...
    def connections(self, user_id: str, secret: str) -> list[dict]: ...
    def accounts(self, user_id: str, secret: str) -> list[dict]: ...
    def holdings(self, user_id: str, secret: str, account_id: str) -> dict: ...
    def transactions(self, user_id: str, secret: str, account_id: str) -> list[dict]: ...
    def remove_connection(self, user_id: str, secret: str, connection_id: str) -> None: ...
    def delete_user(self, user_id: str) -> None: ...


def plain(value: Any) -> Any:
    """SDK response bodies (frozendicts, schema-typed strings and numbers) as plain JSON-style values."""
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    if isinstance(value, (str, date)):
        return str(value)
    return value


class SnapTradeClient:
    def __init__(self, client_id: str, consumer_key: str):
        from snaptrade_client import SnapTrade, SnapTradeAuth

        self._api = SnapTrade(auth=SnapTradeAuth.commercial_api_key(consumer_key=consumer_key, client_id=client_id))

    def _call(self, what: str, fn, **kwargs) -> Any:
        from snaptrade_client.exceptions import ApiException

        try:
            return plain(fn(**kwargs).body)
        except ApiException as e:
            log.warning("SnapTrade %s failed: HTTP %s", what, e.status)
            if e.status == 429:
                raise BrokerageError("SnapTrade is rate-limiting us; try again in a minute.") from e
            raise BrokerageError(f"SnapTrade couldn't {what} (HTTP {e.status}).") from e
        except Exception as e:                                   # network errors, timeouts
            log.warning("SnapTrade %s failed: %s", what, type(e).__name__)
            raise BrokerageError(f"Couldn't reach SnapTrade to {what}.") from e

    def register_user(self, user_id: str) -> str:
        body = self._call("register you", self._api.authentication.register_snap_trade_user, user_id=user_id)
        return body["userSecret"]

    def connect_url(self, user_id: str, secret: str, redirect: str, reconnect: str | None = None) -> str:
        extra = {"reconnect": reconnect} if reconnect else {}
        body = self._call("open the connection screen", self._api.authentication.login_snap_trade_user,
                          user_id=user_id, user_secret=secret, connection_type="read", custom_redirect=redirect,
                          immediate_redirect=True, connection_portal_version="v4", **extra)
        return body["redirectURI"]

    def connections(self, user_id: str, secret: str) -> list[dict]:
        return self._call("list your connections", self._api.connections.list_brokerage_authorizations,
                          user_id=user_id, user_secret=secret)

    # SnapTrade answers HTTP 410 on its deprecated endpoints (/accounts, /accounts/{id}/holdings, ...)
    # for every customer who signed up after Dec 1, 2026, so only the current ones are used here.
    def accounts(self, user_id: str, secret: str) -> list[dict]:
        """Investment accounts only ({id, connection_id, display_name, masked_account_number, ...})."""
        body = self._call("list your accounts", self._api.account_information.list_all_user_accounts,
                          user_id=user_id, user_secret=secret)
        return [a for a in (body.get("results") or []) if a.get("kind", "investment") == "investment"]

    def holdings(self, user_id: str, secret: str, account_id: str) -> dict:
        """{"positions": [...]}, each {instrument: {kind, symbol}, units, cost_basis, cash_equivalent, tax_lots}."""
        body = self._call("read an account's positions", self._api.account_information.get_all_account_positions,
                          account_id=account_id, user_id=user_id, user_secret=secret)
        return {"positions": body.get("results") or []}

    def transactions(self, user_id: str, secret: str, account_id: str) -> list[dict]:
        """Buys and sells, all pages (history depth depends on the brokerage)."""
        out, offset = [], 0
        while True:
            page = self._call("read an account's history", self._api.account_information.get_account_transactions,
                              account_id=account_id, user_id=user_id, user_secret=secret, type="BUY,SELL",
                              offset=offset, limit=1000)
            rows = page.get("data") or []
            out.extend(rows)
            total = (page.get("pagination") or {}).get("total") or 0
            offset += len(rows)
            if not rows or offset >= total or offset >= 10_000:
                return out

    def remove_connection(self, user_id: str, secret: str, connection_id: str) -> None:
        self._call("remove the connection", self._api.connections.delete_connection,
                   connection_id=connection_id, user_id=user_id, user_secret=secret)

    def delete_user(self, user_id: str) -> None:
        self._call("delete your SnapTrade user", self._api.authentication.delete_snap_trade_user, user_id=user_id)


_client: Brokerage | None = None


def get_client() -> Brokerage | None:
    """The SnapTrade client, or None when the keys aren't configured (the feature is then off)."""
    global _client
    if _client is None:
        from app.settings import settings

        if settings.snaptrade_client_id and settings.snaptrade_consumer_key:
            _client = SnapTradeClient(settings.snaptrade_client_id, settings.snaptrade_consumer_key)
    return _client


def set_client(client: Brokerage | None) -> None:
    """Tests swap in a fake."""
    global _client
    _client = client
