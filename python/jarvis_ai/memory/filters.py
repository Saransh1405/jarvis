"""Reject secrets and sensitive categories before they are stored."""

import re

_SK = re.compile(r"sk-[A-Za-z0-9]{8,}")
_SECRET_LABEL = re.compile(
    r"\b(?:password|passcode|otp|api[_ ]?key|secret key)\b\s*[:=]?\s*\S+",
    re.IGNORECASE,
)
_LONG_HEX = re.compile(r"\b[a-fA-F0-9]{32,}\b")
_CARD = re.compile(r"\d{13,19}")
_SENSITIVE = re.compile(
    r"\b(?:diagnosed|diagnosis|cancer|depression|depressed|anxiety disorder|"
    r"salary|bank account|credit card|voted for|republican|democrat|"
    r"muslim|christian|hindu|jewish|atheist|gay|lesbian|bisexual|"
    r"sexual orientation|aadhaar|passport number)\b",
    re.IGNORECASE,
)

# Numbers a government gives a person: Aadhaar, PAN, US social security, and a passport number that is named as one.
_ID_NUMBER = re.compile(
    r"\b(?i:aadhaar)\b\D{0,20}\d|(?<![+\d])[2-9]\d{3}[ -]\d{4}[ -]\d{4}(?![\d -]*\d)|\b[A-Z]{5}\d{4}[A-Z]\b|\b\d{3}-\d{2}-\d{4}\b"
    r"|\b(?i:passport)\b(?:\W+\w+){0,3}?\W+[A-Za-z]{0,2}\d{6,9}\b",
)


def is_id_number(text: str) -> bool:
    return _ID_NUMBER.search(text) is not None


def is_secret(text: str) -> bool:
    if _SK.search(text) or _SECRET_LABEL.search(text) or _LONG_HEX.search(text):
        return True
    digits = re.sub(r"[ -]", "", text)
    return _CARD.search(digits) is not None


def is_sensitive(text: str) -> bool:
    return _SENSITIVE.search(text) is not None


def allow_extracted(text: str, source_turns: list[str]) -> bool:
    """Implicit extraction may store a sensitive fact only when the user said to remember it."""
    if is_secret(text):
        return False
    if not is_sensitive(text):
        return True
    blob = " ".join(source_turns).lower()
    return "remember" in blob
