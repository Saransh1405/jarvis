"""The apps bots can connect to. Each one is only described here: adding an app needs no code of its own.

A tool is written out here, not read from the app's server, so an app can't change what a tool says it does or
add one the user never allowed. Only what is listed here can ever be called.
"""

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class AppAction:
    """One line under "what it may do". default is allow, ask or never."""

    id: str
    label: str
    default: str
    can: str  # for the bot builder: what a bot with this can do
    warning: str = ""


@dataclass(frozen=True)
class Ask:
    """The user's yes or no to a change. Both web apps show these words, so they need none of their own."""

    title: str  # "Post this comment on GitHub?"
    yes: str
    no: str
    done: str  # after yes
    declined: str  # after no


@dataclass(frozen=True)
class Named:
    """The app knows this thing only by an id, so its name is looked up and shown when the user is asked. Without one, the user can't tell what they approve."""

    arg: str  # our argument with the id
    show: str  # what to call the name, as in "page"
    remote: str  # the server's tool that opens it
    remote_arg: str
    field: str  # where the name is in the answer


@dataclass(frozen=True)
class AppTool:
    name: str
    remote: str  # the tool's name on the app's server
    title: str  # for the user, as in "Comment on GitHub"
    action: str
    description: str
    properties: dict[str, dict[str, Any]]
    required: tuple[str, ...] = ()
    reads: bool = True  # False: it changes something, so it is never sent twice
    fixed: dict[str, Any] = field(default_factory=dict)  # always sent, and not the model's to choose. Dots as in rename
    rename: dict[str, str] = field(default_factory=dict)  # our argument name -> the server's; "pages.0.content" puts it inside a list
    about: "Named | None" = None
    then: str = ""  # said after the answer: small models forget what they were asked to do with it
    done: str = ""  # what the user is told when a change went through
    ask: Ask | None = None  # every tool that changes something has one

    @property
    def parameters(self) -> dict[str, Any]:
        return {"type": "object", "properties": self.properties, "required": list(self.required)}


@dataclass(frozen=True)
class App:
    id: str
    name: str
    mcp_url: str
    site: str  # links that start with this come from the app itself
    authorize_url: str
    token_url: str
    actions: tuple[AppAction, ...]
    tools: tuple[AppTool, ...]
    account_tool: str  # says who is signed in
    account_field: tuple[str, ...]  # where the name is in its answer, such as user.email. The first one that isn't empty
    guide: str  # how to use the tools well
    cannot: str  # for the bot builder: what people ask for that we don't do
    mentioned: str  # pattern: the user is talking about this app
    about: str  # the rest is for the Apps page: one line on what it is for
    can: tuple[str, ...]
    wont: tuple[str, ...]
    lose: str  # what stops when it is disconnected
    # A change that went through may still not be all done: text in the answer -> what to say about it.
    doubts: dict[str, str] = field(default_factory=dict)
    manage_label: str = ""  # the button for manage_url
    scope: str = ""
    register_url: str = ""  # the app lets Jarvis register itself here, so no keys are needed
    headers: dict[str, str] = field(default_factory=dict)
    revoke_url: str = ""  # with {client_id} in it: GitHub's own way. Otherwise the standard one (RFC 7009)
    manage_url: str = ""  # where the user picks what we may see. {slug} is filled in


def _text(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


def _number(description: str) -> dict[str, Any]:
    return {"type": "integer", "description": description}


def _object(description: str) -> dict[str, Any]:
    return {"type": "object", "description": description}


def _one_of(description: str, *values: str) -> dict[str, Any]:
    return {"type": "string", "enum": list(values), "description": description}


_REPO = {"owner": _text("Who owns the repository: exactly the part before the slash in owner/name"), "repo": _text("The repository's name: the part after the slash")}
_PAGES = {"page": _number("Page, from 1"), "perPage": _number("Results on a page, at most 100")}
_LABELS = {"type": "array", "items": {"type": "string"}, "description": "Labels to put on it"}
_ISSUE = {"title": _text("Title"), "body": _text("Text, in Markdown"), "labels": _LABELS}

GITHUB = App(
    id="github",
    name="GitHub",
    mcp_url="https://api.githubcopilot.com/mcp/",
    site="https://github.com/",
    headers={"X-MCP-Toolsets": "context,repos,issues,pull_requests"},
    authorize_url="https://github.com/login/oauth/authorize",
    token_url="https://github.com/login/oauth/access_token",
    revoke_url="https://api.github.com/applications/{client_id}/grant",
    manage_url="https://github.com/apps/{slug}/installations/new",
    manage_label="Choose repositories",
    about="Review pull requests and keep up with issues",
    can=("Read code, issues and pull requests in repositories you pick", "Post reviews, comments and issues, after you say yes"),
    wont=("Approve or merge a pull request, or change your code",),
    lose="Tasks and routines that use GitHub will stop until you connect it again. Reviews and comments it posted stay.",
    account_tool="get_me",
    account_field=("login",),
    cannot="merge or approve pull requests, or write, change or delete code on GitHub, even with permission",
    mentioned=r"(?i:\bgit\s?hub\b|\bpull requests?\b)",
    guide=(
        "When only a repository's name is known, find its owner with github_search_repositories. To review a pull request, "
        "read its details and its diff with github_read_pull_request, and check its earlier reviews so you don't repeat one. "
        "Post one review with everything in it, naming the file and line for each point. You can't approve or merge a pull "
        "request or change code. If a repository can't be found, it may be private: the user can choose which repositories "
        "you see in Apps."
    ),
    actions=(
        AppAction("github_read", "See your GitHub", "allow",
                  "see the repositories the user picked on GitHub: code, commits, issues and pull requests"),
        AppAction("github_review", "Comment and review on GitHub", "ask",
                  "comment on issues and pull requests and post reviews, but never approve or merge",
                  "Something it reads on GitHub could trick it into posting under your name."),
        AppAction("github_issues", "Create and change GitHub issues", "ask", "open, edit, label and close issues",
                  "Something it reads on GitHub could trick it into changing an issue."),
    ),
    tools=(
        AppTool("github_me", "get_me", "Look up your GitHub account", "github_read",
                "Who the user is on GitHub. Use it for \"my\" repositories, issues or pull requests.", {}),
        AppTool("github_search_repositories", "search_repositories", "Search GitHub repositories", "github_read",
                "Find repositories, newest or most starred first. For the user's own, search for user:<their login>.",
                {"query": _text("GitHub repository search, e.g. user:<login> or language:python topic:bots"),
                 "sort": _one_of("Order", "stars", "forks", "updated"), **_PAGES}, ("query",)),
        AppTool("github_list_pull_requests", "list_pull_requests", "List pull requests", "github_read",
                "List a repository's pull requests with their number, title, author and dates.",
                {**_REPO, "state": _one_of("Which ones. Default open", "open", "closed", "all"),
                 "sort": _one_of("Order", "created", "updated"), "direction": _one_of("desc is newest first", "asc", "desc"), **_PAGES},
                ("owner", "repo")),
        AppTool("github_search_pull_requests", "search_pull_requests", "Search pull requests", "github_read",
                "Find pull requests across repositories, e.g. is:open review-requested:<login>",
                {"query": _text("GitHub pull request search"), **_PAGES}, ("query",)),
        AppTool("github_read_pull_request", "pull_request_read", "Read a pull request", "github_read",
                "Read one pull request. what = get: its description and state. get_diff: the changed lines. get_files: the changed "
                "files. get_reviews, get_review_comments, get_comments: what people said. get_check_runs: whether its tests passed.",
                {**_REPO, "number": _number("The pull request's number"),
                 "what": _one_of("Which part", "get", "get_diff", "get_files", "get_commits", "get_reviews", "get_review_comments",
                                 "get_comments", "get_check_runs", "get_status"), **_PAGES},
                ("owner", "repo", "number", "what"), rename={"number": "pullNumber", "what": "method"},
                then="If you were asked to post a review, call github_review with all of it once you have read enough. Don't write it as your answer."),
        AppTool("github_list_issues", "list_issues", "List issues", "github_read", "List a repository's issues.",
                {**_REPO, "state": _one_of("Which ones. Default both", "OPEN", "CLOSED"),
                 "since": _text("Only ones changed after this ISO-8601 time"), "perPage": _PAGES["perPage"]}, ("owner", "repo")),
        AppTool("github_search_issues", "search_issues", "Search issues", "github_read",
                "Find issues across repositories, e.g. is:open assignee:<login>",
                {"query": _text("GitHub issue search"), **_PAGES}, ("query",)),
        AppTool("github_read_issue", "issue_read", "Read an issue", "github_read", "Read one issue, or its comments.",
                {**_REPO, "number": _number("The issue's number"), "what": _one_of("Which part", "get", "get_comments", "get_labels"), **_PAGES},
                ("owner", "repo", "number", "what"), rename={"number": "issue_number", "what": "method"}),
        AppTool("github_read_file", "get_file_contents", "Read a file on GitHub", "github_read",
                "Read a file, or list what is in a folder.",
                {**_REPO, "path": _text("File or folder. Leave out for the top folder"), "ref": _text("Branch, tag or refs/pull/<number>/head")},
                ("owner", "repo")),
        AppTool("github_list_commits", "list_commits", "List commits", "github_read", "List a branch's commits, newest first.",
                {**_REPO, "branch": _text("Branch. Default the main one"), "author": _text("Only by this GitHub user"),
                 "since": _text("Only after this ISO-8601 time"), **_PAGES}, ("owner", "repo"), rename={"branch": "sha"}),
        AppTool("github_comment", "add_issue_comment", "Comment on GitHub", "github_review",
                "Add a comment to an issue or a pull request, under the user's name.",
                {**_REPO, "number": _number("The issue's or pull request's number"), "body": _text("The comment, in Markdown")},
                ("owner", "repo", "number", "body"), reads=False, rename={"number": "issue_number"}, done="Commented on GitHub",
                ask=Ask("Post this comment on GitHub?", "Post comment", "Don’t post", "Comment approved", "The comment wasn’t posted")),
        AppTool("github_review", "pull_request_review_write", "Post a review on GitHub", "github_review",
                "Post one finished review on a pull request, under the user's name.",
                {**_REPO, "number": _number("The pull request's number"),
                 "verdict": _one_of("COMMENT, or REQUEST_CHANGES when it must not be merged as it is", "COMMENT", "REQUEST_CHANGES"),
                 "body": _text("The whole review, in Markdown, with file and line for each point")},
                ("owner", "repo", "number", "verdict", "body"), reads=False, fixed={"method": "create"},
                rename={"number": "pullNumber", "verdict": "event"}, done="Posted a review on GitHub",
                ask=Ask("Post this review on GitHub?", "Post review", "Don’t post", "Review approved", "The review wasn’t posted")),
        AppTool("github_create_issue", "issue_write", "Create a GitHub issue", "github_issues", "Open a new issue, under the user's name.",
                {**_REPO, **_ISSUE}, ("owner", "repo", "title"), reads=False, fixed={"method": "create"}, done="Created an issue on GitHub",
                ask=Ask("Create this GitHub issue?", "Create issue", "Don’t create", "Issue approved", "No issue was created")),
        AppTool("github_change_issue", "issue_write", "Change a GitHub issue", "github_issues",
                "Edit, label, close or reopen an issue. Send only what changes. labels replaces all its labels.",
                {**_REPO, "number": _number("The issue's number"), **_ISSUE, "state": _one_of("Close or reopen it", "open", "closed")},
                ("owner", "repo", "number"), reads=False, fixed={"method": "update"}, rename={"number": "issue_number"},
                done="Changed the issue on GitHub",
                ask=Ask("Change this GitHub issue?", "Change issue", "Don’t change", "Change approved", "The issue wasn’t changed")),
    ),
)

_PAGE_ID = _text("The page's id or link, from notion_search or another answer")
_PAGE = Named("page_id", "page", "notion-fetch", "id", "title")
_VALUES = _object(
    "Property names and their values, spelled exactly as notion_read shows them for the database. A date goes in \"date:<name>:start\", "
    "as 2026-12-31. A checkbox is __YES__ or __NO__. A page outside a database has only title"
)

NOTION = App(
    id="notion",
    name="Notion",
    mcp_url="https://mcp.notion.com/mcp",
    site="https://app.notion.com/",
    authorize_url="https://mcp.notion.com/authorize",
    token_url="https://mcp.notion.com/token",
    register_url="https://mcp.notion.com/register",
    revoke_url="https://mcp.notion.com/token",
    about="Find, write and update your notes and databases",
    can=("Read every page and database you can open in Notion", "Write and edit pages, and comment, after you say yes"),
    wont=("Delete or move a page, or change who can see it",),
    lose="Tasks and routines that use Notion will stop until you connect it again. Pages it wrote stay.",
    account_tool="notion-get-self",
    account_field=("user.email", "user.name", "workspace.name"),
    cannot="delete, move or share Notion pages, or set up a new Notion database, even with permission",
    mentioned=r"\bNotion\b|(?i:\b(?:my|our) notion\b)",
    doubts={
        '"async_task"': "Notion is still saving it, so it may not show yet. Read it again before you build on it.",
        '"warnings"': "Notion changed or left out part of it. Read it again and tell the user what is different.",
    },
    guide=(
        "Find a page or database with notion_search and open it with notion_read before you use or change it. A database's answer has "
        "its property names and one or more data sources, whose ids start with collection://. Use those ids for notion_list_rows and "
        "notion_add_row. To change text, copy the old text exactly from notion_read. Ask where a new page belongs if it matters: without "
        "a parent page it is private to the user."
    ),
    actions=(
        AppAction("notion_read", "See your Notion", "allow", "search and read every page and database the user can open in Notion"),
        AppAction("notion_write", "Write and edit in Notion", "ask", "create pages, add rows to a database and edit pages, but never delete or move them",
                  "Something it reads in Notion could trick it into changing a page."),
        AppAction("notion_comment", "Comment in Notion", "ask", "comment on Notion pages",
                  "Something it reads in Notion could trick it into commenting under your name."),
    ),
    tools=(
        AppTool("notion_search", "notion-search", "Search Notion", "notion_read", "Find pages and databases by topic or title.",
                {"query": _text("What to look for")}, ("query",)),
        AppTool("notion_read", "notion-fetch", "Read a Notion page", "notion_read",
                "Open a page or database: its text in Markdown, its properties, and for a database its data sources.",
                {"id": _text("Its id or link")}, ("id",)),
        AppTool("notion_list_pages", "notion-list-pages", "List Notion pages", "notion_read", "List pages from the user's sidebar.",
                {"source": _one_of("Which ones", "recent", "favorites", "shared", "private"), "limit": _number("How many, at most 200")}, ("source",)),
        AppTool("notion_list_rows", "notion-query-data-sources", "Read a Notion database", "notion_read",
                "Read the rows of a database, at most 100.",
                {"data_source": _text("The data source's id, starting with collection://, from notion_read"), "limit": _number("How many, at most 100")},
                ("data_source",), fixed={"data.mode": "rows"}, rename={"data_source": "data.data_source_url", "limit": "data.limit"}),
        AppTool("notion_read_comments", "notion-get-comments", "Read Notion comments", "notion_read", "Read the comments on a page.",
                {"page_id": _PAGE_ID}, ("page_id",)),
        AppTool("notion_create_page", "notion-create-pages", "Create a Notion page", "notion_write", "Write a new page.",
                {"title": _text("Title"), "content": _text("Text, in Markdown, without the title"),
                 "page_id": _text("The id of the page to put it under. Leave out for a private page")}, ("title", "content"), reads=False,
                rename={"title": "pages.0.properties.title", "content": "pages.0.content", "page_id": "parent.page_id"},
                about=Named("page_id", "under", "notion-fetch", "id", "title"), done="Created a page in Notion",
                ask=Ask("Create this page in Notion?", "Create page", "Don’t create", "Page approved", "No page was created")),
        AppTool("notion_add_row", "notion-create-pages", "Add to a Notion database", "notion_write", "Add one row to a database.",
                {"data_source": _text("The data source's id, starting with collection://, from notion_read"), "values": _VALUES,
                 "content": _text("Text for the row's own page, in Markdown")}, ("data_source", "values"), reads=False,
                rename={"data_source": "parent.data_source_id", "values": "pages.0.properties", "content": "pages.0.content"},
                about=Named("data_source", "database", "notion-fetch", "id", "title"), done="Added a row in Notion",
                ask=Ask("Add this to your Notion database?", "Add it", "Don’t add", "Row approved", "Nothing was added")),
        AppTool("notion_add_text", "notion-update-page", "Add to a Notion page", "notion_write", "Add text at the end of a page.",
                {"page_id": _PAGE_ID, "text": _text("What to add, in Markdown")}, ("page_id", "text"), reads=False,
                fixed={"command": "insert_content"}, rename={"text": "content"}, about=_PAGE, done="Added to the page in Notion",
                ask=Ask("Add this to your Notion page?", "Add it", "Don’t add", "Text approved", "Nothing was added")),
        AppTool("notion_edit_page", "notion-update-page", "Edit a Notion page", "notion_write",
                "Replace one piece of a page's text.",
                {"page_id": _PAGE_ID, "old_text": _text("The text to replace, copied exactly. It must be on the page only once"),
                 "new_text": _text("What to put there, in Markdown")}, ("page_id", "old_text", "new_text"), reads=False,
                fixed={"command": "update_content"},
                rename={"old_text": "content_updates.0.old_str", "new_text": "content_updates.0.new_str"}, about=_PAGE, done="Edited the page in Notion",
                ask=Ask("Edit this Notion page?", "Edit page", "Don’t edit", "Edit approved", "The page wasn’t changed")),
        AppTool("notion_set_values", "notion-update-page", "Change Notion properties", "notion_write",
                "Change a page's title or a row's properties, such as its status. Send only what changes.",
                {"page_id": _PAGE_ID, "values": _VALUES}, ("page_id", "values"), reads=False, fixed={"command": "update_properties"},
                rename={"values": "properties"}, about=_PAGE, done="Changed the properties in Notion",
                ask=Ask("Change this in Notion?", "Change it", "Don’t change", "Change approved", "Nothing was changed")),
        AppTool("notion_comment", "notion-create-comment", "Comment in Notion", "notion_comment", "Comment on a page, under the user's name.",
                {"page_id": _PAGE_ID, "text": _text("The comment")}, ("page_id", "text"), reads=False,
                rename={"text": "rich_text.0.text.content"}, about=_PAGE, done="Commented in Notion",
                ask=Ask("Post this comment in Notion?", "Post comment", "Don’t post", "Comment approved", "The comment wasn’t posted")),
    ),
)

APPS: tuple[App, ...] = (GITHUB, NOTION)
BY_ID = {app.id: app for app in APPS}
_TOOLS = {tool.name: (app, tool) for app in APPS for tool in app.tools}


def app_tool(name: str) -> tuple[App, AppTool] | None:
    return _TOOLS.get(name)


def title(name: str) -> str | None:
    """How to name this tool to the user, or None when it isn't an app's."""
    found = _TOOLS.get(name)
    return found[1].title if found else None


def ask_words(name: str) -> dict[str, str] | None:
    """What the web apps show when this tool needs a yes, or None when it isn't an app's."""
    found = _TOOLS.get(name)
    return asdict(found[1].ask) if found and found[1].ask else None
