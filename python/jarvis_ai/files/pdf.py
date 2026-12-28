"""Looks inside one PDF, in a process of its own: a broken or hostile PDF can only stop this, not Jarvis.

python pdf.py [most characters of text]  <  file.pdf  ->  {"pages": 3, "locked": false, "text": "..."}
"""

import json
import resource
import sys
from io import BytesIO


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
        if words := (page.extract_text() or "").strip():
            text += f"[Page {number}]\n{words}\n\n"
        if len(text) > most:
            text = f"{text[:most]}\n[The rest is left out: the document is too long.]"
            break
    print(json.dumps({"pages": len(reader.pages), "locked": False, "text": text.encode("utf-8", "replace").decode()}))


if __name__ == "__main__":
    main()
