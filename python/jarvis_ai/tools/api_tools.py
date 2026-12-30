"""Use a service with an API key the user saved. The model never sees the key."""

from typing import Any

from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import NotPossible, Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text
from jarvis_ai.vault import requests
from jarvis_ai.vault.service import VaultError


async def _item(args: dict[str, Any], method: str, ctx: ToolContext):
    if ctx.vault is None or not ctx.user_id:
        raise VaultError("API keys aren’t set up on this server.")
    host, _ = requests.check(ctx.vault, method, args.get("url"), args.get("params"), args.get("body"))
    return await ctx.vault.find(ctx.user_id, ctx.bot_scope, "key", str(args.get("key") or ""), host=host)


async def _call(args: dict[str, Any], method: str, ctx: ToolContext) -> str:
    if ctx.check is not None:
        await ctx.check()
    try:
        item = await _item(args, method, ctx)
        answer = await requests.call(ctx.vault, item, method, args.get("url"), args.get("params"), args.get("body"), task_id=ctx.task_id)
    except VaultError as exc:
        return f"Error: {exc}"
    return outside_text(answer)


async def _get(args: dict[str, Any], ctx: ToolContext) -> str:
    return await _call(args, "GET", ctx)


async def _send(args: dict[str, Any], ctx: ToolContext) -> str:
    return await _call(args, str(args.get("method") or "").upper(), ctx)


async def _prepare_send(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Everything that will be sent, except the key itself."""
    method = str(args.get("method") or "").upper()
    if method not in requests.CHANGES:
        raise NotPossible(f"Error: method must be one of: {', '.join(requests.CHANGES)}. To read, use api_get.")
    try:
        item = await _item(args, method, ctx)
    except VaultError as exc:
        raise NotPossible(f"Error: {exc}") from None
    shown = {"key": item.name, "method": method, "url": str(args["url"]).strip(), "params": args.get("params"), "body": args.get("body")}
    return {**{k: v for k, v in shown.items() if v is not None}, "bot_says": str(args.get("why") or "").strip()[:500]}


_URL = {"type": "string", "description": "The full address from the service's documentation, starting with https."}
_PARAMS = {"type": "object", "description": "What goes after the ? in the address. Leave the key out."}
_KEY = {"type": "string", "description": "The saved key's name. Only needed when there are several for one service."}


def api_tools() -> list[Tool]:
    return [
        Tool(
            name="api_get",
            description="Read from a service's API with the user's saved key for it. Our server adds the key.",
            tier=Tier.SAFE,
            parameters={"type": "object", "properties": {"url": _URL, "params": _PARAMS, "key": _KEY}, "required": ["url"]},
            async_run=_get,
        ),
        Tool(
            name="api_send",
            description="Create, change or delete something through a service's API with the user's saved key for it. The user is asked first and sees everything that is sent.",
            tier=Tier.ALWAYS_CONFIRM,
            parameters={
                "type": "object",
                "properties": {
                    "method": {"type": "string", "enum": list(requests.CHANGES)},
                    "url": _URL,
                    "params": _PARAMS,
                    "body": {"type": "object", "description": "The JSON to send."},
                    "key": _KEY,
                    "why": {"type": "string", "description": "One sentence for the user: what this does and any cost."},
                },
                "required": ["method", "url", "why"],
            },
            async_run=_send,
            prepare=_prepare_send,
        ),
    ]
