"""Make and change bots from a chat.

Each request becomes a card of plain lines plus the exact plan behind it. The user approves the card, and only the plan it was
made from is carried out, so nothing a model writes later can alter it.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots.models import Bot, BotUnavailable
from jarvis_ai.builder.build import build
from jarvis_ai.builder.draft import (
    _CLOCK, _WHEN, MAX_JOB, MAX_NAME, MAX_ROUTINES, DraftError, _trigger, _limits, _line, _lines, _routine, _sentences, draft_bot, what_it_can,
)
from jarvis_ai.builder.improve import _ADDRESS, _NOTES, _RULE, _SENTENCE, ASK_MORE, improve
from jarvis_ai.llm.patience import patiently
from jarvis_ai.policy import rules as policy_rules
from jarvis_ai.skills.models import DAY_NAMES, Skill
from jarvis_ai.skills.service import SkillError, tidy_days
from jarvis_ai.tasks.planner import _json_object
from jarvis_ai.tools.base import NotPossible
from jarvis_ai.triggers import describe, unfinished
from jarvis_ai.user_settings.formatting import now_local_iso
from jarvis_ai.user_settings.tz import resolve_zone

logger = logging.getLogger(__name__)

COLOR = "#6a4ce2"
MAX_INR = {"daily_limit_inr": 100_000, "run_limit_inr": 10_000}
_STRICT = (policy_rules.ALLOW, policy_rules.ASK, policy_rules.NEVER)
_ALWAYS_ASKED = ("cancel_reminders", "forget", "forget_all", "save_skills", "change_bots")  # the same for every new bot, so left off the card
_CHOICES = {policy_rules.ALLOW: "yes, by itself", policy_rules.ASK: "only after asking you", policy_rules.NEVER: "never"}
_START = re.compile(
    r"\b(?:turn|switch|put)\b[^.\n]{0,60}\bon\b(?! (?:mon|tue|wed|thu|fri|sat|sun|week))|\b(?:re)?start\b(?! (?:at|from|with))|\b(?:resume|activate|enable|chalu|shuru)\b",
    re.IGNORECASE,
)
_TIMING = re.compile(r"\b(?:week(?:end|day)s?|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|at \d|\d\s?[ap]m|earlier|later)\b", re.IGNORECASE)
_MAILING = re.compile(r"^(?:never|don[’']t|do not|stop|no)\b.{0,20}\be?-?mail", re.IGNORECASE)  # a permission, already dealt with
_NUMBER = re.compile(r"(?<![\w.])\d+(?!\d|\s*(?:min|hour|hr))")
_FREER = re.compile(r"\b(?:without (?:asking|my|permission|approval)|freely|by (?:it|your)self|(?:stop|don[’']t|no need to) ask(?:ing)?)\b", re.IGNORECASE)
_ANOTHER = re.compile(r"\b(?:new|another|second|copy|similar|like)\b", re.IGNORECASE)
HOLIDAYS = "To skip holidays by name, open the routine’s schedule on the bot’s page. I can look the dates up there."
_DELETE = re.compile(r"\b(?:delete|remove|get rid of)\b", re.IGNORECASE)
NO_DELETE = "A bot can only be deleted on its own page in Bots. I can pause it from here."
NO_LOOSER = "I can only make its permissions stricter from a chat. To let it do more by itself, change what it may do on its page in Bots."
NOTHING = "I found nothing to change in {name} from that. Ask them what exactly should be different."
WHICH_EMAILS = "Ask the user which emails should start “{name}”: from which addresses or domains, or with which words in the subject or text."
WHICH_PAGE = "Ask the user for the exact web address of the page that should start “{name}”."
WHICH = {
    "email": WHICH_EMAILS,
    "page": WHICH_PAGE,
    "linear": "Ask the user which status in Linear should start “{name}”, such as Done.",
    "notion": "Ask the user for the link of the Notion page or database that should start “{name}”. In Notion it is under Share, Copy link.",
}
GET_ADDRESS = "Tell the user to open “{name}” in Routines, press Get its address, and paste that into the app that should start it. You can’t see the address."
CHANGED_SINCE = "“{name}” has changed since I showed you this, so I saved nothing. Tell me again what you want to change."

SYSTEM = """You turn what a user wants changed about one of their bots into exact changes. A bot is an AI assistant in the Jarvis app. It has a job (who it is and how it always works), permissions, spending limits, and routines: work it repeats by itself, each with instructions and a schedule. You get its setup now and the user's wish. Another step rewrites a routine's instructions, so you only pass on what should be different in them.

Reply with JSON only, with just the keys the wish needs. {} when nothing in it is a change to the bot.
- "wishes": always first: every single thing the user wants, a few words each. "3 points, no crypto and in Hindi at 8" is four wishes. Then carry out every one of them with the keys below.
- "question": one short question, only when you can't tell what should change or which routine is meant. Then leave out everything else.
- "name": a new name for the bot.
- "job": the complete new job, at most 400 characters. Only when the wish changes who the bot is, its tone or a rule for everything it does, or when the job itself mentions the thing that changes. Keep every other sentence word for word. No days, times, permissions or spending limits.
- "paused": true to pause the whole bot, false to start it again. Never for days off, such as weekends: that is "days".
- "daily_limit_inr", "run_limit_inr": the most it may spend in rupees in a day, or on one task. Only a number the user gave.
- "permissions": what it may do, such as {"send_email": "never"}. Values: "allow" (by itself), "ask" (after asking the user), "never". Only for what the user wants it to be allowed or not allowed to do. Say what the user wants even when it gives the bot more freedom, because the app decides about that: "you can send emails without asking" is {"send_email": "allow"}, and "ask me before you use the web" is {"web": "ask"}. The names: PERMISSIONS.
- "routines": a list with one entry for each routine that changes: {"name": its exact name now, plus only what changes}
  - "feedback": a list of everything that should be different in what it does or in its result, one entry for each wish, in the user's words, also when the job changes for the same reason. Never days, times or permissions: being allowed to send emails is not a change to a routine.
  - "days": the complete new list, such as ["mon", "tue"]. Weekdays are mon to fri.
  - "time": the new time, 24-hour HH:MM.
  - "email": when it should start because an email arrives, instead of at a time: {"from": [addresses or domains the user gave], "subject": [phrases in the subject], "words": [phrases anywhere in it]}. The complete new lists. Then leave out days and time.
  - "page": when it should start because one web page or its price changes, instead of at a time: {"url": its address, "watch": "new" (something new appears on it), "price" (its price changes) or "drop" (its price goes down), "words": with "new", phrases when only new text with one of them counts, "below": with "drop", the price the user named}. Give all of it again when any part changes. Then leave out days and time.
  - "webhook": true when it should start because another app sends a webhook, such as a new order or form answer, instead of at a time. Then leave out days and time.
  - "github": when it should start because of something on GitHub, instead of at a time: {"watch": "pull" (a pull request is opened), "review_asked" (the user is asked for a review), "review" (someone reviews one), "issue" (an issue is made), "assigned" (one is given to the user), "comment" (someone comments) or "failed" (checks or tests fail), "repo": owner/name if the user gave it, else an empty string, "branch": only with "failed", if the user named one, "words": phrases when only ones with one of them in the title count}. Then leave out days and time.
  - "linear": when it should start because of an issue in Linear, instead of at a time: {"watch": "new" (an issue is made), "assigned" (one is given to the user) or "status" (one reaches a status), "status": with "status", its name, "team": only a team the user named, "words": phrases when only issues with one of them in the title count}. Then leave out days and time.
  - "notion": when it should start because of a change in Notion, instead of at a time: {"watch": "new" (something is added to a database) "change" (the text of a page changes) or "comment" (someone comments on a page), "url": its link, or an empty string when the user gave none}. Then leave out days and time.
  - "skip_dates": days off, YYYY-MM-DD. Only dates the user gave, never a holiday's name.
  - "on": true to turn it on, false to turn it off. Only when the user says to start or stop it, never because another part changes. When they say to start the bot and it isn't paused, turn on its routines that are off.
  - "new_name": only when the user wants another name.
- "add": a list of new routines, only when the user wants extra work on a schedule beside what it does now: {"name", "instructions": what to do in one run, complete enough to follow without this conversation, "days": all seven unless the user named some, "time"}, or with "email", "page", "webhook", "github", "linear" or "notion", as above, in place of days and time
- "holidays": true when the user wants days off for holidays they only named, such as Diwali or market holidays.
- "cannot": wishes that none of these can carry out, a few words each, such as deleting the bot.

Never invent a wish, a name, a number or a web address that the user didn't give.

Example. The bot has one routine, "New vegan places", every Friday at 18:00, and its job says "You find vegan places to eat in Pune. Never link to Zomato."
The wish: "do it mon and thu at 8am, max 3 places, never send mails, and zomato is fine now"
{"wishes": ["Monday and Thursday", "at 8", "at most 3 places", "never send emails", "Zomato links are fine"], "job": "You find vegan places to eat in Pune.", "permissions": {"send_email": "never"}, "routines": [{"name": "New vegan places", "days": ["mon", "thu"], "time": "08:00", "feedback": ["at most 3 places", "Zomato links are fine now"]}]}
The same bot, and the wish: "be more fun when you talk to me"
{"wishes": ["more fun when talking"], "job": "You find vegan places to eat in Pune. Never link to Zomato. Be playful and fun when you talk with the user."}
""".replace("PERMISSIONS", ", ".join(f"{a.id} ({a.label.lower()})" for a in policy_rules.ACTIONS))


def _which(trigger: dict) -> str:
    return WHICH[trigger["kind"]]


def when(days: list[int] | None, at_time: str | None, skip: list[str] | None = None, trigger: dict | None = None) -> str:
    """For the user, e.g. "Weekdays at 9:30 am"."""
    if trigger:
        text = describe(trigger)
        return text[0].upper() + text[1:]
    if not days or not at_time:
        return "Only when you ask"
    days = sorted(days)
    named = {tuple(range(7)): "Every day", tuple(range(5)): "Weekdays", (5, 6): "Weekends"}.get(tuple(days))
    hour, minute = map(int, at_time.split(":"))
    text = f"{named or ', '.join(DAY_NAMES[d].capitalize() for d in days)} at {hour % 12 or 12}:{minute:02d} {'am' if hour < 12 else 'pm'}"
    return text + (f", except {', '.join(skip)}" if skip else "")


def _coming(day: str, today: str) -> str:
    """Models write "26 January" as this year's even when it has passed."""
    if re.match(r"\d{4}-\d\d-\d\d", day) and day[:10] < today:
        year = int(today[:4]) + (day[4:10] < today[4:])
        return f"{year}{day[4:]}"
    return day


def _reschedules(data: dict) -> bool:
    """"Pause weekends" is about days, though models also pause the whole bot for it."""
    routines = data["routines"] if isinstance(data.get("routines"), list) else []
    return any(isinstance(r, dict) and (r.get("days") or r.get("time")) for r in routines)


def _named_dates(data: dict) -> bool:
    routines = data["routines"] if isinstance(data.get("routines"), list) else []
    return any(isinstance(r, dict) and r.get("skip_dates") for r in routines)


def _same_number(job: str, changes: list[dict]) -> str:
    """The job may say "5 stories" too, and would contradict a routine that now says 3."""
    for c in changes:
        old, new = ({*re.findall(r"\d+", c[k].get("instructions", ""))} for k in ("was", "new"))
        if len(old - new) == len(new - old) == 1:
            job = re.sub(rf"(?<![\w.,:]){(old - new).pop()}(?![\w:%]|[.,]\d)", (new - old).pop(), job)
    return job


def _money(amount: int | None) -> str:
    return "no limit" if amount is None else f"₹{amount}"


def _both(before: str, after: str) -> str:
    return f"Before: {before or 'nothing'}\nAfter: {after or 'nothing'}"


class BotChat:
    def __init__(self, bots, skills, *, user_settings, google=None, browsers=None, web=None, billing=None, apps=None) -> None:
        self._bots, self._skills, self._settings = bots, skills, user_settings
        self._services = {"google": google, "browsers": browsers, "web": web, "billing": billing, "apps": apps}
        self._apps = apps.apps if apps is not None else ()

    async def _now(self, user_id: str) -> str:
        zone = (await self._settings.get(user_id)).timezone or "UTC"
        return f"{now_local_iso(zone)} ({zone})"

    async def prompt(self, user_id: str, bot: Bot) -> str:
        """What the chatting model must know to use the tools."""
        if policy_rules.choice(bot.rules, "change_bot") == policy_rules.NEVER:
            return ""
        if not bot.is_main:
            return (
                "When the user wants something about you or your results to be different from now on, call change_bot at once instead of only "
                "agreeing, because you won't remember it otherwise. For example: be friendlier, write it in Hindi, run at 8, turn yourself on, "
                "stop covering a topic, never send emails. You can't create bots or change other ones: they do that in the chat with Jarvis."
            )
        others = [f"- {b['name']}{' (paused)' if b['paused'] else ''}: {_line(b['job'], 150)}" for b in await self._bots.overview(user_id) if not b["is_main"]]
        return (
            "The user can have bots: helpers with their own job, chats and schedule. Call create_bot when they ask for a bot, an agent or an "
            "assistant for a job. Call change_bot when they want one of their bots changed, stopped or started. A reminder, a note, a question or one piece of "
            "work is not a bot, so do those as usual.\nTheir bots:" + ("\n" + "\n".join(others) if others else " none yet")
        )

    async def not_about_a_bot(self, user_id: str, said: str) -> None:
        """Models make a second bot, or a skill of their own, when the user wants one of their bots changed. Raises NotPossible."""
        names = [b["name"] for b in await self._bots.overview(user_id) if not b["is_main"]]
        if meant := next((n for n in names if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", said, re.IGNORECASE)), None):
            raise NotPossible(f"The user is talking about their bot {meant}. Call change_bot for it now, with everything they said.")

    # ---------- making one ----------

    async def propose_new(self, llm, user_id: str, description: str, answers: str = "", said: str = "") -> dict:
        """The card for a new bot. Raises NotPossible with what to tell or ask the user."""
        if len(description) < 3:
            raise NotPossible("Ask the user what the bot should do.")
        if not _ANOTHER.search(said):
            await self.not_about_a_bot(user_id, said)
        can = await what_it_can(user_id, skills=self._skills, **self._services)
        given = [("What else should I know?", answers)] if answers else []
        try:
            made = await draft_bot(llm, description, given, can, now=await self._now(user_id))
        except DraftError as exc:
            raise NotPossible(str(exc)) from None
        if made.questions:
            raise NotPossible(
                "Nothing is made yet. Ask the user this, and nothing else: " + " ".join(made.questions)
                + " When they reply, call create_bot again with the same description and their reply in answers."
            )
        if made.cannot:
            idea = f" Suggest this instead: {made.instead}" if made.instead else ""
            raise NotPossible(f"A bot can't do this. Tell the user why: {made.cannot}{idea}")
        if vague := next((r for r in made.routines if r.unfinished), None):
            raise NotPossible(
                f"Nothing is made yet. {_which(vague.trigger).format(name=vague.name)} When they reply, call create_bot again with the same description "
                "and their reply in answers."
            )
        first = made.setup + [
            f"Add the {r.holidays} holidays to the schedule of “{r.name}”, on the bot’s page, or it runs on them too." for r in made.routines if r.holidays
        ]
        rules = policy_rules.view(made.rules)
        may = {c: ", ".join(r["label"].lower() for r in rules if r["choice"] == c and r["id"] not in _ALWAYS_ASKED) for c in _STRICT}
        return {
            "name": made.name,
            "job": made.job,
            **{f"Routine “{r.name}”": f"{when(r.days, r.time, trigger=r.trigger)}\n{r.instructions}" for r in made.routines},
            "by_itself": may[policy_rules.ALLOW],
            "after_asking_you": may[policy_rules.ASK],
            "never": may[policy_rules.NEVER],
            "spending_limit": f"{_money(made.daily_limit_inr)} a day, {_money(made.run_limit_inr)} a task",
            "good_to_know": "\n".join(made.limits),
            "before_it_can_work": "\n".join(first),
            "plan": {
                "name": made.name, "job": made.job, "color": COLOR, "rules": made.rules,
                "daily_limit_inr": made.daily_limit_inr, "run_limit_inr": made.run_limit_inr,
                "routines": [
                    {"name": r.name, "instructions": r.instructions, "days": r.days or None, "at_time": r.time or None, "trigger": r.trigger}
                    for r in made.routines
                ],
            },
        }

    async def create(self, user_id: str, plan: dict) -> tuple[str, str | None]:
        """What to tell the user, and the bot's id when it was made."""
        try:
            bot = await build(self._bots, self._skills, user_id, **plan)
        except (BotUnavailable, SkillError, ValueError) as exc:
            return f"I couldn’t create it. {exc}", None
        timed = any(r["days"] or r.get("trigger") for r in plan["routines"])
        nxt = "Its routine is off. Open it in Bots to try it, then turn it on." if timed else "Open it in Bots to give it work or chat with it."
        return f"“{bot['name']}” is ready. {nxt}", bot["id"]

    # ---------- changing one ----------

    async def _find(self, user_id: str, scope: str | None, name: str) -> Bot:
        everyone = await self._bots.overview(user_id)  # also stores the main bot, so it has an id
        own = next(b for b in everyone if (b["is_main"] if scope is None else b["id"] == scope))
        wanted = name.strip().strip("“”\"'").casefold()
        found = [b for b in everyone if b["name"].casefold() == wanted] or [
            b for b in everyone if wanted and (wanted in b["name"].casefold() or b["name"].casefold() in wanted)
        ]
        if not wanted or own in found or (scope is None and wanted in ("jarvis", "you", "yourself", "main")):
            found = [own]
        elif scope is not None and not found:
            found = [own]  # a bot in its own chat can only mean itself
        if scope is not None and found != [own]:
            raise NotPossible("You can only change yourself. Tell the user to ask Jarvis in the main chat, or to open that bot in Bots.")
        if not found:
            names = ", ".join(b["name"] for b in everyone if not b["is_main"]) or "none yet"
            raise NotPossible(f"There is no bot with that name. The user's bots: {names}. Ask which one they mean.")
        if len(found) > 1:
            raise NotPossible("More than one bot fits that name. Ask the user which one, or to change it on its page in Bots: "
                              + ", ".join(b["name"] for b in found))
        return await self._bots.resolve(user_id, found[0]["id"])

    async def propose_change(self, llm, user_id: str, scope: str | None, name: str, wish: str, said: str = "") -> dict:
        """The card for a change. said = the user's own message. Raises NotPossible with what to tell or ask the user."""
        bot = await self._find(user_id, scope, name)
        if len(wish) < 2:
            raise NotPossible(f"Ask the user what should be different about {bot.name}.")
        skills = await self._skills.for_bot(user_id, bot.scope)
        prompt = f"The user's time now: {await self._now(user_id)}\n\n{self._setup(bot, skills)}\n\nThe wish:\n{wish}"
        if said and said != wish:
            prompt += f"\n\nThe user's own last message, in case the wish leaves something out:\n{said}"
            wish = f"{wish}\n{said}"
        today = datetime.now(resolve_zone((await self._settings.get(user_id)).timezone or "UTC")).date().isoformat()
        data = None
        for _attempt in range(2):
            reply = await patiently(lambda: llm.complete(prompt, system=SYSTEM))
            if (data := _json_object(reply)) is not None:
                break
            logger.warning("the bot change could not be read: %.80s", reply)
        if data is None:
            raise NotPossible("I couldn’t work that out. Ask the user to say it another way.")
        for key in ("routines", "add"):  # models send a single one without its list
            if isinstance(data.get(key), dict):
                data[key] = [data[key]]
        if question := _line(data.get("question"), 200):
            raise NotPossible(f"Nothing is changed yet. Ask the user: {question}")

        shown: dict[str, str] = {}
        notes = _limits([], wish, set(), self._apps)
        fields = self._bot_fields(bot, data, wish, shown, notes)
        rules = self._stricter(bot, data.get("permissions"), shown, notes)
        after = {**bot.rules, **rules}
        changes = []
        for raw in data["routines"] if isinstance(data.get("routines"), list) else []:
            if isinstance(raw, dict) and (change := await self._routine_change(llm, raw, skills, after, wish, today, shown, notes)):
                if change["id"] not in [c["id"] for c in changes]:
                    changes.append(change)
        if "job" not in fields and (job := _same_number(bot.job, changes)) != bot.job:
            fields["job"], shown["job"] = job, _both(bot.job, job)
        added = self._added(data.get("add"), skills, wish, shown, notes)
        cannot = _lines(data.get("cannot"), 120, 4)
        notes += [NO_DELETE if _DELETE.search(w) else f"I can’t do this from a chat: {w}." for w in cannot]
        if not cannot and _DELETE.search(wish) and not (fields or rules or changes or added):
            notes.append(NO_DELETE)
        given = {int(n) for n in _NUMBER.findall(wish.split("\n")[-1].replace(",", ""))}
        if shown and (lost := given - {int(n) for text in shown.values() for n in re.findall(r"\d+", text.split("\nAfter: ")[-1])}):
            notes.append(f"Please check: you said {', '.join(map(str, sorted(lost)))}, which isn’t in these changes.")
        if data.get("holidays") is True or (_named_dates(data) and not re.search(r"\d", wish)):
            notes.append(HOLIDAYS)
        if not rules and _FREER.search(wish):
            notes.append(NO_LOOSER)
        if not (fields or rules or changes or added):
            raise NotPossible("Nothing was changed. Tell the user: " + (" ".join(dict.fromkeys(notes)) or NOTHING.format(name=bot.name)))
        return {
            "bot": bot.name,
            **shown,
            "good_to_know": "\n".join(dict.fromkeys(notes)),
            "plan": {
                "bot_id": bot.id, "name": bot.name, "fields": fields, "rules": rules, "routines": changes, "add": added,
                "was": {**{k: getattr(bot, k) for k in fields}, "rules": {k: self._choice(bot, k) for k in rules}},
            },
        }

    def _setup(self, bot: Bot, skills: list[Skill]) -> str:
        lines = [
            f"The bot: {bot.name}{' (the main assistant)' if bot.is_main else ''}{', paused' if bot.paused else ''}",
            f"Its job: {bot.job or '(none)'}",
            f"Spending limits: {_money(bot.daily_limit_inr)} a day, {_money(bot.run_limit_inr)} a task",
            "Permissions: " + ", ".join(f"{r['id']}={r['choice']}" for r in policy_rules.view(bot.rules)),
        ]
        for s in skills:
            state = (", turned off" if s.paused else ", turned on") if s.is_routine else ""
            lines.append(f"Routine “{s.name}” ({s.when() or 'only when asked'}{state}): {s.instructions}")
        return "\n".join(lines if skills else [*lines, "Routines: none"])

    @staticmethod
    def _choice(bot: Bot, action: str) -> str:
        return bot.rules.get(action, policy_rules.BY_ID[action].default)

    def _bot_fields(self, bot: Bot, data: dict, wish: str, shown: dict, notes: list[str]) -> dict:
        fields: dict = {}
        if (name := _line(data.get("name"), MAX_NAME)) and name != bot.name:
            fields["name"], shown["name"] = name, _both(bot.name, name)
        job = " ".join(data["job"].split()) if isinstance(data.get("job"), str) else ""
        if job:
            job = _sentences(_WHEN.sub("", job), MAX_JOB)
            if any(a.rstrip(".,;:") not in f"{bot.job}\n{wish}" for a in _ADDRESS.findall(job)):
                job = ""  # not something the user or the old job said
        if job and job != bot.job:
            fields["job"], shown["job"] = job, _both(bot.job, job)
            lost = [s for s in _SENTENCE.split(bot.job) if _RULE.search(s) and s.rstrip(".!?").lower() not in job.lower()]
            if lost:
                notes.append(f"Please check: this rule in its job was changed or taken out: “{_line(' '.join(lost), 300)}”")
        if isinstance(paused := data.get("paused"), bool) and paused != bot.paused and not (paused and _reschedules(data)):
            if bot.is_main:
                notes.append("Your main bot can’t be paused.")
            else:
                fields["paused"], shown["status"] = paused, "Paused. It does nothing until you start it again" if paused else "Started again"
        for key, label in (("daily_limit_inr", "most_it_may_spend_in_a_day"), ("run_limit_inr", "most_it_may_spend_on_a_task")):
            amount, now = data.get(key), getattr(bot, key)
            said = type(amount) is int and re.search(rf"(?<!\d){amount}(?!\d)", wish.replace(",", ""))
            if said and 1 <= amount <= MAX_INR[key] and amount != now:
                fields[key], shown[label] = amount, _both(_money(now), _money(amount))
        return fields

    def _stricter(self, bot: Bot, asked: object, shown: dict, notes: list[str]) -> dict[str, str]:
        """Only ever less freedom than now, whatever was asked for."""
        rules: dict[str, str] = {}
        for action, picked in asked.items() if isinstance(asked, dict) else ():
            if action not in policy_rules.BY_ID or picked not in _STRICT:
                continue
            now = self._choice(bot, action)
            if _STRICT.index(picked) > _STRICT.index(now):
                rules[action] = picked
                shown[policy_rules.BY_ID[action].label] = _both(_CHOICES[now], _CHOICES[picked])
            elif picked != now:
                notes.append(NO_LOOSER)
        return rules

    async def _routine_change(
        self, llm, raw: dict, skills: list[Skill], rules: dict, wish: str, today: str, shown: dict, notes: list[str]
    ) -> dict | None:
        wanted = _line(raw.get("name"), 80).casefold()
        skill = next((s for s in skills if s.name.casefold() == wanted), None) or (skills[0] if len(skills) == 1 else None)
        if skill is None:
            return None
        new: dict = {}
        if (name := _line(raw.get("new_name"), 80)) and name != skill.name:
            new["name"], shown[f"Name of “{skill.name}”"] = name, _both(skill.name, name)
        said = raw.get("feedback")
        entries = _lines(said if isinstance(said, list) else [said], 400, 6)
        if raw.get("days") or raw.get("time"):  # the schedule is a field of its own, and a run can't follow "pause weekends"
            entries = [e for e in entries if len(e.split()) > 6 or not _TIMING.search(e)]
        if feedback := "\n".join(e for e in entries if not _MAILING.search(e)):
            try:
                made = await improve(llm, instructions=skill.instructions, steps=skill.steps, feedback=feedback, result="", rules=rules, apps=self._apps)
            except DraftError as exc:
                notes.append(str(exc))
            else:
                # The schedule is changed right here, so being told to change it elsewhere would be wrong.
                note = made.note.replace(_NOTES["schedule"], "").replace(_NOTES["send_email"], "").strip()
                if note and note != ASK_MORE:
                    notes.append(note)
                if made.instructions != skill.instructions:
                    new["instructions"] = made.instructions
                    shown[f"What “{skill.name}” does"] = _both(skill.instructions, made.instructions)
                if made.steps != skill.steps:
                    new["steps"] = made.steps
                    shown[f"Steps of “{skill.name}”"] = _both("; ".join(skill.steps), "; ".join(made.steps))
        known = f"{wish}\n{skill.trigger['url']}" if skill.trigger and "url" in skill.trigger else wish
        if (trigger := _trigger(raw, known)) and not (raw.get("days") or raw.get("time")):
            if unfinished(trigger):
                notes.append(_which(trigger).format(name=skill.name))
            elif trigger != skill.trigger:
                new["trigger"] = trigger
                if trigger["kind"] == "webhook":
                    notes.append(GET_ADDRESS.format(name=skill.name))
                shown[f"When “{skill.name}” runs"] = _both(
                    when(skill.days, skill.at_time, skill.skip, skill.trigger), when(None, None, trigger=trigger)
                )
        else:
            self._schedule(raw, skill, today, bool(re.search(r"\d", wish)), new, shown, notes)  # without a number, the date is a guess
        if isinstance(on := raw.get("on"), bool) and on == skill.paused and (not on or _START.search(wish)):  # models turn things on unasked
            if skill.is_routine or "days" in new or "trigger" in new:
                new["paused"], shown[f"“{skill.name}” is"] = not on, _both("off" if on else "on", "on" if on else "off")
        elif ("days" in new or "trigger" in new) and not skill.is_routine:  # like a new routine: tried first, then turned on
            new["paused"] = True
            notes.append(f"“{skill.name}” is off until you turn it on.")
        return {"id": skill.id, "name": skill.name, "new": new, "was": {k: getattr(skill, k) for k in new}} if new else None

    @staticmethod
    def _schedule(raw: dict, skill: Skill, today: str, dated: bool, new: dict, shown: dict, notes: list[str]) -> None:
        named = raw.get("days") if isinstance(raw.get("days"), list) else []
        days = sorted({DAY_NAMES.index(d) for d in (str(n).lower()[:3] for n in named) if d in DAY_NAMES})
        clock = _CLOCK.fullmatch(str(raw.get("time") or "").strip())
        skip = list(skill.skip)
        if dated and isinstance(raw.get("skip_dates"), list) and raw["skip_dates"]:
            try:
                skip = tidy_days([*skill.skip, *(_coming(str(d), today) for d in raw["skip_dates"])])
            except SkillError as exc:
                notes.append(str(exc))
        if not (days or clock or skip != skill.skip):
            return
        days = days or list(skill.days or range(7))
        time = f"{int(clock[1]):02d}:{clock[2]}" if clock else skill.at_time or "09:00"
        if (days, time, skip) != (skill.days, skill.at_time, skill.skip):
            new |= {"days": days, "at_time": time, "skip": skip}
            shown[f"When “{skill.name}” runs"] = _both(when(skill.days, skill.at_time, skill.skip, skill.trigger), when(days, time, skip))

    @staticmethod
    def _added(raw: object, skills: list[Skill], wish: str, shown: dict, notes: list[str]) -> list[dict]:
        taken = {s.name.casefold() for s in skills}
        added = []
        for r in filter(None, (_routine(x, wish) for x in (raw if isinstance(raw, list) else []))):
            made_up = any(a.rstrip(".,;:") not in wish for a in _ADDRESS.findall(r.instructions))
            if made_up or r.name.casefold() in taken or len(added) == MAX_ROUTINES:
                continue
            if r.unfinished:
                notes.append(_which(r.trigger).format(name=r.name))
                continue
            if r.trigger and r.trigger["kind"] == "webhook":
                notes.append(GET_ADDRESS.format(name=r.name))
            taken.add(r.name.casefold())
            added.append({"name": r.name, "instructions": r.instructions, "days": r.days or None, "at_time": r.time or None, "trigger": r.trigger})
            off = ". It’s off until you turn it on" if r.days or r.trigger else ""
            shown[f"New routine “{r.name}”"] = f"{when(r.days, r.time, trigger=r.trigger)}{off}\n{r.instructions}"
        return added

    async def change(self, user_id: str, plan: dict) -> tuple[str, str | None]:
        """What to tell the user, and the bot's id. Saves nothing when the bot is no longer what the card showed."""
        try:
            bot = await self._bots.resolve(user_id, plan["bot_id"])
        except LookupError:
            return f"“{plan['name']}” doesn’t exist any more, so I saved nothing.", None
        skills = {s.id: s for s in await self._skills.for_bot(user_id, bot.scope)}
        was = dict(plan["was"])
        same = all(self._choice(bot, k) == v for k, v in was.pop("rules").items()) and all(getattr(bot, k) == v for k, v in was.items())
        for c in plan["routines"]:
            same = same and c["id"] in skills and all(getattr(skills[c["id"]], k) == v for k, v in c["was"].items())
        if not same:
            return CHANGED_SINCE.format(name=bot.name), bot.id

        saved = False
        try:
            if plan["rules"]:  # the safe part first: it can't fail for want of room
                await self._bots.update(user_id, bot.id, rules=plan["rules"])
                saved = True
            for c in plan["routines"]:
                await self._skills.update(user_id, c["id"], **c["new"])
                saved = True
            for routine in plan["add"]:
                await self._skills.create(user_id, bot.id, paused=True, **routine)
                saved = True
            if plan["fields"]:
                await self._bots.update(user_id, bot.id, **plan["fields"])
        except (BotUnavailable, PlanLimitError, SkillError, LookupError, ValueError) as exc:
            part = "I saved only part of it. Check the bot’s page in Bots." if saved else "I saved nothing."
            return f"{exc} {part}", bot.id
        name = plan["fields"].get("name", bot.name)
        return f"Saved. “{name}” works this way from now on.", bot.id
