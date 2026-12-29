"""USD prices per 1M tokens, used to cost each metered call.

Add a model here before relying on its cost. Unlisted models are still metered,
with an unknown (NULL) cost. Names must match LLM_MODEL exactly: dated snapshots
can be priced differently from their alias.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from jarvis_ai.llm.usage import TokenUsage

_MILLION = Decimal(1_000_000)
LONG_PROMPT = 200_000  # tokens; some models charge more for the whole call above this


@dataclass(frozen=True)
class ModelPrice:
    input: Decimal
    output: Decimal = Decimal(0)
    # None means the vendor has no separate rate, so the input rate applies.
    cached_input: Decimal | None = None
    cache_write: Decimal | None = None
    long_prompt: "ModelPrice | None" = None
    image_output: Decimal | None = None  # of output tokens that are a picture or a video


# Source: developers.openai.com model and pricing pages, checked 2026-12-17.
PRICES: dict[str, ModelPrice] = {
    "gpt-4o-mini": ModelPrice(Decimal("0.15"), Decimal("0.60"), Decimal("0.075")),
    "gpt-4o": ModelPrice(Decimal("2.50"), Decimal("10.00"), Decimal("1.25")),
    # The model page shows this figure under a batch label; confirm against your bill.
    "text-embedding-3-small": ModelPrice(Decimal("0.02")),
    # Source: aistudio.google.com/docs/pricing, Standard paid tier, checked 2026-12-25.
    # Calls on Google's free tier are costed the same, so limits don't change when billing is turned on.
    "gemini-4-carbon": ModelPrice(Decimal("4.00"), Decimal("20.00"), Decimal("0.20")),
    "gemini-4-neon": ModelPrice(Decimal("3.00"), Decimal("15.00"), Decimal("0.15")),
    "gemini-helium": ModelPrice(Decimal("1.50"), Decimal("7.50"), Decimal("0.075")),
    "gemini-4-hydrogen": ModelPrice(Decimal("1.50"), Decimal("7.50"), Decimal("0.075")),
    "gemini-3.8-flash": ModelPrice(Decimal("0.75"), Decimal("3.75"), Decimal("0.075")),
    "gemini-3.6-flash": ModelPrice(Decimal("0.75"), Decimal("3.75"), Decimal("0.075")),
    "gemini-3.5-flash-lite": ModelPrice(Decimal("0.30"), Decimal("2.50"), Decimal("0.03")),
    "gemini-3.1-flash-lite": ModelPrice(Decimal("0.25"), Decimal("1.50"), Decimal("0.025")),
    "gemini-3.1-pro-preview": ModelPrice(
        Decimal("2.00"), Decimal("12.00"), Decimal("0.20"),
        long_prompt=ModelPrice(Decimal("4.00"), Decimal("18.00"), Decimal("0.40")),
    ),
    "gemini-3-flash-preview": ModelPrice(Decimal("0.50"), Decimal("3.00"), Decimal("0.05")),
    "gemini-2.5-flash-lite": ModelPrice(Decimal("0.10"), Decimal("0.40"), Decimal("0.01")),
    # Pictures. One at 1K is 1,120 tokens, so about $0.034. Checked 2026-12-29.
    "gemini-nano-banana-3": ModelPrice(Decimal("1.50"), Decimal("7.50"), image_output=Decimal("30.00")),
    # Recordings, about $0.0032 a minute. Checked 2026-12-30.
    "gemini-transcribe-1": ModelPrice(Decimal("1.25"), Decimal("7.50")),
    # Videos, about $0.07 a second at 720p. Checked 2026-12-30.
    "gemini-omni-1.2-flash": ModelPrice(Decimal("1.50"), Decimal("9.00"), image_output=Decimal("12.00")),
}

# Announced price changes: model -> (from when, new price).
_NEW_YEAR = datetime(2027, 1, 1, tzinfo=timezone.utc)
_FLASH_2027 = ModelPrice(Decimal("1.50"), Decimal("7.50"), Decimal("0.15"))
CHANGES: dict[str, tuple[datetime, ModelPrice]] = {
    "gemini-3.8-flash": (_NEW_YEAR, _FLASH_2027),
    "gemini-3.6-flash": (_NEW_YEAR, _FLASH_2027),
}


def price_for(model: str, now: datetime | None = None) -> ModelPrice | None:
    change = CHANGES.get(model)
    if change is not None and (now or datetime.now(timezone.utc)) >= change[0]:
        return change[1]
    return PRICES.get(model)


def cost_usd(model: str, usage: TokenUsage, now: datetime | None = None) -> Decimal | None:
    price = price_for(model, now)
    if price is None:
        return None
    if price.long_prompt is not None and usage.input_tokens > LONG_PROMPT:
        price = price.long_prompt
    cached_rate = price.input if price.cached_input is None else price.cached_input
    write_rate = price.input if price.cache_write is None else price.cache_write
    fresh = max(usage.input_tokens - usage.cached_tokens - usage.cache_write_tokens, 0)
    total = (
        fresh * price.input
        + usage.cached_tokens * cached_rate
        + usage.cache_write_tokens * write_rate
        + (usage.output_tokens - usage.image_tokens) * price.output
        + usage.image_tokens * (price.output if price.image_output is None else price.image_output)
    )
    return total / _MILLION
