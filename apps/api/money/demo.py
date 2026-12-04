"""Made-up bank data for the demo account, so it can show the Money page without Plaid.

Demo connections are ordinary plaid_items rows whose plaid_item_id starts with "demo-": they never reach Plaid
(sync skips them, removal is local) and use none of the 10 Trial connections. Each calendar month's transactions
come from a generator seeded by that month, so history stays put while the current month fills in day by day;
ensure_fresh() rebuilds once a day, on the first read."""
from __future__ import annotations

import random
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from money.analysis import month_bounds

ET = ZoneInfo("America/New_York")
PREFIX = "demo-"
MONTHS = 12


def is_demo(item: dict) -> bool:
    return str(item.get("plaid_item_id") or "").startswith(PREFIX)


def _acct(aid, name, mask, type_, subtype, current, available, limit=None):
    """In Plaid's /accounts/get shape, so it goes through the same parsing as real data."""
    return {"account_id": aid, "name": name, "mask": mask, "type": type_, "subtype": subtype,
            "balances": {"current": current, "available": available, "limit": limit, "iso_currency_code": "USD"}}


def _months(today: date) -> list[date]:
    starts, d = [], month_bounds(today)[0]
    for _ in range(MONTHS):
        starts.append(d)
        d = month_bounds(d - timedelta(days=1))[0]
    return starts[::-1]


def _month_txns(start: date, today: date) -> dict[str, list[dict]]:
    """One month of believable spending, by connection ('bank' or 'card'). Same month, same output."""
    rng = random.Random(start.year * 100 + start.month)
    end = month_bounds(start)[1]
    out = {"bank": [], "card": []}

    def add(where, day, amount, category, merchant, account):
        d = start + timedelta(days=min(day, end.day) - 1)
        if d <= today:
            out[where].append({"plaid_txn_id": f"demo-{start:%Y%m}-{where}-{len(out[where])}", "date": d,
                               "amount": round(amount, 2), "name": merchant, "merchant": merchant,
                               "category": category, "detail": None, "account_id": account,
                               "pending": d == today, "currency": "USD"})

    add("bank", 1, 1650.00, "RENT_AND_UTILITIES", "Maple Court Apartments", "chk")
    add("bank", 1, -2350.00, "INCOME", "Employer Payroll", "chk")
    add("bank", 15, -2350.00, "INCOME", "Employer Payroll", "chk")
    add("bank", 6, rng.uniform(55, 95), "RENT_AND_UTILITIES", "City Power & Light", "chk")
    add("bank", 11, 65.00, "RENT_AND_UTILITIES", "Spectrum Internet", "chk")
    add("bank", 17, 400.00, "TRANSFER_OUT", "Transfer to Savings", "chk")
    add("bank", 20, 900.00, "LOAN_PAYMENTS", "Harbor Card Payment", "chk")
    for _ in range(rng.randint(4, 6)):
        add("card", rng.randint(1, 28), rng.uniform(45, 140), "FOOD_AND_DRINK", rng.choice(
            ["Whole Foods", "Trader Joe's", "Stop & Shop"]), "rewards")
    for _ in range(rng.randint(5, 9)):
        add("card", rng.randint(1, 28), rng.uniform(9, 48), "FOOD_AND_DRINK", rng.choice(
            ["Chipotle", "Sweetgreen", "Starbucks", "Joe's Pizza", "Shake Shack"]), "rewards")
    for _ in range(rng.randint(3, 6)):
        add("card", rng.randint(1, 28), rng.uniform(12, 38), "TRANSPORTATION", "Uber", "rewards")
    add("card", rng.randint(2, 25), rng.uniform(38, 55), "TRANSPORTATION", "Shell", "cashback")
    add("card", 9, 15.49, "ENTERTAINMENT", "Netflix", "cashback")
    add("card", 12, 11.99, "ENTERTAINMENT", "Spotify", "cashback")
    add("card", 3, 45.00, "PERSONAL_CARE", "Planet Fitness", "cashback")
    if rng.random() < 0.6:
        store = rng.choice(["Amazon", "Target", "Best Buy", "REI"])
        price = rng.uniform(60, 320)
        add("card", rng.randint(5, 20), price, "GENERAL_MERCHANDISE", store, "cashback")
        if rng.random() < 0.3:                               # sometimes part of it goes back
            add("card", rng.randint(22, 28), -round(price * rng.uniform(0.2, 0.5), 2), "GENERAL_MERCHANDISE", store,
                "cashback")
    if start.month in (3, 7, 11):
        add("card", rng.randint(5, 20), rng.uniform(180, 420), "TRAVEL", rng.choice(["Delta", "JetBlue", "Amtrak"]),
            "rewards")
    return out


def build(today: date) -> list[dict]:
    """Two demo connections: [{plaid_item_id_suffix, institution, accounts, liabilities, transactions}]."""
    txns = {"bank": [], "card": []}
    for start in _months(today):
        for k, v in _month_txns(start, today).items():
            txns[k] += v
    due = (month_bounds(today)[0] + timedelta(days=24)).isoformat()
    return [
        {"suffix": "bank", "institution": "Northwind Bank",
         "accounts": [_acct("chk", "Everyday Checking", "0420", "depository", "checking", 4180.55, 4180.55),
                      _acct("sav", "High-Yield Savings", "7731", "depository", "savings", 12500.00, 12500.00)],
         "liabilities": {}, "transactions": txns["bank"]},
        {"suffix": "card", "institution": "Harbor Card",
         "accounts": [_acct("rewards", "Rewards Visa", "3398", "credit", "credit card", 1640.27, 6359.73, 8000.0),
                      _acct("cashback", "Cash Back Mastercard", "5512", "credit", "credit card", 412.80, 2587.20,
                            3000.0)],
         "liabilities": {"credit": [
             {"account_id": "rewards", "aprs": [{"apr_type": "purchase_apr", "apr_percentage": 26.49}],
              "minimum_payment_amount": 41.0, "next_payment_due_date": due, "is_overdue": False,
              "last_statement_balance": 1502.10},
             {"account_id": "cashback", "aprs": [{"apr_type": "purchase_apr", "apr_percentage": 19.24}],
              "minimum_payment_amount": 25.0, "next_payment_due_date": due, "is_overdue": False,
              "last_statement_balance": 388.40}]},
         "transactions": txns["card"]},
    ]


async def seed(repo, today: date) -> int:
    """Replace this user's demo connections with fresh ones. Real Plaid connections are left alone."""
    from money.sync import _account, _cards

    for item in await repo.list_plaid_items():
        if is_demo(item):
            await repo.delete_plaid_item(item["id"])
    count = 0
    for conn in build(today):
        iid = await repo.add_plaid_item(f"{PREFIX}{repo.user_id}-{conn['suffix']}", "demo", conn["institution"])
        accounts = [_account(a) for a in conn["accounts"]]
        await repo.update_plaid_item(iid, payload={"institution": conn["institution"], "accounts": accounts,
                                                   "cards": _cards(conn["liabilities"])},
                                     status="ok", synced=True)
        await repo.apply_transactions(iid, conn["transactions"], [])
        count += len(conn["transactions"])
    return count


async def ensure_fresh(repo, today: date) -> None:
    """Rebuild the demo data if it was last built before today (so dates keep up). No-op for real connections."""
    demo = [i for i in await repo.list_plaid_items() if is_demo(i)]
    if demo and any((i["last_synced_at"] is None or i["last_synced_at"].astimezone(ET).date() < today) for i in demo):
        await seed(repo, today)

