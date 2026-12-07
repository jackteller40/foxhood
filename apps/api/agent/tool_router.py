"""Tool selection with Jev (TypeSafe's classification model), before the agent's first step.

One yes/no question per tool group, asked about the user's own words only (never holdings, bank data or
earlier answers). The model is then shown only the core tools plus the groups Jev thinks it might need:
fewer tool definitions in every prompt, and fewer irrelevant tools to pick from.

It can only narrow, never break a run: with no TYPESAFE_API_KEY, the router switched off, any error or a
slow answer, a very short follow-up ("yes", "do it") or a scheduled brief, the agent gets every tool, as
before. A low threshold keeps it recall-first: a group is dropped only when Jev is fairly sure it's unneeded.
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field

import core.config  # noqa: F401  (loads apps/api/.env, so the key is found even when used on its own)
from agent import features

log = logging.getLogger(__name__)

# Always offered: cheap, broadly useful, or part of the safety story (trades must still be attempted and denied).
CORE = {"get_portfolio_summary", "get_positions", "recall_memory", "load_skill", "submit_trade_order"}

GROUPS: dict[str, tuple[set[str], str]] = {
    "market": ({"get_price_performance", "get_company_profile", "get_watchlist_snapshot", "get_earnings_calendar"},
               "Does answering this need stock or fund prices, returns, valuation, company facts, the watchlist, "
               "or earnings dates?"),
    "news": ({"delegate_news_analysis"},
             "Does this ask about news, headlines, events, or why a stock or the market moved?"),
    "whatif": ({"simulate_portfolio_change"},
               "Does this ask what would happen if they bought, sold, trimmed, added to, rebalanced or resized "
               "a position, or how much to buy or sell?"),
    "macro": ({"get_macro_snapshot", "get_series", "get_upcoming_releases"},
              "Does this involve the economy: interest rates, inflation, jobs, the Fed, GDP, or economic data "
              "releases?"),
    "money": ({"get_cash_and_debt", "get_spending", "search_transactions"},
              "Does this involve their bank accounts, cash, credit cards, debt, net worth, bills or spending?"),
    "edits": ({"add_to_watchlist", "remove_from_watchlist", "add_holding", "remember"},
              "Does the user ask Foxhood to change its saved records now?"),
}

# Yes/no lines for questions that are easy to misread (Jev's Noul criteria).
CRITERIA: dict[str, dict[str, str]] = {
    "edits": {
        "true": "They want a record changed now: add or remove a watchlist ticker, record a purchase they "
                "already made, or save a preference or rule for later.",
        "false": "A question, analysis or hypothetical, even about buying, selling or trimming "
                 "(\"what if I sold half\", \"should I trim NVDA\"). Nothing is to be saved.",
    },
}

THRESHOLD = 0.2          # keep a group unless Jev puts its chance of being needed under 20%
TIMEOUT_S = 3.0          # a slow router is worse than no router
MIN_WORDS = 4            # shorter messages lean on context Jev doesn't see: give every tool
MODEL = os.getenv("TYPESAFE_MODEL", "jev-1.13.0")

_client = None           # tests replace this with set_client()


def set_client(client) -> None:
    global _client
    _client = client


def _get_client():
    global _client
    if _client is None and os.getenv("TYPESAFE_API_KEY"):
        from typesafe_sdk import AsyncTypeSafeClient, RetryPolicy
        _client = AsyncTypeSafeClient(model=MODEL, timeout=TIMEOUT_S, retry=RetryPolicy(max_retries=0))
    return _client


@dataclass
class Route:
    allowed: set[str] | None             # None = every tool
    reason: str                          # why (shown in the trace)
    scores: dict[str, float] = field(default_factory=dict)
    ms: int = 0
    input_tokens: int = 0


async def choose(user_messages: list[str], available: set[str]) -> Route:
    """Which tools to offer for this question. `user_messages` are the user's own words, newest last."""
    if not features.enabled(features.TOOL_ROUTER):
        return Route(None, "router switched off")
    question = (user_messages[-1] if user_messages else "").strip()
    if len(question.split()) < MIN_WORDS:
        return Route(None, "short message: every tool")
    client = _get_client()
    if client is None:
        return Route(None, "no TypeSafe key: every tool")
    groups = {g: q for g, q in GROUPS.items() if GROUPS[g][0] & available}
    if not groups:
        return Route(None, "nothing to narrow")

    from typesafe_sdk import Noul

    state = {"question": question, "earlier_questions": [m[:400] for m in user_messages[-4:-1]]}
    questions = {g: Noul(instructions=f"`question` is a message to a personal investing assistant "
                                      f"(`earlier_questions` are the same user's previous messages). {text}",
                         **({"criteria": CRITERIA[g]} if g in CRITERIA else {}))
                 for g, (_, text) in groups.items()}
    t0 = time.perf_counter()
    try:
        resp = await client.system_one(state=state, questions=questions)
        scores = {g: float(resp.nouls[g].noul) for g in groups}
        tokens = int((resp.usage.input_tokens if resp.usage else 0) or 0)
    except Exception as e:     # fail open: the agent works exactly as before
        log.warning("Tool router failed (%s); offering every tool", type(e).__name__)
        return Route(None, f"router error ({type(e).__name__}): every tool", ms=int((time.perf_counter() - t0) * 1000))
    ms = int((time.perf_counter() - t0) * 1000)
    allowed = set(CORE)
    for g, p in scores.items():
        if p >= THRESHOLD:
            allowed |= GROUPS[g][0]
    allowed &= available
    kept = [g for g, p in scores.items() if p >= THRESHOLD]
    return Route(allowed, f"kept {', '.join(kept) or 'core only'}", scores=scores, ms=ms, input_tokens=tokens)
