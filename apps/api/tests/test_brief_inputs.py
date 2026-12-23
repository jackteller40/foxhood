"""What the briefs are given: the position limit from Settings, and economic releases with clean labels."""
import json
from datetime import date

from datasources import macro


async def test_positions_tool_reports_the_settings_position_limit(fake_market, make_user):
    from agent.tools import make_local_tools

    alice = await make_user()
    await alice.add_holding("NVDA", date(2024, 6, 3), shares=1)
    tool = next(t for t in make_local_tools(alice.user_id) if t.name == "get_positions")

    out = json.loads(await tool.ainvoke({}))
    assert out["position_limit_pct"] is None and out["over_position_limit"] == []

    await alice.update_settings(max_position_pct=30)
    out = json.loads(await tool.ainvoke({}))
    assert out["position_limit_pct"] == 30 and out["over_position_limit"] == ["NVDA"]   # one holding = 100%


def test_release_labels_match_the_release_not_any_mention(monkeypatch):
    names = ["Gross Domestic Product", "Federal Debt: Total Public Debt as Percent of Gross Domestic Product",
             "Gross Domestic Product: Debt to GDP Ratios", "Personal Income and Outlays", "Consumer Price Index",
             "H.8 Assets and Liabilities of Commercial Banks"]
    monkeypatch.setattr(macro, "_fred_get", lambda path, params: {
        "release_dates": [{"release_name": n, "date": date.today().isoformat()} for n in names]})
    rows = macro.get_upcoming_releases(3)
    events = [r["event"] for r in rows if r["event"] != "FOMC rate decision"]
    assert events == ["GDP", "PCE / personal income", "CPI"]
    assert all("release_name" not in r for r in rows)   # raw FRED names no longer reach the model
