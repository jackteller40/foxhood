"""Personal-finance tools for accounts with money access (the owner, and the demo account's made-up data): cash, card debt, net worth and spending from Plaid-synced data.

Only registered for accounts with money access (agent/runner.py), so friends' agents never see them. All arithmetic
happens here and in money/analysis.py; the model gets totals, never a pile of transactions to add up.
Amounts are relabeled as spent/received so the model can't flip Plaid's sign convention."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime

from langchain_core.tools import tool

from datasources.market import ET
from money import analysis

GROUPS = ("category", "merchant", "month")


def _dump(obj) -> str:
    return json.dumps(obj, default=str)


def _day(s: str | None, field: str) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s.strip()[:10])
    except ValueError as e:
        raise ValueError(f"{field} must be a date like 2026-11-01, got {s!r}") from e


def _status(items: list[dict]) -> dict:
    broken = [i["institution"] for i in items if i["status"] != "ok"]
    synced = [i["last_synced_at"] for i in items if i["last_synced_at"]]
    return {"connected_institutions": [i["institution"] for i in items],
            "data_as_of": min(synced).isoformat() if synced else None,
            "needs_attention": broken or None,
            "needs_attention_note": ("These need a fresh sign-in in Settings; their numbers may be stale."
                                     if broken else None)}


NO_BANKS = {"error": "No bank or card accounts are connected.",
            "note": "Tell the user they can connect them in Settings > Bank and card accounts."}


def make_money_tools(user_id: uuid.UUID) -> list:
    from agent.tools import user_repo  # avoid an import cycle

    async def _items():
        from money.demo import ensure_fresh

        async with user_repo(user_id) as repo:
            await ensure_fresh(repo, datetime.now(ET).date())
            return await repo.list_plaid_items()

    async def _txns(start: date | None, end: date | None):
        async with user_repo(user_id) as repo:
            return await repo.list_transactions(start=start, end=end)

    @tool
    async def get_cash_and_debt() -> str:
        """The user's own money outside their investments: cash in checking/savings, each credit
        card's balance, limit, % of limit used, APR, minimum payment and due date (highest APR first, with an
        estimated monthly interest cost), loans, and net worth = Foxhood holdings + cash - cards and loans.
        Use for "how much cash do I have?", "what's my net worth?", "which card should I pay down first?",
        and before suggesting they invest more money (check cash and high-APR debt first)."""
        from portfolio import service

        items = await _items()
        if not items:
            return _dump(NO_BANKS)
        async with user_repo(user_id) as repo:
            holdings = await repo.list_holdings()
        view = await service.portfolio_view(user_id, holdings) if holdings else {"summary": None}
        b = analysis.balances(items, (view.get("summary") or {}).get("total_value"))
        for c in b["cards"]:
            c["est_monthly_interest_usd"] = (round(c["balance"] * c["purchase_apr"] / 100 / 12, 2)
                                             if c["purchase_apr"] and c["balance"] > 0 else None)
        b["interest_note"] = ("est_monthly_interest_usd assumes the whole balance is carried at the purchase APR; "
                              "a balance paid in full each month costs no interest.")
        return _dump({**b, **_status(items), "today": datetime.now(ET).date().isoformat()})

    @tool
    async def get_spending(start: str | None = None, end: str | None = None, group_by: str = "category") -> str:
        """The user's spending between start and end (YYYY-MM-DD, inclusive), grouped by
        'category', 'merchant' or 'month', largest first, with income for the same period. Defaults to this
        month so far. Transfers between their own accounts, card payments and income are not counted as spending, and
        refunds reduce their category. For "this month vs last month", call once per month. Totals are computed
        here: quote them, never add transactions up yourself."""
        if group_by not in GROUPS:
            return _dump({"error": f"group_by must be one of {', '.join(GROUPS)}"})
        today = datetime.now(ET).date()
        try:
            s, e = _day(start, "start"), _day(end, "end")
        except ValueError as err:
            return _dump({"error": str(err)})
        s = s or today.replace(day=1)
        e = min(e or today, today)
        if s > e:
            return _dump({"error": f"start {s} is after end {e}"})
        items = await _items()
        if not items:
            return _dump(NO_BANKS)
        out = analysis.spending(await _txns(s, e), s, e, group_by)
        out["groups"] = out["groups"][:25] if group_by != "month" else out["groups"]
        oldest = min((i["created_at"] for i in items), default=None)
        return _dump({**out, **_status(items), "today": today.isoformat(),
                      "partial_period": e == today,
                      "history_note": ("Plaid backfills up to about 2 years before the first connection"
                                       f" ({oldest.date().isoformat()}).") if oldest else None})

    @tool
    async def search_transactions(query: str | None = None, start: str | None = None, end: str | None = None,
                                  limit: int = 25) -> str:
        """Find the user's bank and card transactions by merchant, description or category
        (e.g. 'uber', 'amazon', 'restaurants'), optionally between start and end (YYYY-MM-DD). Returns the match
        count, total spent and received across ALL matches, and the newest `limit` rows (max 100). Use for
        "how much have I spent at Starbucks this year?" or "when did I last pay rent?"."""
        try:
            s, e = _day(start, "start"), _day(end, "end")
        except ValueError as err:
            return _dump({"error": str(err)})
        items = await _items()
        if not items:
            return _dump(NO_BANKS)
        txns = await _txns(s, e)
        res = analysis.search(txns, query, s, e, limit=max(1, min(int(limit), 100)))
        q = (query or "").strip().lower()
        hits = [t for t in txns if not q or q in (t.get("merchant") or "").lower()
                or q in (t.get("name") or "").lower() or q in analysis._label(t["category"]).lower()]
        rows = [{"date": t["date"], "merchant": t["merchant"], "category": t["category"], "pending": t["pending"],
                 **({"spent_usd": t["amount"]} if t["amount"] > 0 else {"received_usd": -t["amount"]})}
                for t in res["transactions"]]
        return _dump({"query": query, "start": s, "end": e, "matches": res["matches"], "shown": len(rows),
                      "total_spent_usd": round(sum(t["amount"] for t in hits if t["amount"] > 0), 2),
                      "total_received_usd": round(-sum(t["amount"] for t in hits if t["amount"] < 0), 2),
                      "transactions": rows,
                      "note": None if res["matches"] else "No matches: try a shorter word or a wider date range.",
                      **_status(items)})

    return [get_cash_and_debt, get_spending, search_transactions]
