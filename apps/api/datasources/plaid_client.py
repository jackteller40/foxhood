"""Plaid, for the owner's own bank and card accounts (admin-only in Foxhood). A thin wrapper so the app
and tests deal in plain dicts, never the SDK's generated models.

Free Trial plan: at most 10 Items (one Item = one login at one institution), and removing an Item
does NOT free its slot. So a broken login is repaired with Link's update mode (link_token with the
existing access token), never by connecting the institution again.

Switched off unless PLAID_CLIENT_ID and PLAID_SECRET are both set."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Any, Protocol

log = logging.getLogger("foxhood.plaid")

# Plaid errors that mean "the user must sign in again" (fix with update mode, don't reconnect).
RELINK_CODES = {"ITEM_LOGIN_REQUIRED", "PENDING_EXPIRATION", "PENDING_DISCONNECT", "INVALID_CREDENTIALS",
                "INVALID_MFA", "USER_PERMISSION_REVOKED", "ACCESS_NOT_GRANTED"}


class PlaidError(RuntimeError):
    """A Plaid call failed. `code` is Plaid's error_code when there is one; the message is safe to show."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code

    @property
    def needs_relink(self) -> bool:
        return self.code in RELINK_CODES


class Banking(Protocol):
    def link_token(self, client_user_id: str, redirect_uri: str | None, access_token: str | None = None) -> str: ...
    def exchange(self, public_token: str) -> dict: ...                       # {access_token, item_id}
    def item(self, access_token: str) -> dict: ...                           # {item_id, institution_name, ...}
    def accounts(self, access_token: str) -> list[dict]: ...
    def liabilities(self, access_token: str) -> dict: ...                    # {credit: [...], ...} or {}
    def transactions_sync(self, access_token: str, cursor: str | None) -> dict: ...
    def remove(self, access_token: str) -> None: ...


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


class PlaidClient:
    def __init__(self, client_id: str, secret: str, environment: str = "production"):
        import plaid
        from plaid.api import plaid_api

        host = {"production": plaid.Environment.Production, "sandbox": plaid.Environment.Sandbox}[environment]
        config = plaid.Configuration(host=host, api_key={"clientId": client_id, "secret": secret})
        self._api = plaid_api.PlaidApi(plaid.ApiClient(config))

    def _call(self, what: str, fn, request) -> dict:
        """`request` may be a zero-argument function that builds it, so SDK validation errors are caught too."""
        import plaid

        try:
            return _plain(fn(request() if callable(request) else request).to_dict())
        except plaid.ApiException as e:
            try:
                body = json.loads(e.body or "{}")
            except ValueError:
                body = {}
            code = body.get("error_code")
            log.warning("Plaid %s failed: HTTP %s %s", what, e.status, code)
            if code in RELINK_CODES:
                raise PlaidError("Your bank needs you to sign in again.", code) from e
            message = body.get("display_message") or f"Plaid couldn't {what} ({code or f'HTTP {e.status}'})."
            raise PlaidError(message, code) from e
        except Exception as e:                                   # network errors, timeouts, SDK validation
            log.warning("Plaid %s failed: %s: %s", what, type(e).__name__, e)
            raise PlaidError(f"Couldn't reach Plaid to {what}.") from e

    def link_token(self, client_user_id: str, redirect_uri: str | None, access_token: str | None = None) -> str:
        from plaid.model.country_code import CountryCode
        from plaid.model.link_token_create_request import LinkTokenCreateRequest
        from plaid.model.link_token_create_request_user import LinkTokenCreateRequestUser
        from plaid.model.link_token_transactions import LinkTokenTransactions
        from plaid.model.products import Products

        args: dict[str, Any] = {"user": LinkTokenCreateRequestUser(client_user_id=client_user_id),
                                "client_name": "Foxhood", "country_codes": [CountryCode("US")], "language": "en"}
        if redirect_uri:
            args["redirect_uri"] = redirect_uri
        if access_token:                     # update mode: repair this Item's login, using no new slot
            args["access_token"] = access_token
        else:
            args["products"] = [Products("transactions")]
            args["optional_products"] = [Products("liabilities")]     # cards get rates; banks still connect
            args["transactions"] = LinkTokenTransactions(days_requested=730)
        body = self._call("start the connection", self._api.link_token_create, lambda: LinkTokenCreateRequest(**args))
        return body["link_token"]

    def exchange(self, public_token: str) -> dict:
        from plaid.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest

        body = self._call("finish the connection", self._api.item_public_token_exchange,
                          ItemPublicTokenExchangeRequest(public_token=public_token))
        return {"access_token": body["access_token"], "item_id": body["item_id"]}

    def item(self, access_token: str) -> dict:
        from plaid.model.item_get_request import ItemGetRequest

        return self._call("read the connection", self._api.item_get, ItemGetRequest(access_token=access_token))["item"]

    def accounts(self, access_token: str) -> list[dict]:
        from plaid.model.accounts_get_request import AccountsGetRequest

        return self._call("read your accounts", self._api.accounts_get,
                          AccountsGetRequest(access_token=access_token))["accounts"]

    def liabilities(self, access_token: str) -> dict:
        """Card (and loan) details; {} when the institution doesn't offer them."""
        from plaid.model.liabilities_get_request import LiabilitiesGetRequest

        try:
            body = self._call("read card details", self._api.liabilities_get,
                              LiabilitiesGetRequest(access_token=access_token))
        except PlaidError as e:
            if e.code in ("PRODUCTS_NOT_SUPPORTED", "NO_LIABILITY_ACCOUNTS", "PRODUCT_NOT_ENABLED",
                          "ADDITIONAL_CONSENT_REQUIRED"):
                return {}
            raise
        return body.get("liabilities") or {}

    def transactions_sync(self, access_token: str, cursor: str | None) -> dict:
        """Every change since `cursor` (all pages): {added, modified, removed, next_cursor}."""
        from plaid.model.transactions_sync_request import TransactionsSyncRequest

        start = cursor
        added, modified, removed = [], [], []
        restarted = False
        while True:
            args = {"access_token": access_token, "count": 500}
            if cursor:
                args["cursor"] = cursor
            try:
                page = self._call("read your transactions", self._api.transactions_sync,
                                  TransactionsSyncRequest(**args))
            except PlaidError as e:     # data changed mid-pagination: Plaid says start over from the first cursor
                if e.code != "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION" or restarted:
                    raise
                restarted, cursor, added, modified, removed = True, start, [], [], []
                continue
            added += page.get("added") or []
            modified += page.get("modified") or []
            removed += page.get("removed") or []
            cursor = page.get("next_cursor")
            if not page.get("has_more"):
                return {"added": added, "modified": modified, "removed": removed, "next_cursor": cursor}

    def remove(self, access_token: str) -> None:
        from plaid.model.item_remove_request import ItemRemoveRequest

        self._call("remove the connection", self._api.item_remove, ItemRemoveRequest(access_token=access_token))


_client: Banking | None = None


def get_client() -> Banking | None:
    global _client
    if _client is None:
        from app.settings import settings

        if settings.plaid_client_id and settings.plaid_secret:
            _client = PlaidClient(settings.plaid_client_id, settings.plaid_secret, settings.plaid_env)
    return _client


def set_client(client: Banking | None) -> None:
    """Tests swap in a fake."""
    global _client
    _client = client
