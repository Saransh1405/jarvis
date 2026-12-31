"""The message that asks for a yes names its action, so a chat opened later can still answer it."""

import re

_ACTION_ID = re.compile(r"\(action `([0-9a-f-]{36})`\)")  # as _needs_confirm_message in orchestrator/agent_loop.py writes it


def action_id_in(text: str | None) -> str | None:
    found = _ACTION_ID.search(text or "")
    return found[1] if found else None
