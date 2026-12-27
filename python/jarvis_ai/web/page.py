"""Fetch a public web page and keep its text. Never reaches private or local addresses."""

import asyncio
import ipaddress
import re
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

from jarvis_ai.web.dates import published
from jarvis_ai.web.price import Price, find_price
from jarvis_ai.web.search import WebError

MAX_BYTES = 2_000_000
MAX_TEXT = 8_000
MAX_WATCHED = 100_000
MAX_LINKS = 40
MAX_REDIRECTS = 5
PUBLISHED = "Published: "  # first line of a page that says when
TIMEOUT_SECONDS = 20
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; JarvisReader/1.0)",
    "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1",
    "Accept-Encoding": "gzip, deflate",
}
_SKIP = {"script", "style", "noscript", "template", "svg", "nav", "header", "footer", "aside", "form", "iframe"}
_BLOCK = {"p", "div", "section", "article", "main", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "table", "ul", "ol"}
# What a site shows instead of the page when it takes us for a robot.
_WALL = re.compile(r"just a moment|verify(?:ing)? (?:that )?you are (?:a )?human|are you a (?:robot|human)|captcha|unusual traffic|access denied|enable javascript", re.IGNORECASE)
_GLOBAL_V6 = ipaddress.ip_network("2000::/3")
_TUNNEL_V6 = [ipaddress.ip_network("2002::/16"), ipaddress.ip_network("2001::/32")]  # carry an IPv4 address


def is_public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip not in _GLOBAL_V6 or any(ip in net for net in _TUNNEL_V6):
            return False
    return ip.is_global and not ip.is_multicast


async def resolve_public(host: str, port: int) -> str:
    """One public address for the host. Every address it has must be public."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise WebError("I couldn’t find that site.") from None
    addresses = [info[4][0] for info in infos]
    if not addresses or not all(is_public_ip(a) for a in addresses):
        raise WebError("I can only open public web pages.")
    return next((a for a in addresses if ":" not in a), addresses[0])


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.parts: list[str] = []
        self._skip: list[str] = []
        self._in_title = False
        self.links: list[list[str]] = []  # [address, words]
        self._in_link = False

    def handle_starttag(self, tag, attrs) -> None:
        if self._in_link:
            self.links[-1][1] += " "
        if self._skip:
            if tag == self._skip[-1]:
                self._skip.append(tag)
            return
        if tag in _SKIP:
            self._skip.append(tag)
        elif tag == "title" and not self.title:
            self._in_title = True
        elif tag in _BLOCK:
            self.parts.append("\n")
        elif tag == "a" and (href := dict(attrs).get("href")):
            self.links.append([href, ""])
            self._in_link = True

    def handle_endtag(self, tag) -> None:
        if self._skip:
            if tag == self._skip[-1]:
                self._skip.pop()
        elif tag == "title":
            self._in_title = False
        elif tag == "a":
            self._in_link = False
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)
            if self._in_link:
                self.links[-1][1] += data


def page_text(html: str) -> tuple[str, str]:
    parser = _Text()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return " ".join(parser.title.split())[:200], "\n".join(line for line in lines if line)


def page_links(html: str, base: str) -> list[tuple[str, str]]:
    """(words, address) of the page's own links, without its menus."""
    parser = _Text()
    parser.feed(html)
    parser.close()
    found: dict[str, str] = {}
    for href, words in parser.links:
        try:
            url = urljoin(base, href.strip()).split("#")[0]
        except ValueError:
            continue
        label = " ".join(words.split())[:100]
        if label and url.startswith(("http://", "https://")) and url != base.split("#")[0] and not re.search(r"\s", url):
            found.setdefault(url, label)
    return [(label, url) for url, label in found.items() if len(url) <= 300][:MAX_LINKS]


async def _get(client: httpx.AsyncClient, url: str) -> tuple[httpx.Response, bytes]:
    parts = urlsplit(url)
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise WebError("That web address isn’t valid.") from None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or port not in (80, 443):
        raise WebError("I can only open normal web addresses that start with http or https.")
    # Connect to the address that was checked, so a second DNS answer can't point somewhere private.
    address = await resolve_public(parts.hostname, port)
    target = httpx.URL(url).copy_with(host=address)
    request = client.build_request(
        "GET",
        target,
        headers={**_HEADERS, "Host": httpx.URL(url).netloc.decode("ascii")},
        extensions={"sni_hostname": httpx.URL(url).raw_host.decode("ascii")},
    )
    response = await client.send(request, stream=True)
    try:
        body = b""
        if not response.is_redirect:
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    body = body[:MAX_BYTES]
                    break
        return response, body
    finally:
        await response.aclose()


async def read_page(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
    title, text, _ = await read_page_with_links(client, url)
    return title, text


async def _load(client: httpx.AsyncClient, url: str) -> tuple[str, str, bool]:
    """(final address, content, whether it is HTML). The client must not follow redirects itself."""
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            for _ in range(MAX_REDIRECTS + 1):
                client.cookies.clear()
                response, body = await _get(client, url)
                if not response.is_redirect:
                    break
                url = urljoin(url, response.headers["location"])
            else:
                raise WebError("That page keeps redirecting, so I couldn’t open it.")
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, UnicodeError, ValueError):
        raise WebError("That page didn’t load.") from None
    if response.status_code >= 400:
        raise WebError(f"That site wouldn’t let me read the page (error {response.status_code}).")
    kind = response.headers.get("content-type", "text/html").split(";")[0].strip().lower()
    if not (kind.startswith("text/") or kind in ("application/xhtml+xml", "application/json")):
        raise WebError("That link isn’t a web page I can read.")
    charset = response.charset_encoding or _meta_charset(body)
    try:
        text = body.decode(charset, errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    return url, text, kind in ("text/html", "application/xhtml+xml")


@dataclass(frozen=True)
class Page:
    title: str
    text: str  # whole, up to MAX_WATCHED
    price: Price | None


async def look_at_page(client: httpx.AsyncClient, url: str) -> Page:
    """More of the page than a model reads, to compare it with how it was."""
    _, content, is_html = await _load(client, url)
    title, text = page_text(content) if is_html else ("", content)
    if not text.strip():
        raise WebError("That page has no text I can read. It may need a real browser.")
    if len(text) < 1500 and _WALL.search(f"{title}\n{text}"):
        raise WebError("That site only lets people in, so I can’t read the page.")
    return Page(title, text[:MAX_WATCHED], find_price(content if is_html else "", text))


async def read_page_with_links(client: httpx.AsyncClient, url: str) -> tuple[str, str, list[tuple[str, str]]]:
    """(title, text, links) of a page."""
    url, text, is_html = await _load(client, url)
    title, links, day = "", [], ""
    if is_html:
        links, day = page_links(text, url), published(text)
        title, text = page_text(text)
    if not text.strip():
        raise WebError("That page has no text I can read.")
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + "\n[The page is longer; this is the first part.]"
    if day:
        text = f"{PUBLISHED}{day}\n{text}"
    return title, text, links


def _meta_charset(body: bytes) -> str:
    found = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", body[:2048], re.IGNORECASE)
    return found.group(1).decode("ascii") if found else "utf-8"
