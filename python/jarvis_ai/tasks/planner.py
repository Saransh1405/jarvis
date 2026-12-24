"""Turn a task request into steps: rules first, then one call to the big model."""

import json
import re
from dataclasses import dataclass, field
from typing import Any

from jarvis_ai.orchestrator.routing import try_extract_calculator_expression
from jarvis_ai.tasks.models import StepSpec
from jarvis_ai.tools.registry import ToolRegistry

MAX_STEPS = 6
MAX_NAME = 120
MAX_TITLE = 80

PLAN_SYSTEM = (
    "You plan background tasks for JARVIS, a personal assistant. "
    "Split the request into 1 to 6 short steps a smaller model can do one at a time. "
    "Prefer fewer steps, and keep everything done on one website in a single step. When a step is exactly one tool call whose arguments you already "
    "know, give the tool and its arguments so it runs without a model. "
    "Reply with JSON only, no prose, in this shape: "
    '{"title": "short title, at most 8 words", "steps": [{"name": "what this step does"}, '
    '{"name": "...", "tool": "tool_name", "arguments": {}}]}'
)


@dataclass
class Plan:
    steps: list[StepSpec] = field(default_factory=list)
    title: str | None = None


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


def plan_prompt(request: str, registry: ToolRegistry, now: str = "", hidden: frozenset[str] = frozenset()) -> str:
    tools = "\n".join(f"- {t.name}: {t.description}" for t in registry.list_tools() if t.name not in hidden)
    clock = f"The user's time now: {now}\n\n" if now else ""
    return f"Tools you can name:\n{tools}\n\n{clock}Request:\n{request}"


def _json_object(text: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def fallback_plan() -> Plan:
    return Plan(steps=[StepSpec(name="Do the work", model_tier="small")])


def parse_plan(text: str, registry: ToolRegistry) -> Plan:
    """Read the planner's JSON. Anything unusable becomes a single model step."""
    data = _json_object(text)
    if data is None:
        return fallback_plan()
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list):
        return fallback_plan()

    steps: list[StepSpec] = []
    for raw in raw_steps[:MAX_STEPS]:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()[:MAX_NAME]
        if not name:
            continue
        tool = raw.get("tool")
        arguments = raw.get("arguments")
        found = registry.get(tool) if isinstance(tool, str) else None
        if found is not None and not found.interactive and isinstance(arguments, dict):
            steps.append(StepSpec(name=name, model_tier="none", tool=tool, arguments=arguments))
        else:
            steps.append(StepSpec(name=name, model_tier="small"))
    if not steps:
        return fallback_plan()

    title = data.get("title")
    title = short_title(title) if isinstance(title, str) and title.strip() else None
    return Plan(steps=steps, title=title)
