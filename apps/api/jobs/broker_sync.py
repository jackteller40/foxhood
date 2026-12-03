"""Nightly re-sync of every connected brokerage (SnapTrade refreshes its data about once a day)."""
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
