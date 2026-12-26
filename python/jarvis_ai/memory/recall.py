"""What the user told us that matters for a request, for chats and background tasks alike."""

from __future__ import annotations

import re
from typing import Any

from jarvis_ai.memory.rank import cap_memories, render_memory_block

NEAR_ME = re.compile(r"\b(?:near(?:by|est|er)?|close(?:st)?|around)(?: to)? (?:me|us|my (?:location|area|place|home|house))\b", re.IGNORECASE)
_LOCAL = re.compile(NEAR_ME.pattern + r"|\b(?:nearby|nearest|closest|around here|near here|in my (?:area|city|town|neighbou?rhood))\b", re.IGNORECASE)
_WHERE = "Where I live: my home area, address and city"  # "near me" is worded nothing like "I live in ..."
_WHERE_LIMIT = 6


async def recall(memory: Any, user_id: str | None, request: str, previous: str = "") -> list[Any]:
    """Facts for the prompt. For something near the user, where they live comes first."""
    retrieve = getattr(memory, "retrieve_for_prompt", None)
    if retrieve is None or not user_id:
        return []
    facts = await retrieve(user_id, request, previous=previous)
    if _LOCAL.search(request):
        facts = [*await retrieve(user_id, _WHERE, limit=_WHERE_LIMIT), *facts]
    return cap_memories(list({fact.id: fact for fact in facts}.values()))


async def memory_block(memory: Any, user_id: str | None, request: str) -> str:
    """The same as text, or ""."""
    facts = await recall(memory, user_id, request)
    return render_memory_block(facts) if facts else ""
