"""Net worth, card debt and spending, computed in code from synced data (the agent and the Money page
both read these; the model never adds up transactions itself).

Sign conventions follow Plaid: a positive amount is money leaving the account, negative is money coming
in. Spending counts outflows in spending categories, net of refunds in those same categories; transfers
between your own accounts, credit card payments and income are left out so nothing counts twice."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta

NOT_SPENDING = {"TRANSFER_IN", "TRANSFER_OUT", "LOAN_PAYMENTS", "INCOME"}
CASH_TYPES = {"depository"}
DEBT_TYPES = {"credit", "loan"}


def _label(category: str) -> str:
    return category.replace("_", " ").capitalize() if category else "Other"


def balances(items: list[dict], investments_value: float | None) -> dict:
    """Cash, debt and net worth from synced accounts, plus the portfolio Foxhood already tracks."""
    cash, cards, loans, other = [], [], [], []
    for item in items:
        details = item.get("cards") or {}
        for a in item.get("accounts") or []:
            row = {"institution": item["institution"], "name": a["name"], "mask": a["mask"],
                   "subtype": a["subtype"], "balance": round(a["current"] or 0.0, 2)}
            if a["type"] in CASH_TYPES:
                cash.append(row)
            elif a["type"] == "credit":
                d = details.get(a["account_id"], {})
                limit = a.get("limit")
                cards.append({**row, "limit": limit, "purchase_apr": d.get("purchase_apr"),
                              "utilization_pct": round(row["balance"] / limit * 100, 1) if limit else None,
                              "minimum_payment": d.get("minimum_payment"), "next_due": d.get("next_due"),
                              "is_overdue": d.get("is_overdue")})
            elif a["type"] in DEBT_TYPES:
                loans.append(row)
            else:                      # brokerage accounts linked through a bank: shown, not counted
                other.append(row)
    total_cash = round(sum(r["balance"] for r in cash), 2)
    total_debt = round(sum(r["balance"] for r in cards) + sum(r["balance"] for r in loans), 2)
    inv = round(investments_value or 0.0, 2)
    return {"cash": cash, "cards": sorted(cards, key=lambda c: -(c["purchase_apr"] or 0)), "loans": loans,
            "not_counted": other, "total_cash": total_cash, "total_debt": total_debt, "investments": inv,
            "net_worth": round(inv + total_cash - total_debt, 2),
            "note": ("Net worth = Foxhood holdings + bank cash - card and loan balances. Accounts under "
                     "not_counted (e.g. a brokerage linked through a bank) are left out so nothing counts twice.")}


def spending(txns: list[dict], start: date, end: date, group_by: str = "category") -> dict:
    """Spending in [start, end] grouped by category, merchant or month, largest first."""
    key = {"category": lambda t: _label(t["category"]),
           "merchant": lambda t: t.get("merchant") or t.get("name") or "Unknown",
           "month": lambda t: t["date"].strftime("%Y-%m")}[group_by]
    groups: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    income = 0.0
    for t in txns:
        if not (start <= t["date"] <= end):
            continue
        if t["category"] == "INCOME":
            income += -t["amount"]
            continue
        if t["category"] in NOT_SPENDING:
            continue
        groups[key(t)] += t["amount"]
        counts[key(t)] += 1
    rows = [{"group": g, "total": round(v, 2), "transactions": counts[g]} for g, v in groups.items()]
    rows.sort(key=lambda r: (r["group"] if group_by == "month" else -r["total"]))
    return {"start": start.isoformat(), "end": end.isoformat(), "group_by": group_by,
            "total_spent": round(sum(groups.values()), 2), "income": round(income, 2), "groups": rows,
            "note": "Spending excludes transfers between your accounts, card payments and income; refunds "
                    "reduce the category they belong to."}


def search(txns: list[dict], query: str | None, start: date | None, end: date | None, limit: int = 50) -> dict:
    q = (query or "").strip().lower()
    hits = [t for t in txns
            if (not start or t["date"] >= start) and (not end or t["date"] <= end)
            and (not q or q in (t.get("merchant") or "").lower() or q in (t.get("name") or "").lower()
                 or q in _label(t["category"]).lower())]
    total = round(sum(t["amount"] for t in hits), 2)
    rows = [{"date": t["date"].isoformat(), "merchant": t.get("merchant") or t.get("name"), "amount": t["amount"],
             "category": _label(t["category"]), "pending": t["pending"]} for t in hits[:limit]]
    return {"query": query, "matches": len(hits), "net_amount": total, "shown": len(rows), "transactions": rows,
            "note": "Positive amounts are money out, negative are money in."}


def month_bounds(day: date) -> tuple[date, date]:
    first = day.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    return first, nxt - timedelta(days=1)


async def overview(user_id: uuid.UUID, today: date) -> dict:
    """Everything the Money page shows, in one call."""
    from agent.tools import user_repo
    from portfolio import service

    async with user_repo(user_id) as repo:
        items = await repo.list_plaid_items()
        holdings = await repo.list_holdings()
        txns = await repo.list_transactions(start=month_bounds(today.replace(day=1) - timedelta(days=330))[0])
    view = await service.portfolio_view(user_id, holdings) if holdings else {"summary": None}
    invested = (view.get("summary") or {}).get("total_value")
    this_start, this_end = month_bounds(today)
    last_start, last_end = month_bounds(this_start - timedelta(days=1))
    return {"balances": balances(items, invested),
            "this_month": spending(txns, this_start, min(this_end, today)),
            "last_month": spending(txns, last_start, last_end),
            "by_month": spending(txns, month_bounds(this_start - timedelta(days=330))[0], today, "month"),
            "recent": search(txns, None, None, None, limit=25)["transactions"],
            "items": [{"id": str(i["id"]), "institution": i["institution"], "status": i["status"],
                       "last_synced_at": i["last_synced_at"].isoformat() if i["last_synced_at"] else None,
                       "accounts": len(i.get("accounts") or [])} for i in items]}
