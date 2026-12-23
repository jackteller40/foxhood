---
name: premarket-brief
description: Write the user's pre-market brief for the current trading day - recent news on holdings and watchlist, earnings and economic catalysts, active risk-rule breaches, and what to watch.
---

# Pre-market brief

Use before or during the trading day, when the user asks for their morning or pre-market brief.

## Gather (call independent tools in parallel)
1. `recall_memory` with words like "risk limits preferences goals interests".
2. `get_positions` for weights and the latest moves.
3. `get_watchlist_snapshot`.
4. `get_upcoming_releases` with days=2.
5. ONE `delegate_news_analysis` call with the 3-5 largest holdings plus up to 2 watchlist names, focus "recent_news"
6. `get_macro_snapshot`.
7. `get_earnings_calendar` with days_ahead=7 (no tickers: it checks holdings and watchlist).

## Timing
Check the current time in your instructions. Before 9:30 am ET, day-change numbers in tool results
reflect the previous session, so label them "yesterday". After 9:30 am ET the market is open: say so
and label moves "so far today".

## Write (markdown, 250-350 words, these sections in order)
### Today at a glance
Two sentences: the setup for today and the one thing that matters most for this user.
### Today's catalysts
Economic releases today or tomorrow with times when known (FOMC decisions are 2:00 pm ET).
Earnings from holdings or watchlist reporting today or this week, with before/after market timing and the EPS estimate. Anything reported in the last 3 days: actual vs estimate in one line.
### News on your holdings
Company-specific items with relevance 2-3 only; leave out minor items. If there's none, say so in one line.
If the analyst says a report couldn't be confirmed, don't repeat or guess at its claim.
### Watchlist
Only names with real news or a move above 2%. If the watchlist is empty or nothing qualifies, leave this section out.
### Risk reminders
Holdings over the user's position limit (`position_limit_pct` and `over_position_limit` from `get_positions`)
and saved rules that are currently breached, with numbers. If no position limit is set, end with one line:
"No position limit set. [Set one in Settings](https://foxhood.app/settings)." The reader can't reply to this brief,
so never ask them to tell you something.

## Rules
- Every number must come from a tool result in this run.
- No buy/sell instructions. End with "Not financial advice."