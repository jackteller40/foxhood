"""Turn a connected brokerage's positions into Foxhood holdings.

Foxhood measures performance from each lot's purchase date (that's how the comparison with SPY works),
but brokerages report positions as share counts with an average cost. So each position's shares are
dated in this order:

1. Tax lots, when the brokerage reports them with purchase dates (exact).
2. The account's buy and sell history: buys oldest first, sells taken from the oldest lots (FIFO).
3. A date the user typed in Settings for that ticker.
Anything still undated isn't saved; the sync reports it as "needs a date", like the CSV import does.

Options, crypto, cash and short positions are skipped and reported. Prices are checked the same way
as every other holding before anything is saved."""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import date

from datasources.snaptrade import BrokerageError, get_client

log = logging.getLogger("foxhood.broker_sync")
EPS = 1e-6
# What can be priced and benchmarked like a stock. Positions come as {instrument: {kind, symbol}}; older
# responses used {symbol: {symbol: {symbol, type: {code}}}}, with short type codes, and are still read.
STOCK_TYPES = {"stock", "etf", "adr", "preferred_stock", "cef", "mutualfund",
               "cs", "et", "ad", "ps", "oef"}


def _symbol(position: dict) -> tuple[str | None, str | None]:
    """(ticker, instrument kind) from a position, in either response shape."""
    inst = position.get("instrument")
    if isinstance(inst, dict):
        ticker, code = inst.get("symbol") or inst.get("raw_symbol"), (inst.get("kind") or "").lower() or None
    else:
        outer = position.get("symbol") or {}
        inner = outer.get("symbol") if isinstance(outer.get("symbol"), dict) else outer
        ticker = inner.get("symbol") or inner.get("raw_symbol")
        code = ((inner.get("type") or {}).get("code") or "").lower() or None
    return (ticker.strip().upper() if isinstance(ticker, str) and ticker.strip() else None), code


def _txn(t: dict) -> tuple[str | None, str, date | None, float]:
    """(ticker, BUY|SELL, date, units) from a transaction, tolerating both the old and new shapes."""
    inst = t.get("instrument") or t.get("symbol") or {}
    ticker = inst.get("symbol") if isinstance(inst, dict) else None
    raw_date = t.get("date") or t.get("trade_date")
    when = date.fromisoformat(str(raw_date)[:10]) if raw_date else None
    return (ticker.strip().upper() if ticker else None), str(t.get("type") or "").upper(), when, \
        abs(float(t.get("units") or 0))


def _from_tax_lots(position: dict, units: float) -> list[tuple[date, float]] | None:
    lots = []
    for lot in position.get("tax_lots") or []:
        when, qty = lot.get("original_purchase_date"), lot.get("quantity")
        if not when or not qty:
            return None
        lots.append((date.fromisoformat(str(when)[:10]), float(qty)))
    if lots and abs(sum(q for _, q in lots) - units) <= max(EPS, units * 1e-4):
        return lots
    return None


def _from_history(ticker: str, units: float, txns: list[dict]) -> tuple[list[tuple[date, float]], float]:
    """FIFO-replay buys and sells; returns (dated lots summing to at most `units`, undated shares)."""
    events = sorted((when, kind, qty) for t, kind, when, qty in map(_txn, txns)
                    if t == ticker and when and qty > 0 and kind in ("BUY", "SELL"))
    lots: list[list] = []
    for when, kind, qty in events:
        if kind == "BUY":
            lots.append([when, qty])
            continue
        while qty > EPS and lots:            # sells come out of the oldest shares
            take = min(qty, lots[0][1])
            lots[0][1] -= take
            qty -= take
            if lots[0][1] <= EPS:
                lots.pop(0)
    extra = sum(q for _, q in lots) - units  # more history than shares (e.g. a transfer out): drop the oldest
    while extra > EPS and lots:
        take = min(extra, lots[0][1])
        lots[0][1] -= take
        extra -= take
        if lots[0][1] <= EPS:
            lots.pop(0)
    dated = [(w, q) for w, q in lots if q > EPS]
    return dated, max(0.0, units - sum(q for _, q in dated))


def build_lots(positions: list[dict], txns: list[dict], overrides: dict[str, str],
               today: date) -> tuple[list[dict], list[dict], list[dict]]:
    """(lots to save, positions that need a date, positions skipped) for one account."""
    lots, needs, skipped = [], [], []
    for p in positions:
        ticker, code = _symbol(p)
        units = float(p.get("units") or 0)
        if not ticker:
            skipped.append({"ticker": "?", "reason": "no ticker"})
            continue
        if p.get("cash_equivalent") or code == "cash" or (code and code not in STOCK_TYPES):
            skipped.append({"ticker": ticker, "reason": f"not a stock or ETF ({code or 'cash'})"})
            continue
        if units <= EPS:
            skipped.append({"ticker": ticker, "reason": "short or empty position"})
            continue
        dated = _from_tax_lots(p, units)
        undated = 0.0
        if dated is None:
            dated, undated = _from_history(ticker, units, txns)
        if undated > EPS and ticker in overrides:
            dated.append((date.fromisoformat(overrides[ticker]), undated))
            undated = 0.0
        for when, qty in dated:
            lots.append({"ticker": ticker, "purchase_date": min(when, today).isoformat(), "shares": round(qty, 6)})
        if undated > EPS:
            needs.append({"ticker": ticker, "shares": round(undated, 6)})
    return lots, needs, skipped


def _merge(items: list[dict]) -> list[dict]:
    """Same ticker in two accounts: one needs-date row with the shares added up."""
    out: dict[str, dict] = {}
    for n in items:
        cur = out.setdefault(n["ticker"], {"ticker": n["ticker"], "shares": 0.0})
        cur["shares"] = round(cur["shares"] + n["shares"], 6)
    return sorted(out.values(), key=lambda n: n["ticker"])


async def sync_user(user_id: uuid.UUID) -> dict:
    """Re-read every connected account and replace this user's synced holdings. Returns the new state."""
    from agent.tools import user_repo
    from portfolio import service

    client = get_client()
    if client is None:
        raise BrokerageError("Brokerage connections aren't set up on this server.")
    async with user_repo(user_id) as repo:
        link = await repo.get_brokerage_link()
    if link is None:
        raise BrokerageError("No brokerage is connected.")
    sid, secret, state = link["snaptrade_user_id"], link["secret"], link["state"] or {}
    overrides = state.get("date_overrides", {})
    today = date.today()

    conns = await asyncio.to_thread(client.connections, sid, secret)
    accounts = await asyncio.to_thread(client.accounts, sid, secret)
    brokerage_of = {c["id"]: (c.get("brokerage") or {}).get("name") or c.get("name") for c in conns}
    lots, needs, skipped, seen = [], [], [], []
    for acct in accounts:
        holdings = await asyncio.to_thread(client.holdings, sid, secret, acct["id"])
        positions = holdings.get("positions") or []
        txns = await asyncio.to_thread(client.transactions, sid, secret, acct["id"]) if positions else []
        a_lots, a_needs, a_skipped = build_lots(positions, txns, overrides, today)
        lots += a_lots
        needs += a_needs
        skipped += a_skipped
        masked = acct.get("masked_account_number")
        seen.append({"id": acct["id"],
                     "name": acct.get("display_name") or acct.get("name") or (f"Account {masked}" if masked else "Account"),
                     "institution": brokerage_of.get(acct.get("connection_id")) or acct.get("institution_name"),
                     "positions": len(positions)})

    # Price every lot exactly as a typed-in holding would be; unknown tickers are reported, not saved.
    rows = [{"row": i + 1, "ticker": lot["ticker"], "purchase_date": date.fromisoformat(lot["purchase_date"]),
             "shares": lot["shares"], "amount": None} for i, lot in enumerate(lots)]
    good = []
    for lot, c in zip(lots, await service.check_rows(rows), strict=True):
        if c["status"] != "ok":
            skipped.append({"ticker": lot["ticker"], "reason": c.get("error") or "couldn't be priced"})
            continue
        # Brokerages report today's share counts; Foxhood stores shares as bought and applies later splits
        # itself. Undo any split since the purchase date so the position shows the broker's share count.
        split = (c.get("shares_now") or lot["shares"]) / lot["shares"]
        good.append({**lot, "shares": lot["shares"] / split if split > 0 else lot["shares"]})

    new_state = {
        "date_overrides": overrides,
        "needs_date": _merge(needs),
        "skipped": sorted({(s["ticker"], s["reason"]) for s in skipped}),
        "accounts": seen,
        "connections": [{"id": c["id"], "brokerage": (c.get("brokerage") or {}).get("name") or c.get("name"),
                         "disabled": bool(c.get("disabled"))} for c in conns],
        "lots": len(good),
    }
    new_state["skipped"] = [{"ticker": t, "reason": r} for t, r in new_state["skipped"]]
    async with user_repo(user_id) as repo:
        await repo.replace_broker_holdings(good)
        await repo.save_brokerage_state(new_state, synced=True)
    return new_state      # the portfolio cache is keyed by holding ids, so new holdings show at once
