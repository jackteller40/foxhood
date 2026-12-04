"""Pull balances, card details and transactions for each Plaid Item into Foxhood.

Transactions come from /transactions/sync, which hands back only what changed since the stored cursor
(added, modified, removed). They're saved before the cursor moves, and saving is idempotent, so a sync
that dies halfway just repeats the same changes next time."""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import date

from datasources.plaid_client import PlaidError, get_client

log = logging.getLogger("foxhood.money.sync")


def _account(a: dict) -> dict:
    b = a.get("balances") or {}
    return {"account_id": a["account_id"], "name": a.get("official_name") or a.get("name") or "Account",
            "short_name": a.get("name"), "mask": a.get("mask"), "type": a.get("type"), "subtype": a.get("subtype"),
            "current": b.get("current"), "available": b.get("available"), "limit": b.get("limit"),
            "currency": b.get("iso_currency_code") or "USD"}


def _cards(liabilities: dict) -> dict:
    """account_id -> the card details Foxhood uses (rates, minimum payment, due date)."""
    out = {}
    for c in liabilities.get("credit") or []:
        aprs = [{"type": a.get("apr_type"), "pct": a.get("apr_percentage"),
                 "balance": a.get("balance_subject_to_apr")} for a in c.get("aprs") or []]
        purchase = next((a["pct"] for a in aprs if a["type"] == "purchase_apr"), None)
        out[c["account_id"]] = {"aprs": aprs, "purchase_apr": purchase, "is_overdue": c.get("is_overdue"),
                                "minimum_payment": c.get("minimum_payment_amount"),
                                "next_due": c.get("next_payment_due_date"),
                                "last_statement_balance": c.get("last_statement_balance")}
    return out


def _txn(t: dict) -> dict:
    pfc = t.get("personal_finance_category") or {}
    return {"plaid_txn_id": t["transaction_id"], "date": date.fromisoformat(str(t["date"])[:10]),
            "amount": float(t.get("amount") or 0),              # Plaid: positive = money out, negative = in
            "name": t.get("name") or "", "merchant": t.get("merchant_name"),
            "category": pfc.get("primary") or "OTHER", "detail": pfc.get("detailed"),
            "account_id": t.get("account_id"), "pending": bool(t.get("pending")),
            "currency": t.get("iso_currency_code") or "USD"}


async def sync_item(user_id: uuid.UUID, item_id: uuid.UUID) -> dict:
    """Sync one Item. Login problems mark it for update mode instead of raising."""
    from agent.tools import user_repo

    client = get_client()
    if client is None:
        raise PlaidError("Bank connections aren't set up on this server.")
    async with user_repo(user_id) as repo:
        item = next(i for i in await repo.list_plaid_items() if i["id"] == item_id)
        token = await repo.plaid_access_token(item_id)
    try:
        accounts = [_account(a) for a in await asyncio.to_thread(client.accounts, token)]
        has_credit = any(a["type"] in ("credit", "loan") for a in accounts)
        liabilities = await asyncio.to_thread(client.liabilities, token) if has_credit else {}
        changes = await asyncio.to_thread(client.transactions_sync, token, item["cursor"])
    except PlaidError as e:
        async with user_repo(user_id) as repo:
            await repo.update_plaid_item(item_id, status="login_required" if e.needs_relink else "error",
                                         error_code=e.code)
        log.warning("Plaid sync for item %s: %s", item_id, e.code)
        return {"item_id": str(item_id), "status": "login_required" if e.needs_relink else "error",
                "error": str(e)}

    upserts = [_txn(t) for t in changes["added"] + changes["modified"]]
    removed = [r["transaction_id"] for r in changes["removed"] if r.get("transaction_id")]
    payload = {"institution": item["institution"], "accounts": accounts, "cards": _cards(liabilities)}
    async with user_repo(user_id) as repo:
        await repo.apply_transactions(item_id, upserts, removed)
        await repo.update_plaid_item(item_id, payload=payload, cursor=changes["next_cursor"], status="ok",
                                     error_code=None, synced=True)
    return {"item_id": str(item_id), "status": "ok", "added": len(changes["added"]),
            "modified": len(changes["modified"]), "removed": len(removed)}


async def sync_user(user_id: uuid.UUID) -> list[dict]:
    from agent.tools import user_repo

    async with user_repo(user_id) as repo:
        items = await repo.list_plaid_items()
    from money.demo import is_demo  # made-up demo data never goes to Plaid
    return [await sync_item(user_id, i["id"]) for i in items if not is_demo(i)]


async def connect(user_id: uuid.UUID, public_token: str) -> dict:
    """Finish a new Link: exchange the token, save the Item, and run its first sync."""
    from agent.tools import user_repo

    client = get_client()
    if client is None:
        raise PlaidError("Bank connections aren't set up on this server.")
    exchanged = await asyncio.to_thread(client.exchange, public_token)
    info = await asyncio.to_thread(client.item, exchanged["access_token"])
    async with user_repo(user_id) as repo:
        known = {i["plaid_item_id"] for i in await repo.list_plaid_items()}
        if exchanged["item_id"] in known:               # Link returned an Item we already have
            return {"status": "ok", "duplicate": True}
        item_id = await repo.add_plaid_item(exchanged["item_id"], exchanged["access_token"],
                                            info.get("institution_name") or "Bank")
    return await sync_item(user_id, item_id)
