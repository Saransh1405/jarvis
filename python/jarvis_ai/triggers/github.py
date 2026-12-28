"""Start a routine when something happens on GitHub. GitHub tells us through the webhook of our GitHub App, and what it says is kept until the routines that want it have looked."""

import hashlib
import hmac
import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from jarvis_ai.apps.catalog import GITHUB
from jarvis_ai.apps.service import AppError
from jarvis_ai.tools.outside import outside_text
from jarvis_ai.triggers.app import AppSource, cut, own
from jarvis_ai.triggers.base import Event, Found, NotConnected, TriggerError

WATCH = ("pull", "review_asked", "review", "issue", "assigned", "comment", "failed")
MAX_PHRASES, MAX_PHRASE, MAX_BRANCH = 10, 80, 200
SETTLE = timedelta(seconds=10)  # until we have noted what Jarvis itself just posted
TRY_DAYS = 30
PAGES = 10
_NAME = re.compile(r"(?:(?:https?://)?(?:www\.)?github\.com/)?([A-Za-z0-9][A-Za-z0-9-]{0,38})/([\w.-]{1,100}?)(?:\.git)?(?:/.*)?", re.ASCII)
_FAILED = ("failure", "timed_out", "startup_failure")
_PICK = "Press Choose repositories next to GitHub in Apps, and add it."


@dataclass(frozen=True)
class Happened:
    """One thing that happened on GitHub."""

    key: str
    watch: str
    installation: int
    repo: str
    event: Event
    facts: dict[str, Any] = field(default_factory=dict)  # what a routine can choose by
    at: datetime | None = None  # when we were told


def _line(raw: Any, limit: int) -> str:
    return " ".join(str(raw or "").split())[:limit].strip()


def repo_name(raw: Any) -> str:
    """owner/name, also from a link. "" when it is neither."""
    found = _NAME.fullmatch(str(raw or "").strip().split("?")[0].split("#")[0])
    return f"{found[1]}/{found[2]}" if found and found[2] not in (".", "..") else ""


def tidy(raw: dict[str, Any]) -> dict[str, Any]:
    """Raises TriggerError."""
    watch = raw.get("watch") or "pull"
    if watch not in WATCH:
        raise TriggerError("GitHub can’t start a routine with that yet.")
    repo = repo_name(raw.get("repo"))
    if _line(raw.get("repo"), 300) and not repo:
        raise TriggerError("Write the repository as owner/name, such as acme/web.")
    words = list(dict.fromkeys(filter(None, (_line(w, MAX_PHRASE) for w in raw.get("words") or [])))) if watch != "failed" else []
    if len(words) > MAX_PHRASES:
        raise TriggerError(f"Use at most {MAX_PHRASES} phrases.")
    return {"kind": "github", "watch": watch, "repo": repo, "branch": _line(raw.get("branch"), MAX_BRANCH) if watch == "failed" else "", "words": words}


def unfinished(trigger: dict[str, Any]) -> bool:
    return False


def describe(trigger: dict[str, Any]) -> str:
    """Such as: when a pull request is opened on GitHub, in acme/web"""
    text = {
        "pull": "when a pull request is opened on GitHub",
        "review_asked": "when someone asks for your review on GitHub",
        "review": "when someone reviews a pull request on GitHub",
        "issue": "when a new issue is made on GitHub",
        "assigned": "when an issue on GitHub is assigned to you",
        "comment": "when someone comments on an issue or pull request on GitHub",
        "failed": "when checks fail on GitHub",
    }[trigger["watch"]]
    if trigger["branch"]:
        text += f" on the branch {trigger['branch']}"
    if trigger["words"]:
        text += f" with {' or '.join(f'“{w}”' for w in trigger['words'])} in the title"
    return text + (f", in {trigger['repo']}" if trigger["repo"] else "")


# ---------- what GitHub sends ----------


def signed(secret: str, body: bytes, signature: str) -> bool:
    """Whether GitHub sent this. Only GitHub and we know the secret."""
    right = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(right.encode(), signature.encode())


def _of(data: Any, name: str) -> dict[str, Any]:
    return found if isinstance(data, dict) and isinstance(found := data.get(name), dict) else {}


def _clean(text: str) -> str:
    """Without the zero bytes and halves of emoji that the database refuses."""
    return text.encode("utf-8", errors="replace").decode().replace("\x00", "")


_FIRST = {
    "pull": "This pull request was just opened",
    "review_asked": "The user was just asked to review this pull request",
    "review": "Someone just reviewed this pull request",
    "issue": "This issue was just made",
    "assigned": "This issue was just assigned to the user",
    "comment": "Someone just commented here",
    "failed": "Checks just failed on this commit",
}


def _told(first: str, repo: str, number: Any, parts: list[tuple[str, Any]]) -> str:
    owner, name = repo.split("/")
    where = f"{first} on GitHub. For the github_ tools: owner {owner}, repo {name}" + (f", number {number}" if isinstance(number, int) else "")
    return f"{where}\n" + outside_text(_clean(cut("\n".join(f"{label}: {text}" for label, value in parts if (text := str(value or "").strip())))))


def _about(watch: str, repo: str, thing: dict[str, Any], pull: bool, first: str = "", said: list[tuple[str, Any]] | None = None) -> Event:
    """thing = the pull request or issue. said = what somebody wrote about it, which comes first so it isn't cut off."""
    parts = [
        ("Pull request" if pull else "Issue", f"#{thing.get('number')} {_line(thing.get('title'), 300)}"),
        *(said or []),
        ("Opened by", _of(thing, "user").get("login")),
        ("Link", thing.get("html_url")),
        ("Branch", f"{_of(thing, 'head').get('ref')} into {_of(thing, 'base').get('ref')}" if _of(thing, "head") else ""),
        ("Labels", ", ".join(str(x.get("name")) for x in thing.get("labels") or [] if isinstance(x, dict))),
        ("Description", thing.get("body")),
    ]
    return Event(title=_clean(_line(f"#{thing.get('number')} {thing.get('title') or ''}", 200)), text=_told(first or _FIRST[watch], repo, thing.get("number"), parts))


def read_delivery(name: str, data: Any, ours=lambda via: False) -> Happened | None:
    """What a webhook says, or None when no routine can start from it. ours = whether our own app did it, from what GitHub says about the app."""
    data = data if isinstance(data, dict) else {}
    did, sender, home = data.get("action"), _of(data, "sender"), _of(data, "repository")
    installation, repo = _of(data, "installation").get("id"), str(home.get("full_name") or "")
    if not isinstance(installation, int) or repo_name(repo) != repo or not repo:
        return None
    pull, issue, review, comment, suite = (_of(data, n) for n in ("pull_request", "issue", "review", "comment", "check_suite"))
    facts = {"by": str(sender.get("login") or ""), "number": (pull or issue).get("number"), "title": _clean(str((pull or issue).get("title") or "")),
             "ours": ours(_of(comment or issue, "performed_via_github_app"))}
    bot = sender.get("type") == "Bot"

    def made(watch: str, id: Any, event: Event, **more: Any) -> Happened:
        return Happened(f"{watch}:{id}", watch, installation, repo, event, facts | more)

    if name == "pull_request" and pull:
        # A draft counts once it is ready. The key is the same, so going back to a draft and out again starts nothing new.
        if did == "ready_for_review" or did == "opened" and not pull.get("draft"):
            return made("pull", pull.get("id"), _about("pull", repo, pull, True))
        if did == "review_requested" and (who := _of(data, "requested_reviewer").get("login")):
            return made("review_asked", f"{pull.get('id')}:{who}:{pull.get('updated_at')}", _about("review_asked", repo, pull, True), who=who)
    if name == "issues" and issue:
        if did == "opened":
            return made("issue", issue.get("id"), _about("issue", repo, issue, False))
        if did == "assigned" and (who := _of(data, "assignee").get("login")):
            return made("assigned", f"{issue.get('id')}:{who}:{issue.get('updated_at')}", _about("assigned", repo, issue, False), who=who)
    # Other bots' words start nothing: two that answer each other would never stop.
    if name == "pull_request_review" and review and pull and did == "submitted" and not bot:
        state = str(review.get("state") or "").lower()
        if state == "commented" and not str(review.get("body") or "").strip():
            return None  # comments on single lines come by themselves
        said = [("Reviewed by", facts["by"]), ("Verdict", state.replace("_", " ")), ("Review", review.get("body"))]
        return made("review", review.get("id"), _about("review", repo, pull, True, said=said))
    if name in ("issue_comment", "pull_request_review_comment") and comment and did == "created" and not bot:
        line = comment.get("line") or comment.get("original_line")
        said = [("Comment by", facts["by"]), ("On the file", f"{comment['path']}{f', line {line}' if line else ''}" if comment.get("path") else ""),
                ("Comment", comment.get("body")), ("Link of the comment", comment.get("html_url")), ("The lines it is about", str(comment.get("diff_hunk") or "")[-1500:])]
        about = pull or issue
        return made("comment", f"{name}:{comment.get('id')}", _about("comment", repo, about, bool(pull) or bool(about.get("pull_request")), said=said))
    if name == "check_suite" and suite and did == "completed" and suite.get("conclusion") in _FAILED:
        commit, branch = _of(suite, "head_commit"), _clean(str(suite.get("head_branch") or ""))
        message = str(commit.get("message") or "").partition("\n")[0]
        pulls = [p["number"] for p in suite.get("pull_requests") or [] if isinstance(p, dict) and isinstance(p.get("number"), int)]
        parts = [("Checks by", _of(suite, "app").get("name")), ("Result", str(suite["conclusion"]).replace("_", " ")), ("Branch", branch), ("Commit", suite.get("head_sha")),
                 ("Commit message", message), ("Commit by", _of(commit, "author").get("name")), ("Pull requests", ", ".join(f"#{n}" for n in pulls))]
        event = Event(_clean(_line(f"Checks failed on {branch or 'a commit'}{f': {message}' if message else ''}", 200)), _told(_FIRST["failed"], repo, pulls[0] if pulls else None, parts))
        return made("failed", f"{suite.get('id')}:{suite.get('updated_at')}", event, branch=branch, suite=suite.get("id"))
    return None


def _fits(trigger: dict[str, Any], one: Happened, me: str) -> bool:
    title, facts = str(one.facts.get("title") or "").casefold(), one.facts
    return (
        trigger["watch"] == one.watch
        and (not trigger["repo"] or trigger["repo"].casefold() == one.repo.casefold())
        and (not trigger["branch"] or trigger["branch"] == facts.get("branch"))
        and (not trigger["words"] or any(w.casefold() in title for w in trigger["words"]))
        and (one.watch not in ("review_asked", "assigned") or str(facts.get("who")).casefold() == me.casefold())
    )


class GitHubSource(AppSource):
    app = GITHUB
    noun = "GitHub event"
    single = False
    every = timedelta(minutes=1)  # only at what GitHub has told us, which costs no request
    tool = "github_read_pull_request"

    def __init__(self, apps, store) -> None:
        super().__init__(apps)
        self._store = store

    async def received(self, name: str, body: bytes, signature: str) -> bool:
        """GitHub told us something. True when a routine may want it. Raises PermissionError when GitHub didn't send it, or ValueError."""
        if not signed(self._apps.hook_secret(GITHUB) if self._apps is not None else "", body, signature):
            raise PermissionError
        try:
            data = json.loads(body)
        except RecursionError:
            raise ValueError("too deep") from None
        one = read_delivery(name, data, lambda via: self._apps.is_ours(GITHUB, via))
        if one is None or one.facts["ours"]:
            return False
        return await self._store.add_github(one)  # what nobody asked for isn't kept

    async def ready(self, user_id: str) -> None:
        await super().ready(user_id)
        if not self._apps.hook_secret(GITHUB):
            raise NotConnected("GitHub can’t start routines on this server yet.")

    async def _get(self, user_id: str, path: str, **params: Any) -> tuple[int, Any]:
        await self.ready(user_id)
        try:
            return await self._apps.api(user_id, GITHUB, path, params)
        except AppError as exc:
            await self.ready(user_id)  # access can end during the call
            raise TriggerError(str(exc)) from exc

    async def _pages(self, user_id: str, path: str, name: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for page in range(1, PAGES + 1):
            status, answer = await self._get(user_id, path, per_page=100, page=page)
            if status != 200 or not isinstance(answer, dict):
                raise TriggerError("GitHub’s answer couldn’t be read. Try again in a moment.")
            found += (some := [x for x in answer.get(name) or [] if isinstance(x, dict)])
            if len(some) < 100:
                break
        return found

    async def _installed(self, user_id: str) -> list[dict[str, Any]]:
        """Where our app is installed, as far as this user may see."""
        return [x for x in await self._pages(user_id, "/user/installations", "installations") if x.get("id") and not x.get("suspended_at")]

    async def start(self, user_id: str, trigger: dict[str, Any]) -> None:
        installed = await self._installed(user_id)
        if not installed:
            raise TriggerError("Jarvis hasn’t been given any of your repositories. Press Choose repositories next to GitHub in Apps.")
        if not (repo := trigger["repo"]):
            return
        status, about = await self._get(user_id, f"/repos/{repo}")
        if status == 200 and isinstance(about, dict) and str(about.get("full_name") or repo).casefold() != repo.casefold():
            raise TriggerError(f"{repo} is now called {about['full_name']} on GitHub. Use that name.")
        if status != 200:
            raise TriggerError(f"Jarvis can’t see {repo} on GitHub. Check its name. If it’s right: {_PICK[0].lower()}{_PICK[1:]}")
        for one in installed:
            if str(_of(one, "account").get("login")).casefold() != repo.split("/")[0].casefold():
                continue
            if one.get("repository_selection") == "all":
                return
            some = await self._pages(user_id, f"/user/installations/{one['id']}/repositories", "repositories")
            if len(some) >= 100 * PAGES or any(str(x.get("full_name")).casefold() == repo.casefold() for x in some):
                return
        raise TriggerError(f"GitHub doesn’t tell Jarvis about {repo} yet. {_PICK}")

    async def look(self, user_id: str, trigger: dict[str, Any], since: datetime, known, state=None) -> Found:
        await self.ready(user_id)
        until = datetime.now(timezone.utc) - SETTLE
        if not await self._store.list_github(trigger["watch"], trigger["repo"], since, until, limit=1):
            return Found()
        me, installed = await self._me(user_id), [x["id"] for x in await self._installed(user_id)]
        told = [x for x in await self._store.list_github(trigger["watch"], trigger["repo"], since, until, installed) if _fits(trigger, x, me)]
        seen = await known([x.key for x in told])
        told = [x for x in told if x.key not in seen]
        ours = await self._apps.changed_by_anyone(GITHUB, {_thing(x) for x in told}, since - timedelta(minutes=2)) if told else {}
        found, may_see = Found(), {}
        for one in told:
            if one.repo not in may_see:  # being in the same organisation isn't enough
                may_see[one.repo] = (await self._get(user_id, f"/repos/{one.repo}"))[0] == 200
            if not may_see[one.repo] or own(ours.get(_thing(one), []), one.at):
                found.skip.append(one.key)
                continue
            found.match.append(one.key)
            found.events[one.key] = await self._with_checks(user_id, one)
        return found

    async def _me(self, user_id: str) -> str:
        return await self._apps.account(user_id, GITHUB) or ""

    async def _with_checks(self, user_id: str, one: Happened) -> Event:
        """GitHub doesn't say which of the checks failed, so ask."""
        if one.watch != "failed":
            return one.event
        try:
            status, answer = await self._get(user_id, f"/repos/{one.repo}/check-suites/{one.facts.get('suite')}/check-runs", per_page=100)
        except TriggerError:
            return one.event  # it is worth knowing without them
        lines = []
        for run in (answer.get("check_runs") or [] if status == 200 and isinstance(answer, dict) else []):
            if isinstance(run, dict) and run.get("conclusion") in _FAILED:
                about = _of(run, "output")
                lines.append("\n".join(filter(None, [f"Failed: {_line(run.get('name'), 200)}", _line(run.get("html_url"), 300), _line(about.get("title"), 200), str(about.get("summary") or "").strip()[:1500]])))
        return replace(one.event, text=f"{one.event.text}\n{outside_text(_clean(cut('\n\n'.join(lines))))}") if lines else one.event

    async def read(self, user_id: str, key: str) -> Event:
        raise TriggerError("That isn’t kept any more.")

    async def latest(self, user_id: str, trigger: dict[str, Any], skill_id: str) -> Event | None:
        now, me = datetime.now(timezone.utc), await self._me(user_id)
        installed = await self._installed(user_id)
        told = await self._store.list_github(trigger["watch"], trigger["repo"], now - timedelta(days=TRY_DAYS), now, [x["id"] for x in installed])
        for one in reversed([x for x in told if _fits(trigger, x, me)]):
            if (await self._get(user_id, f"/repos/{one.repo}"))[0] == 200:
                return await self._with_checks(user_id, one)
        if trigger["watch"] not in ("pull", "review_asked", "issue", "assigned"):
            raise TriggerError("GitHub hasn’t told Jarvis about one of these yet. Try again after the next one. That works while the routine is off too.")
        return await self._newest(user_id, trigger, me, installed)

    async def _newest(self, user_id: str, trigger: dict[str, Any], me: str, installed: list[dict[str, Any]]) -> Event | None:
        """For trying a routine out before anything has happened."""
        owners = [login for x in installed if (login := _of(x, "account").get("login"))]
        if not (trigger["repo"] or owners):
            return None
        pull = trigger["watch"] in ("pull", "review_asked")
        asked = ["is:pr" if pull else "is:issue", *([f"repo:{trigger['repo']}"] if trigger["repo"] else [f"user:{x}" for x in owners[:10]]),
                 f"created:>{(datetime.now(timezone.utc) - timedelta(days=TRY_DAYS)).date()}"]
        asked += {"review_asked": [f"review-requested:{me}"], "assigned": [f"assignee:{me}"]}.get(trigger["watch"], [])
        status, answer = await self._get(user_id, "/search/issues", q=" ".join(asked), sort="created", order="desc", per_page=50)
        if status != 200 or not isinstance(answer, dict):
            raise TriggerError("GitHub couldn’t look for one to try this on. Try again in a moment.")
        for thing in answer.get("items") or []:
            repo = repo_name(str(thing.get("repository_url") or "").partition("/repos/")[2])
            title = str(thing.get("title") or "").casefold()
            if repo and (not trigger["words"] or any(w.casefold() in title for w in trigger["words"])):
                return _about(trigger["watch"], repo, thing, pull, first="The user is trying this out on this one")
        return None


def _thing(one: Happened) -> str:
    """As apps/service.py notes what Jarvis posts."""
    return f"{one.repo}#{one.facts.get('number')}@{one.facts.get('by')}".lower()
