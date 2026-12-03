"""Bank and card accounts through Plaid: owner-only (admins), since the free Plaid Trial plan allows 10
connections in total and friends' banking data stays out of Foxhood. See money/ and datasources/plaid_client.py."""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.deps import RepoDep
from app.routes.admin import require_admin
from app.settings import settings
from datasources.plaid_client import PlaidError, get_client
from db.repo import NotFound
from money import analysis, sync

log = logging.getLogger("foxhood.money")
router = APIRouter(prefix="/money", dependencies=[Depends(require_admin)])
ET = ZoneInfo("America/New_York")
GONE = {"ITEM_NOT_FOUND", "INVALID_ACCESS_TOKEN"}


class LinkTokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: uuid.UUID | None = None          # set: update mode for this connection (no new Plaid slot)


class PublicTokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    public_token: str = Field(min_length=10, max_length=200)


def _client():
    client = get_client()
    if client is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Bank connections aren't set up yet.")
    return client


def _bad_gateway(e: PlaidError) -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, str(e))


async def _status(repo) -> dict:
    items = await repo.list_plaid_items()
    return {"available": get_client() is not None, "connections_used": len(items), "connections_allowed": 10,
            "items": [{"id": str(i["id"]), "institution": i["institution"], "status": i["status"],
                       "error_code": i["error_code"],
                       "last_synced_at": i["last_synced_at"].isoformat() if i["last_synced_at"] else None,
                       "accounts": [{"name": a["name"], "mask": a["mask"], "type": a["type"],
                                     "subtype": a["subtype"]} for a in i.get("accounts") or []]}
                      for i in items]}


@router.get("/status")
async def money_status(repo: RepoDep) -> dict:
    return await _status(repo)


@router.post("/link-token")
async def link_token(body: LinkTokenIn, repo: RepoDep) -> dict:
    client = _client()
    access_token = await repo.plaid_access_token(body.item_id) if body.item_id else None
    try:
        token = await asyncio.to_thread(client.link_token, str(repo.user_id), settings.plaid_redirect_uri or None,
                                        access_token)
    except PlaidError as e:
        raise _bad_gateway(e) from e
    return {"link_token": token}


@router.post("/items")
async def add_item(body: PublicTokenIn, repo: RepoDep) -> dict:
    """Finish a new connection from Plaid Link and run its first sync."""
    _client()
    try:
        await sync.connect(repo.user_id, body.public_token)
    except PlaidError as e:
        raise _bad_gateway(e) from e
    return await _status(repo)


@router.post("/items/{item_id}/repaired")
async def repaired(item_id: uuid.UUID, repo: RepoDep) -> dict:
    """After update mode succeeds in Link: sync that connection again."""
    _client()
    await sync.sync_item(repo.user_id, item_id)
    return await _status(repo)


@router.post("/sync")
async def sync_all(repo: RepoDep) -> dict:
    _client()
    await sync.sync_user(repo.user_id)
    return await _status(repo)


@router.delete("/items/{item_id}")
async def remove_item(item_id: uuid.UUID, repo: RepoDep) -> dict:
    """Disconnect at Plaid, then delete the connection's accounts and transactions here.
    (On the Trial plan this doesn't give the slot back; Plaid counts Items ever created.)"""
    client = _client()
    token = await repo.plaid_access_token(item_id)
    try:
        await asyncio.to_thread(client.remove, token)
    except PlaidError as e:
        if e.code not in GONE:
            raise _bad_gateway(e) from e
    await repo.delete_plaid_item(item_id)
    return await _status(repo)


@router.get("/overview")
async def money_overview(repo: RepoDep) -> dict:
    return await analysis.overview(repo.user_id, datetime.now(ET).date())


@router.get("/transactions")
async def transactions(repo: RepoDep, q: str | None = None, start: date | None = None, end: date | None = None,
                       limit: int = 100) -> dict:
    txns = await repo.list_transactions(start=start, end=end)
    return analysis.search(txns, q, start, end, limit=max(1, min(limit, 500)))


async def forget_items(repo) -> None:
    """Disconnect every bank at Plaid; used when the account is deleted. Failures are logged, not raised."""
    client = get_client()
    for item in await repo.list_plaid_items():
        if client is not None:
            try:
                await asyncio.to_thread(client.remove, await repo.plaid_access_token(item["id"]))
            except PlaidError:
                log.warning("Couldn't remove Plaid item %s at Plaid; deleting it here anyway", item["id"])
        try:
            await repo.delete_plaid_item(item["id"])
        except NotFound:
            pass
