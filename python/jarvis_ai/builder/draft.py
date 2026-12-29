"""One model call proposes a bot; everything it says is checked here before the user sees it. Saves nothing."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from jarvis_ai.apps.catalog import APPS, App
from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.llm.patience import patiently
from jarvis_ai.policy import rules as policy_rules
from jarvis_ai.skills.models import DAY_NAMES
from jarvis_ai.tasks.planner import _json_object
from jarvis_ai.triggers import TriggerError, github, linear, notion, tidy, unfinished

logger = logging.getLogger(__name__)

MAX_QUESTIONS = 3
MAX_ROUTINES = 3
MAX_NAME, MAX_JOB, MAX_INSTRUCTIONS = 40, 500, 4000
DAILY_LIMIT, RUN_LIMIT = 50, 10  # rupees

# These reach the user's private things or the outside world, so a bot only gets the ones its job needs.
GUARDED = ("send_email", "read_email", "add_events", "read_calendar", "browser", "browser_submit",
           *(a.id for app in APPS for a in app.actions))
# "every Monday morning at 9": the schedule is a field of its own, and the job would go on saying the old one after a change.
_AT = r"\d{1,2}(?:[:.]\d\d)?(?:\s*(?:a\.m\.|p\.m\.|[ap]m\b))?"
_WHEN = re.compile(
    r"(?<!\bfor)(?<!\bof)(?<![.!?])\s+(?:on\s+)?every\s+(?:single\s+)?(?:week)?(?:day|end|week|(?:mon|tues|wednes|thurs|fri|satur|sun)day|morning|evening|night)"
    rf"(?:\s+(?:morning|afternoon|evening|night))?(?:\s+at\s+{_AT}(?:\s*(?:,|and|&)\s*(?:at\s+)?{_AT})*(?:\s+(?:utc|gmt|ist)\b)?)?(?=[\s,.;!]|$)",
    re.IGNORECASE,
)
_CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")


class DraftError(Exception):
    """Worded for the user."""


@dataclass(frozen=True)
class Can:
    """What this user's bots can really do today, and what the user would have to do first."""

    missing: dict[str, str] = field(default_factory=dict)  # action id -> what is needed before it works
    routines_full: str = ""  # why no more routines can be turned on, if so
    apps: tuple[App, ...] = ()  # the ones this server can connect to


@dataclass
class RoutineDraft:
    name: str
    instructions: str
    days: list[int] = field(default_factory=list)  # empty = only when asked
    time: str = ""
    holidays: str = ""  # whose holidays to look up, e.g. "NSE stock market"
    trigger: dict[str, Any] | None = None  # what starts it instead; see triggers/. Without emails or an address, the user still has to say which

    @property
    def unfinished(self) -> bool:
        return self.trigger is not None and unfinished(self.trigger)


@dataclass
class Draft:
    """Exactly one of these is filled in: questions, cannot, or name with the rest."""

    questions: list[str] = field(default_factory=list)
    cannot: str = ""
    instead: str = ""  # with cannot: a description that would work
    name: str = ""
    job: str = ""
    rules: dict[str, str] = field(default_factory=dict)
    routines: list[RoutineDraft] = field(default_factory=list)
    limits: list[str] = field(default_factory=list)  # parts of the request it can't do
    setup: list[str] = field(default_factory=list)  # what the user must do first
    daily_limit_inr: int = DAILY_LIMIT
    run_limit_inr: int = RUN_LIMIT


SYSTEM = """You set up bots for Jarvis, a personal assistant app. The user describes a job in their own words, and you fill in the bot's setup for them to check. You only write the setup. You never do the job.

A bot is an AI assistant that can:
- talk with the user about anything: explain, teach, practise, plan, write, give ideas and feedback
- web: search the web and read public pages, such as news, prices, blogs, product pages and public posts that a search finds
- read_email, send_email: the user's own Gmail, with the files in emails
- read_calendar, add_events: the user's own Google Calendar
- browser: open a website and use it, with logins the user does themselves
- browser_submit: press send, post, buy or book on a website, after asking the user each time
APPS- set reminders, save notes, remember what it told the user before
- make live reports: a page in the app with key numbers, charts, tables and buttons, which a routine can keep up to date and the user can share as a link
- run by itself at a fixed time on chosen days of the week, each routine at most once a day, at most 3 routines
- start a routine within a minute or two when an email arrives in the user's Gmail, chosen by who sent it, or words in its subject or text. The bot is shown that email
- start a routine within 15 minutes when one web page changes: something new appears on it, or its price changes or drops. It works only with the page's exact address and only on public pages. The bot is shown what changed
- start a routine when another app or website sends a webhook, a message to the routine's private web address. Most shop, form, payment, booking and error tracking tools can, such as Shopify, Typeform, Stripe, Calendly, Sentry, PagerDuty and Zapier, and so can the user's own code. The bot is shown what was sent, but can't open or change anything in that app
APP_STARTS- show its results in the app and as a notification, so it never needs email just to report to the user

A bot can't yet:
- connect to accounts in other apps, such as Slack, NOT_YETInstagram, X, WhatsApp or ad accounts. It can still search the web for what is public about them
APPS_CANNOT- start when something happens in an app that isn't listed above and can't send webhooks, such as a new post on a social network. It checks at a set time instead
- start on every email there is. The user has to say which ones
- run every hour, all day long, or on a day of the month
- make or edit pictures, video or files, make phone calls, or trade or move money

Reply with JSON only, in one of three shapes. Nearly every request gets shape 1.

Shape 1, the setup:
{"name": "", "job": "", "needs": [], "routines": [{"name": "", "instructions": "", "days": [], "time": "", "holidays": "", "email": null, "page": null, "webhook": falseAPP_KEYS}], "limits": [], "daily_limit_inr": null}
When the bot can do only part of the request, or can do it only less often or from public pages, still give the setup for the part it can do, and say the rest in limits.
- name: 1 to 3 words that say what the bot is for.
- job: who the bot is and how it always works, at most 400 characters, speaking to the bot as "you" and about "the user". Facts it always needs, such as the user's company, and standing rules, such as never emailing anyone. No days, times or spending limits, because those have their own fields.
- needs: only the abilities the job really uses, by the names above: web, read_email, send_email, read_calendar, add_events, browser, browser_submitAPP_NEEDS. Leave out anything the user forbids.
- routines: the work it repeats, or an empty list when the user only wants to talk with the bot.
  - instructions: what to do in one run, complete enough to follow without having seen this conversation: what to find, for which names, how recent, how many, and what the report must contain. Keep every number, name and wish the user gave. Never invent one they didn't, such as a company, a price or a website. No days or times.
  - days and time: when it runs. If the user gave no time, choose a sensible one. 24-hour clock, the user's own time zone. When they want it only when they ask, an empty list and an empty string.
  - holidays: when the user says to skip holidays, whose they are, such as \"NSE stock market\" or \"India public holidays\". The app looks up the dates. Otherwise an empty string.
  - email: only when the work starts because an email arrives, otherwise null. {"from": [], "subject": [], "words": []}, with days empty and time an empty string. from: the email addresses or domains, only ones the user gave. subject and words: short phrases that such an email has in its subject, or anywhere in it. One phrase of a list is enough, but each list that isn't empty must match. When the user names a kind of email, such as invoices, put its usual subject words in subject. When they mean certain people, such as clients, and gave no address or domain, that is a fact only the user knows, so ask for it with shape 2. Add read_email to needs. In the instructions call it "the email", and never tell the bot to search for it.
  - page: only when the work starts because one web page or its price changes, and the user gave its address, otherwise null. {"url": "", "watch": "new", "words": [], "below": null}, with days empty and time an empty string. url: exactly as the user wrote it. watch: "new" when something new appears on the page, "price" when its price goes up or down, "drop" when its price goes down. words: with "new", short phrases when only new text with one of them counts, such as "in stock". below: with "drop", the price the user named, as a plain number, so that only that price or less counts. When they want to hear of a change at once, "the moment" or "as soon as" it happens, but gave no address of the page, ask for it with shape 2. When they gave days or a time, such as every morning, use days and time instead. Add web to needs. In the instructions say "the page" and what to tell the user about the change, and never tell the bot to check whether it changed.
  - webhook: true only when the work starts because something happens in another app that can send webhooks, such as a new order, form answer, payment or error, or when the user says webhook. Otherwise false. Then days are empty, time is an empty string, and email and page are null. The user connects the two apps later, so never ask for an address or a key, and never list the connection in limits. When the user says that an email tells them of it, use email instead. In the instructions say "what was sent", what to look for in it and what to tell the user.
APP_FIELDS- limits: only parts of the request it can't do, each with what it does instead, one short plain sentence to the user. An empty list when it can do everything asked. Never list things it can do, days it skips, or rules and spending limits the user set. When the work depends on what someone posts on Instagram, X, LinkedIn or similar, say that it only sees the posts a web search finds.
- daily_limit_inr: only when the user names the most it may spend in rupees a day, otherwise null.

Shape 2, questions: {"questions": ["..."]}
Only when the bot would be useless without a fact that only the user knows, such as what their company sells, or who "my competitor" is. This includes a bare role with no work named. At most 3, each one short sentence. Never ask about the time, the format, the length, or anything you can choose sensibly, because the user can change those on the next screen. Never ask for passwords.

Shape 3, refusal: {"cannot": "...", "instead": "..."}
Only when the thing the user asked for is itself impossible, so that a bot without it would be no use to them. cannot: one or two plain sentences to the user. instead: the closest job a bot can do, written the way the user would ask for it.

Examples.

Request: every friday evening find new vegan places in Pune, max 4, and don't show me Zomato links. also book a table when one looks good. not on public holidays, and spend under 30 rupees a day
{"name": "Vegan Finder", "job": "You find vegan places to eat in Pune for the user. Never use or link to Zomato. Give the address and a link for every place.", "needs": ["web", "browser", "browser_submit"], "routines": [{"name": "New vegan places", "instructions": "Find up to 4 vegan restaurants or cafes in Pune that opened or were first reviewed in the last 30 days. For each, give its name, area, what it serves, a price range and a link that is not Zomato. If one takes bookings on its website, offer to book a table.", "days": ["fri"], "time": "18:00", "holidays": "India public holidays"}], "limits": ["It asks you before each booking, so it can't book a table while you are away."], "daily_limit_inr": 30}

Request: post on our Pinterest the moment a new sari arrives in my shop
{"questions": ["What is the web address of your shop?"]}

The same request, after the user said: saripalace.example
{"name": "Sari Posts", "job": "You help the user share new saris from their shop, saripalace.example, on Pinterest. Write warmly and never invent details about a sari.", "needs": ["web"], "routines": [{"name": "New arrivals", "instructions": "Find the saris that are new on the page. For each, give its name, price and link, and write a ready-to-use Pinterest title and description. If nothing new is a sari, say so in one line.", "days": [], "time": "", "holidays": "", "email": null, "page": {"url": "saripalace.example", "watch": "new", "words": [], "below": null}}], "limits": ["It can't connect to Pinterest yet, so it writes each post for you to publish.", "It looks at your shop every 15 minutes, not the moment something arrives."], "daily_limit_inr": null}

Request: whenever acme.example mails me an order, draft an answer that says when it ships, our orders ship in 3 days
{"name": "Order Replies", "job": "You answer order emails for the user. Orders ship in 3 days. Be short and polite.", "needs": ["read_email", "send_email"], "routines": [{"name": "Answer an order", "instructions": "Read the email. If it is an order, write a reply that thanks them, repeats what they ordered and says it ships in 3 days, and send it as a reply in the same conversation. If it isn't an order, say so in one line and send nothing.", "days": [], "time": "", "holidays": "", "email": {"from": ["acme.example"], "subject": [], "words": []}}], "limits": [], "daily_limit_inr": null}

Request: when someone fills in my typeform, tell me if they sound like a serious buyer. we sell office chairs in bulk
{"name": "Lead Checker", "job": "You check new leads for the user, who sells office chairs in bulk. Be brief and honest.", "needs": [], "routines": [{"name": "Check a lead", "instructions": "Read the form answers that were sent. Say whether this sounds like a serious buyer of office chairs in bulk, and why, in at most 3 lines. Then list the name, company, quantity and contact details they gave.", "days": [], "time": "", "holidays": "", "email": null, "page": null, "webhook": true}], "limits": [], "daily_limit_inr": null}

Request: help me get ready for job interviews
{"name": "Interview Coach", "job": "You help the user practise for job interviews. Ask one question at a time, wait for the answer, then say what was good and what to improve. Ask which role they are applying for if you don't know it.", "needs": [], "routines": [], "limits": [], "daily_limit_inr": null}

Request: i need an HR bot
{"questions": ["What should it do for you, such as writing job posts or answering policy questions?", "What does your company do?"]}
"""


# What starts a routine in an app: (what it can do, the field for it). Only said when the server is set up for the app.
_STARTS = {
    "github": (
        "start a routine within a few minutes when something happens on GitHub in repositories the user picked: a pull request is opened, a review is asked from the user or is given, "
        "an issue is made or assigned to the user, someone comments, or checks (tests, builds) fail. The bot is shown it",
        'github: only when the work starts because of something on GitHub, otherwise null. {"watch": "pull", "repo": "", "branch": "", "words": []}, with days empty and time an '
        'empty string. watch: "pull" when a pull request is opened, "review_asked" when the user is asked to review one, "review" when someone has reviewed one, "issue" when an '
        'issue is made, "assigned" when one is given to the user, "comment" when someone comments, "failed" when checks, tests or a build fail. repo: owner/name, only when the user '
        'wrote it, otherwise an empty string, which means all repositories they picked, so that is never a question to the user: "answer comments on my GitHub issues" is complete, with {"watch": "comment", "repo": "", "branch": "", "words": []}. branch: only with "failed", when the user named one. words: short phrases when only ones '
        'with one of them in the title count. Never use webhook or email for GitHub. Add github_read to needs, and github_review only when the bot should post a review or comment. '
        'In the instructions say "the pull request", "the issue", "the comment" or "the failed checks" and what to do with it, and never tell the bot to look for new ones. To judge code it must read the pull request\'s diff, so say that.',
    ),
    "linear": (
        "start a routine within a few minutes when an issue in the user's Linear is made, is assigned to the user, or reaches a status such as Done. The bot is shown that issue",
        'linear: only when the work starts because of an issue in Linear, otherwise null. {"watch": "new", "status": "", "team": "", "words": []}, with days empty and '
        'time an empty string. watch: "new" when an issue is made, "assigned" when one is given to the user, "status" when one moves to a status. status: with "status", '
        'its name, such as "Done". team: only a team the user named. words: short phrases when only issues with one of them in the title count. Add linear_read to needs. '
        'In the instructions say "the issue" and what to do with it, and never tell the bot to look for new ones.',
    ),
    "notion": (
        "start a routine within a few minutes when something new is in one of the user's Notion databases, when one Notion page changes, or when someone comments on one page. It needs the link of it. The bot is shown what is new",
        'notion: only when the work starts because of a change in Notion, otherwise null. {"watch": "new", "url": ""}, with days empty and time an empty string. watch: "new" '
        'when something is added to a database, table, board or list, "change" when the text of one page changes, "comment" when a comment by someone on a page is what starts it, not when the bot should write one. url: the link exactly as the user wrote it, or an empty '
        "string when they gave none, because the next screen asks for it. Never use page for something in Notion. Add notion_read to needs. In the instructions say \"the new "
        'entry", "the page" or "the comment" and what to do with it, and never tell the bot to look for changes.',
    ),
}


def system_for(apps: tuple[App, ...]) -> str:
    """What a bot can do depends on the apps this server is set up for."""
    lines = "".join(f"- {a.id}: {a.can}\n" for app in apps for a in app.actions)
    if apps:
        lines += "  To post or change something in an app, a bot needs the ability to see it too.\n"
    not_yet = "".join(f"{app.name}, " for app in APPS if app not in apps)
    needs = "".join(f", {a.id}" for app in apps for a in app.actions)
    starts = [app.id for app in apps if app.id in _STARTS]
    return SYSTEM.replace("APPS- set", f"{lines}- set").replace("NOT_YET", not_yet).replace("APP_NEEDS", needs).replace(
        "APPS_CANNOT", "".join(f"- {app.cannot}\n" for app in apps)
    ).replace("APP_STARTS", "".join(f"- {_STARTS[a][0]}\n" for a in starts)).replace(
        "APP_FIELDS", "".join(f"  - {_STARTS[a][1]}\n" for a in starts)
    ).replace("APP_KEYS", "".join(f', "{a}": null' for a in starts))


LOOK_AGAIN = (
    "You refused this request:\n{why}\nLook again. If a bot could do a useful part of it, do it once a day instead of at once, work from public pages, "
    "or write something for the user to use themselves, reply with the setup for that and put what it can't do in limits. If a fact is "
    "missing, ask for it. Refuse again only if the thing the user asked for is itself impossible."
)
NO_MORE_QUESTIONS = "You have asked your questions, so reply with the setup now, not with more questions."
SKIPPED = (
    " Where there is no answer, never make the fact up or write a guess, such as a company or an industry. Write the setup so it is useful "
    "without that fact, and tell the bot in its job to ask the user for it when they talk."
)

# Apps people ask for that bots can't connect to, unless the server is set up for them. Take one out when it joins apps/catalog.py.
_UNCONNECTED = {
    name: re.compile(pattern)
    for name, pattern in {
        **{app.name: app.mentioned for app in APPS},
        "Slack": r"\bSlack\b|(?i:\b(?:on|in|to|my|our) slack\b)",
        "Instagram": r"(?i:\binsta(?:gram)?\b)",
        "X": r"(?i:\btwitter\b|\bx\.com\b|\btweets?\b)|\b(?:on|to|from) X\b",
        "Facebook": r"(?i:\bfacebook\b)",
        "LinkedIn": r"(?i:\blinked\s?in\b)",
        "WhatsApp": r"(?i:\bwhats\s?app\b)",
    }.items()
}


def _limits(raw: object, said: str, needs: set[str], apps: tuple[App, ...] = ()) -> list[str]:
    """What it can't connect to is said by code: models leave it out, and the user would find out only after the bot failed."""
    lines = [line for line in _lines(raw, 300, 6) if "spend" not in line.lower()]  # spending limits always work
    named = [name for name, pattern in _UNCONNECTED.items() if pattern.search(said) and name not in {app.name for app in apps}]
    if not named or needs & {"browser", "browser_submit"}:  # there the user signs in to the site themselves
        return lines
    apps = named[0] if len(named) == 1 else f"{', '.join(named[:-1])} or {named[-1]}"
    return [f"It can’t connect to {apps} yet. It can only work from what is public there, and can’t post or reply for you."] + [
        line for line in lines if not any(name in line for name in named if len(name) > 1)
    ]


def _line(value: object, limit: int) -> str:
    """One tidy line, cut at a word."""
    text = " ".join(str(value or "").split()) if isinstance(value, (str, int, float)) else ""
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def _lines(value: object, limit: int, count: int) -> list[str]:
    found = [_line(v, limit) for v in value] if isinstance(value, list) else []
    return list(dict.fromkeys(filter(None, found)))[:count]


def _sentences(text: str, limit: int) -> str:
    """Whole sentences up to the limit: half a rule could mean the opposite."""
    if len(text) <= limit:
        return text
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s)", text[: limit + 1])]
    return text[: ends[-1]] if ends else _line(text, limit)


def _email(raw: object, said: str) -> dict[str, Any] | None:
    """What starts it. A sender the user never wrote is made up."""
    if not isinstance(raw, dict):
        return None
    lists = {k: [v for v in ([raw[k]] if isinstance(raw.get(k), str) else raw.get(k) or []) if isinstance(v, str)][:10] for k in ("from", "subject", "words")}
    lists["from"] = [s for s in lists["from"] if s.strip().lstrip("@").lower() in said.lower()]
    try:
        return tidy({"kind": "email", **lists})
    except TriggerError:  # nothing usable: the user fills it in
        return {"kind": "email", "from": [], "subject": [], "words": []}


def _page(raw: object, said: str) -> dict[str, Any] | None:
    """What starts it. Only an address and a price that the user wrote: a made-up page would be watched for nothing."""
    if not isinstance(raw, dict):
        return None

    def bare(address: str) -> str:
        return re.sub(r"^https?://|^www\.", "", re.sub(r"^https?://", "", address.lower())).rstrip("/.,;:!?")

    wanted = bare(str(raw.get("url") or ""))
    written = [w.strip("()<>[]\"'“”‘’.,;:!?") for w in said.split() if "." in w]
    site = [w for w in written if wanted and bare(w).split("/")[0] == wanted.split("/")[0]]
    url = next((w for w in site if bare(w) == wanted), site[0] if site else "")
    below = raw.get("below") if type(raw.get("below")) in (int, float) else None
    if below is not None:
        plain = said.lower().replace(",", "")
        if not (re.search(rf"(?<![\d.]){re.escape(f'{below:g}' if below < 1e6 else str(below).removesuffix('.0'))}(?![\d])", plain)
                or re.search(rf"(?<![\d.]){below / 1000:g}\s?k\b", plain)):
            below = None
    trigger = {
        "kind": "page",
        "watch": raw.get("watch") if raw.get("watch") in ("new", "price", "drop") else "new",
        "words": [w for w in raw.get("words") or [] if isinstance(w, str)][:10] if isinstance(raw.get("words"), list) else [],
        "below": below,
    }
    try:
        return tidy(trigger | {"url": url})
    except TriggerError:  # the user fills in the address
        return tidy(trigger | {"url": "a.example"}) | {"url": ""}


def _linear(raw: object, said: str) -> dict[str, Any] | None:
    """What starts it. A team the user never named is made up."""
    if not isinstance(raw, dict):
        return None
    watch, status, team = (raw.get(k) if isinstance(raw.get(k), str) else "" for k in ("watch", "status", "team"))
    words = [w for w in raw["words"] if isinstance(w, str)][:10] if isinstance(raw.get("words"), list) else []
    trigger = {"kind": "linear", "watch": watch if watch in linear.WATCH else "new", "status": status, "team": team if team.lower() in said.lower() else "", "words": words}
    try:
        return tidy(trigger)
    except TriggerError:  # the user fills in the status
        return tidy(trigger | {"status": "x"}) | {"status": ""}


def _github(raw: object, said: str) -> dict[str, Any] | None:
    """What starts it. A repository or branch the user never named is made up."""
    if not isinstance(raw, dict):
        return None
    repo, branch = github.repo_name(raw.get("repo")), raw.get("branch") if isinstance(raw.get("branch"), str) else ""
    words = [w for w in raw["words"] if isinstance(w, str)][:10] if isinstance(raw.get("words"), list) else []
    return tidy({
        "kind": "github", "watch": raw.get("watch") if raw.get("watch") in github.WATCH else "pull", "words": words,
        "repo": repo if repo.lower() in said.lower() else "", "branch": branch if branch.lower() in said.lower() else "",
    })


def _notion(raw: object, said: str) -> dict[str, Any] | None:
    """What starts it. Only a link the user wrote."""
    if not isinstance(raw, dict):
        return None
    watch = raw.get("watch") if raw.get("watch") in notion.WATCH else "new"
    if watch == "change" and _COMMENTED.search(said):  # models mix these up
        watch = "comment"
    elif watch == "comment" and not _COMMENTED.search(said) and _INTO.search(said):
        watch = "new"
    links = []
    for word in said.split():
        try:
            links.append(tidy({"kind": "notion", "watch": watch, "url": word.strip("()<>[]\"'“”‘’.,;:!")}))
        except TriggerError:
            pass
    wanted = str(raw.get("url") or "")
    return next((t for t in links if t["url"].partition("?")[0].partition("://")[2] in wanted), links[0] if links else {"kind": "notion", "watch": watch, "url": ""})


_INTO = re.compile(r"\b(?:add(?:s|ed)?|database|new (?:entry|row|item|record|lead|customer|task))\b", re.IGNORECASE)
# A comment is what starts it, and not what the bot should write.
_COMMENTED = re.compile(
    r"\bnew (?:comments?|repl(?:y|ies))\b|\bcomments on\b|\bcommented\b|\bcomments? (?:is|are|appears?|comes?)\b|\brepl(?:y|ies) (?:to|in|on|under)\b[^.]*\bcomments?\b", re.IGNORECASE
)
_OPEN_LIST = re.compile(r'\}\s*,(\s*"limits"\s*:)')  # models forget to close the list of routines


def _trigger(raw: dict, said: str) -> dict[str, Any] | None:
    kinds = (("github", _github), ("linear", _linear), ("notion", _notion), ("page", _page), ("email", _email))
    if not raw.get("notion") and isinstance(page := raw.get("page"), dict) and notion.is_link(url := str(page.get("url") or "")):
        # Models put a link to Notion here, but it needs the user's connection.
        raw = raw | {"page": None, "notion": {"watch": "comment" if _COMMENTED.search(said) else "new" if "?v=" in url or _INTO.search(f"{raw.get('instructions')} {said}") else "change", "url": url}}
    found = [t for name, read in kinds if (t := read(raw.get(name), said)) is not None]
    # Models fill in several, with all but one of them empty.
    if ready := next((t for t in found if not unfinished(t)), None):
        return ready
    return tidy({"kind": "webhook"}) if raw.get("webhook") is True else found[0] if found else None


# What the user still has to fill in.
_LEFT = {
    "email": "Say which emails start “{name}”.",
    "page": "Give the address of the page that starts “{name}”.",
    "linear": "Say which status in Linear starts “{name}”.",
    "notion": "Give the link of the Notion page or database that starts “{name}”.",
}


def _routine(raw: object, said: str) -> RoutineDraft | None:
    if not isinstance(raw, dict):
        return None
    instructions = str(raw.get("instructions") or "").strip()[:MAX_INSTRUCTIONS]
    if not instructions:
        return None
    if (trigger := _trigger(raw, said)) is not None and not raw.get("days"):
        return RoutineDraft(name=_line(raw.get("name"), 80) or "Its work", instructions=instructions, trigger=trigger)
    named = raw.get("days") if isinstance(raw.get("days"), list) else []
    days = sorted({DAY_NAMES.index(d) for d in (str(n).lower()[:3] for n in named) if d in DAY_NAMES})
    clock = _CLOCK.fullmatch(str(raw.get("time") or "").strip())
    if clock and not days:  # "at 9:30" with no days means every day
        days = list(range(7))
    time = f"{int(clock[1]):02d}:{clock[2]}" if clock else "09:00"
    return RoutineDraft(
        name=_line(raw.get("name"), 80) or "Its work",
        instructions=instructions,
        days=days,
        time=time if days else "",
        holidays=_line(raw.get("holidays"), 100) if days else "",
    )


def _routines(raw: object, said: str) -> list[RoutineDraft]:
    found = [r for r in (_routine(x, said) for x in (raw if isinstance(raw, list) else [])) if r is not None][:MAX_ROUTINES]
    names: set[str] = set()
    for routine in found:  # a bot can't have two skills with one name
        base, n = routine.name, 1
        while routine.name.casefold() in names:
            n += 1
            routine.name = f"{base[:76]} {n}"
        names.add(routine.name.casefold())
    return found


def rules_for(needs: set[str]) -> dict[str, str]:
    """Never for what the job doesn't use. What it does use gets its default, so only the user can stop it asking."""
    if "browser_submit" in needs:
        needs = needs | {"browser"}
    needs = needs | {app.actions[0].id for app in APPS for a in app.actions if a.id in needs}  # it can't comment on what it can't see
    apps = {a: policy_rules.BY_ID[a].default for a in policy_rules.APPS_OFF if a in needs}  # said out loud, because apps are off without it
    return {action: policy_rules.NEVER for action in GUARDED if action not in needs} | apps


def read_draft(text: str, said: str, can: Can, *, may_ask: bool) -> Draft | None:
    """Check the model's reply. None when it can't be used. said = everything the user wrote."""
    data = _json_object(text) or _json_object(_OPEN_LIST.sub(r"}],\1", text))
    if data is None:
        return None
    questions = _lines(data.get("questions"), 200, MAX_QUESTIONS)
    if questions and not data.get("job"):
        return Draft(questions=questions) if may_ask else None
    if (cannot := _line(data.get("cannot"), 400)) and not data.get("job"):
        return Draft(cannot=cannot, instead=_line(data.get("instead"), 500))

    name = _line(data.get("name"), MAX_NAME)
    job = _sentences(" ".join(str(data.get("job") or "").split()), MAX_JOB)
    needs = {n for n in _lines(data.get("needs"), 40, 20) if n in policy_rules.BY_ID}
    needs -= {a.id for app in APPS if app not in can.apps for a in app.actions}
    routines = _routines(data.get("routines"), said)
    shown = {"email": "read_email", "page": "web", "github": "github_read", "linear": "linear_read", "notion": "notion_read"}  # it is shown what started it
    needs |= {shown[r.trigger["kind"]] for r in routines if r.trigger and r.trigger["kind"] in shown}
    if any(r.days for r in routines):
        job = _WHEN.sub("", job)
    if not name or not job:
        return None
    setup = list(dict.fromkeys(can.missing[n] for n in policy_rules.BY_ID if n in needs and n in can.missing))
    setup += [
        _LEFT[r.trigger["kind"]].format(name=r.name)
        for r in routines if r.unfinished
    ]
    setup += [f"Get the address of “{r.name}” once the bot is made, and give it to the app that starts it." for r in routines if (r.trigger or {}).get("kind") == "webhook"]
    if can.routines_full and any(r.days or r.trigger for r in routines):
        setup.append(can.routines_full)
    limit = data.get("daily_limit_inr")
    named = type(limit) is int and 1 <= limit <= 100_000 and re.search(rf"(?<!\d){limit}(?!\d)", said.replace(",", ""))
    daily = limit if named else DAILY_LIMIT
    return Draft(
        name=name,
        job=job,
        rules=rules_for(needs),
        routines=routines,
        limits=_limits(data.get("limits"), said, needs, can.apps),
        setup=setup,
        daily_limit_inr=daily,
        run_limit_inr=min(RUN_LIMIT, daily),
    )


async def draft_bot(llm, description: str, answers: list[tuple[str, str]], can: Can, *, now: str = "") -> Draft:
    """answers = (question, what the user said) from the one round of questions. Raises DraftError."""
    asked = "".join(f"\n\nYou asked: {q}\nThe user said: {a or '(no answer)'}" for q, a in answers)
    prompt = f"The user's time now: {now}\n\nThe job, in the user's words:\n{description}{asked}"
    if answers:
        prompt += f"\n\n{NO_MORE_QUESTIONS}{'' if all(a for _, a in answers) else SKIPPED}"
    said = "\n".join([description, *(a for _, a in answers)])
    refused: Draft | None = None
    for _attempt in range(2):
        again = f"\n\n{LOOK_AGAIN.format(why=refused.cannot)}" if refused else ""
        reply = await patiently(lambda: llm.complete(prompt + again, system=system_for(can.apps)))
        draft = read_draft(reply, said, can, may_ask=not answers)
        if draft is None:
            logger.warning("the bot draft could not be read: %.80s", reply)
        elif draft.cannot and refused is None:
            refused = draft  # models refuse too easily, so it has to say it twice
        else:
            if draft.name:  # a skipped question is a fact the bot doesn't have
                draft.setup += [f"You skipped this, so add it to the job below if it matters: {q}" for q, a in answers if not a]
            return draft
    if refused is not None:
        return refused
    raise DraftError("I couldn’t turn that into a bot. Try saying it another way, or set it up by hand.")


async def what_it_can(user_id: str, *, google=None, browsers=None, web=None, billing=None, skills=None, apps=None) -> Can:
    """Looked up, not guessed: what is connected and what the plan allows."""
    missing: dict[str, str] = {}
    if web is None:
        missing["web"] = "Web search isn’t set up on this server, so it can’t look anything up yet."
    status = await google.status(user_id) if google is not None else {}
    live = status.get("status") == "active"
    for actions, scope, name in (
        (("read_email",), "gmail", "Gmail"),
        (("send_email",), "gmail_send", "Gmail"),
        (("read_calendar", "add_events"), "calendar", "Google Calendar"),
    ):
        if google is None:
            missing |= dict.fromkeys(actions, f"{name} isn’t set up on this server yet.")
        elif not (live and status.get(scope)):
            missing |= dict.fromkeys(actions, f"Connect {name} in Apps first.")
    if apps is not None:
        missing |= await apps.missing(user_id)
    if browsers is None:
        missing |= dict.fromkeys(("browser", "browser_submit"), "Using websites isn’t set up on this server yet.")
    elif not await browsers.enabled(user_id):
        missing |= dict.fromkeys(("browser", "browser_submit"), "Using websites needs the Pro plan.")
    full = ""
    if billing is not None and skills is not None:
        on = [s for s in await skills.list(user_id) if s.is_routine and not s.paused]
        try:
            await billing.check_routines(user_id, len(on))
        except PlanLimitError as exc:
            full = f"You can create it, but not turn its routine on yet. {exc}"
    return Can(missing=missing, routines_full=full, apps=apps.apps if apps is not None else ())
