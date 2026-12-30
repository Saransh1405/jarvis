"""One cloud browser per user, lent to one task at a time.

Tasks run in the job worker and approvals can come through the API, so nothing important lives in
memory: the open session is in the database, and any process can connect to it again.
"""

import asyncio
import base64
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame, Locator, Page, async_playwright

from jarvis_ai.browser.guard import URLS, check_address, looks_like_card, names_match, needs_ok, same
from jarvis_ai.browser.providers import BrowserError
from jarvis_ai.browser.store import BrowserSession
from jarvis_ai.vault.service import Secret, VaultError, host_of
from jarvis_ai.vault.store import Item

logger = logging.getLogger(__name__)

SESSION_SECONDS = 5 * 60  # one session at most, chosen by the owner; Steel refuses ones longer than its plan allows. A task can open another
IDLE_SECONDS = SESSION_SECONDS  # it waits for the user's OK until the session ends
MIN_SECONDS = 60
VIEW_CHARS = 6000
MAX_FRAMES = 6
FORM_LOOKS = 12  # half a second apart: how long a sign-in form may take to appear
_JS = (Path(__file__).parent / "page.js").read_text()
_GONE = "That number isn’t on the page any more. Use browser_look to see the page as it is now."
_HAND_OVER = "Use browser_hand_over so the user can do this part themselves."
_BUSY = "Your browser is busy with a task. Stop that task or wait until it finishes."
_ELSEWHERE = (
    "“{name}” is saved for {host}, but the sign-in page is on {there}, so nothing was filled in. If the user trusts that address, they can save a login "
    "for it on the Logins page. " + _HAND_OVER
)
_CLOSED = "The browser isn’t open, or it closed after its time limit. Use browser_open to start again."


@dataclass(frozen=True)
class Work:
    """The task a browser action belongs to."""

    user_id: str
    task_id: str
    text: str = ""  # what the user wrote; addresses in it may be opened
    known: Callable[[str], bool] = lambda _url: False  # addresses from web searches


def own_task(user_id: str) -> str:
    """Stands in for a task when the user opens the browser themselves."""
    return f"own:{user_id}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Browsers:
    def __init__(self, store, provider, billing=None, *, private_ok: bool = False) -> None:
        self._store = store
        self._provider = provider
        self._billing = billing
        self._private_ok = private_ok
        self.vault = None  # set by build_vault: saved logins
        self._playwright = None
        self._start = asyncio.Lock()
        self._looked: dict[str, tuple[float, object]] = {}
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
        await self._note(work, f"Opened {page.url.split('?')[0][:200]}")
        view = await self._view(work, page)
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
            remote = await self._provider.start(seconds, IDLE_SECONDS, await self._store.profile(work.user_id))
        except BaseException:
            await self._store.discard(row.id)
            raise
        await self._store.attach(row.id, remote.id)
        if remote.profile_id:
            await self._store.save_profile(work.user_id, remote.profile_id)
        await self._connect(row.id, remote.cdp_url)
        return await self._store.for_task(work.task_id, _now()) or row

    async def park(self, task_id: str) -> None:
        """The task now waits for the user. The provider closes the browser if that takes too long."""
        row = await self._store.for_task(task_id, _now())
        if row is not None:
            if not row.held:  # a user in control keeps it active themselves
                await self._store.set_idle(row.id, _now() + timedelta(seconds=IDLE_SECONDS))
            await self._disconnect(row.id)

    async def close(self, task_id: str, *, force: bool = False) -> None:
        """Safe to call when there is nothing open. Never raises: the task's own result matters more."""
        try:
            row = await self._store.for_task(task_id, _now())
            if row is None:
                return
            await self._disconnect(row.id)
            if row.held and not force:
                return  # the user is using it; it closes when they hand it back
            if row.remote_id is not None:
                await self._provider.stop(row.remote_id)
            await self._store.end(row.id, _now())
        except Exception:
            logger.exception("could not close the browser for task %s; it closes by itself when idle", task_id)

    # ---------- the user's side ----------

    async def status(self, user_id: str) -> dict:
        """What the computer page shows. The view address goes to its owner only."""
        row = await self._store.current(user_id, _now())
        remote = None
        if row is not None and row.remote_id is not None:
            remote = await self._seen(row)
            if remote is None:
                row = None
        limit = await self._billing.browser_seconds(user_id) if self._billing is not None else None
        return {
            "allowed": limit != 0,
            "used_minutes": round(await self.used_seconds(user_id) / 60),
            "limit_minutes": None if limit is None else limit // 60,
            "saved_logins": self._private_ok or await self._store.profile(user_id) is not None,
            "log": [{"at": n["at"].isoformat(), "text": n["text"]} for n in await self._store.notes(user_id)],
            "session": None
            if row is None
            else {
                "id": row.id,
                "task_id": None if row.task_id == own_task(user_id) else row.task_id,
                "held": row.held,
                "ends_by": min(row.ends_by, row.idle_by or row.ends_by).isoformat(),
                "view_url": remote.view_url if remote is not None else None,
                "screen": await self._screen(row) if remote is not None and remote.view_url is None else None,
            },
        }

    async def _seen(self, row: BrowserSession):
        """The remote browser, asked for at most every 15 seconds however often the page refreshes."""
        at, remote = self._looked.get(row.id, (0.0, None))
        if remote is None or time.monotonic() - at > 15:
            remote = await self._provider.find(row.remote_id)
            if remote is None:
                self._looked.pop(row.id, None)
                await self._store.end(row.id, _now())
                return None
            self._looked = {row.id: (time.monotonic(), remote), **dict(list(self._looked.items())[:500])}
        return remote

    async def _screen(self, row: BrowserSession) -> str | None:
        """A picture instead of a live view, for a provider that has none."""
        try:
            page = await self._page(row, wake=False)
            if page is None:
                return None
            picture = await page.screenshot(type="jpeg", quality=55, timeout=5000)
        except (PlaywrightError, BrowserError):
            return None
        return f"data:image/jpeg;base64,{base64.b64encode(picture).decode()}"

    async def held(self, task_id: str) -> bool:
        row = await self._store.for_task(task_id, _now())
        return row is not None and row.held

    async def take(self, user_id: str, why: str = "You took control") -> None:
        row = await self._store.current(user_id, _now())
        if row is None:
            raise BrowserError("Your browser isn’t open right now.")
        if not row.held:
            await self._store.set_held(row.id, True)
            await self._store.set_idle(row.id, None)
            await self._store.note(user_id, row.task_id, why)

    async def give_back(self, user_id: str) -> str | None:
        """Returns the task it goes back to, or None when the user opened the browser themselves."""
        row = await self._store.current(user_id, _now())
        if row is None:
            raise BrowserError("Your browser has closed. If you logged in somewhere, the login may still be saved.")
        if row.task_id == own_task(user_id):
            await self.close(row.task_id, force=True)
            return None
        if row.held:
            await self._store.set_held(row.id, False)
            await self._store.note(user_id, row.task_id, "You handed it back")
        return row.task_id

    async def open_own(self, user_id: str, url: str) -> None:
        """The user opens a site to log in, with no task involved."""
        work = Work(user_id, own_task(user_id), known=lambda _url: True)
        check_address(url, known=True, private_ok=self._private_ok)
        if await self._store.current(user_id, _now()) is not None:
            raise BrowserError(_BUSY)
        try:
            await self.open(work, url)
            await self.take(user_id, "Ready for you")
            if (row := await self._store.current(user_id, _now())) is not None:
                await self._disconnect(row.id)
        except BaseException:
            await self.close(work.task_id, force=True)
            raise

    async def clear_logins(self, user_id: str) -> None:
        """Signs the user out everywhere the bots were signed in."""
        work = Work(user_id, own_task(user_id))
        if await self._store.current(user_id, _now()) is not None:
            raise BrowserError(_BUSY)
        if not self._private_ok and await self._store.profile(user_id) is None:
            return
        # The provider can't delete a saved browser, so empty it. It is forgotten here even if that fails.
        try:
            page = await self._page(await self._begin(work))
            if page is None:
                raise BrowserError(_CLOSED)
            client = await page.context.new_cdp_session(page)
            await client.send("Network.clearBrowserCookies")
        except (BrowserError, PlaywrightError):
            logger.warning("could not empty a saved browser; the provider removes it when unused")
        finally:
            await self.close(work.task_id, force=True)
            await self._store.save_profile(user_id, None)

    async def aclose(self) -> None:
        for row_id in list(self._connected):
            await self._disconnect(row_id)
        if self._playwright is not None:
            await self._playwright.stop()
        await self._provider.aclose()

    # ---------- actions ----------

    async def look(self, work: Work, part: int = 1) -> str:
        return await self._view(work, await self._current(work), part)

    async def click(self, work: Work, ref: int, name: str = "") -> str:
        page = await self._current(work)
        target, facts = await self._find(page, ref, name)
        if needs_ok(facts):
            raise BrowserError(
                f"“{facts['label'] or 'That button'}” may send, buy or agree to something, so it needs the user’s OK. "
                "Use browser_submit for it."
            )
        view = await self._press(work, page, target)
        await self._note(work, f"Pressed “{facts['label'] or 'a button with no name'}”")
        return view

    async def fill(self, work: Work, entries: list[tuple[int, str, str]], enter: bool = False) -> str:
        """Fill several fields at once: (number, the field's name, value). Reports each problem and does the rest."""
        page = await self._current(work)
        done, problems = [], []
        target = None
        for ref, name, value in entries:
            try:
                target, label = await self._fill_one(page, ref, name, value, enter and ref == entries[-1][0])
                done.append(label)
            except BrowserError as exc:
                problems.append(f"[{ref}] {name}: {exc}")
        if done:
            await self._note(work, f"Filled in {', '.join(done)}")
        if enter and target is not None and not problems:
            await target.press("Enter")
        if not done:
            raise BrowserError("Nothing was filled in.\n" + "\n".join(problems))
        await self._settle(page)
        report = f"Filled in: {'; '.join(done)}."
        if problems:
            report += "\nNot filled in:\n" + "\n".join(problems)
        return f"{report}\nCheck the values below against the request.\n{await self._view(work, self._newest(page))}"

    async def _fill_one(self, page: Page, ref: int, name: str, value: str, enter: bool) -> tuple[Locator, str]:
        target, facts = await self._find(page, ref, "")
        if facts["type"] in ("checkbox", "radio"):
            meant = await target.evaluate(f"(el, value) => {_JS}.pick(el, value)", value)
            if meant and meant != ref:
                target, facts = await self._find(page, meant, "")
            if meant:
                name, value = "", "yes"
        if not names_match(name, f"{facts['label']} {facts['group']}"):
            raise BrowserError(f"[{ref}] is “{facts['label']}”, not “{name}”. Check the numbers on the page.")
        if not facts["field"]:
            raise BrowserError("That is not a field. Use browser_click for it.")
        if facts["type"] == "file":
            raise BrowserError("I can’t upload files.")
        if facts["secret"] or looks_like_card(value):
            raise BrowserError(f"I never enter passwords, codes, card, bank or ID numbers. {_HAND_OVER}")
        if enter and not facts["searchy"]:
            raise BrowserError("Enter only works in search boxes. For other forms, use the form’s button.")
        try:
            if facts["type"] in ("checkbox", "radio"):
                await target.set_checked(value.strip().lower() not in ("no", "false", "off", "untick", ""), timeout=5000)
            elif facts["tag"] == "select":
                try:
                    await target.select_option(label=value, timeout=3000)
                except PlaywrightError:
                    raise BrowserError("That isn’t one of the options in this dropdown.") from None
            else:
                await target.fill("", timeout=5000)
                if len(value) <= 60 and facts["type"] in ("", "text", "search", "email", "tel", "url"):
                    await target.press_sequentially(value, delay=20)  # suggestion lists need real key presses
                else:
                    await target.fill(value)
        except PlaywrightError as exc:
            logger.info("filling in failed: %s", type(exc).__name__)
            raise BrowserError("That field didn’t accept it. Check the format it wants.") from None
        return target, ", ".join(filter(None, [facts["group"], facts["label"]])) or name

    async def describe_submit(self, work: Work, ref: int, name: str = "") -> dict:
        """What pressing this really does, read from the page, for the user to approve."""
        page = await self._current(work)
        _, facts = await self._find(page, ref, name)
        if facts["field"]:
            raise BrowserError("That is a field, not a button.")
        if facts["asksSecret"]:
            raise BrowserError(
                f"This form asks for a password, code, card, bank or ID number, which only the user may enter. {_HAND_OVER}"
            )
        return {
            "website": page.url.split("?")[0].split("#")[0],
            "button": facts["label"] or "(a button with no name)",
            "filled_in": await self._without_passwords(work, "\n".join(f"{name}: {value}" for name, value in facts["filled"])),
            "left_empty": ", ".join(facts["missed"]),
        }

    async def submit(self, work: Work, ref: int, approved: dict) -> str:
        """Press it, but only if the page still shows exactly what the user said yes to."""
        row = await self._store.for_task(work.task_id, _now())
        if row is not None and row.held:
            await self._store.set_held(row.id, False)  # their yes also hands it back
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
            view = await self._press(work, page, target)
        finally:
            page.remove_listener("dialog", answer)
        said = "".join(f"\nThe site asked: {text}" for text in asked)
        await self._note(work, f"Pressed “{now['button']}” after your yes")
        sent = f"\nWhat was filled in, exactly:\n{now['filled_in']}" if now["filled_in"] else ""
        sent += f"\nLeft empty, so not sent: {now['left_empty']}" if now["left_empty"] else ""
        return (
            f"Pressed “{now['button']}”. Read the page to see whether it worked, and report only what it and this say."
            f"{sent}{said}\n{view}"
        )

    # ---------- saved logins ----------

    async def sign_in(self, work: Work, item: Item) -> str:
        """Fill in a saved login on its own website and send it. The bot only learns how it went."""
        row = await self._store.for_task(work.task_id, _now())
        if row is not None and row.held:
            await self._store.set_held(row.id, False)  # their yes also hands it back
        page = await self._page(row) if row else None
        if page is None or await self._sign_in_form(page, item.host) is None:
            await self.open(replace(work, known=lambda _url: True), item.url)
            page = self._newest(await self._current(work))
            if host_of(page.url, private_ok=self._private_ok) != item.host:
                raise BrowserError(_ELSEWHERE.format(name=item.name, host=item.host, there=host_of(page.url, private_ok=self._private_ok) or "another page"))
            if await self._sign_in_form(page, item.host, wait=True) is None:
                return f"There is no sign-in form on {item.host}, so nothing was filled in. The user may be signed in already. The page now:\n{await self._view(work, page)}"
        secret: Secret | None = None
        for _ in range(2):  # some sites ask for the username first, then the password
            found = await self._sign_in_form(page, item.host, wait=True)
            if found is None:
                raise BrowserError(await self._no_form(page, item))
            if secret is None:
                try:
                    secret = await self.vault.take(item, work.task_id)
                except VaultError as exc:
                    raise BrowserError(str(exc)) from None
            step = await self._enter(found, item, secret)
            page = self._newest(page)
            if step == "password":
                break
            await self._until_gone(page, item.host, "username")
        else:
            raise BrowserError(f"{item.host} never asked for the password. {_HAND_OVER}")
        await self._until_gone(page, item.host, "password")
        await self._note(work, f"Filled in your saved login “{item.name}” on {item.host}")
        page = self._newest(page)
        left = await self._sign_in_form(page, item.host)
        if left is not None:
            await self._wipe(left)
            said = (
                "The site still shows its sign-in form, so signing in didn’t work. The saved username or password may be wrong, or the site wants something "
                "more. Don’t try again by yourself: use browser_hand_over, and tell the user to check this login on the Logins page."
            )
        else:
            said = "The login was filled in and sent. Read the page to see whether it worked. If it asks for a code or a check, use browser_hand_over."
        return f"{said}\n{await self._view(work, page)}"

    async def _sign_in_form(self, page: Page, host: str, wait: bool = False) -> Frame | None:
        """The frame with a form for this login. Both the page and the frame must be the login's own website."""
        for turn in range(FORM_LOOKS if wait else 1):
            if turn:
                await asyncio.sleep(0.5)
            if host_of(page.url, private_ok=self._private_ok) != host:
                return None
            for frame in page.frames[:MAX_FRAMES]:
                if host_of(frame.url, private_ok=self._private_ok) != host:
                    continue
                try:
                    if await frame.evaluate(f"() => {_JS}.signIn()") in ("password", "username"):
                        return frame
                except PlaywrightError:
                    continue
        return None

    async def _no_form(self, page: Page, item: Item) -> str:
        there = host_of(page.url, private_ok=self._private_ok)
        if there != item.host:
            return _ELSEWHERE.format(name=item.name, host=item.host, there=there or "another page")
        return f"The page has no place for this login now. {_HAND_OVER}"

    async def _enter(self, frame: Frame, item: Item, secret: Secret) -> str:
        """Returns which step was filled in. Errors from the page are never passed on or logged, since they could hold what was typed."""
        problem = "failed"
        try:
            pair = await frame.evaluate_handle(f"() => {_JS}.lock()")
            lock = serialization.load_der_public_key(base64.b64decode(await frame.evaluate(f"(pair) => {_JS}.publicPart(pair)", pair)))

            def locked(text: str) -> str:
                how = padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None)
                return base64.b64encode(lock.encrypt(text.encode(), how)).decode()

            done = await frame.evaluate(
                f"(login) => {_JS}.enter(login)",
                {"pair": pair, "host": item.host, "username": locked(secret.username), "password": locked(secret.value)},
            )
            problem = done.get("problem") or ""
            if not problem:
                if done["button"]:
                    await frame.locator("[data-jarvis-go]").click(timeout=8000)
                else:
                    await frame.locator("[data-jarvis-in]").press("Enter", timeout=8000)
                return done["step"]
        except Exception as exc:
            logger.info("signing in failed: %s", type(exc).__name__)
        await self._wipe(frame)
        if problem == "strays":
            raise BrowserError(f"This form sends what is typed to another website, so nothing was filled in. {_HAND_OVER}")
        if problem == "moved":
            raise BrowserError("The page changed to another website, so nothing was filled in. Look at the page again.")
        if problem == "no username":
            raise BrowserError(f"“{item.name}” has no username saved, and this site asks for one. The user can add it on the Logins page. {_HAND_OVER}")
        raise BrowserError(f"The login couldn’t be filled in on this page. {_HAND_OVER}")

    @staticmethod
    async def _wipe(frame: Frame) -> None:
        try:
            await frame.evaluate(f"() => {_JS}.wipe()")
        except PlaywrightError:
            pass  # the page moved on, and the field with it

    async def _until_gone(self, page: Page, host: str, step: str) -> None:
        """Wait up to about 10 seconds for the site to answer."""
        await self._settle(page)
        for _ in range(16):
            page = self._newest(page)
            try:
                if host_of(page.url, private_ok=self._private_ok) != host:
                    return
                steps = [await f.evaluate(f"() => {_JS}.signIn()") for f in page.frames[:MAX_FRAMES] if host_of(f.url, private_ok=self._private_ok) == host]
                if step not in steps:
                    return
            except PlaywrightError:
                pass  # it is loading the next page
            await asyncio.sleep(0.5)

    async def resume(self, work: Work) -> str:
        """The user is done with their part. Carry on from the page they left."""
        await self.give_back(work.user_id)
        return f"The user did their part and handed the browser back. The page now:\n{await self.look(work)}"

    async def describe_hand_over(self, work: Work) -> dict:
        """The bot asks for the user, so they are in control from now on."""
        page = await self._current(work)
        await self.take(work.user_id, "Asked you to take over")
        return {"website": page.url.split("?")[0].split("#")[0]}

    # ---------- helpers ----------

    async def _note(self, work: Work, text: str) -> None:
        await self._store.note(work.user_id, work.task_id, (await self._without_passwords(work, text))[:300])

    async def _without_passwords(self, work: Work, text: str) -> str:
        """A page can show a password it was given, so what this task used is taken out of all it reads."""
        return text if self.vault is None else await self.vault.hide(work.user_id, work.task_id, text)

    async def _press(self, work: Work, page: Page, target: Locator) -> str:
        try:
            await target.click(timeout=8000)
        except PlaywrightError as exc:
            logger.info("click failed: %s", type(exc).__name__)
            raise BrowserError("That couldn’t be pressed. Something may be covering it, or it may be turned off.") from None
        await self._settle(page)
        return await self._view(work, self._newest(page))

    async def _current(self, work: Work) -> Page:
        row = await self._store.for_task(work.task_id, _now())
        page = await self._page(row) if row else None
        if page is None:
            raise BrowserError(_CLOSED)
        return page

    async def _page(self, row: BrowserSession, wake: bool = True) -> Page | None:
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
        if wake and row.idle_by is not None:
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

    async def _view(self, work: Work, page: Page, part: int = 1) -> str:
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
        text = await self._without_passwords(work, text)
        parts = max(1, -(-len(text) // VIEW_CHARS))
        part = min(max(part, 1), parts)
        title = await self._title(page)
        note = f"\n[Part {part} of {parts}. Use browser_look with another part to see the rest.]" if parts > 1 else ""
        address = (await self._without_passwords(work, page.url))[:300]
        return f"{title}\n{address}\n\n{text[(part - 1) * VIEW_CHARS : part * VIEW_CHARS]}{note}"

    @staticmethod
    async def _title(page: Page) -> str:
        try:
            return (await page.title())[:200]
        except PlaywrightError:
            return ""

    async def _find(self, page: Page, ref: int, name: str = "") -> tuple[Locator, dict]:
        for frame in page.frames[:MAX_FRAMES]:
            target = frame.locator(f'[data-jarvis-ref="{int(ref)}"]')
            try:
                if await target.count() == 1:
                    facts = await target.evaluate(f"(el) => {_JS}.facts(el)")
                    if not names_match(name, facts["label"]):
                        raise BrowserError(f"[{ref}] is “{facts['label']}”, not “{name}”. Check the numbers on the page.")
                    return target, facts
            except PlaywrightError:
                continue
        raise BrowserError(_GONE)


__all__ = ["Browsers", "Work"]
