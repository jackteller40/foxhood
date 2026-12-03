"""Weekday re-sync of every connected account: brokerages (SnapTrade, about daily data) and the owner's
banks and cards (Plaid)."""
from __future__ import annotations

import logging
import uuid
from collections import Counter

from datasources.snaptrade import get_client
from db.repo import AdminRepo
from db.session import SessionLocal
from portfolio.broker_sync import sync_user

log = logging.getLogger("foxhood.jobs.broker_sync")


async def run_broker_sync(user_ids: list[uuid.UUID] | None = None) -> dict:
    out = {"brokerages": await _brokerages(user_ids), "banks": await _banks()}
    # Same shape as before for brokerages, so the admin page and tests read it the same way.
    return {**out["brokerages"], "banks": out["banks"]}


async def _banks() -> dict:
    from datasources.plaid_client import get_client as plaid_client
    from money.sync import sync_user as sync_banks

    if plaid_client() is None:
        return {"ran": False, "reason": "Plaid keys not set"}
    async with SessionLocal() as s:
        user_ids = await AdminRepo(s).plaid_user_ids()
    results = Counter()
    for uid in user_ids:
        try:
            for r in await sync_banks(uid):
                results[r["status"]] += 1
        except Exception:
            log.exception("Bank sync failed for user %s", uid)
            results["failed"] += 1
    return {"ran": True, "items": dict(results)}


async def _brokerages(user_ids: list[uuid.UUID] | None) -> dict:
    if get_client() is None:
        return {"ran": False, "reason": "SnapTrade keys not set"}
    if user_ids is None:
        async with SessionLocal() as s:
            user_ids = await AdminRepo(s).linked_user_ids()
    outcomes = Counter()
    for uid in user_ids:
        try:
            await sync_user(uid)
            outcomes["synced"] += 1
        except Exception:
            log.exception("Brokerage sync failed for user %s", uid)
            outcomes["failed"] += 1
    return {"ran": True, "users": len(user_ids), "outcomes": dict(outcomes)}
