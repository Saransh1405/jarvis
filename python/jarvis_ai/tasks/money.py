"""Whose prices a page shows. Sites pick the country by where the page is read from, and that is the server's, not the user's."""

from __future__ import annotations

import re

_AMOUNT = r"\s?\d"
_CURRENCIES = {
    "₹": re.compile(rf"(?:₹|\bRs\.?|\bINR){_AMOUNT}|\d\s?(?:INR|rupees?)\b", re.IGNORECASE),
    "€": re.compile(rf"(?:€|\bEUR){_AMOUNT}|\d\s?(?:€|EUR\b|euros?\b)", re.IGNORECASE),
    "£": re.compile(rf"(?:£|\bGBP){_AMOUNT}|\d\s?(?:GBP|pounds)\b", re.IGNORECASE),
    "$": re.compile(rf"(?:\$|\bUSD){_AMOUNT}|\d\s?(?:USD|dollars?)\b", re.IGNORECASE),
}
_COUNTRIES = {
    "₹": ("India", re.compile(r"\b(?:India|Indian|INR|rupees?)\b|₹", re.IGNORECASE), {"Asia/Kolkata", "Asia/Calcutta"}),
    "£": ("the UK", re.compile(r"\b(?:UK|Britain|British|England|GBP)\b|£"), {"Europe/London"}),
    "$": ("the US", re.compile(r"\b(?:USA?|U\.S\.|America|USD)(?![\w])"),
          {"America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles"}),
}
_AWAY = re.compile(r"\b(?:trips?|travel\w*|visit\w*|hotels?|flights?|holidays?|vacation|tour\w*)\b", re.IGNORECASE)


def home(request: str, timezone: str) -> tuple[str, str]:
    """(currency sign, country) the user wants prices for, or ("", ""). The request decides, then where the user lives."""
    named = [(sign, country) for sign, (country, words, _) in _COUNTRIES.items() if words.search(request)]
    if named:
        return named[0] if len(named) == 1 else ("", "")
    if _AWAY.search(request):  # prices of the place they go to are right
        return "", ""
    return next(((sign, country) for sign, (country, _, zones) in _COUNTRIES.items() if timezone in zones), ("", ""))


def foreign(line: str, sign: str) -> bool:
    """Whether the line has a price, and none in the user's currency."""
    return bool(sign) and not _CURRENCIES[sign].search(line) and any(c.search(line) for s, c in _CURRENCIES.items() if s != sign)


def mark_foreign(text: str, sign: str) -> str:
    return "\n".join(
        f"{line.rstrip()} (not in {sign}, so this may be another country’s price and plan)" if foreign(line, sign) else line
        for line in text.splitlines()
    )
