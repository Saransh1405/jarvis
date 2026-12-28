"""Which parts of a long file go to the model for one question.

By meaning, from pgvector, and by the words themselves, since names, codes and amounts have no meaning to compare. Either
works alone: the embeddings come a moment after the upload, and only with an OpenAI key.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # files use this, so not at run time
    from jarvis_ai.files.store import Part

_WORD = re.compile(r"[\w\u0900-\u0dff]+")  # the second part keeps the vowel signs of Indian languages in their words
_COMMON = frozenset(
    "a an and are as at be by can did do does for from give has have how i in is it its me my of on or our please show tell "
    "that the their there this to was we were what when where which who why will with you your file document sheet table attached".split()
)


def _words(text: str) -> list[str]:
    found = []
    for word in _WORD.findall(text.lower()):
        if word not in _COMMON:
            found.append(word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word)
    return found


def by_words(question: str, parts: list[Part]) -> list[int]:
    """Parts that hold its words, best first. A word that is in few parts counts for more (BM25)."""
    asked = set(_words(question))
    held = {p.n: Counter(_words(p.text)) for p in parts} if asked else {}
    in_parts = Counter(w for counts in held.values() for w in asked & counts.keys())
    usual = sum(c.total() for c in held.values()) / max(len(held), 1) or 1
    scores = {}
    for n, counts in held.items():
        score = 0.0
        for word in asked & counts.keys():
            rare = math.log(1 + (len(held) - in_parts[word] + 0.5) / (in_parts[word] + 0.5))
            score += rare * counts[word] * 2.2 / (counts[word] + 1.2 * (0.25 + 0.75 * counts.total() / usual))
        if score:
            scores[n] = score
    return sorted(scores, key=lambda n: (-scores[n], n))


def together(*rankings: list[int]) -> list[int]:
    """One order from several. What is high in both comes first."""
    scores: Counter[int] = Counter()
    for ranking in rankings:
        for place, n in enumerate(ranking):
            scores[n] += 1 / (60 + place)
    return sorted(scores, key=lambda n: (-scores[n], n))


def fill(order: list[int], parts: list[Part], room: int) -> list[Part]:
    """As many as fit in this many characters, in the order of the file."""
    by_n, taken = {p.n: p for p in parts}, []
    for n in dict.fromkeys(order):
        if n in by_n and len(by_n[n].text) <= room:
            taken.append(by_n[n])
            room -= len(by_n[n].text)
    return sorted(taken, key=lambda p: p.n)


def written(parts: list[Part]) -> str:
    """Parts as one text. A heading is said once, and a gap is shown."""
    lines, before = [], None
    for part in parts:
        if before is not None and part.n != before.n + 1:
            lines.append("[…]")
        if part.heading and (before is None or part.heading != before.heading or part.n != before.n + 1):
            lines.append(part.heading)
        lines.append(part.words)
        before = part
    return "\n".join(line for line in lines if line)
