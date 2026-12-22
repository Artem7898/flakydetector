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
        self.language = ""
        self.translations: dict[str, str] = {}
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "html":
            self.language = attributes.get("lang") or ""
        if tag == "a" and (lang := attributes.get("hreflang")):
            self.translations[lang] = attributes.get("href") or ""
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
    sites = [root, root / "ru"] if (root / "ru/index.html").is_file() else [root]
    for site in sites:
        pages[site / "index.html"].targets.extend(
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
    print(f"Checked {len(pages)} pages and {len(sites) * len(RULES)} SARIF anchors")
    return errors


def translation_errors(root: Path) -> list[str]:
    """Every Russian article and generated index must link back to its English peer."""
    root = root.resolve()
    ru = root / "ru"
    if not (ru / "index.html").is_file():
        return ["Missing the Russian documentation build"]
    errors: list[str] = []
    for page in sorted(ru.rglob("*.html")):
        links = Links(page)
        target = (page.parent / links.translations.get("en", "")).resolve()
        if not target.is_relative_to(root) or target.is_relative_to(ru) or not target.is_file():
            errors.append(f"{page.relative_to(root)} needs an English counterpart")
            continue
        peer = Links(target)
        back = (target.parent / peer.translations.get("ru", "")).resolve()
        if links.language != "ru" or peer.language != "en" or back != page:
            errors.append(f"Broken language switch for {page.relative_to(root)}")
    return errors


if __name__ == "__main__":
    site_root = Path(sys.argv[1])
    errors = broken_links(site_root) + translation_errors(site_root)
    for error in errors:
        print(error)
    raise SystemExit(int(bool(errors)))
