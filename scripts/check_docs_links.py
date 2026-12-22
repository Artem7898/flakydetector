"""Check the rendered local documentation, including the public SARIF anchors."""

from __future__ import annotations

import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from flakydetector.reporting.catalog import RULES


class Links(HTMLParser):
    def __init__(self, path: Path):
        super().__init__()
        self.ids: set[str] = set()
        self.targets: list[str] = []
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for attr, value in attrs:
            if not value:
                continue
            if attr == "id":
                self.ids.add(value)
            if attr in ("href", "src"):
                self.targets.append(value)


def broken_links(root: Path) -> list[str]:
    root = root.resolve()
    pages = {page: Links(page) for page in root.rglob("*.html")}
    pages[root / "index.html"].targets.extend(
        "RULES.html#" + rule.id.lower() for rule in RULES.values()
    )
    errors: list[str] = []
    for page, links in pages.items():
        for link in links.targets:
            parsed = urlsplit(link)
            if parsed.scheme or parsed.netloc:
                continue
            target = (page.parent / unquote(parsed.path)).resolve() if parsed.path else page
            if target.is_dir():
                target /= "index.html"
            if (
                not target.is_relative_to(root)
                or not target.is_file()
                or (
                    parsed.fragment
                    and target in pages
                    and unquote(parsed.fragment) not in pages[target].ids
                )
            ):
                errors.append(f"{page.relative_to(root)} -> {link}")
    print(f"Checked {len(pages)} pages and {len(RULES)} SARIF anchors")
    return errors


if __name__ == "__main__":
    errors = broken_links(Path(sys.argv[1]))
    for error in errors:
        print(error)
    raise SystemExit(int(bool(errors)))
