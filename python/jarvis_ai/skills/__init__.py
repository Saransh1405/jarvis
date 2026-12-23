"""Skills (saved instructions) and routines (skills that run on a schedule)."""

from jarvis_ai.skills.models import Skill
from jarvis_ai.skills.service import SkillError, Skills
from jarvis_ai.skills.store import InMemorySkillsStore, SkillsRepository


def skills_store(pool=None):
    return SkillsRepository(pool) if pool is not None else InMemorySkillsStore()


__all__ = ["InMemorySkillsStore", "Skill", "SkillError", "Skills", "SkillsRepository", "skills_store"]
