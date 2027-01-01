"""Turn a task request into steps: rules first, then one call to the big model."""

import json
import re
from dataclasses import dataclass, field
from typing import Any

from jarvis_ai.apps.catalog import APPS
from jarvis_ai.orchestrator.routing import try_extract_calculator_expression
from jarvis_ai.tasks.models import StepSpec
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.registry import ToolRegistry

MAX_STEPS = 6
MAX_NAME = 120
MAX_TITLE = 80

PLAN_SYSTEM = (
    "You plan background tasks for JARVIS, a personal assistant. "
    "Split the request into 1 to 6 short steps a smaller model can do one at a time. "
    "Prefer fewer steps. When a step is exactly one tool call whose arguments you already "
    "know, give the tool and its arguments so it runs without a model. "
    "Use exactly the argument names listed for that tool. Write times as ISO-8601 with the user's UTC offset. "
    "If an argument needs something an earlier step finds out, leave the tool out of that step: never write a "
    "placeholder. Being reminded of something, once or repeatedly, is set_reminder and never save_skill. "
    "Approval is asked for automatically, so it is not a step. "
    "The user gets the text of the last step. So writing something, such as facts, ideas, a plan or a list, is one step without a "
    "tool that writes all of it, never one step for each item. Save a note only when the request asks for a note. "
    "Some requests are open-ended: finding out, researching, comparing, tracking or reviewing, where the next move depends "
    "on what the last one turned up. For those give no steps. Reply "
    '{"title": "...", "done_when": ["At least 3 launches from the last 7 days, each with its date and a link", '
    '"For each launch, what people said about it, with a source"]}. '
    "done_when is 2 to 5 short lines saying what the finished result must contain, never what to do. Write "
    "them as exactly as in that example. Cover every part of the request, with "
    "numbers and dates where they fit. "
    "When such a request is about news or recent events, also give \"since\": the first day that still counts as new, as "
    "YYYY-MM-DD. The latest or today's news starts 2 days ago, this week 7 days ago, trends or no period given 30 days ago. "
    "Leave since out when the request is not about recent events, such as comparing prices, plans or products. "
    "When it asks for a number of findings, such as at least 5 or 5 to 10, also give \"at_least\": the smallest number that is enough. "
    "When the request names companies, products or people to look into, also give \"subjects\": their names, exactly as the request writes them. "
    "A request with a known, short list of actions is never open-ended: one lookup, one email, one reminder, one form. "
    "Reply with JSON only, no prose, in this shape: "
    '{"title": "short title, at most 8 words", "steps": [{"name": "what this step does"}, '
    '{"name": "...", "tool": "tool_name", "arguments": {}}]}'
)


@dataclass
class Plan:
    steps: list[StepSpec] = field(default_factory=list)
    title: str | None = None
    since: str = ""  # open-ended work about news: the first day that counts as new, YYYY-MM-DD
    at_least: int = 0  # how many findings the request asks for
    subjects: list[str] = field(default_factory=list)  # the names the request wants looked into
    done_when: list[str] = field(default_factory=list)  # set = open-ended: no steps, see tasks/goal.py


_NEWS = re.compile(
    r"\b(?:news|headlines?|announce\w*|launched|latest|recent\w*|trend\w*|updates?|happen\w*|today|yesterday|this (?:week|month)|track\w*"
    r"|(?:what|anything)[’']?s? new)\b", re.IGNORECASE)
_SHOPPING = re.compile(r"\b(?:pric\w+|costs?|cheap\w*|buy|choose|budget|specs?|plans?|compare)\b", re.IGNORECASE)
_COUNTS = "one two three four five six seven eight nine ten".split()
_UNITS = r"(?:gb|tb|mb|ghz|v?cpus?|cores?|%|percent|rupees|rs|inr|usd|dollars?|minutes?|hours?|days?|weeks?|months?|years?)"


def is_news(request: str) -> bool:
    """Whether "new since" makes sense. Prices and features have no day, so their report must not be sorted by one."""
    return bool(_NEWS.search(request)) or not _SHOPPING.search(request)


_ONLY_NEW = re.compile(r"\bsince (?:the |your |my |our |you |we |i )?last\b|(?:\b(?:not|already|never)|n[’']t) (?:yet )?(?:told|tell) me\b", re.IGNORECASE)


def only_new(request: str) -> bool:
    """Whether the user wants what they were told before left out. Asking a question again is not that."""
    return bool(_ONLY_NEW.search(request))


def asked_for(request: str, count: int) -> int:
    """The count if the request really names it, else 0. "Compare" three things is not "find three"."""
    word = _COUNTS[count - 1] if 0 < count <= len(_COUNTS) else ""
    names = "|".join(filter(None, [str(count), word]))
    return count if count > 0 and re.search(rf"\b(?:{names})\b(?!\s*{_UNITS}\b)", request, re.IGNORECASE) else 0


def _own_names(text: str) -> set[str]:
    """Words written like a name: a capital letter that doesn't just open a sentence."""
    middle = re.sub(r"(?:^|[.!?:]\s+|\n\s*)[\"“]?[A-Z][a-z]*\b", " ", text)
    return {w.lower() for w in re.findall(r"\b\w*[A-Z]\w+", middle)}


def drifted(plan: Plan, request: str, job: str) -> bool:
    """The plan is about the bot's standing job and not about what was asked now."""
    asked, standing = _own_names(request) - _own_names(job), _own_names(job) - _own_names(request)
    planned = set(re.findall(r"\w+", " ".join([*plan.done_when, *(s.name for s in plan.steps)]).lower()))
    return bool(asked and standing & planned) and len(asked & planned) < len(asked) / 2


RESEARCH_AGAIN = (
    "Your plan was a list of steps, but this needs several searches or pages, so it is open-ended. "
    'Reply again in the open-ended shape: "title", "done_when", and "since" and "at_least" when they apply. No "steps".'
)


_LOOKUP = re.compile(r"(?:search|research|find|look up|gather|identify)\b(?!.*\b(?:e-?mails?|inbox|calendar|notes?|contacts?)\b)", re.IGNORECASE)


_FURTHER = re.compile(r"\b(?:search\w*|research\w*|web|internet|online|google|look(?:ing)? up|find out|sources?|news|competitors?)\b", re.IGNORECASE)


def looks_further(request: str) -> bool:
    """Whether work on something that arrived needs more than what arrived. "A plan of 3 steps" is not "find 3 plans"."""
    return bool(_FURTHER.search(request))


def is_research(plan: Plan) -> bool:
    """Several steps that only look things up and write. That needs goal mode, which checks dates and sources."""
    tools = [s.tool for s in plan.steps]
    lookups = sum(s.tool == "web_search" or s.tool is None and bool(_LOOKUP.match(s.name)) for s in plan.steps)
    return (lookups > 1 or lookups == 1 and len(tools) > 2) and set(tools) <= {"web_search", "read_page", None}


_RAW = frozenset({"give_to_bot", "web_search", "read_page", "search_email", "read_email", "open_email_file", "list_calendar_events", "past_findings", "read_google_file",
                  *(t.name for app in APPS for t in app.tools if t.reads)})


def with_answer(steps: list[StepSpec]) -> list[StepSpec]:
    """The last step's output is what the user gets, and a list of search results is not an answer."""
    return [*steps, StepSpec(name="Write the answer", model_tier="small")] if steps and steps[-1].tool in _RAW else steps


def short_title(request: str) -> str:
    text = " ".join(request.split())
    if len(text) <= MAX_TITLE:
        return text
    return text[: MAX_TITLE - 1].rstrip() + "…"


def deterministic_plan(request: str, registry: ToolRegistry) -> Plan | None:
    """Requests that need no model at all."""
    expression = try_extract_calculator_expression(request)
    if expression and registry.get("calculator") is not None:
        return Plan(
            steps=[
                StepSpec(
                    name="Work it out",
                    model_tier="none",
                    tool="calculator",
                    arguments={"expression": expression},
                )
            ]
        )
    return None


_WEBSITE = (
    "Everything done on one website is a single step, from opening it to the result, because a step can't see what an "
    "earlier one saw. Add \"website\": true to that step.\n\n"
)


_REPLIES = (
    "When something should happen after a person replies, use wait_for_reply, then one step without a tool for each "
    "thing to do with the reply. If the user only wants to be told, or the task moved to 'Needs you', wait_for_reply is "
    'the last step: it tells them itself. Example request: "mail a@b.com about the invoice, and when she answers, sum it up". Its steps: '
    '[{"name": "Email her about the invoice", "tool": "send_email", "arguments": {"to": ["a@b.com"], "subject": "Invoice", '
    '"body": "..."}}, {"name": "Wait for her reply", "tool": "wait_for_reply", "arguments": {"from": ["a@b.com"]}}, '
    '{"name": "Sum up her reply"}]\n\n'
)


_TEAM = (
    "\nWork for one of them is one step with give_to_bot, and what is done with its answer is the next step, without a tool. A request with such a step "
    "is never open-ended, even when the part given away is: give its steps. Example request: \"have Scout find three cafes near me and write an "
    'invitation". Its steps: [{"name": "Scout finds three cafes", "tool": "give_to_bot", "arguments": {"bot": "Scout", "work": "Find three cafes '
    'near ..., each with its address and a link"}}, {"name": "Write the invitation"}]\n\n'
)


def _join_website_steps(raw_steps: list, website: bool) -> list:
    """Planners split a form into a step per field anyway, and then the later steps have lost the page.

    From the first website step on, steps without a tool of their own join it. website = the request names a site.
    """
    joined: list = []
    for raw in raw_steps:
        if not isinstance(raw, dict):
            continue
        tool = str(raw.get("tool") or "")
        on_site = raw.get("website") is True or tool.startswith("browser_") or (website and not tool)
        last = joined[-1] if joined else None
        if last is not None and last["website"] and (on_site or not tool):
            last["name"] = f"{last.get('name')}; {raw.get('name')}"
        else:
            joined.append({**raw, "website": on_site, **({"tool": None} if on_site else {})})
    return joined


# "[insert findings here]", "{{result}}", "<summary from step 1>"
_FILLER = re.compile(r"\[(?:insert|add|your|result|summary)\b[^\]]*\]|\{\{.*?\}\}|<[^<>]*\bstep \d[^<>]*>", re.IGNORECASE)


def _argument_help(tool: Tool) -> str:
    required = tool.parameters.get("required", [])
    lines = [
        f"    {name}{' (required)' if name in required else ''}: {about.get('description') or about.get('type', '')}"
        for name, about in tool.parameters.get("properties", {}).items()
    ]
    return "".join(f"\n{line}" for line in lines)


def _usable(tool: Tool, arguments: dict[str, Any]) -> bool:
    """Planners sometimes invent argument names. The user would be asked to approve a call that can't work."""
    known = tool.parameters.get("properties", {})
    missing = [n for n in tool.parameters.get("required", []) if arguments.get(n) in (None, "")]
    filler = any(isinstance(value, str) and _FILLER.search(value) for value in arguments.values())
    return not missing and not filler and all(name in known for name in arguments)


def plan_prompt(
    request: str, registry: ToolRegistry, now: str = "", hidden: frozenset[str] = frozenset(), about: str = "", team: str = ""
) -> str:
    """about = what the user told us before that may matter here. team = the bots that can take some of the work."""
    tools = "\n".join(f"- {t.name}: {t.description}{_argument_help(t)}" for t in registry.list_tools() if t.name not in hidden)
    clock = f"The user's time now: {now}\n\n" if now else ""
    website = _WEBSITE if registry.get("browser_open") is not None and "browser_open" not in hidden else ""
    replies = _REPLIES if registry.get("wait_for_reply") is not None and "wait_for_reply" not in hidden else ""
    about = f"{about}\nPut what matters from it, such as the user's city, into the arguments and lines you write.\n\n" if about else ""
    return f"Tools you can name:\n{tools}\n\n{website}{replies}{f'{team}{_TEAM}' if team else ''}{clock}{about}Request:\n{request}"


# Small models close a step that has no arguments twice: {"name": "Sum it up"}}
_EXTRA_BRACE = re.compile(r'("name"\s*:\s*"(?:[^"\\]|\\.)*"\s*)\}\s*\}')
# And leave a comma after the last thing in a list. A comma inside a text stays.
_EXTRA_COMMA = re.compile(r'("(?:[^"\\]|\\.)*")|,(?=\s*[\]}])')


def _json_object(text: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    body = cleaned[start : end + 1]
    try:
        value = json.loads(body)
    except json.JSONDecodeError:
        try:
            value = json.loads(_EXTRA_BRACE.sub(r"\1}", _EXTRA_COMMA.sub(lambda m: m[1] or "", body)))
        except json.JSONDecodeError:
            return None
    return value if isinstance(value, dict) else None


WHOLE = "Do the work"  # the one step of a task that isn't split up


def fallback_plan() -> Plan:
    return Plan(steps=[StepSpec(name=WHOLE, model_tier="small")])


def parse_plan(text: str, registry: ToolRegistry, website: bool = False) -> Plan:
    """Read the planner's JSON. Anything unusable becomes a single model step."""
    data = _json_object(text)
    if data is None:
        return fallback_plan()
    wanted = data.get("done_when")
    if isinstance(wanted, list) and not data.get("steps"):
        done_when = [str(w).strip()[:300] for w in wanted if str(w).strip()][:6]
        if done_when:
            title = data.get("title")
            count = data.get("at_least")
            return Plan(
                title=short_title(title) if isinstance(title, str) and title.strip() else None,
                done_when=done_when,
                since=str(data.get("since") or "")[:10],
                at_least=min(count, 20) if type(count) is int and count > 0 else 0,
                subjects=[str(n).strip()[:60] for n in subjects if str(n).strip()][:6] if isinstance(subjects := data.get("subjects"), list) else [],
            )
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list):
        return fallback_plan()

    steps: list[StepSpec] = []
    for raw in _join_website_steps(raw_steps, website)[:MAX_STEPS]:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()[:MAX_NAME]
        if not name:
            continue
        tool = raw.get("tool")
        arguments = raw.get("arguments")
        found = registry.get(tool) if isinstance(tool, str) else None
        if found is not None and not found.interactive and isinstance(arguments, dict) and _usable(found, arguments):
            steps.append(StepSpec(name=name, model_tier="none", tool=tool, arguments=arguments))
        else:
            steps.append(StepSpec(name=name, model_tier="small"))
    if not steps:
        return fallback_plan()

    title = data.get("title")
    title = short_title(title) if isinstance(title, str) and title.strip() else None
    return Plan(steps=steps, title=title)
