"""Search the web and read pages. Searches count toward the user's daily limit."""

from typing import Any

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.memory.recall import NEAR_ME
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text
from jarvis_ai.web.search import RECENT, WebError

PAGE_LINKS = "Links on this page you can open:"
# Search engines take "me" to be this server, which is in another country.
_WHERE = (
    "Error: search can't tell where the user is. Search again with their area and city instead of 'near me'. "
    "If you don't know them, look with search_memory, and if they aren't there, say you need the user's area."
)
_OFF = "Error: web search is not set up on this server."


async def _web_search(args: dict[str, Any], ctx: ToolContext) -> str:
    query = " ".join(str(args.get("query") or "").split())[:400]
    if not query:
        return "Error: query is required."
    if NEAR_ME.search(query):
        return _WHERE
    recent = args.get("recent") if args.get("recent") in RECENT else None
    if ctx.web is None:
        return _OFF
    try:
        ticket = await ctx.billing.take(ctx.user_id, "search") if ctx.billing is not None else None
    except PlanLimitError as exc:
        return f"Error: {exc}"
    try:
        results = await ctx.web.search(ctx.user_id, query, **({"recent": recent} if recent else {}))
    except WebError as exc:
        if ticket is not None:
            await ctx.billing.give_back(ticket)
        return f"Error: {exc}"
    if not results:
        return "No results. Try different words."
    return outside_text(
        "\n\n".join(
            f"{i}. {r.title}{f' ({r.date})' if r.date else ''}\n{r.url}\n{r.snippet}".rstrip()
            for i, r in enumerate(results, 1)
        )
    )


async def _read_page(args: dict[str, Any], ctx: ToolContext) -> str:
    url = str(args.get("url") or "").strip()
    if not url:
        return "Error: url is required."
    if ctx.web is None:
        return _OFF
    links: list[tuple[str, str]] = []
    try:
        if ctx.follow_links:
            title, text, links = await ctx.web.read_with_links(ctx.user_id, url)
        else:
            title, text = await ctx.web.read(ctx.user_id, url)
    except WebError as exc:
        return f"Error: {exc}"
    if links:
        text += f"\n\n{PAGE_LINKS}\n" + "\n".join(f"- {label}: {link}" for label, link in links)
    return outside_text(f"{title}\n{url}\n\n{text}".lstrip())


def web_tools() -> list[Tool]:
    return [
        Tool(
            name="web_search",
            description=(
                "Search the web for current information. Returns titles, addresses and short previews. "
                "Add the place or date to the query when it matters; 'near me' does not work."
            ),
            tier=Tier.SAFE,
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string", "description": "What to search for."},
                    "recent": {"type": "string", "enum": [*RECENT, "any"], "description": "Only pages from the last day, week, month or year. any = older ones too."},
                },
                "required": ["query"],
            },
            async_run=_web_search,
        ),
        Tool(
            name="read_page",
            description="Read a web page. Only addresses from web_search or links on pages you read, or ones the user wrote.",
            tier=Tier.SAFE,
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string", "description": "The full address, exactly as given."}},
                "required": ["url"],
            },
            async_run=_read_page,
        ),
    ]
