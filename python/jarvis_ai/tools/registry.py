"""Tool registration and execution."""

from typing import Any

from jarvis_ai.apps.catalog import App
from jarvis_ai.tools.api_tools import api_tools
from jarvis_ai.tools.app_tools import app_tools, open_app_tool
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.bot_tools import bot_tools
from jarvis_ai.tools.browser_tools import browser_tools
from jarvis_ai.tools.calculator import calculator_tool
from jarvis_ai.tools.cancel_reminder import cancel_reminder_tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.file_tools import file_tools
from jarvis_ai.tools.forget_all_memories import forget_all_memories_tool
from jarvis_ai.tools.forget_memory import forget_memory_tool
from jarvis_ai.tools.get_note import get_note_tool
from jarvis_ai.tools.google_file_tools import google_file_tools
from jarvis_ai.tools.google_tools import google_tools, wait_tool
from jarvis_ai.tools.list_reminders import list_reminders_tool
from jarvis_ai.tools.own_tools import own_tools
from jarvis_ai.tools.past_findings import past_findings_tool
from jarvis_ai.tools.remember_fact import remember_fact_tool
from jarvis_ai.tools.report_tools import report_tools
from jarvis_ai.tools.save_note import save_note_tool
from jarvis_ai.tools.search_memory import search_memory_tool
from jarvis_ai.tools.set_reminder import set_reminder_tool
from jarvis_ai.tools.skill_tools import skill_tools
from jarvis_ai.tools.snooze_reminder import snooze_reminder_tool
from jarvis_ai.tools.team_tools import team_tools
from jarvis_ai.tools.web_tools import web_tools


class ToolNotFoundError(KeyError):
    """Raised when an unknown tool name is requested."""


class ToolRegistry:
    """Registry of tools the agent can invoke."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list_tools(self) -> list[Tool]:
        return list(self._tools.values())

    def names(self) -> list[str]:
        return sorted(self._tools.keys())

    async def run(self, name: str, args: dict[str, Any], ctx: ToolContext) -> str:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolNotFoundError(name)
        return await tool.execute(args, ctx)

    def schemas_for_llm(self, hidden: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
        """OpenAI-compatible tool definitions for the agent loop (Phase 2.4)."""
        return [tool.to_openai_schema() for tool in self.list_tools() if tool.name not in hidden]


def build_default_registry(*, google: bool = False, web: bool = False, browser: bool = False, tasks: bool = False, bots: bool = False, files: bool = False, images: bool = False, videos: bool = False, reports: bool = False, vault: bool = False, team: bool = False, apps: tuple[App, ...] = (), google_agent: bool = False, google_files: bool = False, own: bool = False) -> ToolRegistry:
    """Registry with all built-in tools. Google, web and browser tools only when set up. tasks = for background tasks. bots = may make and change bots, so never for background tasks. files = may make files. images, videos = may make those too. reports = may make live reports. vault = saved logins and API keys are set up. team = background tasks may give work to the user's other bots. apps = the ones set up on this server. own = users may add apps by address."""
    registry = ToolRegistry()
    registry.register(calculator_tool())
    registry.register(save_note_tool())
    registry.register(get_note_tool())
    registry.register(set_reminder_tool())
    registry.register(list_reminders_tool())
    registry.register(cancel_reminder_tool())
    registry.register(snooze_reminder_tool())
    registry.register(remember_fact_tool())
    registry.register(search_memory_tool())
    registry.register(forget_memory_tool())
    registry.register(forget_all_memories_tool())
    registry.register(past_findings_tool())
    for tool in skill_tools():
        registry.register(tool)
    if google:
        for tool in google_tools(files=files, agent=google_agent):
            registry.register(tool)
        if tasks:
            registry.register(wait_tool())
    if google_files:
        for tool in google_file_tools():
            registry.register(tool)
    if web:
        for tool in web_tools():
            registry.register(tool)
    if bots:
        for tool in bot_tools():
            registry.register(tool)
    if team:
        for tool in team_tools():
            registry.register(tool)
    if files:
        for tool in file_tools(images=images, videos=videos):
            registry.register(tool)
    if reports:
        for tool in report_tools():
            registry.register(tool)
    if apps and not tasks:
        registry.register(open_app_tool(apps))
    for app in apps:
        for tool in app_tools(app):
            registry.register(tool)
    if own:
        for tool in own_tools():
            registry.register(tool)
    if vault:
        for tool in api_tools():
            registry.register(tool)
    if browser:
        for tool in browser_tools():
            if vault or tool.name != "browser_sign_in":
                registry.register(tool)
    return registry
