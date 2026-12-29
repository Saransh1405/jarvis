"""Bots: named helpers that each have their own chats, memory, tasks and spending limit."""

from jarvis_ai.bots.models import MAIN, Bot, BotUnavailable, bot_prompt
from jarvis_ai.bots.service import Bots
from jarvis_ai.bots.store import BotsRepository, InMemoryBotsStore
from jarvis_ai.config.settings import Settings


def build_bots(settings: Settings, pool=None, *, memory=None, conversations=None, tasks=None, skills=None, findings=None, files=None, reports=None) -> Bots:
    return Bots(
        BotsRepository(pool) if pool is not None else InMemoryBotsStore(),
        memory=memory,
        conversations=conversations,
        tasks=tasks,
        skills=skills,
        findings=findings,
        files=files,
        reports=reports,
        usd_inr=settings.usd_inr,
        zone=settings.plan_limits_timezone,
    )


__all__ = ["MAIN", "Bot", "BotUnavailable", "Bots", "bot_prompt", "build_bots"]
