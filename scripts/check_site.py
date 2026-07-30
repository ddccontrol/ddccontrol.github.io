#!/usr/bin/env python3
"""Run dependency-free checks against the generated Pages artifact."""

from __future__ import annotations

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse


class DocumentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.ids: set[str] = set()
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "title":
            self._in_title = True
        if identifier := values.get("id"):
            self.ids.add(identifier)
        if tag in {"a", "link"} and (href := values.get("href")):
            self.links.append(href)
        if tag in {"img", "script"} and (source := values.get("src")):
            self.links.append(source)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data


def local_target(root: Path, document: Path, href: str) -> Path | None:
    parsed = urlparse(href)
    if parsed.scheme or parsed.netloc or not parsed.path:
        return None
    document_url = f"/{document.relative_to(root).as_posix()}"
    path = urljoin(document_url, parsed.path)
    target = root / path.lstrip("/")
    return target / "index.html" if path.endswith("/") else target


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "_site").resolve()
    required = (
        "index.html",
        "download/index.html",
        "documentation/index.html",
        "database/index.html",
        "database/contributing/index.html",
        "release-data.json",
        "legacy/index.html",
        "assets/site.css",
    )
    errors = [f"missing required output: {path}" for path in required if not (root / path).is_file()]

    metadata_path = root / "release-data.json"
    if metadata_path.is_file():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not re.fullmatch(r"\d+\.\d+\.\d+", metadata["ddccontrol"]["version"]):
            errors.append("invalid DDCcontrol release version")
        if not re.fullmatch(r"\d{8}", metadata["ddccontrol_db"]["version"]):
            errors.append("invalid database release version")
        if metadata["monitor_profiles"] < 1:
            errors.append("monitor profile index is empty")

    for html_path in root.rglob("*.html"):
        if "legacy" in html_path.parts or "docs" in html_path.parts:
            continue
        parser = DocumentParser()
        parser.feed(html_path.read_text(encoding="utf-8"))
        if not parser.title.strip():
            errors.append(f"missing title: {html_path.relative_to(root)}")
        for href in parser.links:
            target = local_target(root, html_path, href)
            if target is not None and not target.exists():
                errors.append(f"broken local link in {html_path.relative_to(root)}: {href}")

    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Site checks passed for {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
