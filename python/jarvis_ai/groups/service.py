"""Make, change and delete group chats. A group is a conversation with members; what is said in it is in talk.py and the orchestrator."""

from jarvis_ai.bots.models import Bot
from jarvis_ai.conversations.models import Conversation

MIN_MEMBERS, MAX_MEMBERS = 2, 6
MAX_GROUPS = 100
MAX_NAME = 60


class GroupError(Exception):
    """Worded for the user."""


class Groups:
    def __init__(self, conversations, bots) -> None:
        self._conversations = conversations
        self._bots = bots

    async def list(self, user_id: str) -> list[dict]:
        return [_view(c) for c in await self._conversations.list_groups(user_id, MAX_GROUPS)]

    async def create(self, user_id: str, bot_ids: list[str], name: str = "") -> dict:
        members = await self._members(user_id, bot_ids)
        if len(await self._conversations.list_groups(user_id, MAX_GROUPS)) >= MAX_GROUPS:
            raise GroupError(f"You can have up to {MAX_GROUPS} group chats. Delete one to make room.")
        made = await self._conversations.create_group(user_id, _name(name) or _named_after(members), [b.id for b in members])
        return _view(made)

    async def update(self, user_id: str, group_id: str, *, name: str | None = None, bot_ids: list[str] | None = None) -> dict:
        """Raises LookupError when there is no such group."""
        members = None if bot_ids is None else [b.id for b in await self._members(user_id, bot_ids)]
        changed = await self._conversations.update_group(user_id, group_id, title=_name(name or "") or None, members=members)
        if changed is None:
            raise LookupError("group not found")
        return _view(changed)

    async def delete(self, user_id: str, group_id: str) -> None:
        if not await self._conversations.delete_group(user_id, group_id):
            raise LookupError("group not found")

    async def _members(self, user_id: str, bot_ids: list[str]) -> list[Bot]:
        ids = list(dict.fromkeys(bot_ids))
        if not MIN_MEMBERS <= len(ids) <= MAX_MEMBERS:
            raise GroupError(f"Pick {MIN_MEMBERS} to {MAX_MEMBERS} bots for a group chat.")
        try:
            if not all(ids):  # resolve() would take it for the main bot, which here has an id like the others
                raise LookupError("no bot id")
            return [await self._bots.resolve(user_id, i) for i in ids]
        except LookupError:
            raise GroupError("One of these bots doesn’t exist any more. Pick the bots again.") from None


def _name(name: str) -> str:
    return " ".join(name.split())[:MAX_NAME].rstrip()


def _named_after(members: list[Bot]) -> str:
    names = [b.name for b in members]
    full = f"{', '.join(names[:-1])} and {names[-1]}"
    return full if len(full) <= MAX_NAME else _name(f"{names[0][: MAX_NAME - 14]} and {len(names) - 1} more")


def _view(c: Conversation) -> dict:
    return {
        "id": c.id, "title": c.title or "Group chat", "bot_ids": list(c.members or ()),
        "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat(),
    }
