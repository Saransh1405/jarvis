from typing import Any

from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import NotPossible, Tool
from jarvis_ai.tools.context import ToolContext


async def _run_forget_memory(args: dict[str, Any], ctx: ToolContext) -> str:
    if not ctx.user_id:
        return "Error: user identity is required to forget a memory."
    if ctx.memory is None:
        return "Error: memory store is not configured."

    memory_id = str(args.get("memory_id") or "").strip()
    query = str(args.get("query") or "").strip()
    if memory_id:
        row = await ctx.memory.get(ctx.user_id, memory_id)
        if row is None:
            return "I couldn't find that memory."
        await ctx.memory.delete(ctx.user_id, memory_id)
        return f"Forgot: {row.content}"
    if not query:
        return "Error: say which memory to forget."

    matches = await _matches(ctx, query)
    if not matches:
        return "I couldn't find a matching memory."
    forgotten: list[str] = []
    for match in matches:
        await ctx.memory.delete(ctx.user_id, match.id)
        forgotten.append(match.content)
    lines = "\n".join(f"- {content}" for content in forgotten)
    return f"Forgot:\n{lines}"


async def _matches(ctx: ToolContext, query: str) -> list[Any]:
    finder = getattr(ctx.memory, "search_for_forget", None) or ctx.memory.search
    return await finder(ctx.user_id, query, limit=5)


async def _name_them(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """What would be deleted, for the user and for the second look."""
    memory_id, query = str(args.get("memory_id") or "").strip(), str(args.get("query") or "").strip()
    if not ctx.user_id or ctx.memory is None or not (memory_id or query):
        return args
    if memory_id:
        found = [row] if (row := await ctx.memory.get(ctx.user_id, memory_id)) is not None else []
    else:
        found = await _matches(ctx, query)
    if not found:
        raise NotPossible("I couldn't find a matching memory.")
    return {**args, "will_forget": "\n".join(row.content for row in found)}


def forget_memory_tool() -> Tool:
    return Tool(
        name="forget_memory",
        description=(
            "Delete memories that match a query or a specific memory id. "
            "The app asks the user first when that is needed. The arguments must name what will be deleted."
        ),
        tier=Tier.CONFIRM_REQUIRED,
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Text to match against stored memories.",
                },
                "memory_id": {
                    "type": "string",
                    "description": "Exact memory id to delete.",
                },
            },
        },
        async_run=_run_forget_memory,
        prepare=_name_them,
    )
