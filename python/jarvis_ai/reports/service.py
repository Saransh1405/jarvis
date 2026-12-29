"""Keep live reports: bots write them as blocks of data, routines refresh them, and the user may share a link."""

from __future__ import annotations

import re
import secrets
from typing import TYPE_CHECKING, Any

from jarvis_ai.reports.blocks import ReportError, add, check
from jarvis_ai.reports.store import Comment, Report

if TYPE_CHECKING:
    from jarvis_ai.tasks.models import Task

MOST_REPORTS = 100
MOST_COMMENTS = 100
MOST_HOW = 1000
_KEY = re.compile(r"[\w-]{43}")


class ReportConflict(Exception):
    """Worded for the user."""


def clean_name(name: Any) -> str:
    return " ".join(str(name or "").split())[:80].strip(" .“”\"")


class Reports:
    def __init__(self, store, web_app_url: str = "") -> None:
        self._store = store
        self._url = web_app_url.rstrip("/")
        self.skills = None  # the Skills service; set after both exist

    def ref(self, report: Report) -> dict[str, str]:
        """What a message or a task keeps about it. url is for channels outside the web app."""
        return {"id": report.id, "name": report.name, "url": f"{self._url}/reports/{report.id}"}

    # ---------- for bots ----------

    async def save(
        self, user_id: str, bot_id: str | None, name: Any, blocks: Any, how: str = "", *, comments_done: list[int] | None = None,
        skill_id: str | None = None, task_id: str | None = None,
    ) -> tuple[Report, bool]:
        """(the report, whether it is new). The same name again replaces what is in it. Raises ReportError."""
        if not (name := clean_name(name)):
            raise ReportError("give the report a short name.")
        for _ in range(3):
            old = await self._store.named(user_id, bot_id, name)
            kept = await self._with_skills(user_id, bot_id, check(blocks, old.blocks if old else None))
            note = how.strip()[:MOST_HOW]
            if old is None:
                if len(await self._store.list(user_id)) >= MOST_REPORTS:
                    raise ReportError(f"the user has {MOST_REPORTS} reports, which is the most there can be. They can delete some in Reports.")
                row = await self._store.add(user_id, bot_id, name, blocks=kept, how=note, skill_id=skill_id, task_id=task_id)
            else:
                row = await self._store.write(old, kept, note or old.how, skill_id or old.skill_id, task_id)
            if row is not None:
                if comments_done:
                    await self._store.done(row.id, comments_done)
                return row, old is None
        raise ReportError("something else is changing this report. Try once more.")

    async def add_row(self, user_id: str, bot_id: str | None, name: Any, title: Any, row: Any, *, skill_id: str | None = None, task_id: str | None = None) -> Report:
        for _ in range(5):
            old = await self.find(user_id, bot_id, name)
            new = await self._store.write(old, add(old.blocks, str(title or ""), row), old.how, skill_id or old.skill_id, task_id)
            if new is not None:
                return new
        raise ReportError("something else is changing this report. Try once more.")

    async def find(self, user_id: str, bot_id: str | None, name: Any) -> Report:
        """By its name or part of it. Raises ReportError."""
        name = clean_name(name)
        if found := await self._store.named(user_id, bot_id, name):
            return found
        mine = [r for r in await self._store.list(user_id) if r.bot_id == bot_id]
        like = [r for r in mine if name and name.casefold() in r.name.casefold()]
        if len(like) == 1:
            return await self.get(user_id, like[0].id)
        names = ", ".join(f"“{r.name}”" for r in mine[:20])
        raise ReportError(f"you have no report called “{name}”. " + (f"You have: {names}." if names else "You have made none yet."))

    async def open_comments(self, report: Report) -> list[Comment]:
        return [c for c in await self._store.comments(report.id) if not c.done]

    async def with_names(self, report: Report) -> list[dict[str, Any]]:
        """Its blocks, with each button's skill by name. A button whose skill is gone is left out."""
        names = {s.id: s.name for s in await self.skills.usable(report.user_id, report.bot_id)} if any(b["type"] == "button" for b in report.blocks) else {}
        return [
            {**b, "skill": names[b["skill_id"]]} if b["type"] == "button" else b
            for b in report.blocks if b["type"] != "button" or b["skill_id"] in names
        ]

    async def _with_skills(self, user_id: str, bot_id: str | None, blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """A button is tied to the skill itself, so a new name doesn't break it and another skill can't take its place."""
        out = []
        for b in blocks:
            if b["type"] == "button":
                skill = await self.skills.find_usable(user_id, bot_id, b["skill"])
                if skill is None:
                    names = ", ".join(f"“{s.name}”" for s in await self.skills.usable(user_id, bot_id))
                    raise ReportError(
                        f"you have no skill called “{b['skill']}”, so the button “{b['label']}” would do nothing. "
                        + (f"Your skills: {names}." if names else "You have no skills yet.") + " Leave the button out, or name one of these."
                    )
                b = {"type": "button", "label": b["label"], "skill_id": skill.id}
            out.append(b)
        return out

    # ---------- for the user ----------

    async def list(self, user_id: str) -> list[Report]:
        return await self._store.list(user_id)

    async def get(self, user_id: str, report_id: str) -> Report:
        row = await self._store.get(user_id, report_id)
        if row is None:
            raise LookupError("report not found")
        return row

    async def comments(self, report: Report) -> list[Comment]:
        return await self._store.comments(report.id)

    async def for_tasks(self, user_id: str, task_ids: list[str]) -> dict[str, list[dict[str, str]]]:
        found: dict[str, list[dict[str, str]]] = {}
        for r in await self._store.for_tasks(user_id, task_ids):
            found.setdefault(r.task_id, []).append(self.ref(r))
        return found

    async def comment(self, user_id: str, report_id: str, text: str, about: str = "") -> Comment:
        row = await self.get(user_id, report_id)
        if len(await self._store.comments(row.id)) >= MOST_COMMENTS:
            raise ReportConflict("This report has too many comments. Delete some first.")
        return await self._store.comment(row.id, text.strip(), " ".join(about.split()))

    async def uncomment(self, user_id: str, report_id: str, comment_id: int) -> None:
        await self._store.uncomment((await self.get(user_id, report_id)).id, comment_id)

    async def delete(self, user_id: str, report_id: str) -> None:
        if not await self._store.delete(user_id, report_id):
            raise LookupError("report not found")

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        await self._store.delete_for_bot(user_id, bot_id)

    async def press(self, user_id: str, report_id: str, skill_id: str) -> Task:
        """A button was pressed. Only a skill that one of its buttons names can run, and what it does still asks as always."""
        report = await self.get(user_id, report_id)
        if not any(b["type"] == "button" and b["skill_id"] == skill_id for b in await self.with_names(report)):
            raise ReportConflict("That button isn’t on this report any more. Open the report again.")
        return await self.skills.run(user_id, skill_id, scope=report.bot_id)

    async def refresh(self, user_id: str, report_id: str) -> Task:
        """Bring it up to date now, with what the user's comments ask."""
        report = await self.get(user_id, report_id)
        skill = next((s for s in await self.skills.usable(user_id, report.bot_id) if s.id == report.skill_id), None)
        comments = await self.open_comments(report)
        if skill is not None and skill.trigger is None and not comments:
            return await self.skills.run(user_id, skill.id, scope=report.bot_id)
        ask = (
            f"Bring my report “{report.name}” up to date. Open it with open_report first. Look up again what may have changed, "
            "keep what is still right, and save it under the same name."
        )
        if comments:
            ask += "\nChange it as my comments ask:\n" + "\n".join(f"- {_said(c)}" for c in comments)[:2500]
        return await self.skills.tasks.create(user_id, ask, bot_id=report.bot_id, title=f"Update “{report.name}”")

    # ---------- sharing ----------

    async def share(self, user_id: str, report_id: str, on: bool) -> str | None:
        """The key at the end of the link. Off and on again makes a new one, so an old link never comes back."""
        row = await self._store.share(user_id, report_id, secrets.token_urlsafe(32) if on else None)
        if row is None:
            raise LookupError("report not found")
        return row.share_key

    async def shared(self, key: str) -> Report | None:
        """What a visitor with the link sees. Buttons stay out: they act for the user."""
        return await self._store.shared(key) if _KEY.fullmatch(key) else None


def _said(c: Comment) -> str:
    return f"(comment {c.id}{f', about “{c.about}”' if c.about else ''}) {c.text}"


def comments_text(comments: list[Comment]) -> str:
    return "\n".join(f"- {_said(c)}" for c in comments)
