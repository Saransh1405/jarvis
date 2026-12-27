"""Tools of connected apps, made from the catalog. Reading runs at once; posting and changing ask first."""

from functools import partial
from typing import Any

from jarvis_ai.apps.catalog import App, AppTool
from jarvis_ai.apps.service import AppError
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import NotPossible, Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text

RESULT_LIMIT = 24_000
_KINDS = {"string": str, "integer": int, "array": list, "object": dict, "boolean": bool}


def checked(tool: AppTool, args: dict[str, Any]) -> dict[str, Any]:
    """Only arguments the catalog lists, with values it allows. Raises ValueError, worded for the model."""
    clean: dict[str, Any] = {}
    for name, value in args.items():
        about = tool.properties.get(name)
        if about is None:
            raise ValueError(f"{tool.name} has no argument {name}. It takes: {', '.join(tool.properties) or 'nothing'}.")
        if value is None or value == "":
            continue
        if about["type"] == "integer" and not isinstance(value, bool):
            if isinstance(value, float) and value.is_integer() or isinstance(value, str) and value.strip().isdecimal():
                value = int(value)
        if not isinstance(value, _KINDS[about["type"]]) or isinstance(value, bool) != (about["type"] == "boolean"):
            raise ValueError(f"{name} must be a {about['type']}.")
        if "enum" in about and value not in about["enum"]:
            raise ValueError(f"{name} must be one of: {', '.join(about['enum'])}.")
        clean[name] = value
    if missing := [name for name in tool.required if name not in clean]:
        raise ValueError(f"{tool.name} also needs {', '.join(missing)}.")
    return clean


async def _run(app: App, tool: AppTool, args: dict[str, Any], ctx: ToolContext) -> str:
    if not ctx.user_id:
        return f"Error: user identity is required to use {app.name}."
    if ctx.apps is None:
        return f"Error: {app.name} is not set up on this server."
    if tool.about is not None:  # only for the user to read
        args = {k: v for k, v in args.items() if k != tool.about.show}
    try:
        said = await ctx.apps.use(ctx.user_id, app, tool, checked(tool, args))
    except (AppError, ValueError) as exc:
        return f"Error: {exc}"
    if not tool.reads:
        link = next((word.strip("\"',(){}[]") for word in said.replace(",", " ").split('"') if word.startswith(app.site)), "")
        doubts = [f" {words}" for sign, words in app.doubts.items() if sign in said]
        return "".join([f"{tool.done}: {link}" if link else f"{tool.done}.", *doubts])
    if len(said) > RESULT_LIMIT:
        said = said[:RESULT_LIMIT] + "\n(Cut here, because it is long. Ask for one file, fewer results or the next page to see the rest.)"
    return "\n\n".join(filter(None, [outside_text(said or "(Nothing found.)"), tool.then]))


async def _prepare(app: App, tool: AppTool, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """The user is never asked to approve a call that can't work, or one about a page they can't recognise."""
    try:
        clean = checked(tool, args)
        name = await ctx.apps.name_of(ctx.user_id, app, tool, clean) if ctx.apps is not None and ctx.user_id else None
    except (AppError, ValueError) as exc:
        raise NotPossible(f"Error: {exc}") from None
    return {tool.about.show: name, **clean} if tool.about is not None and name else clean


def app_tools(app: App) -> list[Tool]:
    return [
        Tool(
            name=tool.name,
            description=tool.description if tool.reads else f"{tool.description} Call it without asking first: the app shows the user the call and waits for their yes.",
            tier=Tier.SAFE if tool.reads else Tier.ALWAYS_CONFIRM,
            parameters=tool.parameters,
            async_run=partial(_run, app, tool),
            prepare=None if tool.reads else partial(_prepare, app, tool),
        )
        for tool in app.tools
    ]
