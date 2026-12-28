"""Markdown, as blocks that word.py and pdf.py write in their own way."""

import re
from dataclasses import dataclass, field

from markdown_it import MarkdownIt

_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_LINK = re.compile(r"(?:https?://|mailto:)", re.IGNORECASE)
_reader = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])


class MakeError(Exception):
    """Worded for the model, which can put it right and try again."""


@dataclass(frozen=True)
class Run:
    """Some words in one style."""

    text: str
    bold: bool = False
    italic: bool = False
    link: str = ""


Runs = list[Run]


@dataclass
class Block:
    kind: str  # heading | text | item | quote | code | table | line
    runs: Runs = field(default_factory=list)
    level: int = 1  # of a heading, or how deep in a list
    number: int = 0  # of an item in a numbered list; 0 = a bullet
    rows: list[list[Runs]] = field(default_factory=list)  # the first is the heading
    right: list[bool] = field(default_factory=list)  # the columns set to the right


def plain(runs: Runs) -> str:
    return "".join(r.text for r in runs)


def _runs(token) -> Runs:
    runs: Runs = []
    bold = italic = 0
    link = ""
    for t in token.children or ():
        if t.type in ("strong_open", "strong_close"):
            bold += 1 if t.nesting > 0 else -1
        elif t.type in ("em_open", "em_close"):
            italic += 1 if t.nesting > 0 else -1
        elif t.type == "link_open":
            href = str(t.attrs.get("href") or "")
            link = href if _LINK.match(href) else ""
        elif t.type == "link_close":
            link = ""
        elif t.type in ("softbreak", "hardbreak"):
            runs.append(Run(" " if t.type == "softbreak" else "\n"))
        elif t.type in ("text", "code_inline", "image") and t.content:
            runs.append(Run(_BREAK.sub("\n", t.content), bold > 0, italic > 0, link))
    return runs


def read_inline(text: str) -> Runs:
    """One line that may have **bold** in it."""
    [token] = _reader.parseInline(text)
    return _runs(token)


def read(markdown: str) -> list[Block]:
    blocks: list[Block] = []
    lists: list[int | None] = []  # the next number of each list we are in; None = bullets
    first = False  # the next text starts an item
    quote = 0
    table: Block | None = None
    tokens = _reader.parse(markdown)
    for i, t in enumerate(tokens):
        match t.type:
            case "bullet_list_open":
                lists.append(None)
            case "ordered_list_open":
                lists.append(int(t.attrs.get("start", 1)))
            case "bullet_list_close" | "ordered_list_close":
                lists.pop()
            case "list_item_open":
                first = True
            case "blockquote_open" | "blockquote_close":
                quote += t.nesting
            case "hr":
                blocks.append(Block("line"))
            case "fence" | "code_block":
                blocks.append(Block("code", [Run(t.content.rstrip("\n"))]))
            case "table_open":
                table = Block("table")
            case "table_close":
                blocks.append(table)
                table = None
            case "tr_open":
                table.rows.append([])
            case "th_open":
                table.right.append("right" in str(t.attrs.get("style", "")))
            case "inline" if table is not None:
                table.rows[-1].append(_runs(t))
            case "inline":
                before = tokens[i - 1]
                if before.type == "heading_open":
                    blocks.append(Block("heading", _runs(t), level=int(before.tag[1])))
                elif lists and first:
                    number = lists[-1] or 0
                    blocks.append(Block("item", _runs(t), level=len(lists), number=number))
                    if number:
                        lists[-1] += 1
                    first = False
                else:
                    blocks.append(Block("quote" if quote else "text", _runs(t), level=len(lists)))
    return blocks
