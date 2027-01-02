"""What each bot may do without asking. The user picks allow, ask or never for each action."""

from dataclasses import dataclass

from jarvis_ai.apps.catalog import APPS

ALLOW, ASK, NEVER = "allow", "ask", "never"


@dataclass(frozen=True)
class Action:
    id: str
    label: str
    tools: tuple[str, ...]
    default: str
    locked: bool = False  # can never be set to allow
    warning: str = ""  # shown next to allow


ACTIONS = (
    Action("send_email", "Send emails", ("send_email",), ASK,
           warning="An email or web page it reads could trick it into sending something. It still asks before it sends a file."),
    Action("read_email", "Read your email", ("search_email", "read_email", "open_email_file", "wait_for_reply"), ALLOW),
    Action("add_events", "Add calendar events", ("create_calendar_event",), ASK,
           warning="Guests you name get an invitation straight away."),
    Action("read_calendar", "See your calendar", ("list_calendar_events",), ALLOW),
    Action("read_files", "Read your Google files", ("read_google_file",), ALLOW),
    Action("sheet_rows", "Add rows to your Google Sheets", ("add_sheet_rows",), ASK,
           warning="An email or web page it reads could trick it into writing something wrong. It only reaches files you let it use."),
    Action("change_files", "Change and make Google files",
           ("change_sheet_cells", "edit_google_file", "add_slide", "create_google_file"), ASK, locked=True),
    Action("web", "Search the web and read pages", ("web_search", "read_page"), ALLOW),
    Action("browser", "Use its browser", ("browser_open", "browser_look", "browser_click", "browser_fill",
                                               "browser_hand_over"), ALLOW,
           warning="A website could trick it into typing something private. Before it sends or books, it asks."),
    Action("browser_submit", "Send, buy or book on websites", ("browser_submit",), ASK, locked=True),
    Action("sign_in", "Sign in with your saved logins", ("browser_sign_in",), ASK,
           warning="Only with the logins you let this bot use, and only on their own websites."),
    Action("api_get", "Read from services with your API keys", ("api_get",), ALLOW),
    Action("api_send", "Change things with your API keys", ("api_send",), ASK, locked=True),
    # One set for each app that can be connected, from apps/catalog.py.
    *(Action(a.id, a.label, tuple(t.name for t in app.tools if t.action == a.id), a.default, warning=a.warning)
      for app in APPS for a in app.actions),
    Action("own_look", "Look things up in apps you added", ("own_app_tools", "own_look"), ALLOW),
    Action("own_change", "Change things in apps you added", ("own_change",), ASK, locked=True),
    Action("give_work", "Give work to your other bots", ("give_to_bot",), ALLOW),
    Action("set_reminders", "Set reminders", ("set_reminder",), ASK),
    Action("cancel_reminders", "Cancel reminders", ("cancel_reminder",), ASK),
    Action("save_notes", "Save notes", ("save_note",), ASK),
    Action("forget", "Forget one memory", ("forget_memory",), ASK),
    Action("forget_all", "Forget everything", ("forget_all_memories",), ASK, locked=True),
    Action("save_skills", "Save skills and routines", ("save_skill",), ASK, locked=True),
    Action("change_bots", "Set up and change bots", ("create_bot", "change_bot"), ASK, locked=True),
)
BY_ID = {a.id: a for a in ACTIONS}
# A bot the user made can't use an app until its rules say so. So a new app reaches no bot that was made before it.
APPS_OFF = {a.id: NEVER for app in APPS for a in app.actions}
_BY_TOOL = {tool: a for a in ACTIONS for tool in a.tools}


def action_for(tool_name: str) -> Action | None:
    return _BY_TOOL.get(tool_name)


def choice(rules: dict[str, str] | None, tool_name: str) -> str | None:
    """The user's own choice for this tool, or None to use the default."""
    action = action_for(tool_name)
    if action is None or not rules:
        return None
    picked = rules.get(action.id)
    if tool_name == "browser_hand_over" and picked != NEVER:
        return None  # it only ever waits for the user
    return ASK if picked == ALLOW and action.locked else picked


def never(rules: dict[str, str] | None) -> frozenset[str]:
    return frozenset(t for t in _BY_TOOL if choice(rules, t) == NEVER) if rules else frozenset()


def check(rules: dict[str, str]) -> None:
    """Raises ValueError, worded for the user."""
    for action_id, picked in rules.items():
        action = BY_ID.get(action_id)
        if action is None or picked not in (ALLOW, ASK, NEVER):
            raise ValueError("That isn’t a rule a bot can have.")
        if action.locked and picked == ALLOW:
            raise ValueError(f"“{action.label}” always needs your OK.")


def always_problem(tool_name: str) -> str | None:
    """Why this tool can't be set to always allow, or None when it can."""
    action = action_for(tool_name)
    if action is None or action.locked or tool_name == "browser_hand_over":
        return "This one always needs your OK, so I can’t stop asking."
    return None


def view(rules: dict[str, str] | None) -> list[dict]:
    return [
        {"id": a.id, "label": a.label, "choice": (rules or {}).get(a.id, a.default), "locked": a.locked, "warning": a.warning}
        for a in ACTIONS
    ]
