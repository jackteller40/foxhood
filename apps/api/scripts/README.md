# Manual scripts

Not tests: these hit real services (Claude, Tiingo, Finnhub, FRED), some cost a cent or two, and pytest never
collects them. Run from `apps/api` with your `.env` filled in.

| Script | What it checks |
|---|---|
| `uv run python -m scripts.smoke_data` | Each market and macro data source answers |
| `uv run python -m scripts.smoke_market` | Price history, splits and the shared cache |
| `uv run python -m scripts.smoke_portfolio` | Lots, cost basis and returns on real prices |
| `uv run python -m scripts.smoke_mcp` | The FRED MCP server, connected the way the agent connects |
| `uv run python -m scripts.smoke_live` | One real chat: streaming, token costs, the shared news cache |
| `uv run python -m scripts.show_trace "question"` | One real question with its full trace printed |

The automated tests are in `tests/` (`uv run pytest -q`); the live-model eval suite is `python -m evals`.
