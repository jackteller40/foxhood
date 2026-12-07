# Foxhood

**Market research, written for your portfolio.** Foxhood is an AI research assistant for a small,
invite-only group of friends. It knows what you own and what you care about, writes you a brief every
trading morning, flags what matters during the day, and answers questions about your holdings in plain
English. Live at [foxhood.app](https://foxhood.app) (invite only).

> Research only, not financial advice. Foxhood can't place trades, and the agent is blocked from trying.

## What it does
- **Today**: one sentence on how your day is going (written from the numbers, so it's instant and never
  wrong), a treemap of your holdings sized by weight and colored by today's move, your value against the
  same dollars in SPY, upcoming earnings, and this morning's brief.
- **Chat**: ask about your portfolio, a stock or the market. Answers stream in, show which tools ran, and
  cite their data sources. Anything that would change your data (watchlist, holdings, saved notes) pauses
  for your approval first.
- **What-if sizing**: "what if I trimmed NVDA to 30%?" runs through a simulator that does the arithmetic,
  states whether sale proceeds stay as cash, and spells out which way each number moved.
- **Morning briefs**: written for each user at 8:30 a.m. ET on trading days and emailed if they want it.
- **Alerts**: a holding moved 5% or more, reports earnings on the next trading day, or grew past your own
  position limit. Rule-based, so they cost nothing to run.
- **Portfolio**: connect a brokerage read-only through SnapTrade (purchase dates are rebuilt from tax lots
  or by replaying the account's buy and sell history), import broker CSVs including Fidelity's positions
  export, or add purchases by hand on any past date (it finds the price you paid and handles splits).
- **Money** (owner only): checking, savings and credit cards through Plaid: net worth, card rates and
  utilization, spending by category and month, transaction search, and chat tools to ask about them.
  The demo account shows the same page with made-up data.
- **Your data**: a first-run welcome tour, export everything as one file, or delete your account and all of it.

## Architecture

```mermaid
flowchart TB
  user([Browser]) --> web["Next.js site<br/>Google sign-in, Today, Portfolio, Chat, Money, Settings"]
  web -- "5-minute signed token" --> api["FastAPI<br/>auth, invite list, rate limit, daily AI caps"]
  sched([Cloud Scheduler]) -- "job key" --> jobs["Jobs<br/>morning briefs, alerts, account sync"]
  jobs --> agent
  api --> agent

  subgraph agent["Agent (LangGraph)"]
    direction LR
    router["Tool router (Jev)<br/>keeps only the tool groups<br/>the question needs"] --> llm
    llm["Claude Haiku<br/>picks the next step"] --> gate["Permission gate<br/>allow / ask / deny"]
    gate --> approval["Approval pause<br/>user says yes or no"]
    approval --> tools["Tools"]
    gate --> tools
    tools --> llm
    llm --> check["Direction check<br/>one rewrite if a claim<br/>contradicts the simulator"]
  end

  tools --> data["Portfolio, what-if and market tools"]
  tools --> money["Banking tools (owner only)"]
  tools --> news["News analyst subagent"]
  tools --> mcp["MCP server: FRED macro data"]
  tools --> skills["Skills: brief playbooks"]
  router -.->|"the user's words only"| jev[("TypeSafe API<br/>Jev classifier")]
  data --> providers[("Tiingo, Finnhub")]
  api --> brokers[("SnapTrade<br/>read-only brokerages")]
  api --> plaid[("Plaid<br/>banks and cards")]
  jobs --> brokers
  api --> db[("Postgres (Neon)<br/>field-level encrypted")]
  agent --> db
  jobs --> email["Resend email"]
```

Both apps run on **Google Cloud Run** (scale to zero). Postgres is hosted on **Neon**. Every push to `main`
that passes CI is built and deployed by GitHub Actions, using Workload Identity Federation (no stored keys).

## How it's built

| Area | What and where |
|---|---|
| Agent loop | Hand-built LangGraph `StateGraph` (`apps/api/agent/graph.py`): the model picks each tool call and when to stop (up to 15 rounds); approvals use LangGraph `interrupt()` |
| Tools | Portfolio, prices, company profiles, earnings, memory (`agent/tools.py`), write tools that always need approval (`agent/write_tools.py`), banking tools (`agent/money_tools.py`) |
| Subagent | News analyst with its own prompt, tools and loop, returning validated structured output (`agent/subagents/news_analyst.py`) |
| Skills | Brief and deep-dive procedures in `skills/*/SKILL.md`, loaded on demand |
| MCP | FastMCP server for FRED economic data (`mcp_servers/macro_server.py`) via `langchain-mcp-adapters` |
| Tool routing | Before the first step, Jev (TypeSafe's classification model) answers one yes/no per tool group about the user's question, and the model is shown only the likely groups plus a small core; it falls back to every tool on any doubt (`agent/tool_router.py`) |
| Faithfulness | The what-if simulator returns direction words with its numbers (`portfolio/whatif.py`), and a final check rewrites an answer once if it states a direction the simulator contradicts (`agent/direction_check.py`). Both can be switched off for ablations (`agent/features.py`) |
| Permissions | Allow / ask / deny policy (`config/permissions.yaml`, `agent/permissions.py`), enforced before any tool runs. Trading is denied outright. See `docs/permissions.md` |
| Memory | Saved notes the agent can recall, plus conversation history in an encrypted Postgres checkpointer (`agent/checkpoint.py`) |
| Tracing | Every run, model call, tool call and permission decision is recorded per user (`agent/tracing.py`); failures investigated in `docs/failure_log.md` |
| Evals | 37 live-model cases against a fixed fake market (`evals/`), described below |
| Cost control | Per-call pricing (`agent/pricing.py`), daily caps per user and for everyone combined, one run per user at a time |
| Portfolio math | Backdated lots, split handling, price and total return against SPY (`apps/api/portfolio/`) |
| Accounts | SnapTrade brokerage sync (`portfolio/broker_sync.py`) and Plaid banking (`money/`), both read-only |
| Scheduled work | Idempotent jobs for briefs, alerts and account sync (`apps/api/jobs/`), triggered by Cloud Scheduler |
| Web | Next.js 16, Auth.js (Google), a server-side proxy so the browser never talks to the API directly (`apps/web`) |

## Evals
`apps/api/evals` runs the real model against a fake, fixed market, so every case has a known right answer.
Each case records its input, conditions, expected behavior and pass rule (`python -m evals --spec` prints them).

| Set | Cases | What it covers |
|---|---|---|
| Suite | 20 | 7 everyday questions, plus 13 extreme ones: 10-15 step dependent tasks, made-up tickers, off-topic and gibberish prompts, injected outages (FRED, quotes), approval bypass attempts, prompt injection saved in memory |
| Regression | 11 | Earlier failures and long reviews, kept so they stay fixed |
| Experiment | 1 | Wrong-direction wording inside a long answer, for the faithfulness ablation |
| Money | 5 | Banking tools on an owner test account, and a friend's account that must not get them |

```bash
cd apps/api
uv run python -m evals                      # the 20-case suite
uv run python -m evals --all                # all 37
uv run python -m evals --money              # just the banking cases
uv run python -m evals --variant=baseline --repeat=10 direction   # ablation: safeguards off, 10 runs each
uv run python -m evals --all --variant=norouter --repeat=3        # same suite with the Jev tool router off
```
Results (answers, checks, redacted traces) are written to `evals/results/`. In the ablation, with the
simulator's comparisons on, the model stated the return's direction in 10 of 10 long answers, versus 0 of 10
without (it gave the numbers only). No run in either variant stated a direction backwards. Latest full run:
109 of 111 passed (37 cases, 3 runs each, Jev router on). One miss batched a 10-step task into 5 tool
rounds where the check expects 6; the other gave a long answer's numbers without saying "higher". Nothing
was stated wrong.

Tool router, same suite with it on and off (`--variant=norouter`):

| 37 cases × 3 runs | Router off | Router on |
|---|---|---|
| Passed | 111/111 | 109/111 (neither miss needed a hidden tool) |
| Input tokens per answer, median | 11,415 | 7,728 (−32%) |
| Input tokens, whole run | 1.48 M | 1.14 M (−23%) |
| Claude cost, whole run | $0.204 | $0.166 (−19%) |
| Time per answer, median | 3.8 s | 3.9 s (the router call takes about 66 ms) |

The router narrowed all 111 runs, hiding a median of 6 of the 15 tools (18 with banking). Short questions
save the most (30–55%); long tasks save 13–24%, since their history outweighs the tool definitions.

## Security and privacy
- **Invite only.** Sign-in is checked against the invite list on every request, and each email is bound to
  one Google account. Revoking an invite takes effect immediately.
- **Encrypted at rest, per field.** Holdings, notes, profiles, conversations, briefs, alerts, brokerage
  secrets, bank access tokens and transactions are encrypted with AES-GCM before they reach the database,
  bound to their owner, table and row so ciphertext can't be copied between users. Keys live in Google
  Secret Manager.
- **Isolation by construction.** All data access goes through a repository bound to one verified user id;
  tests check users can't read or delete each other's data.
- **Read-only connections.** SnapTrade and Plaid are both asked for read access only. SnapTrade users are
  registered under random ids, and Plaid is limited to the owner's own account.
- **Least privilege.** Separate service accounts for the API, the site, deploys and backups, each with
  only the secrets and permissions it needs.
- **Limits.** 60 requests a minute per user, daily AI spending caps, security headers, no API docs in
  production, and no third-party tracing of user data in production.
- **Backups.** Nightly `pg_dump` to a private bucket, deleted after 30 days; restores are tested.
- **Tool routing sees only the question.** Jev gets the user's current question and up to 3 earlier ones,
  never holdings, notes, bank data or answers. Hiding a tool from the model doesn't change permissions:
  the gate still checks every call.
- What's shared with which service is on the [privacy page](https://foxhood.app/privacy).

## Data sources
Tiingo (split- and dividend-adjusted price history), Finnhub (quotes, company data, news, earnings calendar),
FRED (economic series), SnapTrade (brokerage holdings) and Plaid (bank and card accounts). Market data is
cached in Postgres and shared across users, so each ticker is fetched a few times a day at most. Details and
limits: `docs/data-sources.md`.

## Running it locally

Needs Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 with pnpm, and Postgres 16.

```bash
# API
cd apps/api
cp .env.example .env            # fill in the keys listed below
uv sync
uv run alembic upgrade head
uv run python -m app.cli invite you@gmail.com
uv run uvicorn app.main:app --reload --port 8000

# Site (second terminal)
cd apps/web
cp .env.example .env.local      # Google OAuth client, AUTH_SECRET, API_JWT_SECRET (same as the API's)
pnpm install
pnpm dev                        # http://localhost:3000
```

| Key | Where to get it |
|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com |
| `TIINGO_API_KEY` | tiingo.com (free) |
| `FINNHUB_API_KEY` | finnhub.io (free) |
| `FRED_API_KEY` | fred.stlouisfed.org (free) |
| `FOXHOOD_DATA_KEYS` | generate: `printf 'v1:%s' "$(openssl rand -base64 32)"`, and back it up |
| `API_JWT_SECRET` | generate: `openssl rand -hex 32` |
| `RESEND_API_KEY` | resend.com (optional; without it no email is sent) |
| `SNAPTRADE_CLIENT_ID`, `SNAPTRADE_CONSUMER_KEY` | dashboard.snaptrade.com (optional; brokerage connections) |
| `PLAID_CLIENT_ID`, `PLAID_SECRET`, `PLAID_ENV` | dashboard.plaid.com (optional; use `PLAID_ENV=sandbox` locally) |
| `TYPESAFE_API_KEY` | TypeSafe (optional; without it the tool router is off and the model sees every tool) |

Other admin commands:
```bash
uv run python -m app.cli make-admin you@gmail.com            # after your first sign-in
uv run python -m app.cli seed-demo demo@gmail.com --persona balanced --replace --with-banks
uv run python -m jobs briefs                                  # or: alerts, broker-sync
```

## Tests
```bash
cd apps/api && uv run ruff check . && uv run pytest -q      # 201 tests, fake market data, no network
cd apps/web && pnpm lint && pnpm build
```
CI runs both on every push, against a real Postgres. Manual checks against the real services are in
`apps/api/scripts/`.

## Deploying your own
`infra/setup.sh` (registry, service accounts, secrets), `infra/snaptrade-secrets.sh` and
`infra/plaid-secrets.sh` (account connections), `infra/typesafe-secret.sh` (tool router), `infra/deploy.sh` (build, migrate, deploy),
`infra/github-setup.sh` (deploys from GitHub Actions), `infra/scheduler.sh` and `infra/backup-setup.sh`.
`infra/prod.sh` runs admin commands against production. Roughly $5 a month plus Claude usage, which the
daily caps keep under $15.

## Repo layout
```
apps/api/    FastAPI, the agent, jobs, portfolio math, banking, data sources, database (Alembic migrations)
  evals/     live-model eval suite
  scripts/   manual checks against real services
  tests/     automated tests (pytest)
apps/web/    Next.js site
infra/       Google Cloud setup and deploy scripts
docs/        Data sources, permission policy, failure log
```
