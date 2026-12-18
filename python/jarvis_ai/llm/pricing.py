"""USD prices per 1M tokens, used to cost each metered call.

Add a model here before relying on its cost. Unlisted models are still metered,
with an unknown (NULL) cost. Names must match LLM_MODEL exactly: dated snapshots
can be priced differently from their alias.
"""

from dataclasses import dataclass
from decimal import Decimal

from jarvis_ai.llm.usage import TokenUsage

_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class ModelPrice:
    input: Decimal
    output: Decimal = Decimal(0)
    # None means the vendor has no separate rate, so the input rate applies.
    cached_input: Decimal | None = None
    cache_write: Decimal | None = None


# Source: developers.openai.com model and pricing pages, checked 2026-12-17.
PRICES: dict[str, ModelPrice] = {
    "gpt-4o-mini": ModelPrice(Decimal("0.15"), Decimal("0.60"), Decimal("0.075")),
    "gpt-4o": ModelPrice(Decimal("2.50"), Decimal("10.00"), Decimal("1.25")),
    # The model page shows this figure under a batch label; confirm against your bill.
    "text-embedding-3-small": ModelPrice(Decimal("0.02")),
}


def cost_usd(model: str, usage: TokenUsage) -> Decimal | None:
    price = PRICES.get(model)
    if price is None:
        return None
    cached_rate = price.input if price.cached_input is None else price.cached_input
    write_rate = price.input if price.cache_write is None else price.cache_write
    fresh = max(usage.input_tokens - usage.cached_tokens - usage.cache_write_tokens, 0)
    total = (
        fresh * price.input
        + usage.cached_tokens * cached_rate
        + usage.cache_write_tokens * write_rate
        + usage.output_tokens * price.output
    )
    return total / _MILLION
