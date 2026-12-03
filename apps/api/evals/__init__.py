"""Agent evals: real Claude, fixed fake market data, checks on what it did and said.

    uv run python -m evals                    # the 20-case suite: 7 normal + 13 extreme (2+ per category)
    uv run python -m evals --spec             # print every case's input, conditions, expected, pass rule
    uv run python -m evals long hallucination # only cases whose name or category contains these words
    uv run python -m evals --regression       # the older regression cases
    uv run python -m evals --all              # everything
    uv run python -m evals direction --repeat=10 --variant=baseline   # repeat one case with safeguards off
                                              # variants: full (default), baseline, comparisons, check

Results (answers, per-check pass/fail, run IDs and the redacted trace of each run) are saved to
evals/results/. Runs against a separate local database (foxhood_eval), never the dev or production
one. Cases marked MCP start the real FRED MCP server. Not part of CI, so it never spends money by accident."""
