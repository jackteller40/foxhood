"""Switches for the answer-faithfulness safeguards, read at call time so the evals can compare them.

Both default to on. Set FOXHOOD_WHATIF_COMPARISONS=0 or FOXHOOD_DIRECTION_CHECK=0 to turn one off
(the eval runner does this for its ablation: `python -m evals --variant baseline`)."""
from __future__ import annotations

import os

WHATIF_COMPARISONS = "WHATIF_COMPARISONS"   # the simulator states each before/after direction in words
DIRECTION_CHECK = "DIRECTION_CHECK"         # code check: an answer can't reverse a direction the simulator gave


def enabled(name: str) -> bool:
    return os.getenv(f"FOXHOOD_{name}", "1").strip().lower() not in ("0", "false", "off", "no")
