"""Looks inside one PDF, in a process of its own: a broken or hostile PDF can only stop this, not Jarvis.

python pdf.py [most characters of text]  <  file.pdf  ->  {"pages": 3, "locked": false, "text": "..."}
"""

import json
import re
import resource
import sys
import time
from io import BytesIO


LAYOUT_SECONDS = 10  # of processor time; after that a long document is read the quick way
_GAP = re.compile(r" {3,}")


def with_columns(shown: str, plain: str) -> str | None:
    """A page as rows with " | " between cells, or None when it holds no table. Read plainly, "rice 5 kg" and "12" run together.

    shown = the page with its spaces as they look. Text in two columns has gaps too, but long words on both sides of them."""
    lines = [[cell for cell in _GAP.split(line.strip()) if cell] for line in shown.splitlines()]
    rows = sum(len(cells) > 2 or len(cells) == 2 and len(cells[1]) <= 25 for cells in lines)
    pairs = sum(len(cells) == 2 and min(map(len, cells)) > 25 for cells in lines)
    text = "\n".join(" | ".join(cells) for cells in lines if cells)
    # Turned text is missing from the shown page, so a page that lost some is read plainly.
    whole = len("".join(text.replace(" | ", "").split())) >= 0.95 * len("".join(plain.split()))
    return text if rows > 1 and rows > pairs and whole else None


def read_page(page) -> str:
    plain = (page.extract_text() or "").strip()
    if plain and time.process_time() < LAYOUT_SECONDS:
        try:
            return with_columns(page.extract_text(extraction_mode="layout"), plain) or plain
        except Exception:  # pypdf raises many kinds here for unusual fonts
            pass
    return plain


def main() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    from pypdf import PdfReader

    most = int(sys.argv[1])
    reader = PdfReader(BytesIO(sys.stdin.buffer.read()))
    if reader.is_encrypted and not reader.decrypt(""):
        print(json.dumps({"pages": 0, "locked": True, "text": ""}))
        return
    text = ""
    for number, page in enumerate(reader.pages, 1) if most else ():
        if words := read_page(page):
            text += f"[Page {number}]\n{words}\n\n"
        if len(text) > most:
            text = f"{text[:most]}\n[The rest is left out: the document is too long.]"
            break
    print(json.dumps({"pages": len(reader.pages), "locked": False, "text": text.encode("utf-8", "replace").decode()}))


if __name__ == "__main__":
    main()
