"""Tools of connected apps, made from the catalog. Reading runs at once; posting and changing ask first."""

import re
from functools import partial
from typing import Any
from urllib.parse import urlparse

from jarvis_ai.apps.catalog import App, AppTool
from jarvis_ai.apps.service import AppError, read_value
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
    shown = {about.show for about in tool.about}  # only for the user to read
    args = {k: v for k, v in args.items() if k not in shown}
    try:
        said = await ctx.apps.use(ctx.user_id, app, tool, checked(tool, args))
    except (AppError, ValueError) as exc:
        return f"Error: {exc}"
    if not tool.reads:
        found = re.search(re.escape(app.site) + r"[^\s\"'<>(){}\[\],]*", said)
        what = ": ".join(filter(None, [str(read_value(said, tool.key) or "") if tool.key else "", found[0] if found else ""]))
        doubts = [f" {words}" for sign, words in app.doubts.items() if sign in said]
        return "".join([f"{tool.done}: {what}" if what else f"{tool.done}.", *doubts])
    if len(said) > RESULT_LIMIT:
        said = said[:RESULT_LIMIT] + "\n(Cut here, because it is long. Ask for one file, fewer results or the next page to see the rest.)"
    return "\n\n".join(filter(None, [outside_text(said or "(Nothing found.)"), tool.then]))


async def _prepare(app: App, tool: AppTool, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """The user is never asked to approve a call that can't work, or one about a page they can't recognise."""
    try:
        clean = checked(tool, args)
        names = await ctx.apps.names(ctx.user_id, app, tool, clean) if ctx.apps is not None and ctx.user_id else {}
    except (AppError, ValueError) as exc:
        raise NotPossible(f"Error: {exc}") from None
    return {**names, **clean}


# ---------- opening an app in the main chat ----------
# It can reach every connected app, and sending all their tools with each message is slow, costly and makes a small model pick the wrong one.
# Bots the user made have only the apps picked for their job, so theirs are always open.

OPEN_APP = "open_app"
_RECENT = 3  # the user's messages in which an app stays open after it was named or used


def _open_app(args: dict[str, Any], ctx: ToolContext) -> str:
    brief = ctx.apps_to_open.get(str(args.get("app") or "").lower())
    if brief is None:
        return f"Error: that app isn't connected. {'Connected: ' + ', '.join(ctx.apps_to_open) + '.' if ctx.apps_to_open else 'The user can connect it in Apps.'}"
    return f"{brief.app.name} is open and its tools are ready. {brief.text}"


def open_app_tool(apps: tuple[App, ...]) -> Tool:
    return Tool(
        name=OPEN_APP,
        description="Get the tools of one of the user's connected apps, to look something up or do something there. Then use them to do what the user asked.",
        tier=Tier.SAFE,
        parameters={
            "type": "object",
            "properties": {"app": {"type": "string", "enum": [app.id for app in apps]}},
            "required": ["app"],
        },
        run=_open_app,
    )


def _open(ctx: ToolContext, messages: list[dict[str, Any]]) -> set[str]:
    """Apps the user named, or that were opened or used, in the last few messages."""
    asked = [i for i, m in enumerate(messages) if m.get("role") == "user" and not m.get("from_bot")]
    recent = messages[asked[-_RECENT] if len(asked) >= _RECENT else 0 :]
    said = "\n".join(str(m.get("content") or "") for m in recent if m.get("role") == "user" and not m.get("from_bot"))
    calls = [c["function"] for m in recent for c in m.get("tool_calls") or ()]
    used = {c["name"] for c in calls}
    opened = " ".join(c["arguments"] for c in calls if c["name"] == OPEN_APP).lower()
    return {
        id
        for id, brief in ctx.apps_to_open.items()
        if re.search(brief.app.mentioned, said) or urlparse(brief.app.site).netloc in said
        or f'"{id}"' in opened or not used.isdisjoint(t.name for t in brief.app.tools)
    }


def waiting(ctx: ToolContext, messages: list[dict[str, Any]]) -> frozenset[str]:
    """Tools to leave out of the next call to the model."""
    closed = ctx.apps_to_open.keys() - _open(ctx, messages)
    return frozenset(t.name for id in closed for t in ctx.apps_to_open[id].app.tools) | (frozenset() if closed else {OPEN_APP})


def apps_prompt(ctx: ToolContext, messages: list[dict[str, Any]]) -> str:
    opened = _open(ctx, messages)
    closed = [f"- {id}: {brief.app.name}. {brief.app.about}." for id, brief in ctx.apps_to_open.items() if id not in opened]
    return "\n\n".join(filter(None, [
        *(ctx.apps_to_open[id].text for id in ctx.apps_to_open if id in opened),
        "The user has connected these apps. When a request needs one, call open_app first, and never say you can't reach it:\n" + "\n".join(closed) if closed else "",
        ctx.apps_prompt,
    ]))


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
