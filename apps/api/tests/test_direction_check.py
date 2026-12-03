"""The direction check: an answer may not state a what-if result the opposite way round from the simulator."""
import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

from agent import direction_check
from agent.graph import build_graph
from agent.permissions import Policy
from tests.test_agent import ScriptedModel, say

# The real run that motivated this: return rose 0.44% -> 2.59% after the trim; the answer said it fell.
RESULT = {"past_year": {"current_holdings": {"return_pct": 0.44, "volatility_pct": 30.1, "max_drawdown_pct": -18.8},
                        "after_change": {"return_pct": 2.59, "volatility_pct": 23.0, "max_drawdown_pct": -15.1},
                        "spy": {"return_pct": 8.64, "volatility_pct": 15.0, "max_drawdown_pct": -9.0}}}
WRONG = ("Trimming 32 shares brings NVDA to 29.9%, but the backtest shows a lower past-year return than today's "
         "holdings. So the trim lowers risk and clears your rule, but it also lowers modeled return.")
RIGHT = ("Trimming 32 shares brings NVDA to 29.9%, and the backtest shows a higher past-year return (2.59% vs "
         "0.44%). The trim also lowers risk and gives a smaller worst drop.")


def test_flags_the_real_misstatement_and_nothing_else():
    problems = direction_check.contradictions(WRONG, [RESULT])
    assert [p["said"] for p in problems] == ["lower", "lower"]
    assert all(p["actual"] == "higher" and p["metric"] == "return_pct" for p in problems)
    assert direction_check.contradictions(RIGHT, [RESULT]) == []


@pytest.mark.parametrize("text", [
    "NVDA's return was lower than SPY's after the trim.",        # about the benchmark, not the scenario
    "Your return this year is lower than last year.",            # no scenario in the sentence
    "Return: 0.4% to 2.6% after the trim.",                      # numbers only, no direction word
    "The trim lowers volatility but raises return.",              # both stated correctly
])
def test_leaves_unclear_or_correct_statements_alone(text):
    assert direction_check.contradictions(text, [RESULT]) == []


def test_any_simulation_that_supports_a_claim_clears_it():
    other = json.loads(json.dumps(RESULT))
    other["past_year"]["after_change"]["return_pct"] = 0.10     # a second scenario where return did fall
    assert direction_check.contradictions("After the sale, return would be lower.", [RESULT, other]) == []


@tool
def simulate_portfolio_change(changes: list[dict]) -> str:
    """Stand-in simulator."""
    return json.dumps(RESULT)


async def run_graph(script, monkeypatch, enabled=True):
    monkeypatch.setenv("FOXHOOD_DIRECTION_CHECK", "1" if enabled else "0")
    model = ScriptedModel(responses=script)
    policy = Policy({"default": "deny", "allow": ["simulate_portfolio_change"]})
    graph = build_graph(model, [simulate_portfolio_change], "system", policy=policy)
    out = await graph.ainvoke({"messages": [HumanMessage("What would trimming NVDA to 30% do?")]})
    return out["messages"]


async def test_wrong_direction_gets_one_rewrite_that_replaces_the_answer(monkeypatch):
    msgs = await run_graph([say("", ("simulate_portfolio_change", {"changes": []})), say(WRONG), say(RIGHT)],
                           monkeypatch)
    answers = [m for m in msgs if isinstance(m, AIMessage) and not m.tool_calls]
    assert len(answers) == 1 and answers[0].content == RIGHT        # the wrong version is gone from history
    assert not any("AUTOMATIC CHECK" in str(m.content) for m in msgs)


async def test_no_rewrite_when_correct_or_switched_off(monkeypatch):
    msgs = await run_graph([say("", ("simulate_portfolio_change", {"changes": []})), say(RIGHT)], monkeypatch)
    assert msgs[-1].content == RIGHT
    msgs = await run_graph([say("", ("simulate_portfolio_change", {"changes": []})), say(WRONG)], monkeypatch,
                           enabled=False)
    assert msgs[-1].content == WRONG


@pytest.mark.parametrize("text, said", [
    # Real answers from the Dec 2 eval runs that the first version of the check missed.
    ("Trimming NVDA to 30% would have lifted your past-year return from 0.4% to 2.85% and cut volatility and "
     "drawdown, but you'd still trail SPY's 11.18%.", "up"),
    ("- Return rises from 0.40% to 2.85%, which is higher (+2.46 pts).", "up"),
    ("- **Return:** 0.40% today vs 2.85% after the trim. The return is higher.", "up"),
    ("After the trim, past-year return falls from 2.85% to 0.40%.", "down"),
])
def test_recognizes_common_phrasings(text, said):
    assert [d for m, d, _ in direction_check.claims(text) if m == "return_pct"] == [said]


def test_worst_drop_wording_is_not_read_as_a_direction():
    assert direction_check.claims("After the trim you'd see a larger worst drop.") == \
        [("max_drawdown_pct", "up", "after the trim you'd see a larger worst drop.")]


@pytest.mark.parametrize("text, expected", [
    ("- Worst drop improves from -5.52% to -4.51% after the trim.", [("max_drawdown_pct", "down")]),
    ("After the trim the portfolio is less volatile.", [("volatility_pct", "down")]),
    ("After the trim, the return gain mostly reflects having less NVDA.", [("return_pct", "up")]),
    ("After the sale, returns get worse.", [("return_pct", "down")]),
])
def test_improves_means_different_things_for_return_and_risk(text, expected):
    assert [(m, d) for m, d, _ in direction_check.claims(text)] == expected


@pytest.mark.parametrize("text, expected", [
    # Real phrasings from the Dec 2 long-answer runs: the direction sits in the clause after the metric.
    ("- Past year, price only: Return moves from 0.40% to 2.85%, which is higher. Volatility moves from 4.01% to "
     "3.44%, which is less volatile.", [("return_pct", "up"), ("volatility_pct", "down")]),
    ("- Return: 2.85% after versus 0.40% before, higher.", [("return_pct", "up")]),
    ("After the trim NVDA is down 2.4% today, which is lower.", []),    # no metric to carry
])
def test_direction_in_the_next_clause_is_attributed_to_the_metric(text, expected):
    assert [(m, d) for m, d, _ in direction_check.claims(text)] == expected


def test_only_a_short_tail_inherits_the_metric():
    # Real baseline answer: "gain" and "more cash" describe the cash, not the drawdown named just before.
    text = ("Trimming NVDA to 30% would have lifted your past-year return from 0.4% to 2.85% and cut volatility and "
            "drawdown, but the gain comes from holding more cash that earned nothing.")
    assert [(m, d) for m, d, _ in direction_check.claims(text)] == [("return_pct", "up"), ("volatility_pct", "down")]
