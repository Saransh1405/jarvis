from typing import Any

from jarvis_ai.policy.policy import Tier
from jarvis_ai.reminders.actions import cancel_reminder
from jarvis_ai.tools.base import NotPossible, Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.user_settings.formatting import resolve_zone


async def _run_cancel_reminder(args: dict[str, Any], ctx: ToolContext) -> str:
    if not ctx.user_id:
        return "Error: user identity is required to cancel reminders."
    if ctx.reminders is None:
        return "Error: reminders storage is not configured."
    reminder_id = str(args.get("reminder_id", "")).strip()
    if not reminder_id:
        return "Error: reminder_id is required."
    reminder = await ctx.reminders.get_for_user(ctx.user_id, reminder_id)
    if reminder is None:
        return "I couldn't find that reminder."
    return await cancel_reminder(ctx.reminders, ctx.jobs, reminder)


async def _name_it(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """An id says nothing to the user, or to the second look."""
    reminder_id = str(args.get("reminder_id", "")).strip()
    if not ctx.user_id or ctx.reminders is None or not reminder_id:
        return args
    reminder = await ctx.reminders.get_for_user(ctx.user_id, reminder_id)
    if reminder is None:
        raise NotPossible("I couldn't find that reminder. Take the id from list_reminders.")
    return {"reminder_id": reminder_id, "reminder": reminder.message, "due": reminder.due_at.astimezone(resolve_zone(ctx.timezone)).isoformat()}


def cancel_reminder_tool() -> Tool:
    return Tool(
        name="cancel_reminder",
        description=(
            "Cancel a scheduled reminder so it will not fire. "
            "The app asks the user first when that is needed. Use the reminder id from list_reminders."
        ),
        tier=Tier.CONFIRM_REQUIRED,
        parameters={
            "type": "object",
            "properties": {
                "reminder_id": {
                    "type": "string",
                    "description": "Id of the reminder to cancel.",
                }
            },
            "required": ["reminder_id"],
        },
        async_run=_run_cancel_reminder,
        prepare=_name_it,
    )
