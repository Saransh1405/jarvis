"""Say in plain text exactly what the user is being asked to approve."""

from typing import Any

from jarvis_ai.apps.catalog import title


def describe_action(tool_name: str, arguments: dict[str, Any], reason: str = "") -> str:
    """reason = why this is asked although the bot may do it by itself."""
    lines = [f"{title(tool_name) or _words(tool_name)}?"]
    for key, value in arguments.items():
        if key in ("plan", "reminder_id") or value in (None, "", []):  # the lines beside these say what they are
            continue
        text = ", ".join(str(v["name"]) if isinstance(v, dict) and "name" in v else str(v) for v in value) if isinstance(value, list) else "yes" if value is True else str(value)
        lines.append(f"{_words(key)}:\n{text}" if "\n" in text else f"{_words(key)}: {text}")
    if reason:
        lines.append(f"\nWhy I’m asking: {reason}")
    return "\n".join(lines)


def _words(name: str) -> str:
    text = name.replace("_", " ")
    return text[:1].upper() + text[1:]
