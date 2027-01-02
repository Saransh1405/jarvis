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
    remote_arg: str  # where that tool wants the id. Dots as in AppTool.rename
    name: str  # where the name is in the answer
    fixed: dict[str, Any] = field(default_factory=dict)
    real_id: str = ""  # the user and the model write a short key, such as ENG-12, but changes need the id in this place of the answer. Also: refuse when there is no such thing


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
    about: "tuple[Named, ...]" = ()
    then: str = ""  # said after the answer: small models forget what they were asked to do with it
    done: str = ""  # what the user is told when a change went through
    key: str = ""  # where the answer has the short name people use for it, such as ENG-12, to report when it is done
    ask: Ask | None = None  # every tool that changes something has one
    edit: tuple[str, ...] = ()  # texts the user may rewrite before saying yes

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
    account_args: dict[str, Any] = field(default_factory=dict, kw_only=True)  # what account_tool must be sent
    account_field: tuple[str, ...]  # where the name is in its answer, such as user.email. The first one that isn't empty. () when the app has no way to say
    guide: str  # how to use the tools well
    cannot: str  # for the bot builder: what people ask for that we don't do
    mentioned: str  # pattern: the user is talking about this app
    about: str  # the rest is for the Apps page: one line on what it is for
    can: tuple[str, ...]
    wont: tuple[str, ...]
    lose: str  # what stops when it is disconnected
    # A change that went through may still not be all done: text in the answer -> what to say about it.
    doubts: dict[str, str] = field(default_factory=dict)
    # The app's own words for a refusal nobody would understand -> what to say instead.
    refusals: dict[str, str] = field(default_factory=dict)
    manage_label: str = ""  # the button for manage_url
    scope: str = ""
    register_url: str = ""  # the app lets Jarvis register itself here, so no keys are needed
    resource: str = ""  # what its sign-in calls the MCP server, when that isn't mcp_url
    headers: dict[str, str] = field(default_factory=dict)
    api_url: str = ""  # its ordinary web API, for our own code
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
    api_url="https://api.github.com",
    revoke_url="https://api.github.com/applications/{client_id}/grant",
    manage_url="https://github.com/apps/{slug}/installations/new",
    manage_label="Choose repositories",
    refusals={
        "Resource not accessible by integration": "Jarvis hasn’t been given that repository. Tell the user to press Choose repositories next to "
        "GitHub in Apps, and add it.",
    },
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
                edit=("body",), ask=Ask("Post this comment on GitHub?", "Post comment", "Don’t post", "Comment approved", "The comment wasn’t posted")),
        AppTool("github_review", "pull_request_review_write", "Post a review on GitHub", "github_review",
                "Post one finished review on a pull request, under the user's name.",
                {**_REPO, "number": _number("The pull request's number"),
                 "verdict": _one_of("COMMENT, or REQUEST_CHANGES when it must not be merged as it is", "COMMENT", "REQUEST_CHANGES"),
                 "body": _text("The whole review, in Markdown, with file and line for each point")},
                ("owner", "repo", "number", "verdict", "body"), reads=False, fixed={"method": "create"},
                rename={"number": "pullNumber", "verdict": "event"}, done="Posted a review on GitHub",
                edit=("body",), ask=Ask("Post this review on GitHub?", "Post review", "Don’t post", "Review approved", "The review wasn’t posted")),
        AppTool("github_create_issue", "issue_write", "Create a GitHub issue", "github_issues", "Open a new issue, under the user's name.",
                {**_REPO, **_ISSUE}, ("owner", "repo", "title"), reads=False, fixed={"method": "create"}, done="Created an issue on GitHub",
                edit=("title", "body"), ask=Ask("Create this GitHub issue?", "Create issue", "Don’t create", "Issue approved", "No issue was created")),
        AppTool("github_change_issue", "issue_write", "Change a GitHub issue", "github_issues",
                "Edit, label, close or reopen an issue. Send only what changes. labels replaces all its labels.",
                {**_REPO, "number": _number("The issue's number"), **_ISSUE, "state": _one_of("Close or reopen it", "open", "closed")},
                ("owner", "repo", "number"), reads=False, fixed={"method": "update"}, rename={"number": "issue_number"},
                done="Changed the issue on GitHub",
                edit=("title", "body"), ask=Ask("Change this GitHub issue?", "Change issue", "Don’t change", "Change approved", "The issue wasn’t changed")),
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
                about=(Named("page_id", "under", "notion-fetch", "id", "title"),), done="Created a page in Notion",
                edit=("title", "content"), ask=Ask("Create this page in Notion?", "Create page", "Don’t create", "Page approved", "No page was created")),
        AppTool("notion_add_row", "notion-create-pages", "Add to a Notion database", "notion_write", "Add one row to a database.",
                {"data_source": _text("The data source's id, starting with collection://, from notion_read"), "values": _VALUES,
                 "content": _text("Text for the row's own page, in Markdown")}, ("data_source", "values"), reads=False,
                rename={"data_source": "parent.data_source_id", "values": "pages.0.properties", "content": "pages.0.content"},
                about=(Named("data_source", "database", "notion-fetch", "id", "title"),), done="Added a row in Notion",
                edit=("content",), ask=Ask("Add this to your Notion database?", "Add it", "Don’t add", "Row approved", "Nothing was added")),
        AppTool("notion_add_text", "notion-update-page", "Add to a Notion page", "notion_write", "Add text at the end of a page.",
                {"page_id": _PAGE_ID, "text": _text("What to add, in Markdown")}, ("page_id", "text"), reads=False,
                fixed={"command": "insert_content"}, rename={"text": "content"}, about=(_PAGE,), done="Added to the page in Notion",
                edit=("text",), ask=Ask("Add this to your Notion page?", "Add it", "Don’t add", "Text approved", "Nothing was added")),
        AppTool("notion_edit_page", "notion-update-page", "Edit a Notion page", "notion_write",
                "Replace one piece of a page's text.",
                {"page_id": _PAGE_ID, "old_text": _text("The text to replace, copied exactly. It must be on the page only once"),
                 "new_text": _text("What to put there, in Markdown")}, ("page_id", "old_text", "new_text"), reads=False,
                fixed={"command": "update_content"},
                rename={"old_text": "content_updates.0.old_str", "new_text": "content_updates.0.new_str"}, about=(_PAGE,), done="Edited the page in Notion",
                edit=("new_text",), ask=Ask("Edit this Notion page?", "Edit page", "Don’t edit", "Edit approved", "The page wasn’t changed")),
        AppTool("notion_set_values", "notion-update-page", "Change Notion properties", "notion_write",
                "Change a page's title or a row's properties, such as its status. Send only what changes.",
                {"page_id": _PAGE_ID, "values": _VALUES}, ("page_id", "values"), reads=False, fixed={"command": "update_properties"},
                rename={"values": "properties"}, about=(_PAGE,), done="Changed the properties in Notion",
                ask=Ask("Change this in Notion?", "Change it", "Don’t change", "Change approved", "Nothing was changed")),
        AppTool("notion_comment", "notion-create-comment", "Comment in Notion", "notion_comment", "Comment on a page, under the user's name.",
                {"page_id": _PAGE_ID, "text": _text("The comment")}, ("page_id", "text"), reads=False,
                rename={"text": "rich_text.0.text.content"}, about=(_PAGE,), done="Commented in Notion",
                edit=("text",), ask=Ask("Post this comment in Notion?", "Post comment", "Don’t post", "Comment approved", "The comment wasn’t posted")),
    ),
)

_KEY = _text("The issue's key, such as ENG-12")


def _linear_named(arg: str, show: str, kind: str, name: str = "name") -> Named:
    return Named(arg, show, "RetrieveEntities", "entities.0.id", name, {"entities.0.type": kind}, "id")


_LINEAR_ISSUE = _linear_named("issue", "current_title", "Issue", "title")
_LINEAR_NAMES = (_linear_named("team_id", "team", "Team"), _linear_named("assignee_id", "assigned_to", "User"), _linear_named("project_id", "project", "Project"))
_ISSUE_PARTS = {
    "description": _text("Description, in Markdown"),
    "status": _text("Status, by the name its team uses, from linear_read_team"),
    "assignee_id": _text("The id of the person it is for, from linear_find or linear_me"),
    "priority": {"type": "integer", "enum": [0, 1, 2, 3, 4], "description": "0 none, 1 urgent, 2 high, 3 medium, 4 low"},
    "project_id": _text("The project's id, from linear_list_projects or linear_find"),
    "due": _text("Due date, as 2026-12-31"),
}
_ISSUE_NAMES = {"team_id": "team.id", "status": "state.name", "assignee_id": "assignee.id", "project_id": "project.id", "due": "dueDate.date"}
_ISSUE_FIELDS = ("identifier", "title", "url", "status", "priority", "assignee", "creator", "team", "project", "dueDate", "labels", "description",
                 "parentIssue", "subIssues", "relations", "comments", "createdAt", "updatedAt")

LINEAR = App(
    id="linear",
    name="Linear",
    mcp_url="https://mcp.linear.app/mcp",
    site="https://linear.app/",
    authorize_url="https://mcp.linear.app/authorize",
    token_url="https://mcp.linear.app/token",
    register_url="https://mcp.linear.app/register",
    revoke_url="https://mcp.linear.app/token",
    scope="read write",
    about="Follow, create and update your team's issues",
    can=("Read the issues, projects and comments you can open in Linear", "Create and change issues, and comment, after you say yes"),
    wont=("Delete anything, or change your projects, teams or settings",),
    lose="Tasks and routines that use Linear will stop until you connect it again. Issues it made stay.",
    account_tool="GetCurrentUser",
    account_args={"select": {"email": True, "name": True}},
    account_field=("user.email", "user.name"),
    cannot="delete Linear issues, or create or change Linear projects, teams or cycles, even with permission",
    mentioned=r"\bLinear\b|(?i:\b(?:my|our) linear\b)",
    guide=(
        "Issues have keys such as ENG-12. Teams, people and projects go by id: find the id first, never guess one or put a name there. A new "
        "issue needs a team: use linear_list_teams, and ask when there are several and it isn't clear which. Statuses differ between teams, "
        "so look them up with linear_read_team before you set one. Before you create an issue, use linear_find for one that already covers it."
    ),
    actions=(
        AppAction("linear_read", "See your Linear", "allow", "read the issues, projects and comments the user can open in Linear"),
        AppAction("linear_issues", "Create and change Linear issues", "ask", "create Linear issues and change them, but never delete them",
                  "Something it reads in Linear could trick it into changing an issue."),
        AppAction("linear_comment", "Comment in Linear", "ask", "comment on Linear issues",
                  "Something it reads in Linear could trick it into commenting under your name."),
    ),
    tools=(
        AppTool("linear_find", "SearchEntities", "Search Linear", "linear_read", "Search Linear by meaning or name.",
                {"query": _text("One to five words, or an issue's key"), "kind": _one_of("What to find", "Issue", "Project", "User", "Team", "Document")},
                ("query", "kind"), rename={"query": "queries.0", "kind": "entityType"}),
        AppTool("linear_list_issues", "ListIssues", "List Linear issues", "linear_read", "List issues, newest change first. Give any of these to narrow it.",
                {"assignee": _text("A person's id, or current for the user's own issues"), "team_id": _text("The team's id"),
                 "project_id": _text("The project's id"), "status": _text("Status, by the name its team uses"),
                 "state": _one_of("How far along", "triage", "backlog", "unstarted", "started", "completed", "canceled"),
                 "limit": _number("How many, at most 50"), "skip": _number("How many to skip, for the next page")}, (),
                fixed={"view.type": "All", "orderBy": "updatedAt"},
                rename={"assignee": "filter.assignee.$is", "team_id": "filter.team.$is", "project_id": "filter.project.$is",
                        "status": "filter.status.$is", "state": "filter.statusType.$is"}),
        AppTool("linear_read_issue", "RetrieveEntities", "Read a Linear issue", "linear_read", "Open one issue, with its description and comments.",
                {"issue": _KEY}, ("issue",), rename={"issue": "entities.0.id"},
                fixed={"entities.0.type": "Issue", "selectByType": {"Issue": {name: True for name in _ISSUE_FIELDS}}}),
        AppTool("linear_list_projects", "ListProjects", "List Linear projects", "linear_read", "List projects with their status and dates.",
                {"limit": _number("How many, at most 50"), "skip": _number("How many to skip, for the next page")}, (), fixed={"view.type": "All"}),
        AppTool("linear_list_teams", "ListTeams", "List Linear teams", "linear_read", "List the teams the user can open.", {}, ()),
        AppTool("linear_read_team", "RetrieveEntities", "Read a Linear team", "linear_read", "See a team's statuses.",
                {"team_id": _text("The team's id")}, ("team_id",), rename={"team_id": "entities.0.id"},
                fixed={"entities.0.type": "Team", "selectByType": {"Team": {"name": True, "key": True, "issueStates": True}}}),
        AppTool("linear_me", "GetCurrentUser", "See who you are in Linear", "linear_read", "Get the user's own id and name.", {}, ()),
        AppTool("linear_create_issue", "CreateIssue", "Create a Linear issue", "linear_issues", "Create an issue.",
                {"title": _text("Title"), "team_id": _text("The team's id"), **_ISSUE_PARTS}, ("title", "team_id"), reads=False,
                rename=_ISSUE_NAMES, about=_LINEAR_NAMES, done="Created the issue in Linear", key="issue.identifier",
                edit=("title", "description"), ask=Ask("Create this issue in Linear?", "Create issue", "Don’t create", "Issue approved", "No issue was created")),
        AppTool("linear_change_issue", "UpdateIssue", "Change a Linear issue", "linear_issues",
                "Change an issue. Send only what changes. A new description replaces all of the old one.",
                {"issue": _KEY, "title": _text("New title"), **_ISSUE_PARTS}, ("issue",), reads=False,
                rename={"issue": "issue.id", **{k: v for k, v in _ISSUE_NAMES.items() if k != "team_id"}}, about=(_LINEAR_ISSUE, *_LINEAR_NAMES[1:]),
                done="Changed the issue in Linear", key="issue.identifier",
                edit=("title", "description"), ask=Ask("Change this issue in Linear?", "Change issue", "Don’t change", "Change approved", "The issue wasn’t changed")),
        AppTool("linear_comment", "PostComment", "Comment in Linear", "linear_comment", "Comment on an issue, under the user's name.",
                {"issue": _KEY, "text": _text("The comment, in Markdown")}, ("issue", "text"), reads=False, fixed={"target.type": "Issue"},
                rename={"issue": "target.id", "text": "body"}, about=(_LINEAR_ISSUE,), done="Commented in Linear",
                edit=("text",), ask=Ask("Post this comment in Linear?", "Post comment", "Don’t post", "Comment approved", "The comment wasn’t posted")),
    ),
)

_RZP_PAGE = {"count": _number("How many, at most 100. 10 if left out"), "skip": _number("How many to skip, for the next page")}
_RZP_TIMES = {"from": _number("Only from this time on, as a Unix time in seconds"), "to": _number("Only up to this time, as a Unix time in seconds")}


def _rzp(name: str, remote: str, title: str, description: str, properties: dict[str, Any], required: tuple[str, ...] = ()) -> AppTool:
    return AppTool(f"razorpay_{name}", remote, title, "razorpay_read", description, properties, required)


RAZORPAY = App(
    id="razorpay",
    name="Razorpay",
    mcp_url="https://mcp.razorpay.com/mcp",
    resource="https://mcp.razorpay.com",
    site="https://dashboard.razorpay.com/",
    authorize_url="https://mcp.razorpay.com/authorize",
    token_url="https://mcp.razorpay.com/token",
    register_url="https://mcp.razorpay.com/register",
    scope="read_only",
    about="Check your payments, orders, refunds and settlements",
    can=("See the payments, orders, payment links, refunds and settlements of your live Razorpay account",),
    wont=("Take, refund or send money, or create payment links",),
    lose="Tasks and routines that use Razorpay will stop until you connect it again.",
    account_tool="fetch_all_payments",
    account_args={"count": 1},
    account_field=(),
    cannot="take, refund or send money in Razorpay, or create or change payment links or orders, even with permission",
    mentioned=r"(?i:\brazor\s?pay\b)",
    guide=(
        "Amounts are in the smallest unit of their currency: for INR that is paise, so divide by 100 before you say how many rupees. "
        "Times are Unix times in seconds. Say times in India's time unless the user uses another."
    ),
    actions=(AppAction("razorpay_read", "See your Razorpay", "allow", "read the payments, orders, payment links, refunds and settlements in Razorpay"),),
    tools=(
        _rzp("list_payments", "fetch_all_payments", "List Razorpay payments", "List payments, newest first.", {**_RZP_PAGE, **_RZP_TIMES}),
        _rzp("read_payment", "fetch_payment", "Read a Razorpay payment", "Open one payment.", {"payment_id": _text("Its id, starting with pay_")}, ("payment_id",)),
        _rzp("list_orders", "fetch_all_orders", "List Razorpay orders", "List orders, newest first.", {**_RZP_PAGE, **_RZP_TIMES}),
        _rzp("order_payments", "fetch_order_payments", "Read an order's payments", "See every payment tried for one order.",
             {"order_id": _text("The order's id, starting with order_")}, ("order_id",)),
        _rzp("list_payment_links", "fetch_all_payment_links", "List Razorpay payment links", "List payment links and whether they were paid.",
             {"reference_id": _text("Only the link with this reference")}),
        _rzp("list_refunds", "fetch_all_refunds", "List Razorpay refunds", "List refunds, newest first.", {**_RZP_PAGE, **_RZP_TIMES}),
        _rzp("list_settlements", "fetch_all_settlements", "List Razorpay settlements", "List the money Razorpay sent to the bank.",
             {**_RZP_PAGE, **_RZP_TIMES}),
    ),
)

_SHIP_PIN = _text("A six digit PIN code")

SHIPROCKET = App(
    id="shiprocket",
    name="Shiprocket",
    mcp_url="https://mcp.shiprocket.in/mcp",
    site="https://app.shiprocket.in/",
    authorize_url="https://mcp.shiprocket.in/oauth/authorize",
    token_url="https://mcp.shiprocket.in/oauth/token",
    register_url="https://mcp.shiprocket.in/oauth/register",
    scope="seller:read",
    about="Follow your orders and shipments, and compare courier rates",
    can=("See your orders, tracking, pickup addresses and courier rates",),
    wont=("Create, ship or cancel an order, or book a pickup",),
    lose="Tasks and routines that use Shiprocket will stop until you connect it again.",
    account_tool="list_pickup_addresses",
    account_field=(),
    cannot="create, ship or cancel orders in Shiprocket, or book pickups, even with permission",
    mentioned=r"(?i:\bship\s?rocket\b)",
    guide="Tracking needs the AWB number, which is the courier's number for the parcel, not the order number. Money is in rupees.",
    actions=(AppAction("shiprocket_read", "See your Shiprocket", "allow", "read orders, tracking, pickup addresses and courier rates in Shiprocket"),),
    tools=(
        AppTool("shiprocket_list_orders", "order_list", "List Shiprocket orders", "shiprocket_read", "List orders.",
                {"status": _one_of("Only these. RTO is returned to the seller", "NEW", "READY_TO_SHIP", "IN_TRANSIT", "DELIVERED", "CANCELLED", "RTO")}),
        AppTool("shiprocket_track", "order_track", "Track a shipment", "shiprocket_read", "See where a parcel is.",
                {"awb_number": _text("The AWB number")}, ("awb_number",)),
        AppTool("shiprocket_rates", "shipping_rate_calculator", "Compare courier rates", "shiprocket_read", "Couriers and their price between two places.",
                {"pickup_postcode": _SHIP_PIN, "delivery_postcode": _SHIP_PIN, "weight_in_kg": {"type": "number", "description": "Weight in kilograms"},
                 "cod_or_prepaid": _one_of("How the customer pays", "COD", "PREPAID")},
                ("pickup_postcode", "delivery_postcode", "weight_in_kg", "cod_or_prepaid")),
        AppTool("shiprocket_delivery_date", "estimated_delivery", "Estimate a delivery date", "shiprocket_read",
                "When a parcel sent now would reach a PIN code.", {"delivery_pincode": _SHIP_PIN}, ("delivery_pincode",)),
        AppTool("shiprocket_pickup_addresses", "list_pickup_addresses", "List pickup addresses", "shiprocket_read",
                "The addresses parcels are picked up from.", {}),
    ),
)

_SENTRY_ORG = {
    "organization": _text("The organization's slug, from sentry_list_organizations"),
    "region_url": _text("The organization's regionUrl, from sentry_list_organizations"),
}
_SENTRY_ISSUE = _text("The issue's short id, such as WEB-1Z")
_SENTRY_WHERE = {"organization": "organizationSlug", "region_url": "regionUrl"}
_SENTRY_NAMES = {**_SENTRY_WHERE, "issue": "issueId"}

SENTRY = App(
    id="sentry",
    name="Sentry",
    mcp_url="https://mcp.sentry.dev/mcp",
    site="https://sentry.io/",
    authorize_url="https://mcp.sentry.dev/oauth/authorize",
    token_url="https://mcp.sentry.dev/oauth/token",
    register_url="https://mcp.sentry.dev/oauth/register",
    revoke_url="https://mcp.sentry.dev/oauth/token",
    about="Look into your app's errors, and resolve or comment on them",
    can=("Read the projects, errors and issues you can open in Sentry", "Resolve, assign and comment on issues, after you say yes"),
    wont=("Delete anything, or change your projects, alerts or settings",),
    lose="Tasks and routines that use Sentry will stop until you connect it again.",
    account_tool="whoami",
    account_field=("user.email", "user.name"),
    cannot="delete anything in Sentry, or change its projects, alerts or settings, even with permission",
    mentioned=r"\bSentry\b|(?i:\b(?:on|in|from|my|our) sentry\b)",
    guide=(
        "Start with sentry_list_organizations: the other tools need its slug and regionUrl. Never guess a slug or an issue id. "
        "Search words follow Sentry's own syntax, such as is:unresolved level:error firstSeen:-24h."
    ),
    actions=(
        AppAction("sentry_read", "See your Sentry", "allow", "read the projects, errors and issues the user can open in Sentry"),
        AppAction("sentry_issues", "Resolve and assign Sentry issues", "ask", "resolve, ignore, reopen, assign and prioritise Sentry issues",
                  "Something it reads in an error report could trick it into closing an issue."),
        AppAction("sentry_comment", "Comment in Sentry", "ask", "comment on Sentry issues",
                  "Something it reads in an error report could trick it into commenting under your name."),
    ),
    tools=(
        AppTool("sentry_list_organizations", "find_organizations", "List Sentry organizations", "sentry_read",
                "List the organizations the user can open.", {}),
        AppTool("sentry_list_projects", "find_projects", "List Sentry projects", "sentry_read", "List an organization's projects.",
                dict(_SENTRY_ORG), ("organization",), rename=_SENTRY_WHERE),
        AppTool("sentry_search_issues", "search_issues", "Search Sentry issues", "sentry_read", "List issues: grouped errors and crashes.",
                {**_SENTRY_ORG, "query": _text("Sentry search words. Leave out for all"), "project": _text("Only this project's slug"),
                 "sort": _one_of("Order", "date", "freq", "new", "user"), "period": _one_of("Active within", "24h", "7d", "14d", "30d", "90d"),
                 "limit": _number("How many")},
                ("organization",), rename={**_SENTRY_WHERE, "project": "projectSlugOrId"}),
        AppTool("sentry_read_issue", "get_sentry_resource", "Read a Sentry issue", "sentry_read",
                "Open one issue, with its latest error and stack trace.", {**_SENTRY_ORG, "issue": _SENTRY_ISSUE},
                ("organization", "issue"), fixed={"resourceType": "issue"}, rename={**_SENTRY_WHERE, "issue": "resourceId"}),
        AppTool("sentry_change_issue", "update_issue", "Change a Sentry issue", "sentry_issues",
                "Resolve, ignore, reopen, assign or prioritise an issue. Send only what changes.",
                {**_SENTRY_ORG, "issue": _SENTRY_ISSUE, "status": _one_of("New status", "resolved", "resolvedInNextRelease", "unresolved", "ignored"),
                 "assign_to": _text("user:<id> or team:<slug>"), "priority": _one_of("New priority", "low", "medium", "high")},
                ("organization", "issue"), reads=False, rename={**_SENTRY_NAMES, "assign_to": "assignedTo"}, done="Changed the issue in Sentry",
                ask=Ask("Change this issue in Sentry?", "Change issue", "Don’t change", "Change approved", "The issue wasn’t changed")),
        AppTool("sentry_comment", "add_issue_note", "Comment in Sentry", "sentry_comment", "Comment on an issue, under the user's name.",
                {**_SENTRY_ORG, "issue": _SENTRY_ISSUE, "text": _text("The comment")}, ("organization", "issue", "text"), reads=False,
                rename=_SENTRY_NAMES, done="Commented in Sentry", edit=("text",),
                ask=Ask("Post this comment in Sentry?", "Post comment", "Don’t post", "Comment approved", "The comment wasn’t posted")),
    ),
)

_DESIGN = _text("The design's id, from canva_search_designs")

CANVA = App(
    id="canva",
    name="Canva",
    mcp_url="https://api.canva.com/connect/v1/mcp",
    resource="https://api.canva.com/connect/v1/mcp",
    site="https://www.canva.com/",
    authorize_url="https://www.canva.com/api/oauth/authorize",
    token_url="https://api.canva.com/auth/v1/oauth/token",
    scope="profile:read design:meta:read design:content:read comment:read comment:write",
    about="Find your designs, read their text and comment on them",
    can=("Find your designs and read their text and comments", "Comment on a design after you say yes"),
    wont=("Create, change, delete or share a design",),
    lose="Tasks and routines that use Canva will stop until you connect it again. Comments it posted stay.",
    account_tool="search-designs",
    account_field=(),
    cannot="create, change, export, delete or share Canva designs, even with permission",
    mentioned=r"(?i:\bcanva\b)",
    guide="Find a design with canva_search_designs before you open it. Give the user the design's link.",
    actions=(
        AppAction("canva_read", "See your Canva", "allow", "find the user's Canva designs and read their text and comments"),
        AppAction("canva_comment", "Comment in Canva", "ask", "comment on Canva designs",
                  "Something it reads in a design could trick it into commenting under your name."),
    ),
    tools=(
        AppTool("canva_search_designs", "search-designs", "Search Canva", "canva_read", "Find the user's designs by keyword.",
                {"query": _text("What to look for")}),
        AppTool("canva_read_design", "get-design", "Read about a Canva design", "canva_read", "See a design's title, links and page count.",
                {"design_id": _DESIGN}, ("design_id",)),
        AppTool("canva_read_text", "get-design-content", "Read a Canva design's text", "canva_read", "Read the words on a design.",
                {"design_id": _DESIGN}, ("design_id",), fixed={"content_types.0": "richtexts"}),
        AppTool("canva_read_comments", "list-comments", "Read Canva comments", "canva_read", "Read the comment threads on a design.",
                {"design_id": _DESIGN}, ("design_id",)),
        AppTool("canva_comment", "comment-on-design", "Comment in Canva", "canva_comment", "Comment on a design, under the user's name.",
                {"design_id": _DESIGN, "text": _text("The comment, at most 1,000 characters")}, ("design_id", "text"), reads=False,
                rename={"text": "message_plaintext"}, done="Commented in Canva", edit=("text",),
                ask=Ask("Post this comment in Canva?", "Post comment", "Don’t post", "Comment approved", "The comment wasn’t posted")),
    ),
)

APPS: tuple[App, ...] = (GITHUB, NOTION, LINEAR, RAZORPAY, SHIPROCKET, SENTRY, CANVA)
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
