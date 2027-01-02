"""Persist tool invocations for auditing and emit structured logs."""

import json
import logging
from typing import Any

import asyncpg

from jarvis_ai.apps.catalog import app_tool

logger = logging.getLogger(__name__)

_RESULT_LOG_MAX = 240
_ARGS_LOG_MAX = 500


def _preview(text: str, limit: int) -> str:
    one_line = " ".join(text.split())
    if len(one_line) <= limit:
        return one_line
    return one_line[: limit - 3] + "..."


_PRIVATE_RESULTS = {
    "list_calendar_events",
    "create_calendar_event",
    "search_email",
    "read_email",
    "open_email_file",
    "browser_open",
    "browser_look",
    "browser_click",
    "browser_fill",
    "browser_hand_over",
    "browser_submit",
    "browser_sign_in",
    "api_get",
    "api_send",
    "own_app_tools",
    "own_look",
    "own_change",
    "create_document",
    "create_spreadsheet",
    "create_presentation",
    "create_image",
    "create_video",
    "open_made_file",
    "search_file",
    "use_skill",
    "add_up_sheet",
    "save_report",
    "add_to_report",
    "open_report",
    "read_google_file",
    "add_sheet_rows",
    "change_sheet_cells",
    "edit_google_file",
    "add_slide",
    "create_google_file",
}
_PRIVATE_ARGS = {"body", "description", "fields", "filled_in", "left_empty", "bot_says", "markdown", "sheets", "slides", "blocks", "how", "row", "params", "arguments", "rows", "text", "find", "replace_with", "add_text", "points", "question"}


def redact(tool_name: str, arguments: dict[str, Any], result: str) -> tuple[dict[str, Any], str]:
    """Keep mail, calendar, connected app and web page content out of the logs; who, when and errors stay."""
    from_app = app_tool(tool_name) is not None
    private = tool_name in _PRIVATE_RESULTS or from_app
    if not private and tool_name != "send_email":
        return arguments, result
    args = {
        k: f"[{len(str(v))} characters]" if k in _PRIVATE_ARGS or (from_app and len(str(v)) > 100) else v for k, v in arguments.items()
    }
    if private and not result.startswith("Error:"):
        result = f"[{len(result)} characters, not logged]"
    return args, result


def log_tool_executed(
    user_id: str | None,
    tool_name: str,
    arguments: dict[str, Any],
    result: str,
) -> None:
    """INFO log when a tool runs successfully (shows in API / docker compose logs)."""
    arguments, result = redact(tool_name, arguments, result)
    args_json = _preview(json.dumps(arguments, default=str), _ARGS_LOG_MAX)
    logger.info(
        "tool_executed user_id=%s tool=%s args=%s result_preview=%s",
        user_id or "-",
        tool_name,
        args_json,
        _preview(result, _RESULT_LOG_MAX),
    )


def log_tool_policy_denied(user_id: str | None, tool_name: str) -> None:
    logger.warning(
        "tool_denied user_id=%s tool=%s",
        user_id or "-",
        tool_name,
    )


def log_tool_confirm_required(
    user_id: str | None,
    tool_name: str,
    action_id: str | None,
) -> None:
    logger.info(
        "tool_confirm_required user_id=%s tool=%s action_id=%s",
        user_id or "-",
        tool_name,
        action_id or "-",
    )


def log_agent_tools_summary(
    user_id: str | None,
    conversation_id: str | None,
    tools_used: list[str],
) -> None:
    if not tools_used:
        logger.info(
            "agent_no_tools user_id=%s conversation_id=%s",
            user_id or "-",
            conversation_id or "-",
        )
        return
    logger.info(
        "agent_tools_used user_id=%s conversation_id=%s tools=%s",
        user_id or "-",
        conversation_id or "-",
        ",".join(tools_used),
    )


class ToolCallLogger:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def log(
        self,
        user_id: str | None,
        tool_name: str,
        arguments: dict[str, Any],
        result: str,
    ) -> None:
        log_tool_executed(user_id, tool_name, arguments, result)
        if not user_id:
            logger.warning(
                "tool_call_db skipped: missing user_id tool=%s",
                tool_name,
            )
            return
        arguments, result = redact(tool_name, arguments, result)
        await self._pool.execute(
            """
            INSERT INTO tool_call_logs (user_id, tool_name, arguments, result)
            VALUES ($1, $2, $3::jsonb, $4)
            """,
            user_id,
            tool_name,
            json.dumps(arguments),
            result[:8000],
        )


class NoOpToolCallLogger:
    async def log(
        self,
        user_id: str | None,
        tool_name: str,
        arguments: dict[str, Any],
        result: str,
    ) -> None:
        log_tool_executed(user_id, tool_name, arguments, result)


class InMemoryToolCallLogger:
    """Records tool invocations for unit tests."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    async def log(
        self,
        user_id: str | None,
        tool_name: str,
        arguments: dict[str, Any],
        result: str,
    ) -> None:
        log_tool_executed(user_id, tool_name, arguments, result)
        if not user_id:
            return
        self.entries.append(
            {
                "user_id": user_id,
                "tool_name": tool_name,
                "arguments": dict(arguments),
                "result": result,
            }
        )
