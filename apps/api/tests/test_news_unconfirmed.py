"""Unconfirmed news never reaches a brief as fact, and the analyst is told when we cut a summary."""
import json

from agent.subagents import news_analyst as na
from agent.subagents.news_analyst import Headline, TickerNews, withhold_unconfirmed


def _item(confirmed: bool) -> TickerNews:
    return TickerNews(ticker="NVDA", summary="S&P downgraded NVIDIA and named a CEO successor.",
                      sentiment="negative", relevance=3, explains_price_move=True, confirmed=confirmed,
                      key_headlines=[Headline(headline="S&P cuts NVIDIA rating", source="Yahoo", url="https://x")])


def test_unconfirmed_item_loses_its_claim_and_headlines():
    out = withhold_unconfirmed(_item(confirmed=False))
    assert "downgrad" not in out.summary.lower() and "successor" not in out.summary.lower()
    assert "Yahoo" in out.summary and "couldn't be confirmed" in out.summary
    assert out.relevance == 0 and out.sentiment == "neutral" and not out.explains_price_move
    assert out.key_headlines == []


def test_confirmed_item_is_unchanged():
    item = _item(confirmed=True)
    assert withhold_unconfirmed(item) == item


def test_news_tool_marks_summaries_it_cut(monkeypatch):
    long, short = "x" * (na.SUMMARY_CHARS + 50), "Short and complete."
    monkeypatch.setattr(na.news, "get_company_news",
                        lambda ticker, days, limit: [{"headline": "a", "summary": long},
                                                     {"headline": "b", "summary": short}])
    articles = json.loads(na.get_company_news.invoke({"ticker": "nvda"}))["articles"]
    assert articles[0]["summary_cut"] is True and len(articles[0]["summary"]) == na.SUMMARY_CHARS
    assert articles[1]["summary_cut"] is False and articles[1]["summary"] == short
