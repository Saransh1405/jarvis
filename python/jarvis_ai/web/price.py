"""Find the price on a product page."""

import json
import re
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

SIGNS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}
_CODES = {**{sign: code for code, sign in SIGNS.items()}, "RS": "INR", "RS.": "INR"}
_NUMBER = r"\d[\d.,]*(?<![.,])"
_WRITTEN = re.compile(
    rf"(?:(₹|\bRs\.?|\bINR|\$|€|£|\bUSD|\bEUR|\bGBP)[ \xa0]?({_NUMBER}))|(?:({_NUMBER})[ \xa0]?(€|£|EUR\b|USD\b|INR\b|GBP\b))", re.IGNORECASE
)
_META_PRICE = {"product:price:amount", "og:price:amount", "product:sale_price:amount"}
_META_CURRENCY = {"product:price:currency", "og:price:currency", "product:sale_price:currency"}


@dataclass(frozen=True)
class Price:
    amount: float
    currency: str = ""  # "INR", or "" when the page doesn't say
    exact: bool = True  # the page says so for machines. False = worked out from the prices written on it

    def __str__(self) -> str:
        return money(self.amount, self.currency)


def money(amount: float, currency: str = "") -> str:
    """Such as ₹1,29,999 or $1,299.50"""
    whole, _, cents = f"{amount:.2f}".partition(".")
    if currency == "INR" and len(whole) > 3:
        head = re.sub(r"(?<=\d)(?=(?:\d\d)+$)", ",", whole[:-3])
        whole = f"{head},{whole[-3:]}"
    else:
        whole = f"{int(whole):,}"
    number = whole if cents == "00" else f"{whole}.{cents}"
    return f"{SIGNS[currency]}{number}" if currency in SIGNS else f"{currency} {number}".strip()


def amount(text: Any) -> float | None:
    """A number as people write it: 64,999.00 or 1.299,50 or 1,29,999"""
    found = re.search(_NUMBER, str(text))
    if not found:
        return None
    digits = found[0]
    cut = max(digits.rfind("."), digits.rfind(","))
    # The last mark starts the cents when one or two digits follow it, and it is the only one of its kind.
    if cut >= 0 and len(digits) - cut - 1 <= 2 and digits.count(digits[cut]) == 1:
        digits = re.sub(r"[.,]", "", digits[:cut]) + "." + digits[cut + 1 :]
    else:
        digits = re.sub(r"[.,]", "", digits)
    value = float(digits)
    return value if 0 < value < 1e12 else None


def _plain(value: Any) -> float | None:
    """In data for machines a point always starts the decimals."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if 0 < value < 1e12 else None
    text = str(value or "").strip()
    if re.fullmatch(r"\d{1,12}(?:\.\d+)?", text):
        return float(text) or None
    return amount(text)


class _Data(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: list[str] = []
        self.meta: dict[str, str] = {}
        self.price = self.currency = ""  # from itemprop
        self._script = self._reading = False

    def handle_starttag(self, tag, attrs) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "script":
            self._script = a.get("type", "").lower().startswith("application/ld+json")
            if self._script:
                self.scripts.append("")
        elif tag == "meta" and (name := (a.get("property") or a.get("name") or "").lower()) and a.get("content"):
            self.meta.setdefault(name, a["content"])
        self._reading = False
        if a.get("itemprop") in ("price", "lowPrice") and not self.price:
            self.price = a.get("content", "")
            self._reading = not self.price
        elif a.get("itemprop") == "priceCurrency" and not self.currency:
            self.currency = a.get("content", "")

    def handle_endtag(self, tag) -> None:
        self._script = self._reading = False

    def handle_data(self, data) -> None:
        if self._script:
            self.scripts[-1] += data
        elif self._reading:
            self.price += data


def _offer(node: Any) -> Price | None:
    for offer in node if isinstance(node, list) else [node]:
        if not isinstance(offer, dict):
            continue
        spec = offer.get("priceSpecification")
        spec = spec[0] if isinstance(spec, list) and spec else spec
        for source in (offer, spec if isinstance(spec, dict) else {}):
            value = _plain(source.get("price")) or _plain(source.get("lowPrice"))
            if value:
                return Price(value, str(source.get("priceCurrency") or offer.get("priceCurrency") or "").upper()[:3])
        if found := _offer(offer.get("offers") or []):
            return found
    return None


def _product(node: Any, depth: int = 0) -> Price | None:
    """The first offer in the page's own data."""
    if depth > 8:
        return None
    if isinstance(node, dict):
        if node.get("offers") and (found := _offer(node["offers"])):
            return found
        node = list(node.values())
    if isinstance(node, list):
        return next((found for child in node if isinstance(child, (dict, list)) and (found := _product(child, depth + 1))), None)
    return None


def find_price(html: str, text: str) -> Price | None:
    """text = what a person reads on the page."""
    data = _Data()
    data.feed(html)
    data.close()
    for script in data.scripts:
        try:
            if found := _product(json.loads(script, strict=False)):
                return found
        except (ValueError, RecursionError):
            continue
    currency = next((data.meta[n].upper()[:3] for n in data.meta if n in _META_CURRENCY), "")
    # A sale price is what one pays, so it comes first.
    for name in sorted(_META_PRICE, key=lambda n: "sale" not in n):
        if value := _plain(data.meta.get(name)):
            return Price(value, currency)
    if value := _plain(data.price):
        return Price(value, data.currency.upper()[:3])
    return _written(text)


def _written(text: str) -> Price | None:
    """The only price, or one repeated more than any other and at least a third of them all. Any other could be for delivery, or for something else."""
    found = [
        Price(value, _CODES.get(sign, sign), exact=False)
        for m in _WRITTEN.finditer(text) if (value := amount(m[2] or m[3])) and (sign := (m[1] or m[4]).upper())
    ]
    if not found:
        return None
    [(top, times), *rest] = Counter(found).most_common(2)
    return top if times * 3 >= len(found) and (not rest or times > rest[0][1]) else None
