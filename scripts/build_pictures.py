"""Puts every picture that pictures.txt names into one file, reachpilot/static/pictures.svg.

    npm pack @iconify-json/fluent-emoji-flat && tar xf iconify-json-fluent-emoji-flat-*.tgz
    python scripts/build_pictures.py package/icons.json

The pictures are Fluent Emoji by Microsoft, MIT licence (reachpilot/static/pictures-LICENSE.txt)."""

import json
import re
import sys
from pathlib import Path

from reachpilot.pictures import EXTRA, PATTERNS

OUT = Path(__file__).resolve().parents[1] / "reachpilot/static/pictures.svg"


def main(source: str) -> None:
    icons = json.loads(Path(source).read_text(encoding="utf-8"))["icons"]
    names = sorted({name for *_, name in PATTERNS} | set(EXTRA))
    if missing := [n for n in names if n not in icons]:
        sys.exit(f"Diese Bilder gibt es nicht: {', '.join(missing)}")
    symbols = []
    for name in names:
        body = re.sub(r'(id="|url\(#)', rf"\1{name}-", icons[name]["body"])  # colour runs of two pictures must not have the same name
        symbols.append(f'<symbol id="{name}" viewBox="0 0 32 32">{body}</symbol>')
    OUT.write_text('<svg xmlns="http://www.w3.org/2000/svg">\n' + "\n".join(symbols) + "\n</svg>\n", encoding="utf-8")
    print(f"{len(names)} Bilder, {OUT.stat().st_size // 1024} kB")


if __name__ == "__main__":
    main(sys.argv[1])
