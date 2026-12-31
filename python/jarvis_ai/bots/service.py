"""Make, change and delete bots, and decide whether one may work right now."""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from jarvis_ai.bots.models import MAIN, Bot, BotUnavailable
from jarvis_ai.policy import rules as policy_rules

MAX_BOTS = 20
DEFAULT_LIMIT_INR = 50


class Bots:
    def __init__(
        self,
        store,
        *,
        memory=None,
        conversations=None,
        tasks=None,
        skills=None,
        findings=None,
        files=None,
        reports=None,
        usd_inr: float = 88,
        zone: str = "Asia/Kolkata",
    ) -> None:
        self._store = store
        self._memory = memory
        self._conversations = conversations
        self._tasks = tasks
        self._skills = skills  # the store
        self._findings = findings
        self._files = files
        self._reports = reports
        self._rate = Decimal(str(usd_inr))
        self._zone = ZoneInfo(zone)

    # ---------- used by chat and tasks ----------

    async def resolve(self, user_id: str, bot_id: str | None) -> Bot:
        """The bot with this id, or the main bot for None. Raises LookupError."""
        if not bot_id:
            return await self._store.main(user_id) or MAIN
        bot = await self._store.get(user_id, bot_id)
        if bot is None:
            raise LookupError("bot not found")
        return bot

    async def ready(self, user_id: str, bot_id: str | None) -> Bot:
        """The bot, if it may work now. Raises BotUnavailable when paused or out of money."""
        bot = await self.resolve(user_id, bot_id)
        if bot.paused:
            raise BotUnavailable(f"{bot.name} is paused. Start it again in Bots.")
        if bot.daily_limit_inr is not None:
            usd, _unpriced = (await self._spend(user_id)).get(bot.scope, (Decimal(0), 0))
            if usd * self._rate >= bot.daily_limit_inr:
                raise BotUnavailable(
                    f"{bot.name} has reached its limit of ₹{bot.daily_limit_inr} for today. "
                    "It can carry on after midnight, or you can raise the limit in Bots."
                )
        return bot

    async def left_today(self, user_id: str, bot: Bot) -> Decimal | None:
        """Rupees left of the daily limit. None = no limit."""
        if bot.daily_limit_inr is None:
            return None
        usd, _unpriced = (await self._spend(user_id)).get(bot.scope, (Decimal(0), 0))
        return Decimal(bot.daily_limit_inr) - usd * self._rate

    async def helpers(self, user_id: str, bot: Bot) -> list[Bot]:
        """The bots that could take work from this one now. Never the main bot, which has no job of its own."""
        others = [b for b in await self._store.list(user_id) if not b.is_main and not b.paused and b.id != bot.id]
        if not others:
            return []
        spend = await self._spend(user_id)
        return [b for b in others if b.daily_limit_inr is None or spend.get(b.scope, (Decimal(0), 0))[0] * self._rate < b.daily_limit_inr]

    async def _spend(self, user_id: str):
        midnight = datetime.now(self._zone).replace(hour=0, minute=0, second=0, microsecond=0)
        return await self._store.spend(user_id, midnight)

    async def always_allow(self, user_id: str, bot_id: str | None, tool_name: str) -> None:
        """Stop asking about this kind of action. Raises ValueError when it must always ask."""
        action = policy_rules.action_for(tool_name)
        rules = {action.id if action else tool_name: policy_rules.ALLOW}
        policy_rules.check(rules)
        bot = await self.resolve(user_id, bot_id)
        if not bot.id:  # the main bot is only stored once it is first needed
            await self._store.ensure_main(user_id)
            bot = await self._store.main(user_id)
        await self._store.add_rules(user_id, bot.id, rules)

    # ---------- used by the Bots screen ----------

    async def overview(self, user_id: str) -> list[dict]:
        await self._store.ensure_main(user_id)
        spend = await self._spend(user_id)
        return [self._view(bot, spend) for bot in await self._store.list(user_id)]

    async def one(self, user_id: str, bot_id: str) -> dict:
        return self._view(await self.resolve(user_id, bot_id), await self._spend(user_id))

    def _view(self, bot: Bot, spend) -> dict:
        usd, unpriced = spend.get(bot.scope, (Decimal(0), 0))
        return {
            "id": bot.id,
            "name": bot.name,
            "job": bot.job,
            "color": bot.color,
            "is_main": bot.is_main,
            "paused": bot.paused,
            "daily_limit_inr": bot.daily_limit_inr,
            "run_limit_inr": bot.run_limit_inr,
            "spent_today_inr": round(float(usd * self._rate), 2),
            "unpriced_calls": unpriced,
            "rules": policy_rules.view(bot.rules),
        }

    async def create(
        self,
        user_id: str,
        name: str,
        job: str,
        color: str,
        daily_limit_inr: int | None,
        run_limit_inr: int = 10,
        rules: dict[str, str] | None = None,
    ) -> dict:
        policy_rules.check(rules or {})
        await self._store.ensure_main(user_id)
        if len(await self._store.list(user_id)) >= MAX_BOTS:
            raise BotUnavailable(f"You can have up to {MAX_BOTS} bots. Delete one to make room.")
        bot = await self._store.create(user_id, name, job, color, daily_limit_inr, run_limit_inr)
        if rules:
            await self._store.add_rules(user_id, bot.id, rules)
            bot = await self.resolve(user_id, bot.id)
        return self._view(bot, {})

    async def update(self, user_id: str, bot_id: str, **fields) -> dict:
        bot = await self.resolve(user_id, bot_id)
        if bot.is_main and fields.get("paused"):
            raise BotUnavailable("Your main bot can’t be paused.")
        rules = fields.pop("rules", None)
        if rules:
            policy_rules.check(rules)
            await self._store.add_rules(user_id, bot.id, rules)
        await self._store.update(user_id, bot.id, **fields)
        return await self.one(user_id, bot.id)

    async def delete(self, user_id: str, bot_id: str) -> None:
        """Deletes its chats, files, reports, memories, tasks, skills and findings too. The bot goes last, so a failure can be tried again."""
        bot = await self.resolve(user_id, bot_id)
        if bot.is_main:
            raise BotUnavailable("Your main bot can’t be deleted.")
        await self._store.update(user_id, bot.id, paused=True)  # nothing new starts while we clean up
        if self._skills is not None:
            await self._skills.delete_for_bot(user_id, bot.id)
        if self._findings is not None:
            await self._findings.delete_all(user_id, bot.id)
        if self._tasks is not None:
            await self._tasks.delete_for_bot(user_id, bot.id)
        if self._files is not None:
            await self._files.hide_for_bot(user_id, bot.id)
        if self._reports is not None:
            await self._reports.delete_for_bot(user_id, bot.id)
        if self._conversations is not None:
            await self._conversations.delete_for_bot(user_id, bot.id)
        if self._memory is not None:
            await self._memory.for_bot(bot.id).forget_all(user_id)
        await self._store.delete(user_id, bot.id)
