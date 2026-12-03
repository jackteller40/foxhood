"""Brokerage connections through SnapTrade (read-only). See datasources/snaptrade.py and
portfolio/broker_sync.py. Every handler works on the verified caller's own link only."""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict

from app.deps import RepoDep
from app.settings import settings
from datasources.snaptrade import BrokerageError, get_client
from portfolio import broker_sync

log = logging.getLogger("foxhood.brokerage")
router = APIRouter(prefix="/brokerage")


class Needed(BaseModel):
    ticker: str
    shares: float


class Skipped(BaseModel):
    ticker: str
    reason: str


class Connection(BaseModel):
    id: str
    brokerage: str | None
    disabled: bool


class Account(BaseModel):
    id: str
    name: str
    institution: str | None
    positions: int


class BrokerageOut(BaseModel):
    available: bool                 # the server has SnapTrade keys
    connected: bool                 # this user has a SnapTrade link
    last_synced_at: datetime | None = None
    connections: list[Connection] = []
    accounts: list[Account] = []
    needs_date: list[Needed] = []
    skipped: list[Skipped] = []
    synced_lots: int = 0


class ConnectOut(BaseModel):
    url: str


class DateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str
    purchase_date: date


def _client():
    client = get_client()
    if client is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Brokerage connections aren't set up yet.")
    return client


def _out(link: dict | None) -> BrokerageOut:
    if link is None:
        return BrokerageOut(available=get_client() is not None, connected=False)
    s = link["state"] or {}
    return BrokerageOut(available=get_client() is not None, connected=True, last_synced_at=link["last_synced_at"],
                        connections=s.get("connections", []), accounts=s.get("accounts", []),
                        needs_date=s.get("needs_date", []), skipped=s.get("skipped", []),
                        synced_lots=s.get("lots", 0))


async def _sync(repo: RepoDep) -> BrokerageOut:
    try:
        await broker_sync.sync_user(repo.user_id)
    except BrokerageError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    return _out(await repo.get_brokerage_link())


@router.get("", response_model=BrokerageOut)
async def get_brokerage(repo: RepoDep) -> BrokerageOut:
    return _out(await repo.get_brokerage_link())


@router.post("/connect", response_model=ConnectOut)
async def connect(repo: RepoDep, reconnect: str | None = None,
                  return_to: Literal["settings", "welcome"] = "settings") -> ConnectOut:
    """A one-time SnapTrade Connection Portal link (read-only). Registers the SnapTrade user on first use."""
    client = _client()
    link = await repo.get_brokerage_link()
    try:
        if link is None:
            sid = f"fx-{uuid.uuid4()}"                    # random: SnapTrade never sees who this is
            secret = await asyncio.to_thread(client.register_user, sid)
            await repo.create_brokerage_link(sid, secret)
            link = await repo.get_brokerage_link()
        back = ("/welcome?step=holdings&brokerage=connected" if return_to == "welcome"
                else "/settings?brokerage=connected#s-brokerage")       # fixed paths only: no open redirect
        url = await asyncio.to_thread(client.connect_url, link["snaptrade_user_id"], link["secret"],
                                      f"{settings.app_url}{back}", reconnect)
    except BrokerageError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    return ConnectOut(url=url)


@router.post("/sync", response_model=BrokerageOut)
async def sync(repo: RepoDep) -> BrokerageOut:
    _client()
    if await repo.get_brokerage_link() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No brokerage is connected.")
    return await _sync(repo)


@router.post("/dates", response_model=BrokerageOut)
async def set_purchase_date(body: DateIn, repo: RepoDep) -> BrokerageOut:
    """Date the shares the brokerage's history couldn't, then re-sync."""
    link = await repo.get_brokerage_link()
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No brokerage is connected.")
    if body.purchase_date > date.today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Purchase date can't be in the future.")
    state = link["state"] or {}
    state["date_overrides"] = {**state.get("date_overrides", {}),
                               body.ticker.strip().upper(): body.purchase_date.isoformat()}
    await repo.save_brokerage_state(state)
    return await _sync(repo)


@router.delete("/connections/{connection_id}", response_model=BrokerageOut)
async def remove_connection(connection_id: str, repo: RepoDep) -> BrokerageOut:
    """Disconnect one brokerage; its holdings disappear on the re-sync that follows."""
    client = _client()
    link = await repo.get_brokerage_link()
    known = {c["id"] for c in ((link or {}).get("state") or {}).get("connections", [])}
    if link is None or connection_id not in known:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such connection.")
    try:
        await asyncio.to_thread(client.remove_connection, link["snaptrade_user_id"], link["secret"], connection_id)
    except BrokerageError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    return await _sync(repo)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_all(repo: RepoDep) -> None:
    """Delete the SnapTrade user (and with it every connection), then every synced holding."""
    await forget_link(repo)


async def forget_link(repo) -> None:
    """Also used when an account is deleted. SnapTrade failures are logged, never block the deletion."""
    link = await repo.get_brokerage_link()
    if link is None:
        return
    client = get_client()
    if client is not None:
        try:
            await asyncio.to_thread(client.delete_user, link["snaptrade_user_id"])
        except BrokerageError:
            log.warning("Couldn't delete SnapTrade user for %s; removing the link anyway", repo.user_id)
    await repo.delete_brokerage_link()
