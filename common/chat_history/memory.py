"""Hard limits for prompt memory assembled from persisted conversations."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any


def estimate_tokens(value: Any) -> int:
    """Conservative tokenizer-independent estimate used as a hard fallback."""
    if isinstance(value, str):
        text = value
    else:
        text = str(value)
    return max(1, math.ceil(len(text.encode("utf-8")) / 4))


def bound_turns(
    turns: Sequence[Mapping[str, Any]],
    *,
    max_turns: int,
    token_budget: int,
) -> list[dict[str, Any]]:
    """Keep the newest complete turns within both limits."""
    selected: list[dict[str, Any]] = []
    used = 0
    for turn in reversed(turns):
        cost = estimate_tokens(turn.get("query", "")) + estimate_tokens(
            turn.get("response", "")
        )
        if selected and used + cost > token_budget:
            break
        if not selected and cost > token_budget:
            # A single oversized historical turn is excluded; the current
            # request remains available to the model.
            break
        selected.append(dict(turn))
        used += cost
        if len(selected) >= max_turns:
            break
    selected.reverse()
    return selected
