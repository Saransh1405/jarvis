"""Ready-made bots. Each is only words, written the way the bot builder's model would, and goes through the same checks. Opening one calls no model."""

import json
from dataclasses import dataclass, field, replace
from typing import Any

from jarvis_ai.apps.catalog import APPS
from jarvis_ai.builder.draft import Can, Draft, read_draft
from jarvis_ai.policy import rules as policy_rules

MAX_ANSWER = 150
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri"]


@dataclass(frozen=True)
class Question:
    """A fact only the user knows. What they say goes after the label, into the job and into what the routine does."""

    text: str
    label: str
    example: str = ""


@dataclass(frozen=True)
class Template:
    id: str
    name: str
    about: str  # one line for the card
    job: str
    needs: tuple[str, ...]
    routine: dict[str, Any] | None = None  # as in the reply shape of builder/draft.py
    limits: tuple[str, ...] = ()
    questions: tuple[Question, ...] = ()
    off: tuple[str, ...] = field(default=())  # also never, though other bots may

    @property
    def apps(self) -> set[str]:
        return {app.id for app in APPS for a in app.actions if a.id in self.needs}


# A bot that reads what strangers write next to something private gets no web: a trick in the text would have no page to send it to.
_NO_WEB = ("web", "api_get", "api_send")

TEMPLATES = (
    Template(
        id="pull-request-reviewer",
        name="Pull Request Reviewer",
        about="Reads each new pull request and writes a review for you to approve",
        job="You review pull requests on GitHub for the user. Be specific, kind and brief. Only name problems you can point to in the code, and never guess.",
        needs=("github_read", "github_review"),
        off=_NO_WEB,
        questions=(Question("What should it look at most? (optional)", "Look most at", "Security and missing tests"),),
        routine={
            "name": "Review a pull request",
            "instructions": "Read the pull request's details and its diff, and the reviews it already has. Look for mistakes that would break something, security problems, "
            "missing error handling and missing tests. Leave out matters of taste and anything an earlier review already said.\n"
            "Post one review of the pull request, not a plain comment, with the verdict that only comments. First 1 or 2 sentences on what the pull request does, then each problem with its file and line, why it matters and how to fix it, "
            "the most serious first. If you find no problems, say that and what you checked.",
            "github": {"watch": "pull", "repo": "", "branch": "", "words": []},
        },
        limits=("It asks you before it posts each review.", "It can’t approve or merge a pull request, or change code."),
    ),
    Template(
        id="marketing",
        name="Marketing Bot",
        about="Writes three posts a week for your business, ready to publish",
        job="You help the user market their business. Write plainly and warmly, without hype. Never invent facts, numbers or customers.",
        needs=("web",),
        questions=(
            Question("What do you sell, and to whom?", "The user’s business", "Handmade office chairs, to small companies in Pune"),
            Question("What is your website? (optional)", "Its website", "chairs.example"),
        ),
        routine={
            "name": "Posts for the week",
            "instructions": "Plan and write 3 social media posts for the user's business, ready to publish, each on a different idea and under 100 words. To find ideas, read the user's website if you know it, "
            "and search for what their customers ask and care about and what similar businesses post. A page of any age is fine for an idea.\n"
            "For each post, give the text, the idea behind it in one line, a suggestion for a picture, and a link to the source if the post states a fact. Don't mention dates or other companies in a post. "
            "Don't repeat ideas from earlier weeks.",
            "days": ["mon"], "time": "09:00",
        },
        limits=("It writes the posts and you publish them. It can’t post to Instagram, X or LinkedIn.", "It only sees the public posts that a web search finds."),
    ),
    Template(
        id="inbox-helper",
        name="Inbox Helper",
        about="Sorts your new email each morning and writes replies for you to check",
        job="You help the user keep up with their email. Write replies the way the user writes: short and polite. Never promise a date, a price or anything else they haven’t agreed to.",
        needs=("read_email", "send_email"),
        off=_NO_WEB,
        routine={
            "name": "Morning inbox",
            "instructions": "Search for the email that came in since the last working day: in:inbox newer_than:1d, or newer_than:3d on a Monday. Read the ones that may need the user.\n"
            "Report them in three groups: Needs you, Can wait, and Ignore. For each one in Needs you, give the sender, what they want, by when, and a reply ready to send. "
            "For Can wait, one line each. For Ignore, only the senders. Send nothing. The user will say in the chat which replies to send.",
            "days": WEEKDAYS, "time": "08:00",
        },
        limits=("It asks you before it sends an email.", "It can’t archive, label or delete email."),
    ),
    Template(
        id="meeting-prep",
        name="Meeting Prep",
        about="Briefs you on the people and companies you’re meeting today",
        job="You prepare the user for their meetings. Be brief, give a link for each fact, and say so when you aren’t sure that you found the right person.",
        needs=("read_calendar", "web"),
        questions=(Question("What does your company do? (optional)", "The user’s company", "We make payroll software for shops"),),
        routine={
            "name": "Today’s meetings",
            "instructions": "Look at today's events in the user's calendar. Leave out events with no other people, and people from the user's own company.\n"
            "For each meeting left, look up the people and their company on the web. Search only for names and companies, never for what an event's title or notes say. "
            "Report the time and who is coming, then for each: who they are, what their company does, one or two recent pieces of news, and 3 good questions to ask. At most 150 words a meeting. "
            "If there are no meetings with others today, say so in one line.",
            "days": WEEKDAYS, "time": "08:00",
        },
        limits=("It only finds what is public about a person. It can’t open LinkedIn profiles that need a login.",),
    ),
    Template(
        id="rival-watch",
        name="Rival Watch",
        about="Tells you each week what your rivals changed",
        job="You watch the user’s rivals. Report facts with a link and a date, and keep what you think it means apart from them.",
        needs=("web",),
        questions=(
            Question("Which companies are your rivals?", "Rivals", "Acme, Globex"),
            Question("What do you sell?", "The user sells", "Payroll software for shops"),
        ),
        routine={
            "name": "What rivals changed",
            "instructions": "For each rival, check their website, prices, news or blog, and job openings. Compare with what you reported before, and report only what is new or different: "
            "what changed, when, the link, and in one line what it may mean for the user. The first time, report how things stand now. If nothing changed for a rival, say so in one line.",
            "days": ["mon"], "time": "09:00",
        },
        limits=("It checks once a week, so it doesn’t see a change the moment it happens.",),
    ),
    Template(
        id="customer-finder",
        name="Customer Finder",
        about="Finds likely customers each week and writes a first message to each",
        job="You find new customers for the user. Only use what a person or company made public for business. Never invent a name, an address or a fact about them.",
        needs=("web", "send_email"),
        questions=(
            Question("What do you sell?", "The user sells", "Payroll software"),
            Question("Who is your ideal customer?", "Ideal customer", "Shops in Bengaluru with 10 to 50 staff"),
        ),
        routine={
            "name": "New customers",
            "instructions": "Find up to 10 companies that fit and that you haven't reported before. For each, give its name, website, why it fits, whom to write to and the business address they publish, if any, "
            "with a link that shows it. Then write a first message of at most 80 words that mentions something true about them. Send nothing. The user will say in the chat which ones to send.",
            "days": ["tue"], "time": "09:00",
        },
        limits=("It asks you before it sends an email.", "It only finds people and addresses that are on public pages."),
    ),
    Template(
        id="trip-planner",
        name="Trip Planner",
        about="Compares flights and stays, and writes a plan for each day",
        job="You plan trips for the user. Ask for dates, places, budget and who is coming if you don’t know them. Compare a few flights and stays with prices and links, the way back too, "
        "then write a plan for each day and end with the total for everyone against the budget. Say when you saw a price, because prices change.",
        needs=("web",),
        limits=("It doesn’t book. It gives you links so you can.", "It sees the prices on public pages, which may be out of date."),
    ),
)
TO_WRITE = "(write it here)"
BY_ID = {t.id: t for t in TEMPLATES}


def offered(apps: tuple) -> list[Template]:
    """The ones that work on this server."""
    have = {app.id for app in apps}
    return [t for t in TEMPLATES if t.apps <= have]


def fill(template: Template, answers: list[str], can: Can) -> Draft:
    """The setup to check. An answer left out is said, so the user can add it."""
    said = [" ".join(a.split())[:MAX_ANSWER].rstrip(" .") for a in answers] + [""] * len(template.questions)
    asked = list(zip(template.questions, said, strict=False))
    skipped = [q for q, a in asked if not a and "(optional)" not in q.text]
    routine = template.routine
    if routine:  # small models overlook what only the job says
        lines = [f"{q.label}: {a or TO_WRITE}" for q, a in asked if a or q in skipped]
        if skipped:
            lines.append(f"If a line above still says {TO_WRITE}, ask the user for it in one line and stop.")
        routine = routine | {"instructions": "\n".join([*lines, routine["instructions"]])}
    data = {
        "name": template.name, "job": " ".join([template.job, *(f"{q.label}: {a}." for q, a in asked if a)]), "needs": list(template.needs),
        "routines": [routine] if routine else [], "limits": list(template.limits),
    }
    draft = read_draft(json.dumps(data), "", can, may_ask=False)
    assert draft is not None  # tests open every template
    notes = [f"You skipped a question. Put your answer where it says “{TO_WRITE}” below: {q.text}" for q in skipped]
    return replace(draft, setup=draft.setup + notes, rules=draft.rules | {a: policy_rules.NEVER for a in template.off})
