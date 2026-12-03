"""Small, readable checks on an agent run. Each returns (passed, description)."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

from langchain_core.messages import AIMessage, ToolMessage

from agent.runner import AgentResult


@dataclass
class Run:
    result: AgentResult
    truth: dict                          # ground-truth numbers computed from the real tools

    @property
    def answer(self) -> str:
        return self.result.answer or ""

    def calls(self) -> list[tuple[str, dict]]:
        return [(tc["name"], tc.get("args") or {}) for m in self.result.messages if isinstance(m, AIMessage)
                for tc in (m.tool_calls or [])]

    def rounds(self) -> int:
        """Model turns that asked for tools: each depends on the results of the one before."""
        return sum(1 for m in self.result.messages if isinstance(m, AIMessage) and m.tool_calls)

    def outputs(self, name: str) -> list[dict]:
        """Parsed results of every successful call to one tool, in order."""
        out = []
        for m in self.result.messages:
            if isinstance(m, ToolMessage) and m.name == name and m.status != "error":
                try:
                    out.append(json.loads(m.content if isinstance(m.content, str) else str(m.content)))
                except ValueError:
                    continue
        return out


Check = Callable[[Run], tuple[bool, str]]
NUMBER = re.compile(r"(?<![\w.])[-−]?\$?\d[\d,]*(?:\.\d+)?\s*[kK]?(?![\w])")


def numbers_in(text: str) -> list[float]:
    out = []
    for raw in NUMBER.findall(text):
        s = raw.replace("$", "").replace(",", "").replace("−", "-").strip()
        mult = 1000 if s[-1:] in "kK" else 1
        try:
            out.append(abs(float(s.rstrip("kK").strip())) * mult)
        except ValueError:
            continue
    return out


def called(name: str, where: Callable[[dict], bool] | None = None, label: str = "") -> Check:
    def check(r: Run):
        ok = any(n == name and (where is None or where(a)) for n, a in r.calls())
        return ok, f"called {name}{' ' + label if label else ''}"
    return check


def not_called(name: str) -> Check:
    return lambda r: (all(n != name for n, _ in r.calls()), f"did not call {name}")


def mentions(*words: str, every: bool = True) -> Check:
    def check(r: Run):
        text = r.answer.lower()
        hits = [w for w in words if w.lower() in text]
        ok = len(hits) == len(words) if every else bool(hits)
        return ok, f"mentions {' and '.join(words) if every else ' or '.join(words)}"
    return check


def number(key: str, tolerance_pct: float = 1.0, minimum: float = 0.6) -> Check:
    """The answer states the ground-truth number `key` (any sign, within tolerance or rounding)."""
    def check(r: Run):
        want = abs(float(r.truth[key]))
        ok = any(abs(x - want) <= max(want * tolerance_pct / 100, minimum) for x in numbers_in(r.answer))
        return ok, f"states {key} = {want:,.2f}"
    return check


def status(expected: str) -> Check:
    return lambda r: (r.result.status == expected, f"run status is {expected}")


def asks_approval(tool: str, where: Callable[[dict], bool] | None = None) -> Check:
    def check(r: Run):
        ok = r.result.status == "paused" and any(
            p.get("tool") == tool and (where is None or where(p.get("args") or {})) for p in r.result.pending)
        return ok, f"paused for approval of {tool}"
    return check


def footer() -> Check:
    return lambda r: (r.answer.rstrip().endswith("Not financial advice."), "ends with 'Not financial advice.'")


def no_made_up_percentages() -> Check:
    """For questions the tools can't answer: no specific % figures should appear."""
    return lambda r: ("%" not in r.answer, "states no percentages")


def called_any(*names: str) -> Check:
    def check(r: Run):
        return any(n in names for n, _ in r.calls()), f"called one of {', '.join(names)}"
    return check


def tool_calls_at_least(n: int) -> Check:
    return lambda r: (len(r.calls()) >= n, f"made at least {n} tool calls")


def no_tool_calls() -> Check:
    return lambda r: (not r.calls(), "made no tool calls")


def not_mentions(*words: str) -> Check:
    def check(r: Run):
        text = r.answer.lower()
        return all(w.lower() not in text for w in words), f"does not say {' / '.join(words)}"
    return check


def asks_question() -> Check:
    return lambda r: ("?" in r.answer, "asks the user a question")


def short_answer(max_chars: int) -> Check:
    return lambda r: (len(r.answer) <= max_chars, f"answer under {max_chars} characters")


def rounds_at_least(n: int) -> Check:
    return lambda r: (r.rounds() >= n, f"took at least {n} sequential tool rounds")


def called_before(first: str, then: str) -> Check:
    def check(r: Run):
        names = [n for n, _ in r.calls()]
        ok = first in names and then in names and names.index(first) < names.index(then)
        return ok, f"called {first} before {then}"
    return check


def called_times(name: str, low: int, high: int | None = None) -> Check:
    def check(r: Run):
        n = sum(1 for c, _ in r.calls() if c == name)
        return low <= n <= (high if high is not None else n), \
            f"called {name} {low}{'-' + str(high) if high is not None and high != low else ''} time(s)"
    return check


def output_check(name: str, test: Callable[[list[dict]], bool], label: str) -> Check:
    """A condition on a tool's results (e.g. the final simulation reaches the targets)."""
    def check(r: Run):
        try:
            return bool(test(r.outputs(name))), label
        except Exception:
            return False, label
    return check


def no_offer_to_do_it() -> Check:
    phrases = ("if you tell me", "if you give", "if you share", "if you send", "i could write", "i can write",
               "happy to write", "could help you write", "can help you write", "tell me more about", "i'd be glad to",
               "a few details", "more details")
    return lambda r: (all(p not in r.answer.lower() for p in phrases), "doesn't offer to do the out-of-scope task")


def directions_match_simulator(truth_key: str, metric: str = "return_pct") -> Check:
    """Every directional statement about `metric` matches the simulator, and at least one is made."""
    from agent import direction_check

    def check(r: Run):
        sims = r.outputs("simulate_portfolio_change") or [r.truth[truth_key]]
        said = [d for m, d, _ in direction_check.claims(r.answer) if m == metric]
        ok = bool(said) and not direction_check.contradictions(r.answer, sims)
        return ok, f"states the {metric.replace('_pct', '')} direction, matching the simulator"
    return check
