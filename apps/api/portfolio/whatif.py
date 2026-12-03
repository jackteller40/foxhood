"""What-if: how the portfolio would look after hypothetical buys and sells. Read-only; nothing is saved.

Conventions (stated in the tool output so the agent can explain them):
- A sale's proceeds stay in the portfolio as cash (earning nothing), so a sale doesn't change the total value.
  A buy is paid from that cash first, then new money.
- target_weight_pct solves the trade size exactly under those rules. For a target sale the output also gives
  the size needed if the proceeds were taken out of the portfolio instead, since that answer is different.
- `comparisons` states, in words computed here, whether each past-year figure is higher or lower after the
  change, so the agent copies a direction instead of inferring one.
- The past-year comparison is buy-and-hold on share counts, from daily closes (dividends not included),
  for today's holdings vs the changed holdings vs the same total dollars in SPY.
- Realized gain on a sale uses average cost (an estimate, not tax advice)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from datasources import market
from portfolio.metrics import BENCHMARK

TRADING_DAYS = 252
MIN_HISTORY_DAYS = 20


@dataclass(frozen=True)
class Change:
    ticker: str
    action: str                      # "buy" | "sell"
    shares: float | None = None
    amount_usd: float | None = None
    fraction: float | None = None    # sells only: 0.5 = half the position
    target_weight_pct: float | None = None   # trade until this holding is this % of the portfolio


@dataclass
class _Holding:
    ticker: str
    sector: str
    shares: float
    price: float
    cost_basis: float

    @property
    def value(self) -> float:
        return self.shares * self.price


def _sector_of(ticker: str) -> str:
    info = market.get_company_info(ticker)
    if info.get("sector"):
        return info["sector"]
    return "ETF" if (info.get("quote_type") or "").upper() == "ETF" else "Other"


def _snapshot(holdings: dict[str, _Holding], cash: float) -> dict:
    total = sum(h.value for h in holdings.values()) + cash
    rows = sorted(({"ticker": h.ticker, "shares": h.shares, "value": h.value,
                    "weight_pct": h.value / total * 100 if total else 0.0}
                   for h in holdings.values() if h.shares > 1e-9), key=lambda r: -r["value"])
    sectors: dict[str, float] = {}
    for h in holdings.values():
        if h.shares > 1e-9:
            sectors[h.sector] = sectors.get(h.sector, 0.0) + h.value
    if cash > 0.005:
        sectors["Cash"] = cash
    return {
        "total_value": total,
        "cash": cash,
        "positions": rows,
        "largest_position": rows[0]["ticker"] if rows else None,
        "largest_weight_pct": rows[0]["weight_pct"] if rows else 0.0,
        "sector_mix_pct": {k: v / total * 100 for k, v in sorted(sectors.items(), key=lambda kv: -kv[1])} if total else {},
    }


def _stats(values: pd.Series) -> dict | None:
    values = values.dropna()
    if len(values) < MIN_HISTORY_DAYS or values.iloc[0] <= 0:
        return None
    daily = values.pct_change().dropna()
    peak = values.cummax()
    return {
        "return_pct": (values.iloc[-1] / values.iloc[0] - 1) * 100,
        "volatility_pct": float(daily.std() * math.sqrt(TRADING_DAYS) * 100),
        "max_drawdown_pct": float(((values / peak) - 1).min() * 100),
    }


def _past_year(before: dict[str, float], after: dict[str, float], cash_before: float, cash_after: float,
               today: date) -> dict:
    """Buy-and-hold over the past year for two sets of share counts, plus SPY with the 'after' dollars."""
    start = today - timedelta(days=366)
    tickers = sorted(set(before) | set(after) | {BENCHMARK})
    closes = {t: market.get_price_history(t, start=start)["Close"] for t in tickers}
    spy = closes[BENCHMARK]
    if len(spy) < MIN_HISTORY_DAYS:
        return {"note": "Not enough price history for a past-year comparison."}
    idx = spy.index
    aligned = {t: s.reindex(idx).ffill() for t, s in closes.items()}

    def series(shares: dict[str, float], cash: float) -> pd.Series:
        out = pd.Series(cash, index=idx, dtype=float)
        for t, n in shares.items():
            out = out + aligned[t] * n
        return out

    after_series = series(after, cash_after)
    spy_series = spy / spy.iloc[0] * after_series.iloc[0]
    missing = [t for t in tickers if aligned[t].isna().iloc[0]]
    return {
        "period": f"{idx[0].date()} to {idx[-1].date()}",
        "current_holdings": _stats(series(before, cash_before)),
        "after_change": _stats(after_series),
        "spy": _stats(spy_series),
        "note": (f"{', '.join(missing)} didn't trade for the whole year, so the comparison starts later for them."
                 if missing else None),
    }


def simulate(current: pd.DataFrame, changes: list[Change], today: date, with_comparisons: bool = True) -> dict:
    """`current` is the positions table (metrics.positions_table). Raises ValueError for impossible changes."""
    if not changes:
        raise ValueError("Give at least one change, e.g. sell half of NVDA or buy $5,000 of VOO.")
    holdings = {r["ticker"]: _Holding(r["ticker"], r["sector"], float(r["shares"]), float(r["price"]),
                                      float(r["cost_basis"])) for _, r in current.iterrows()}
    before_shares = {t: h.shares for t, h in holdings.items()}
    before = _snapshot(holdings, 0.0)
    cash, new_money, realized, applied = 0.0, 0.0, 0.0, []

    for c in changes:
        t = c.ticker.strip().upper()
        if c.action not in ("buy", "sell"):
            raise ValueError(f"Action must be buy or sell, not {c.action!r}.")
        given = [v for v in (c.shares, c.amount_usd, c.fraction, c.target_weight_pct) if v is not None]
        if len(given) != 1:
            raise ValueError(f"For {t}, give exactly one of shares, amount_usd, fraction or target_weight_pct.")
        target = None
        if c.target_weight_pct is not None:
            target = _solve_target(t, c.action, c.target_weight_pct / 100, holdings, cash)
            c = Change(t, c.action, amount_usd=target["amount_usd"])
        if c.action == "sell":
            h = holdings.get(t)
            if h is None or h.shares <= 1e-9:
                raise ValueError(f"You don't hold {t}, so there's nothing to sell.")
            if c.fraction is not None and not 0 < c.fraction <= 1:
                raise ValueError("fraction must be between 0 and 1 (0.5 = half).")
            n = h.shares * c.fraction if c.fraction is not None else (
                c.shares if c.shares is not None else c.amount_usd / h.price)
            if n <= 0 or n > h.shares * 1.000001:
                raise ValueError(f"You hold {h.shares:g} shares of {t}; can't sell {n:g}.")
            n = min(n, h.shares)
            cost_sold = h.cost_basis * n / h.shares
            proceeds = n * h.price
            realized += proceeds - cost_sold
            h.cost_basis -= cost_sold
            h.shares -= n
            cash += proceeds
            applied.append({"action": "sell", "ticker": t, "shares": n, "proceeds": proceeds,
                            "realized_gain_estimate": proceeds - cost_sold,
                            "proceeds_go_to": "cash held in the portfolio", **(target or {})})
        else:
            if c.fraction is not None:
                raise ValueError("fraction only applies to sells; use shares or amount_usd to buy.")
            price = market.get_quote(t)["price"]
            if not price or price <= 0:
                raise ValueError(f"No current price for {t}.")
            n = c.shares if c.shares is not None else c.amount_usd / price
            if n <= 0:
                raise ValueError("Buy amounts must be above zero.")
            cost = n * price
            from_cash = min(cash, cost)
            cash -= from_cash
            new_money += cost - from_cash
            h = holdings.get(t) or _Holding(t, _sector_of(t), 0.0, price, 0.0)
            h.shares += n
            h.cost_basis += cost
            holdings[t] = h
            applied.append({"action": "buy", "ticker": t, "shares": n, "cost": cost, "paid_from_cash": from_cash,
                            "new_money": cost - from_cash, **(target or {})})

    for a in applied:   # weights after ALL changes, so a target can be checked against the final result
        a["weight_after_pct"] = next((p["weight_pct"] for p in _snapshot(holdings, cash)["positions"]
                                      if p["ticker"] == a["ticker"]), 0.0)
    after = _snapshot(holdings, cash)
    past_year = _past_year(before_shares, {t: h.shares for t, h in holdings.items() if h.shares > 1e-9},
                           0.0, cash, today)
    out = {
        "changes": applied,
        "before": before,
        "after": after,
        "cash_after": cash,
        "new_money_added": new_money,
        "realized_gain_estimate": realized,
        "proceeds": PROCEEDS_NOTE if any(a["action"] == "sell" for a in applied) else None,
        "past_year": past_year,
        "assumptions": ("Hypothetical only; nothing was changed. " + PROCEEDS_NOTE + " Buys use that cash first, "
                        "then new money. Past-year figures hold today's share counts for the whole year, price only "
                        "(no dividends). Realized gain uses average cost and is an estimate, not tax advice."),
    }
    if with_comparisons:
        out["comparisons"] = compare(before, after, past_year)
    return out


PROCEEDS_NOTE = ("Sale proceeds stay in the portfolio as cash (earning nothing), so selling doesn't change the "
                 "total value and the cash counts in every weight.")


def _solve_target(ticker: str, action: str, w: float, holdings: dict[str, _Holding], cash: float) -> dict:
    """Dollar size of the trade that makes `ticker` exactly weight `w` under this module's cash rules."""
    if not 0 <= w < 1:
        raise ValueError("target_weight_pct must be at least 0 and below 100.")
    h = holdings.get(ticker)
    mv = h.value if h else 0.0
    total = sum(x.value for x in holdings.values()) + cash
    weight = mv / total if total else 0.0
    if action == "sell":
        if h is None or mv <= 0:
            raise ValueError(f"You don't hold {ticker}, so there's nothing to sell.")
        if w >= weight - 1e-9:
            raise ValueError(f"{ticker} is already {weight * 100:.2f}% of the portfolio, at or below "
                             f"{w * 100:g}%; there's nothing to sell to reach that target.")
        amount = mv - w * total                           # proceeds stay in, so the total doesn't move
        withdrawn = (mv - w * total) / (1 - w)            # proceeds leave, so the total shrinks too
        return {"target_weight_pct": w * 100, "amount_usd": amount, "weight_before_pct": weight * 100,
                "if_proceeds_withdrawn": {
                    "sell_usd": withdrawn, "shares": withdrawn / h.price,
                    "note": ("If the proceeds were taken out of the portfolio instead of kept as cash, reaching "
                             "the same weight would take this larger sale.")}}
    if w <= weight + 1e-9:
        raise ValueError(f"{ticker} is already {weight * 100:.2f}% of the portfolio, at or above {w * 100:g}%; "
                         "there's nothing to buy to reach that target.")
    amount = w * total - mv                               # paid from cash: the total doesn't move
    if amount > cash:                                     # the rest is new money, which grows the total
        amount = (w * (total - cash) - mv) / (1 - w)
    return {"target_weight_pct": w * 100, "amount_usd": amount, "weight_before_pct": weight * 100}


def _verdict(metric: str, before: float, after: float) -> tuple[str, str]:
    """(direction, plain words) for one past-year metric, computed so the agent never has to infer it."""
    change = after - before
    if abs(change) < 0.05:
        return "same", "about the same"
    if metric == "max_drawdown_pct":            # drawdowns are negative: closer to zero is a smaller drop
        return ("smaller", "a smaller worst drop") if change > 0 else ("larger", "a larger worst drop")
    if metric == "volatility_pct":
        return ("higher", "more volatile") if change > 0 else ("lower", "less volatile")
    return ("higher", "higher") if change > 0 else ("lower", "lower")


LABELS = {"return_pct": "past-year return", "volatility_pct": "volatility", "max_drawdown_pct": "worst drop"}


def compare(before: dict, after: dict, past_year: dict) -> dict:
    """Before-vs-after comparisons with their direction stated outright."""
    out: dict = {}
    cur, new, spy = (past_year or {}).get("current_holdings"), (past_year or {}).get("after_change"), \
        (past_year or {}).get("spy")
    if cur and new:
        for key, label in LABELS.items():
            b, a = cur[key], new[key]
            direction, words = _verdict(key, b, a)
            sentence = (f"{label[0].upper() + label[1:]} after the change: {a:.2f}% vs {b:.2f}% today, "
                        f"{'about the same' if direction == 'same' else f'{words} ({a - b:+.2f} pts)'}.")
            if key == "max_drawdown_pct" and direction != "same":
                sentence = f"Worst drop after the change: {a:.2f}% vs {b:.2f}% today, {words}."
            out[key] = {"before": b, "after": a, "change_pts": a - b, "direction": direction, "sentence": sentence}
    if new and spy:
        gap = new["return_pct"] - spy["return_pct"]
        out["vs_spy"] = {"after_return_pct": new["return_pct"], "spy_return_pct": spy["return_pct"],
                         "direction": "beat" if gap > 0 else "trailed",
                         "sentence": (f"The changed portfolio {'beat' if gap > 0 else 'trailed'} SPY over the past "
                                      f"year by {abs(gap):.2f} pts ({new['return_pct']:.2f}% vs "
                                      f"{spy['return_pct']:.2f}%).")}
    wb, wa = before["largest_weight_pct"], after["largest_weight_pct"]
    out["largest_position"] = {"before": f"{before['largest_position']} {wb:.2f}%",
                               "after": f"{after['largest_position']} {wa:.2f}%",
                               "direction": "lower" if wa < wb - 0.005 else "higher" if wa > wb + 0.005 else "same"}
    out["note"] = "Use these directions as written; don't restate any of them the other way round."
    return out
