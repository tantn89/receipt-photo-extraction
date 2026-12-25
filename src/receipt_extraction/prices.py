"""Model prices for cost per document, with where each number comes from.

Only prices that could be checked are listed. gpt-6-luna is not: its runs report tokens only.
"""

from __future__ import annotations

# model: (USD per 1M input tokens, USD per 1M output tokens, source)
PRICES: dict[str, tuple[float, float, str]] = {
    "gpt-4.1-mini": (0.40, 1.60, "OpenAI list price, as of 2026-12-25"),
}


def cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float | None:
    if model not in PRICES:
        return None
    per_in, per_out, _ = PRICES[model]
    return round((prompt_tokens * per_in + completion_tokens * per_out) / 1_000_000, 6)
