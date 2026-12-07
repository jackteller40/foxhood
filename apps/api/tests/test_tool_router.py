"""The Jev tool router: which tools the model is shown. A fake Jev client, no network."""
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from agent import tool_router
from tests.test_agent import ScriptedModel, run, say


class FakeJev:
    """Answers each yes/no question from a dict of group -> probability; records what it was sent."""

    def __init__(self, scores=None, error=None):
        self.scores, self.error, self.calls = scores or {}, error, []

    async def system_one(self, state, questions):
        self.calls.append({"state": state, "questions": list(questions)})
        if self.error:
            raise self.error
        return SimpleNamespace(nouls={g: SimpleNamespace(noul=self.scores.get(g, 0.0)) for g in questions},
                               usage=SimpleNamespace(input_tokens=420))


class _Bound:
    def __init__(self, model, names):
        self.model, self.names = model, names

    async def ainvoke(self, messages, config=None, **kw):
        seen.append(self.names)                 # recorded when the model is actually called
        return await self.model.ainvoke(messages, config, **kw)


class SeeingModel(ScriptedModel):
    """Records which tools each model call was offered."""

    def bind_tools(self, tools, **kwargs):
        return _Bound(self, sorted(t.name for t in tools))


seen: list[list[str]] = []


@pytest.fixture
def jev():
    def _install(**kw):
        fake = FakeJev(**kw)
        tool_router.set_client(fake)
        return fake
    yield _install
    tool_router.set_client(None)


ALL = {name for names, _ in tool_router.GROUPS.values() for name in names} | tool_router.CORE


async def test_keeps_likely_groups_and_the_core(jev):
    fake = jev(scores={"whatif": 0.93, "market": 0.31, "news": 0.05, "macro": 0.02, "money": 0.01, "edits": 0.03})
    r = await tool_router.choose(["What would trimming NVDA to 30% do to my risk?"], ALL)
    assert r.allowed == tool_router.CORE | tool_router.GROUPS["whatif"][0] | tool_router.GROUPS["market"][0]
    assert r.reason == "kept market, whatif" and r.input_tokens == 420
    assert fake.calls[0]["state"]["question"].startswith("What would trimming")


async def test_sends_only_the_users_own_words(jev):
    fake = jev(scores={"news": 0.9})
    await tool_router.choose(["Remember I hold for 5 years please", "Why did my chip stocks fall today?"], ALL)
    state = fake.calls[0]["state"]
    assert set(state) == {"question", "earlier_questions"}
    assert state["earlier_questions"] == ["Remember I hold for 5 years please"]


async def test_fails_open(jev, monkeypatch):
    jev(error=TimeoutError("slow"))
    r = await tool_router.choose(["How is my portfolio doing against SPY this year?"], ALL)
    assert r.allowed is None and "error" in r.reason                      # Jev down: every tool
    assert (await tool_router.choose(["yes do it"], ALL)).allowed is None    # too short to judge alone
    tool_router.set_client(None)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    assert "no TypeSafe key" in (await tool_router.choose(["How is my portfolio doing this year?"], ALL)).reason
    monkeypatch.setenv("FOXHOOD_TOOL_ROUTER", "0")
    assert (await tool_router.choose(["How is my portfolio doing this year?"], ALL)).reason == "router switched off"


async def test_only_asks_about_groups_the_user_has(jev):
    fake = jev(scores={"market": 0.9})
    await tool_router.choose(["How is NVDA doing over the past year?"], ALL - tool_router.GROUPS["money"][0])
    assert "money" not in fake.calls[0]["questions"]       # a friend's account has no banking tools to route


async def test_agent_sees_only_routed_tools_and_trace_records_it(make_user, jev):
    jev(scores={"whatif": 0.95})
    alice = await make_user()
    seen.clear()
    r, _ = await run(alice, "What would trimming NVDA to 30% do to my portfolio?",
                     model=SeeingModel(responses=[say("Here's the what-if. Not financial advice.")]))
    assert r.status == "ok"
    offered = seen[-1]
    assert "simulate_portfolio_change" in offered and "get_portfolio_summary" in offered
    assert "delegate_news_analysis" not in offered and "add_to_watchlist" not in offered
    assert "submit_trade_order" in offered                 # still visible, so the policy can deny a trade
    events = await alice.get_run_events(r.run_id)
    route = next(e for e in events if e["event_type"] == "router")
    assert route["status"] == "narrowed" and "delegate_news_analysis" in route["output"]["hidden"]


async def test_loading_a_skill_widens_to_every_tool(make_user, jev):
    jev(scores={"market": 0.9})
    alice = await make_user()
    seen.clear()
    r, _ = await run(alice, "Give me a deep dive on my biggest position please", model=SeeingModel(responses=[
        say("", ("load_skill", {"name": "deep-dive"})),
        say("Deep dive done. Not financial advice."),
    ]))
    assert r.status == "ok"
    assert "delegate_news_analysis" not in seen[0]         # first step: routed
    assert "delegate_news_analysis" in seen[-1]            # after the skill loads: every tool


async def test_no_router_without_a_key(make_user):
    alice = await make_user()
    seen.clear()
    r, _ = await run(alice, "How is my portfolio doing this year?",
                     model=SeeingModel(responses=[say("Fine. Not financial advice.")]))
    events = await alice.get_run_events(r.run_id)
    route = next(e for e in events if e["event_type"] == "router")
    assert route["status"] == "all_tools" and "delegate_news_analysis" in seen[-1]


def test_turn_start_finds_the_latest_question():
    from agent.graph import _turn_start
    msgs = [HumanMessage("a"), say("b"), HumanMessage("c"), say("d")]
    assert _turn_start(msgs) == 2
