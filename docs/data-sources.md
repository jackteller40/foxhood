# Market data sources

| Data | Provider | Plan | Limits we design around |
|---|---|---|---|
| Daily price history (split + dividend adjusted) | Tiingo | Free | 50 requests/hour, 1,000/day, 500 unique symbols/month |
| Live quotes, company profiles and metrics, earnings calendar, news | Finnhub | Free | 60 requests/minute |
| Economic data (rates, CPI, unemployment) | FRED (via our MCP server) | Free | Generous |
| Brokerage holdings and buy/sell history (read-only) | SnapTrade | Commercial, free tier | 5 connected users |
| Bank and card balances, card rates, transactions (owner only) | Plaid | Trial | 10 connections ever; removing one doesn't free it |

Every market-data call goes through the shared Postgres cache (`datasources/cache.py`), so each ticker's history is
downloaded about once every few hours for all users together, not once per user.

## Licensing
Both free plans are licensed for personal use. Foxhood is a small, invite-only app for a handful of
friends with no ads or payments. Before inviting anyone, email the providers (Tiingo: sales@tiingo.com)
describing exactly that, and keep their reply here. If either says the use needs a commercial plan,
either upgrade or limit Foxhood to personal use.

Answers name their sources ("Prices: Tiingo · Quotes & earnings: Finnhub").

## Account connections
SnapTrade and Plaid are per user, not cached. SnapTrade syncs on demand and each weekday morning
(`jobs/broker_sync.py`); users are registered under random ids, never their email. Plaid is limited to the
owner's account: its access tokens are encrypted like other user data, a broken login is repaired with
Link's update mode (never by reconnecting, which would burn a Trial slot), and the demo account's bank data
is made up locally (`money/demo.py`) and never sent to Plaid.
