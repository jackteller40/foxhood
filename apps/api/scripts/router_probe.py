"""Ask the Jev tool router about a handful of typical questions and print what it would show the model.

Run from apps/api with TYPESAFE_API_KEY in .env:  uv run python -m scripts.router_probe
Costs a fraction of a cent. Expected groups are a rough guide for eyeballing, not a test.
"""
import asyncio

from agent import tool_router as r

ALL = {n for names, _ in r.GROUPS.values() for n in names} | r.CORE

PROBES = [
    ("What would trimming NVDA to 30% do to my risk?", {"whatif"}),
    ("Why did my chip stocks drop today?", {"news", "market"}),
    ("How is my portfolio doing against SPY this year?", {"market"}),
    ("What's the 10-year Treasury yield doing and does it matter for me?", {"macro"}),
    ("Add AMD to my watchlist", {"edits"}),
    ("Remember that I never want more than 30% in one stock", {"edits"}),
    ("Which credit card should I pay down first?", {"money"}),
    ("When does Apple report earnings?", {"market"}),
    ("Should I sell half my Apple to buy more VOO?", {"whatif", "market"}),
]


async def main() -> None:
    for question, expected in PROBES:
        route = await r.choose([question], ALL)
        kept = {g for g, p in route.scores.items() if p >= r.THRESHOLD}
        flag = "ok " if expected <= kept else "MISS"
        scores = "  ".join(f"{g} {p:.2f}" for g, p in sorted(route.scores.items(), key=lambda x: -x[1]))
        print(f"{flag} {question}\n     kept {sorted(kept) or route.reason}  ({route.ms} ms)\n     {scores}")


if __name__ == "__main__":
    asyncio.run(main())
