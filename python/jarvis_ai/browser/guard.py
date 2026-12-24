"""What the bot may press or type by itself. Decided here from the page, not by the model."""

import re
from urllib.parse import urlsplit

from jarvis_ai.browser.providers import BrowserError
from jarvis_ai.web.page import is_public_ip

URLS = re.compile(r"https?://[^\s<>\"'\])]+", re.IGNORECASE)

# Buttons that send, buy, change or agree to something.
_BINDING = re.compile(
    r"\b(buy|pay|purchase|order|book|reserve|checkout|check out|send|submit|post|publish|reply|comment|delete|remove|"
    r"confirm|sign ?up|register|subscribe|unsubscribe|accept|agree|allow|authori[sz]e|approve|transfer|donate|apply|"
    r"log ?in|sign ?in|log ?out|sign ?out|follow|like|share|save|update|cancel|join|rsvp|place|proceed|finish|complete|"
    r"create|invite|upload|vote|rate|withdraw|redeem|activate|deactivate|enrol+|request|schedule|start|continue with)\b",
    re.IGNORECASE,
)
# Plain links mostly just open a page, so only words that act at once count.
_BINDING_LINK = re.compile(
    r"\b(unsubscribe|delete|remove|confirm|pay now|buy now|place order|log ?out|sign ?out|cancel|accept|approve|vote)\b",
    re.IGNORECASE,
)
# Buttons that only look something up, even inside a form.
_LOOKUP = re.compile(
    r"^(search|find|filter|show|sort|apply filters?|go|look up|check|view|see|more|less|close|dismiss|reject|decline|"
    r"no thanks|not now|back|previous|clear|reset|edit|modify|next (day|month|week)|get (prices|quotes)|compare)\b",
    re.IGNORECASE,
)
_CARD = re.compile(r"(?:\d[ -]?){13,19}")


def needs_ok(facts: dict) -> bool:
    """True when pressing this could send, buy or agree to something."""
    label = facts["label"]
    if facts["field"] or facts["role"] in ("option", "gridcell", "tab"):
        return False
    if facts["link"] and not facts["submits"]:
        return bool(_BINDING_LINK.search(label))
    if facts["personal"]:  # it would take someone's details or words with it
        return not re.match(r"(close|dismiss|back|previous|clear|edit)\b", label, re.IGNORECASE)
    if _LOOKUP.match(label) and not re.search(r"\b(pay|buy|book|order)\b", label, re.IGNORECASE):
        return False
    if facts["submits"] or _BINDING.search(label):
        return True
    # No readable English label: a person can judge it, these patterns can't.
    return not label or (not re.search(r"[A-Za-z]", label) and any(c.isalpha() for c in label))


def names_match(said: str, actual: str) -> bool:
    """Does the bot mean the control it numbered? Catches it mixing up fields."""
    a, b = (set(re.findall(r"\w+", text.lower())) for text in (said, actual))
    tight_a, tight_b = (re.sub(r"\W+", "", text.lower()) for text in (said, actual))  # Email, E-mail address
    return not a or not b or bool(a & b) or tight_a in tight_b or tight_b in tight_a


def looks_like_card(text: str) -> bool:
    for match in _CARD.finditer(text):
        digits = [int(c) for c in match.group() if c.isdigit()]
        total = sum(d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2) for i, d in enumerate(reversed(digits)))
        if len(digits) >= 13 and total % 10 == 0:
            return True
    return False


def same(url: str) -> str:
    parts = urlsplit(url.strip())
    return f"{parts.netloc.lower()}{parts.path.rstrip('/')}?{parts.query}"


def check_address(url: str, *, known: bool, private_ok: bool = False) -> str:
    """The address to open. Raises BrowserError when the bot shouldn't open it directly.

    A model tricked by a page could write private details into an address, so it may only type a
    site's front page. Deeper pages must come from the user or a search, or be reached by clicking.
    """
    url = url.strip()
    if "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        raise BrowserError("That web address isn’t valid.") from None
    if parts.scheme not in ("http", "https") or not host or parts.username is not None:
        raise BrowserError("I can only open normal web addresses that start with http or https.")
    if not private_ok:
        try:
            public = is_public_ip(host)
        except ValueError:
            public = "." in host and not host.endswith((".local", ".internal", ".localhost", ".lan"))
        if not public or port not in (None, 80, 443):
            raise BrowserError("I can only open public web pages.")
    if not known:
        labels = host.split(".")
        if parts.path.strip("/") or parts.query or parts.fragment or len(labels) > 4 or any(len(x) > 30 for x in labels):
            raise BrowserError(
                "I can only open a full address if you gave it to me or it came from a web search. "
                "Open the site’s front page and click from there."
            )
    return url


__all__ = ["URLS", "check_address", "looks_like_card", "names_match", "needs_ok", "same"]
