"""Look up what this bot found in earlier tasks."""

from typing import Any

from jarvis_ai.findings import about
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text

LIMIT = 15


async def _run(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.findings is None or not ctx.user_id:
        return "Error: findings are not set up."
    query = str(args.get("query") or "").strip()
    rows = await ctx.findings.recent(ctx.user_id, ctx.bot_scope)
    rows = about(rows, query, LIMIT) if query else rows[:LIMIT]
    if not rows:
        return "Nothing found about that in earlier tasks."
    return outside_text("\n".join(f"- Told on {f.created_at:%Y-%m-%d}: {f.text} {f.url}".rstrip() for f in rows))


def past_findings_tool() -> Tool:
    return Tool(
        name="past_findings",
        description="Look up what you found and told the user in earlier research tasks and routines.",
        tier=Tier.SAFE,
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string", "description": "What to look for. Empty for the newest."}},
        },
        async_run=_run,
    )
