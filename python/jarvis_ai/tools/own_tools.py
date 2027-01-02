"""Use an app the user added. Three fixed tools, so what an app calls its own tools never becomes a tool of ours."""

import json
from typing import Any

from jarvis_ai.apps.service import AppError
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import NotPossible, Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text

RESULT_LIMIT = 24_000
OWN_TOOLS = ("own_app_tools", "own_look", "own_change")


def _cut(text: str) -> str:
    return text if len(text) <= RESULT_LIMIT else text[:RESULT_LIMIT] + "\n(Cut here, because it is long.)"


def _arguments(args: dict[str, Any]) -> dict[str, Any]:
    given = args.get("arguments") or {}
    if isinstance(given, str):
        try:
            given = json.loads(given)
        except ValueError:
            given = None
    if not isinstance(given, dict):
        raise AppError("arguments must be an object.")
    return given


def _service(ctx: ToolContext):
    if ctx.own is None or not ctx.user_id:
        raise AppError("Adding apps isn’t set up on this server.")
    return ctx.own


async def _describe(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        said = await _service(ctx).describe(ctx.user_id, ctx.bot_scope, args.get("app"))
    except AppError as exc:
        return f"Error: {exc}"
    return outside_text(_cut(said))


async def _call(args: dict[str, Any], ctx: ToolContext, *, change: bool) -> str:
    if ctx.check is not None:
        await ctx.check()
    try:
        own = _service(ctx)
        row, tool = await own.ready(ctx.user_id, ctx.bot_scope, args.get("app"), args.get("tool"), change=change)
        if change and args.get("version") not in (None, tool["version"]):
            raise AppError(f"{row.name} changed {tool['name']} after you were asked, so nothing was done.")
        said = await own.use(row, tool["name"], _arguments(args), change=change)
    except AppError as exc:
        return f"Error: {exc}"
    return outside_text(_cut(said or "(Nothing came back.)"))


async def _look(args: dict[str, Any], ctx: ToolContext) -> str:
    return await _call(args, ctx, change=False)


async def _change(args: dict[str, Any], ctx: ToolContext) -> str:
    return await _call(args, ctx, change=True)


async def _prepare(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Everything that will be sent, and where."""
    try:
        row, tool = await _service(ctx).ready(ctx.user_id, ctx.bot_scope, args.get("app"), args.get("tool"), change=True)
        arguments = _arguments(args)
    except AppError as exc:
        raise NotPossible(f"Error: {exc}") from None
    return {"app": row.name, "tool": tool["name"], "address": row.url, "arguments": arguments, "version": tool["version"]}


_APP = {"type": "string", "description": "The app's name, as listed."}
_TOOL = {"type": "string", "description": "The tool's name, as listed."}
_ARGS = {"type": "object", "description": "What the tool takes, as own_app_tools shows it."}
_CALL = {"type": "object", "properties": {"app": _APP, "tool": _TOOL, "arguments": _ARGS}, "required": ["app", "tool"]}


def own_tools() -> list[Tool]:
    return [
        Tool(name="own_app_tools", description="See what the tools of an app the user added do, and what they take.", tier=Tier.SAFE,
             parameters={"type": "object", "properties": {"app": _APP}, "required": ["app"]}, async_run=_describe),
        Tool(name="own_look", description="Use a tool that only looks things up, in an app the user added.", tier=Tier.SAFE,
             parameters=_CALL, async_run=_look),
        Tool(name="own_change", description="Use a tool that changes something, in an app the user added. The user is asked first and sees everything that is sent.",
             tier=Tier.ALWAYS_CONFIRM, parameters=_CALL, async_run=_change, prepare=_prepare),
    ]
