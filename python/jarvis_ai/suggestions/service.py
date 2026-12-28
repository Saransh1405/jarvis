"""The user's yes or no to a suggestion."""

from datetime import datetime, timezone

from jarvis_ai.skills import SkillError
from jarvis_ai.suggestions import ROUTINE, Suggestion
from jarvis_ai.triggers import TriggerError


class SuggestionError(Exception):
    """Worded for the user."""


class Suggestions:
    def __init__(self, store, *, tasks, skills) -> None:
        self._store = store
        self._tasks = tasks
        self._skills = skills

    async def list(self, user_id: str) -> list[Suggestion]:
        now = datetime.now(timezone.utc)
        return [s for s in await self._store.recent(user_id) if s.shown(now)]

    async def accept(self, user_id: str, suggestion_id: str) -> tuple[str, str]:
        """Starts the task or adds the routine: ("task" or "skill", its id).
        Raises LookupError, SuggestionError, SkillError, BotUnavailable or PlanLimitError."""
        row = await self._claim(user_id, suggestion_id, "accepted")
        try:
            return await (self._add_routine(row) if row.topic == ROUTINE else self._start(row))
        except BaseException:
            await self._store.move(row, "accepted", "open")  # nothing happened, so they can try again
            raise

    async def dismiss(self, user_id: str, suggestion_id: str, less: bool = False) -> None:
        await self._claim(user_id, suggestion_id, "less" if less else "dismissed")

    async def _claim(self, user_id: str, suggestion_id: str, to: str) -> Suggestion:
        row = await self._store.get(user_id, suggestion_id)
        if row is None:
            raise LookupError("suggestion not found")
        if not await self._store.move(row, "open", to):
            raise SuggestionError("You already answered this one.")
        return row

    async def _start(self, row: Suggestion) -> tuple[str, str]:
        about = row.about
        if row.topic == "email":  # the whole email, which isn't kept here
            try:
                about = (await self._skills.sources["email"].read(row.user_id, row.key.partition(":")[2])).text
            except TriggerError as exc:
                raise SuggestionError(str(exc)) from None
        task = await self._tasks.create(row.user_id, row.request, bot_id=row.bot_id, source="check_in", title=row.title, input=about)
        return "task", task.id

    async def _add_routine(self, row: Suggestion) -> tuple[str, str]:
        name, n = row.title, 1
        while await self._skills.find(row.user_id, row.bot_id, name) is not None:
            name, n = f"{row.title[:75]} {n + 1}", n + 1
        skill = await self._skills.create(row.user_id, row.bot_id, name=name, instructions=row.request, days=row.days, at_time=row.at_time)
        return "skill", skill.id


__all__ = ["SkillError", "SuggestionError", "Suggestions"]
