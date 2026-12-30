"""Use a website in a real browser. Only background tasks have these."""

from collections.abc import Awaitable, Callable
from typing import Any

from jarvis_ai.browser.providers import BrowserError
from jarvis_ai.browser.service import Work
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text
from jarvis_ai.vault.service import VaultError

VIEW = "Page view\n"
_OLD = f"{VIEW}[An earlier view, removed to save space. Its numbers no longer work.]"


def drop_old_views(messages: list[dict[str, Any]]) -> None:
    """Every turn sends the whole conversation again, so keep only the newest page."""
    views = [m for m in messages if m.get("role") == "tool" and str(m.get("content") or "").startswith(VIEW)]
    for message in views[:-1]:
        message["content"] = _OLD


def _ref(args: dict[str, Any]) -> int:
    try:
        return int(str(args.get("ref")).strip("[] "))
    except ValueError:
        raise BrowserError("ref must be a number shown in [brackets] on the page.") from None


def _work(ctx: ToolContext) -> Work:
    if ctx.browser is None or not ctx.user_id or not ctx.task_id:
        raise BrowserError("The browser only works in background tasks on a server where it is set up.")
    web = ctx.web
    return Work(
        ctx.user_id,
        ctx.task_id,
        ctx.task_text,
        (lambda url: web.knows(ctx.user_id, url)) if web is not None else (lambda _url: False),
    )


def _viewing(action: Callable[[Any, Work, dict[str, Any]], Awaitable[str]]):
    async def run(args: dict[str, Any], ctx: ToolContext) -> str:
        if ctx.check is not None:
            await ctx.check()  # stops here if the user stopped the task or paused the bot
        try:
            said = VIEW + outside_text(await action(ctx.browser, _work(ctx), args))
        except BrowserError as exc:
            said = f"Error: {exc}"
        return said if ctx.vault is None else await ctx.vault.hide(ctx.user_id, ctx.task_id, said)

    return run


async def _open(browser, work: Work, args) -> str:
    url = str(args.get("url") or "").strip()
    if not url:
        raise BrowserError("url is required.")
    return await browser.open(work, url)


async def _look(browser, work: Work, args) -> str:
    part = args.get("part")
    return await browser.look(work, part if isinstance(part, int) else 1)


async def _click(browser, work: Work, args) -> str:
    return await browser.click(work, _ref(args), str(args.get("name") or ""))


async def _fill(browser, work: Work, args) -> str:
    fields = args.get("fields")
    if not isinstance(fields, list) or not fields or not all(isinstance(f, dict) for f in fields):
        raise BrowserError("fields must be a list like [{\"ref\": 3, \"name\": \"Email\", \"value\": \"...\"}].")
    entries = [(_ref(f), str(f.get("name") or ""), str(f.get("value") or "")) for f in fields[:40]]
    return await browser.fill(work, entries, args.get("enter") is True)


async def _hand_over(browser, work: Work, args) -> str:
    return await browser.resume(work)


async def _prepare_hand_over(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    return {**await ctx.browser.describe_hand_over(_work(ctx)), "bot_says": str(args.get("why") or "").strip()[:500]}


async def _login(args: dict[str, Any], ctx: ToolContext):
    said = str(args.get("login") or "").strip()
    if ctx.vault is None or not ctx.user_id or not said:
        raise BrowserError("login must be the name of a saved login.")
    try:
        item = await ctx.vault.find(ctx.user_id, ctx.bot_scope, "login", said)
    except VaultError as exc:
        raise BrowserError(str(exc)) from None
    if args.get("website") and args["website"] != item.host:  # what the user said yes to
        raise BrowserError("That login was changed after the user said yes, so nothing was filled in. Ask again.")
    return item


async def _prepare_sign_in(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """The website is the one saved with the login, whatever the bot says."""
    item = await _login({"login": args.get("login")}, ctx)
    return {"login": item.name, "website": item.host, "bot_says": str(args.get("why") or "").strip()[:500]}


async def _sign_in(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.check is not None:
        await ctx.check()
    try:
        return VIEW + outside_text(await ctx.browser.sign_in(_work(ctx), await _login(args, ctx)))
    except BrowserError as exc:
        return f"Error: {exc}"


async def _submit(browser, work: Work, args) -> str:
    return await browser.submit(work, _ref(args), args)


async def _prepare_submit(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """The bot only says why. What will be pressed and sent is read from the page itself."""
    ref = _ref(args)
    # Shown to the user, and checked again after their yes.
    facts = await ctx.browser.describe_submit(_work(ctx), ref, str(args.get("name") or ""))
    return {"ref": ref, **facts, "bot_says": str(args.get("why") or "").strip()[:500]}


def _tool(name: str, description: str, action, properties: dict, required: list[str], **more) -> Tool:
    return Tool(
        name=name,
        description=description,
        tier=more.pop("tier", Tier.SAFE),
        parameters={"type": "object", "properties": properties, "required": required},
        async_run=_viewing(action),
        interactive=True,
        **more,
    )


_REF = {"type": "integer", "description": "The number in [brackets] on the latest page view."}
_NAME = {"type": "string", "description": "Its text or label on the page, to check the number is right."}


def browser_tools() -> list[Tool]:
    return [
        _tool(
            "browser_open",
            "Open a website in a real browser and see the page. Use the site’s front page, or a full address the "
            "user gave or a web search returned.",
            _open,
            {"url": {"type": "string"}},
            ["url"],
        ),
        _tool(
            "browser_look",
            "See the current page again, or another part of a long page.",
            _look,
            {"part": {"type": "integer", "description": "Which part of a long page. Starts at 1."}},
            [],
        ),
        _tool("browser_click", "Press a link, button or option on the page.", _click,
              {"ref": _REF, "name": _NAME}, ["ref", "name"]),
        _tool(
            "browser_fill",
            "Fill in one or more fields at once, replacing what is there. Dropdowns take an option’s text; checkboxes "
            "and radio buttons take yes or no. If a field shows a list of suggestions, fill it alone, then press one.",
            _fill,
            {
                "fields": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"ref": _REF, "name": _NAME, "value": {"type": "string"}},
                        "required": ["ref", "name", "value"],
                    },
                },
                "enter": {"type": "boolean", "description": "Press Enter afterwards. Search boxes only."},
            },
            ["fields"],
        ),
        _tool(
            "browser_submit",
            "Press a button that sends, buys, books, saves or agrees to something. The user is asked first and sees "
            "the button and everything filled in, so fill in the form completely before this. Look at the page first: anything the request asks for must be on it.",
            _submit,
            {"ref": _REF, "name": _NAME, "why": {"type": "string", "description": "One sentence: what this does and any cost."}},
            ["ref", "name", "why"],
            tier=Tier.ALWAYS_CONFIRM,
            prepare=_prepare_submit,
        ),
        Tool(
            name="browser_sign_in",
            description="Sign in to a website with one of the user's saved logins. Opens the sign-in page if needed, fills it in and sends it. You never see the password.",
            tier=Tier.CONFIRM_REQUIRED,
            parameters={
                "type": "object",
                "properties": {
                    "login": {"type": "string", "description": "The saved login's name, exactly as listed."},
                    "why": {"type": "string", "description": "One sentence for the user: what you need to do there."},
                },
                "required": ["login", "why"],
            },
            async_run=_sign_in,
            interactive=True,
            prepare=_prepare_sign_in,
        ),
        _tool(
            "browser_hand_over",
            "Let the user do a part only they may do in this browser: log in, enter a code, pay, or prove they are "
            "human. You carry on from the same page afterwards.",
            _hand_over,
            {"why": {"type": "string", "description": "One sentence for the user: what to do, e.g. Log in to your account."}},
            ["why"],
            tier=Tier.ALWAYS_CONFIRM,
            prepare=_prepare_hand_over,
        ),
    ]
