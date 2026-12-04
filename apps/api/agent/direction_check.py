"""Catch answers that state a what-if result in the wrong direction, before the user sees them.

The model copies numbers well but sometimes words them backwards: in one traced run the simulator said
past-year return rises from 0.44% to 2.59% after a trim, and the answer said the trim "lowers modeled
return". This check is plain code, so it costs nothing and behaves the same every time:

1. From every simulate_portfolio_change result in this turn, read the true direction of past-year
   return, volatility and worst drop (computed from the numbers, not from the tool's wording).
2. In the answer, find clauses about the scenario that name one of those metrics with a direction word.
3. A clause that no simulation supports is a contradiction. The graph then asks the model for one rewrite.

It only flags clear cases (one metric and one direction in a clause, about the scenario, not about SPY),
so a missed error is likelier than a false alarm. The eval runs of Dec 2, 2026 showed its first version
missed correct statements too ("lifted your return ..., but you'd still trail SPY" was skipped whole
because SPY appeared in the sentence), so the benchmark filter now works clause by clause."""
from __future__ import annotations

import json
import re

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent.tracing import content_to_text

SIMULATOR = "simulate_portfolio_change"

METRICS = {
    "return_pct": re.compile(r"\b(returns?|returned)\b"),
    "volatility_pct": re.compile(r"\b(volatil\w*|swings?|risk(?:ier)?)\b"),
    "max_drawdown_pct": re.compile(r"\b(drawdowns?|worst (?:drop|decline|fall)s?)\b"),
}
UP = re.compile(r"\b(higher|raises?|raised|raising|increases?|increased|increasing|boosts?|boosted|lifts?|"
                r"lifted|lifting|rises?|rose|rising|climbs?|climbed|jumps?|jumped|grows?|grew|gains?|bigger|larger|"
                r"deeper|greater|adds?)\b")
DOWN = re.compile(r"\b(lower|lowers|lowered|lowering|reduces?|reduced|reducing|decreases?|decreased|decreasing|"
                  r"cuts?|smaller|shallower|milder|hurts?|gives? up|giving up|sacrific\w*|costs?|falls?|fell|"
                  r"falling|drops?|dropped|declines?|declined|shrinks?|shrank|shrunk|slips?|slipped)\b")
# "Improves" means up for return but down for risk measures; "more/less" only count right before the metric.
TAIL = re.compile(r"\s*(which|that is|that's|i\.e\.)\b|\s*\S+\s*\S*\s*\S*[.!?]?\s*$")
GOOD = re.compile(r"\b(improves?|improved|improving|better)\b")
BAD = re.compile(r"\b(worse|worsens?|worsened|worsening)\b")
MORE = re.compile(r"\bmore (?:volatil|risk)")
LESS = re.compile(r"\bless (?:volatil|risk)")
SCENARIO = re.compile(r"\b(trim\w*|sell\w*|sold|sale|buy\w*|bought|after|scenario|change[sd]?|backtest\w*|"
                      r"model(?:ed|led)?|rebalanc\w*|would|swap\w*|move\w*|plan)\b"
                      r"|from -?\d[\d.,]*% to -?\d")       # "goes from 0.40% to 2.85%" is a before/after statement
BENCHMARK = re.compile(r"\b(spy|s&p|benchmark|index)\b")
CLAUSE_SPLIT = re.compile(r"[,;:]|\bbut\b|\bwhile\b|\bwhereas\b|\band\b|\balthough\b|\bthough\b|—|–")
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
WORDS = {("return_pct", "up"): "higher", ("return_pct", "down"): "lower",
         ("volatility_pct", "up"): "more volatile", ("volatility_pct", "down"): "less volatile",
         ("max_drawdown_pct", "up"): "a larger worst drop", ("max_drawdown_pct", "down"): "a smaller worst drop"}
LABEL = {"return_pct": "past-year return", "volatility_pct": "volatility", "max_drawdown_pct": "worst drop"}


def directions(result: dict) -> dict[str, tuple[str, float, float]]:
    """metric -> ("up" | "down", before, after) from one simulator result, for clear changes only."""
    year = (result or {}).get("past_year") or {}
    cur, new = year.get("current_holdings"), year.get("after_change")
    out = {}
    if not (cur and new):
        return out
    for metric in METRICS:
        before, after = cur.get(metric), new.get(metric)
        if before is None or after is None or abs(after - before) < 0.1:
            continue
        if metric == "max_drawdown_pct":      # negative numbers: more negative is a larger drop ("up")
            out[metric] = ("up" if after < before else "down", before, after)
        else:
            out[metric] = ("up" if after > before else "down", before, after)
    return out


def claims(text: str) -> list[tuple[str, str, str]]:
    """(metric, "up" | "down", clause) for each clear directional statement about the scenario."""
    found = []
    for line in text.splitlines():           # a bullet or paragraph about the scenario covers all its sentences
        # Parentheses are asides inside a clause ("return (price only) would rise", "2.85% vs 0.40% (higher)"),
        # not clause breaks; splitting there separated the metric from its direction (Dec 4 eval run).
        line = line.lower().replace("*", "").replace("(", " ").replace(")", " ")
        if not SCENARIO.search(line):
            continue
        for sentence in SENTENCE_SPLIT.split(line):
            carried = None                    # "Return moves from 0.40% to 2.85%, which is higher": the metric
            for clause in CLAUSE_SPLIT.split(sentence):   # is in one clause and the direction in the next
                if BENCHMARK.search(clause):  # "but it would still trail SPY": about the benchmark
                    carried = None
                    continue
                metrics = [m for m, rx in METRICS.items() if rx.search(clause)]
                directional = any(rx.search(clause) for rx in (UP, DOWN, GOOD, BAD, MORE, LESS))
                if not metrics and directional and not TAIL.match(clause):
                    carried = None                # only a short tail ("which is higher") inherits the metric
                if len(metrics) > 1 or (not metrics and carried is None):
                    carried = None
                    continue
                metric = metrics[0] if metrics else carried
                rest = METRICS[metric].sub(" ", clause)   # "worst drop" names the metric; it isn't a direction
                up = bool(UP.search(rest) or MORE.search(clause))
                down = bool(DOWN.search(rest) or LESS.search(clause))
                good, bad = bool(GOOD.search(rest)), bool(BAD.search(rest))
                if metric == "return_pct":
                    up, down = up or good, down or bad
                else:                              # for risk, better means lower
                    up, down = up or bad, down or good
                if up != down:
                    found.append((metric, "up" if up else "down", clause.strip()))
                    carried = None             # a direction was stated; don't reuse the metric again
                else:
                    carried = metric           # still waiting for this metric's direction
    return found


def simulator_results(messages: list) -> list[dict]:
    """Parsed simulate_portfolio_change results since the user's latest message."""
    out = []
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            break
        if isinstance(m, ToolMessage) and m.name == SIMULATOR and m.status != "error":
            try:
                out.append(json.loads(content_to_text(m.content)))
            except (TypeError, ValueError):
                continue
    return out


def contradictions(answer: str, results: list[dict]) -> list[dict]:
    truths = [directions(r) for r in results]
    truths = [t for t in truths if t]
    problems = []
    for metric, said, clause in claims(answer):
        known = [t[metric] for t in truths if metric in t]
        if known and all(direction != said for direction, _b, _a in known):
            direction, before, after = known[-1]
            problems.append({"metric": metric, "said": WORDS[(metric, said)], "clause": clause,
                             "actual": WORDS[(metric, direction)], "before": before, "after": after})
    return problems


def correction_prompt(problems: list[dict]) -> str:
    lines = [f'- You wrote "{p["clause"]}", but the simulator says {LABEL[p["metric"]]} goes from '
             f'{p["before"]:.2f}% to {p["after"]:.2f}%: {p["actual"]}.' for p in problems]
    return ("AUTOMATIC CHECK (from the app, not the user): your answer states a what-if result in the wrong "
            "direction.\n" + "\n".join(lines) + "\nRewrite your whole answer with these directions fixed. Keep "
            "everything else the same: numbers, sources, format and the closing line. Don't mention this check.")


def check(messages: list) -> list[dict]:
    """Contradictions between the last AI answer and this turn's simulations (empty if none)."""
    last = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
    if last is None or last.tool_calls:
        return []
    results = simulator_results(messages)
    return contradictions(content_to_text(last.content), results) if results else []
