"""Save a reviewed setup: the bot, what it may do, and its routines, which start switched off."""

import logging

logger = logging.getLogger(__name__)


async def build(bots, skills, user_id: str, *, rules: dict[str, str], routines: list[dict], **fields) -> dict:
    """All of it or none of it. Raises BotUnavailable, SkillError or ValueError, worded for the user."""
    bot = await bots.create(user_id, rules=rules, **fields)
    try:
        for routine in routines:
            await skills.create(user_id, bot["id"], paused=True, **routine)
    except Exception:
        try:
            await bots.delete(user_id, bot["id"])
        except Exception:
            logger.exception("could not remove the half-made bot %s", bot["id"])
        raise
    return bot
