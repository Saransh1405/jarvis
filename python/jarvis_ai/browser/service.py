"""One cloud browser per user, lent to one task at a time.

Tasks run in the job worker and approvals can come through the API, so nothing important lives in
memory: the open session is in the database, and any process can connect to it again.
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page, async_playwright

from jarvis_ai.browser.guard import URLS, check_address, looks_like_card, needs_ok, same
from jarvis_ai.browser.providers import BrowserError
from jarvis_ai.browser.store import BrowserSession

logger = logging.getLogger(__name__)

SESSION_SECONDS = 20 * 60  # one session at most; a task can open another
IDLE_SECONDS = 10 * 60  # how long it stays open while waiting for the user's OK
MIN_SECONDS = 60
VIEW_CHARS = 6000
MAX_FRAMES = 6
_JS = (Path(__file__).parent / "page.js").read_text()
_GONE = "That number isn’t on the page any more. Use browser_look to see the page as it is now."
_CLOSED = "The browser isn’t open, or it closed after its time limit. Use browser_open to start again."


@dataclass(frozen=True)
class Work:
    """The task a browser action belongs to."""

    user_id: str
    task_id: str
    text: str = ""  # what the user wrote; addresses in it may be opened
    known: Callable[[str], bool] = lambda _url: False  # addresses from web searches


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Browsers:
    def __init__(self, store, provider, billing=None, *, private_ok: bool = False) -> None:
        self._store = store
        self._provider = provider
        self._billing = billing
        self._private_ok = private_ok
        self._playwright = None
        self._start = asyncio.Lock()
        self._connected: dict[str, object] = {}  # our row id -> Playwright browser

    # ---------- hours ----------

    async def enabled(self, user_id: str) -> bool:
        return self._billing is None or await self._billing.browser_seconds(user_id) != 0

    async def used_seconds(self, user_id: str) -> int:
        since = self._billing.month_start() if self._billing is not None else _now() - timedelta(days=30)
        return await self._store.seconds(user_id, since, _now())

    async def _seconds_left(self, user_id: str) -> int:
        limit = await self._billing.browser_seconds(user_id) if self._billing is not None else None
        if limit is None:
            return SESSION_SECONDS
        if limit == 0:
            raise BrowserError("Using a browser is part of the Pro plan. The user can change plan in Settings, Plans.")
        left = limit - await self.used_seconds(user_id)
        if left < MIN_SECONDS:
            raise BrowserError(
                f"The user has used all {limit // 3600} browser hours for this month. They get more on the 1st."
            )
        return min(left, SESSION_SECONDS)

    # ---------- open and close ----------

    async def open(self, work: Work, url: str) -> str:
        known = same(url) in {same(u.rstrip(".,;:!?")) for u in URLS.findall(work.text)} or work.known(url)
        url = check_address(url, known=known, private_ok=self._private_ok)
        row = await self._store.for_task(work.task_id, _now())
        page = await self._page(row) if row else None
        if page is None:
            page = await self._page(await self._begin(work))
            if page is None:
                raise BrowserError("The browser couldn’t start. Try again in a few minutes.")
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        except PlaywrightError as exc:
            logger.info("page did not open: %s", type(exc).__name__)
            raise BrowserError("That page didn’t load. The site may be down or may block automated browsers.") from None
        await self._settle(page)
        view = await self._view(page)
        if response is not None and response.status in (401, 403, 429):
            view = f"The site answered with error {response.status}, so it may be blocking automated browsers.\n{view}"
        return view

    async def _begin(self, work: Work) -> BrowserSession:
        seconds = await self._seconds_left(work.user_id)
        now = _now()
        row = await self._store.reserve(work.user_id, work.task_id, now, now + timedelta(seconds=seconds))
        if row is None:
            raise BrowserError("The user’s browser is busy with another task. Stop here and say so.")
        try:
            remote = await self._provider.start(seconds, IDLE_SECONDS)
        except BaseException:
            await self._store.discard(row.id)
            raise
        await self._store.attach(row.id, remote.id)
        await self._connect(row.id, remote.cdp_url)
        return await self._store.for_task(work.task_id, _now()) or row

    async def park(self, task_id: str) -> None:
        """The task now waits for the user. The provider closes the browser if that takes too long."""
        row = await self._store.for_task(task_id, _now())
        if row is not None:
            await self._store.set_idle(row.id, _now() + timedelta(seconds=IDLE_SECONDS))
            await self._disconnect(row.id)

    async def close(self, task_id: str) -> None:
        """Safe to call when there is nothing open. Never raises: the task's own result matters more."""
        try:
            row = await self._store.for_task(task_id, _now())
            if row is None:
                return
            await self._disconnect(row.id)
            if row.remote_id is not None:
                await self._provider.stop(row.remote_id)
            await self._store.end(row.id, _now())
        except Exception:
            logger.exception("could not close the browser for task %s; it closes by itself when idle", task_id)

    async def aclose(self) -> None:
        for row_id in list(self._connected):
            await self._disconnect(row_id)
        if self._playwright is not None:
            await self._playwright.stop()
        await self._provider.aclose()

    # ---------- actions ----------

    async def look(self, work: Work, part: int = 1) -> str:
        return await self._view(await self._current(work), part)

    async def click(self, work: Work, ref: int) -> str:
        page = await self._current(work)
        target, facts = await self._find(page, ref)
        if needs_ok(facts):
            raise BrowserError(
                f"“{facts['label'] or 'That button'}” may send, buy or agree to something, so it needs the user’s OK. "
                "Use browser_submit for it."
            )
        return await self._press(page, target)

    async def type(self, work: Work, ref: int, text: str, enter: bool = False) -> str:
        page = await self._current(work)
        target, facts = await self._find(page, ref)
        if not facts["field"] or facts["type"] in ("checkbox", "radio", "file"):
            raise BrowserError("You can’t type into that. Use browser_click, or pick a field.")
        if facts["secret"] or looks_like_card(text):
            raise BrowserError(
                "I never type passwords, codes, card, bank or ID numbers. Stop here and tell the user "
                "this site needs them to enter those themselves."
            )
        if enter and not facts["searchy"]:
            raise BrowserError("Enter only works in search boxes. For other forms, use the form’s button.")
        try:
            if facts["tag"] == "select":
                try:
                    await target.select_option(label=text, timeout=5000)
                except PlaywrightError:
                    raise BrowserError("That isn’t one of the options in this dropdown.") from None
            else:
                await target.fill("", timeout=8000)
                if len(text) <= 60 and facts["type"] in ("", "text", "search", "email", "tel", "url"):
                    await target.press_sequentially(text, delay=25)  # suggestion lists need real key presses
                else:
                    await target.fill(text)
            if enter:
                await target.press("Enter")
        except PlaywrightError as exc:
            logger.info("typing failed: %s", type(exc).__name__)
            raise BrowserError("That field didn’t accept the text. Check the format it wants.") from None
        await self._settle(page)
        return await self._view(self._newest(page))

    async def describe_submit(self, work: Work, ref: int) -> dict:
        """What pressing this really does, read from the page, for the user to approve."""
        page = await self._current(work)
        _, facts = await self._find(page, ref)
        if facts["field"]:
            raise BrowserError("That is a field, not a button.")
        if facts["asksSecret"]:
            raise BrowserError(
                "This form asks for a password, code, card, bank or ID number, which only the user may enter. "
                "Stop here and tell them how far you got."
            )
        return {
            "website": page.url.split("?")[0].split("#")[0],
            "button": facts["label"] or "(a button with no name)",
            "filled_in": "\n".join(f"{name}: {value}" for name, value in facts["filled"]),
        }

    async def submit(self, work: Work, ref: int, approved: dict) -> str:
        """Press it, but only if the page still shows exactly what the user said yes to."""
        now = await self.describe_submit(work, ref)
        if any(now[key] != approved.get(key, "") for key in now):
            raise BrowserError("The page changed after the user said yes, so I pressed nothing. Look again, then ask again.")
        page = await self._current(work)
        target, _ = await self._find(page, ref)
        asked: list[str] = []

        async def answer(dialog) -> None:  # "Are you sure?" after the user's yes
            asked.append(dialog.message)
            await (dialog.accept() if dialog.type in ("confirm", "alert", "beforeunload") else dialog.dismiss())

        page.on("dialog", answer)
        try:
            view = await self._press(page, target)
        finally:
            page.remove_listener("dialog", answer)
        said = "".join(f"\nThe site asked: {text}" for text in asked)
        return f"Pressed “{now['button']}”. Read the page to see whether it worked.{said}\n{view}"

    # ---------- helpers ----------

    async def _press(self, page: Page, target: Locator) -> str:
        try:
            await target.click(timeout=8000)
        except PlaywrightError as exc:
            logger.info("click failed: %s", type(exc).__name__)
            raise BrowserError("That couldn’t be pressed. Something may be covering it, or it may be turned off.") from None
        await self._settle(page)
        return await self._view(self._newest(page))

    async def _current(self, work: Work) -> Page:
        row = await self._store.for_task(work.task_id, _now())
        page = await self._page(row) if row else None
        if page is None:
            raise BrowserError(_CLOSED)
        return page

    async def _page(self, row: BrowserSession) -> Page | None:
        """The tab in use. None, with the session marked ended, once the browser has closed."""
        if row.remote_id is None:
            return None
        browser = self._connected.get(row.id)
        if browser is None or not browser.is_connected():
            remote = await self._provider.find(row.remote_id)
            if remote is None:
                await self._disconnect(row.id)
                await self._store.end(row.id, _now())
                return None
            browser = await self._connect(row.id, remote.cdp_url)
        if row.idle_by is not None:
            await self._store.set_idle(row.id, None)
        context = browser.contexts[0]
        return context.pages[-1] if context.pages else await context.new_page()

    @staticmethod
    def _newest(page: Page) -> Page:
        return page.context.pages[-1] if page.context.pages else page

    async def _connect(self, row_id: str, cdp_url: str):
        async with self._start:
            if self._playwright is None:
                self._playwright = await async_playwright().start()
        try:
            browser = await self._playwright.chromium.connect_over_cdp(cdp_url, timeout=30_000)
        except PlaywrightError as exc:
            # The message can hold the session address and its token, so only the kind is logged.
            logger.error("could not connect to the browser: %s", type(exc).__name__)
            raise BrowserError("The browser didn’t answer. Try again in a few minutes.") from None
        self._connected[row_id] = browser
        return browser

    async def _disconnect(self, row_id: str) -> None:
        browser = self._connected.pop(row_id, None)
        if browser is not None:
            try:
                await browser.close()  # ends our connection, not the remote browser
            except PlaywrightError:
                pass

    async def _settle(self, page: Page) -> None:
        for state, timeout in (("domcontentloaded", 10_000), ("networkidle", 3_000)):
            try:
                await page.wait_for_load_state(state, timeout=timeout)
            except PlaywrightError:
                pass
        await asyncio.sleep(0.4)

    async def _view(self, page: Page, part: int = 1) -> str:
        lines: list[str] = []
        number = 1
        for i, frame in enumerate(page.frames[:MAX_FRAMES]):
            try:
                found = await frame.evaluate(f"(start) => {_JS}.read(start)", number)
            except PlaywrightError:
                continue  # the frame went away or is still loading
            if found["lines"] and i:
                lines.append("(inside a frame on this page)")
            lines.extend(found["lines"])
            number = found["next"]
        text = "\n".join(lines) or "(The page looks empty. It may still be loading.)"
        parts = max(1, -(-len(text) // VIEW_CHARS))
        part = min(max(part, 1), parts)
        title = await self._title(page)
        note = f"\n[Part {part} of {parts}. Use browser_look with another part to see the rest.]" if parts > 1 else ""
        return f"{title}\n{page.url[:300]}\n\n{text[(part - 1) * VIEW_CHARS : part * VIEW_CHARS]}{note}"

    @staticmethod
    async def _title(page: Page) -> str:
        try:
            return (await page.title())[:200]
        except PlaywrightError:
            return ""

    async def _find(self, page: Page, ref: int) -> tuple[Locator, dict]:
        for frame in page.frames[:MAX_FRAMES]:
            target = frame.locator(f'[data-jarvis-ref="{int(ref)}"]')
            try:
                if await target.count() == 1:
                    return target, await target.evaluate(f"(el) => {_JS}.facts(el)")
            except PlaywrightError:
                continue
        raise BrowserError(_GONE)


__all__ = ["Browsers", "Work"]
