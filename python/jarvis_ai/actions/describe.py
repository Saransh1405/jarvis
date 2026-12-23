"""Say in plain text exactly what the user is being asked to approve."""

from typing import Any


def describe_action(tool_name: str, arguments: dict[str, Any]) -> str:
    lines = [f"{_words(tool_name)}?"]
    for key, value in arguments.items():
        if value in (None, "", []):
            continue
        text = ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
        lines.append(f"{_words(key)}:\n{text}" if "\n" in text else f"{_words(key)}: {text}")
    return "\n".join(lines)


def _words(name: str) -> str:
    return name.replace("_", " ").capitalize()
