#!/usr/bin/env python3
"""Build the DDCcontrol project site from released source trees."""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import markdown
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape


SITE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_REPO = "https://github.com/ddccontrol/ddccontrol"
DATABASE_REPO = "https://github.com/ddccontrol/ddccontrol-db"
LEGACY_PATHS = (
    "index.html",
    "download.html",
    "ddccontrol.css",
    "doc",
    "graphics",
    "nvidia",
)


@dataclass(frozen=True)
class Release:
    project: str
    version: str
    date: str
    url: str
    notes_html: str
    assets: tuple[dict[str, str], ...]


@dataclass(frozen=True)
class Monitor:
    pnp_id: str
    name: str
    profile_type: str
    includes: str
    source_url: str


def run(command: list[str], cwd: Path, *, required: bool = True) -> str:
    result = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if required and result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{' '.join(command)} failed: {detail}")
    return result.stdout.strip() if result.returncode == 0 else ""


def latest_tag(repo: Path, pattern: re.Pattern[str]) -> str:
    tags = run(["git", "tag", "--sort=-version:refname"], repo).splitlines()
    for tag in tags:
        if pattern.fullmatch(tag):
            return tag
    raise RuntimeError(f"No matching release tag found in {repo}")


def release_date(repo: Path, tag: str) -> str:
    return run(["git", "log", "-1", "--format=%cs", tag], repo)


def markdown_fragment(source: str) -> str:
    return markdown.markdown(
        source,
        extensions=("fenced_code", "tables", "sane_lists"),
        output_format="html5",
    )


def rewrite_guide_links(source: str, version: str) -> str:
    pattern = re.compile(r"(?P<prefix>\]\()(?P<target>(?!https?://|#|mailto:)[^)]+)(?P<suffix>\))")

    def replace(match: re.Match[str]) -> str:
        target = match.group("target")
        path, separator, fragment = target.partition("#")
        repository_path = posixpath.normpath(posixpath.join("doc", path))
        url = f"{DATABASE_REPO}/blob/{version}/{repository_path}"
        if separator:
            url = f"{url}#{fragment}"
        return f"{match.group('prefix')}{url}{match.group('suffix')}"

    return pattern.sub(replace, source)


def changelog_section(changelog: str, version: str) -> str:
    heading = re.compile(rf"^##\s+(?:\[)?{re.escape(version)}(?:\])?(?:\([^)]*\))?.*$")
    lines = changelog.splitlines()
    start = next((index + 1 for index, line in enumerate(lines) if heading.match(line)), None)
    if start is None:
        return "Release notes are available on GitHub."

    section: list[str] = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        section.append(line)
    text = "\n".join(section).strip()
    return text or "Release notes are available on GitHub."


def shorten_release_notes(source: str, limit: int = 8) -> str:
    lines: list[str] = []
    list_items = 0
    for line in source.splitlines():
        if re.match(r"^\s*[-*]\s+", line):
            list_items += 1
            if list_items > limit:
                continue
        lines.append(line)
    return "\n".join(lines).strip()


def build_release(
    project: str,
    repo: Path,
    version: str,
    base_url: str,
    metadata_path: Path | None,
) -> Release:
    changelog_path = repo / "CHANGELOG.md"
    changelog = changelog_path.read_text(encoding="utf-8") if changelog_path.exists() else ""
    notes = changelog_section(changelog, version)
    date = release_date(repo, version)
    url = f"{base_url}/releases/tag/{version}"
    assets: tuple[dict[str, str], ...] = ()

    if metadata_path is not None:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if metadata.get("tag_name") != version:
            raise RuntimeError(f"Release metadata tag does not match {version}: {metadata_path}")
        notes = metadata.get("body") or notes
        date = (metadata.get("published_at") or date)[:10]
        url = metadata.get("html_url") or url
        assets = tuple(
            {"name": asset["name"], "url": asset["browser_download_url"]}
            for asset in metadata.get("assets", ())
            if asset.get("name") and asset.get("browser_download_url")
        )

    return Release(
        project=project,
        version=version,
        date=date,
        url=url,
        notes_html=markdown_fragment(shorten_release_notes(notes)),
        assets=assets,
    )


def load_monitors(database_repo: Path, version: str) -> list[Monitor]:
    monitor_dir = database_repo / "db" / "monitor"
    monitors: list[Monitor] = []
    for xml_path in sorted(monitor_dir.glob("*.xml")):
        try:
            root = ET.parse(xml_path).getroot()
        except ET.ParseError as error:
            raise RuntimeError(f"Invalid monitor profile {xml_path}: {error}") from error

        profile_id = xml_path.stem
        is_pnp_id = bool(re.fullmatch(r"[A-Z]{3}[0-9A-F]{4}", profile_id))
        includes = ", ".join(
            include for element in root.findall("include")
            if (include := element.get("file"))
        )
        monitors.append(
            Monitor(
                pnp_id=profile_id,
                name=root.get("name", "Unnamed profile"),
                profile_type="Monitor" if is_pnp_id else "Reusable",
                includes=includes,
                source_url=f"{DATABASE_REPO}/blob/{version}/db/monitor/{xml_path.name}",
            )
        )
    return monitors


def copy_legacy(output: Path) -> None:
    legacy = output / "legacy"
    legacy.mkdir(parents=True, exist_ok=True)
    for relative in LEGACY_PATHS:
        source = SITE_ROOT / relative
        destination = legacy / relative
        if source.is_dir():
            shutil.copytree(source, destination, dirs_exist_ok=True)
        elif source.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)


def build_docbook(ddccontrol_repo: Path, output: Path, version: str) -> bool:
    xsltproc = shutil.which("xsltproc")
    if xsltproc is None:
        print("warning: xsltproc not found; skipping generated DocBook HTML", file=sys.stderr)
        return False

    version_dir = output / "docs" / "ddccontrol" / version
    version_dir.mkdir(parents=True, exist_ok=True)
    source_doc = ddccontrol_repo / "doc"
    with tempfile.TemporaryDirectory(prefix="ddccontrol-docs-") as temporary:
        build_doc = Path(temporary) / "doc"
        shutil.copytree(source_doc, build_doc)
        main_xml = build_doc / "main.xml"
        if not main_xml.exists():
            template = build_doc / "main.xml.in"
            if not template.exists():
                raise RuntimeError(f"No DocBook main.xml or main.xml.in found in {source_doc}")
            configured = (
                template.read_text(encoding="utf-8")
                .replace("@srcdir@", ".")
                .replace("@PACKAGE@", "ddccontrol")
                .replace("@VERSION@", version)
            )
            main_xml.write_text(configured, encoding="utf-8")

        command = [
            xsltproc,
            "--nonet",
            "-o",
            f"{version_dir}/",
            str(build_doc / "style.xsl"),
            str(main_xml),
        ]
        result = subprocess.run(command, cwd=build_doc, check=False)
        if result.returncode != 0:
            raise RuntimeError("DocBook HTML generation failed")

    latest_dir = output / "docs" / "ddccontrol" / "latest"
    shutil.copytree(version_dir, latest_dir, dirs_exist_ok=True)
    return True


def write_redirect(output: Path, relative_path: str, destination: str) -> None:
    path = output / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\">"
        f"<meta http-equiv=\"refresh\" content=\"0;url={destination}\">"
        f"<link rel=\"canonical\" href=\"{destination}\">"
        f"<title>Moved</title><p><a href=\"{destination}\">Continue</a></p>",
        encoding="utf-8",
    )


def render_site(
    output: Path,
    ddccontrol_repo: Path,
    database_repo: Path,
    ddc_release: Release,
    db_release: Release,
    monitors: list[Monitor],
    docs_built: bool,
) -> None:
    environment = Environment(
        loader=FileSystemLoader(SITE_ROOT / "templates"),
        autoescape=select_autoescape(("html", "xml")),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    common = {
        "ddc": ddc_release,
        "db": db_release,
        "monitor_count": len(monitors),
        "generated_at": generated_at,
        "project_repo": PROJECT_REPO,
        "database_repo": DATABASE_REPO,
        "docs_built": docs_built,
    }

    pages = {
        "index.html": ("index.html", {"page": "home"}),
        "download/index.html": ("download.html", {"page": "download"}),
        "documentation/index.html": ("documentation.html", {"page": "documentation"}),
        "database/index.html": ("database.html", {"page": "database", "monitors": monitors}),
        "database/contributing/index.html": (
            "contributing.html",
            {
                "page": "database",
                "guide_html": markdown_fragment(rewrite_guide_links(
                    (database_repo / "doc" / "how-to-add-a-monitor.md").read_text(encoding="utf-8"),
                    db_release.version,
                )),
            },
        ),
        "404.html": ("404.html", {"page": ""}),
    }
    for relative, (template_name, context) in pages.items():
        destination = output / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            environment.get_template(template_name).render(**common, **context),
            encoding="utf-8",
        )

    metadata = {
        "generated_at": generated_at,
        "ddccontrol": {key: value for key, value in asdict(ddc_release).items() if key != "notes_html"},
        "ddccontrol_db": {key: value for key, value in asdict(db_release).items() if key != "notes_html"},
        "monitor_profiles": len(monitors),
    }
    (output / "release-data.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    shutil.copytree(SITE_ROOT / "assets", output / "assets", dirs_exist_ok=True)
    shutil.copy2(SITE_ROOT / "graphics" / "ddccontrol.jpeg", output / "assets" / "ddccontrol-logo.jpg")
    (output / ".nojekyll").touch()
    (output / "robots.txt").write_text(
        "User-agent: *\nAllow: /\nSitemap: https://ddccontrol.github.io/sitemap.xml\n",
        encoding="utf-8",
    )
    paths = ("/", "/download/", "/documentation/", "/database/", "/database/contributing/")
    urls = "".join(f"  <url><loc>https://ddccontrol.github.io{path}</loc></url>\n" for path in paths)
    (output / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}</urlset>\n",
        encoding="utf-8",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ddccontrol", type=Path, required=True, help="Released ddccontrol checkout")
    parser.add_argument("--database", type=Path, required=True, help="Released ddccontrol-db checkout")
    parser.add_argument("--output", type=Path, default=SITE_ROOT / "_site")
    parser.add_argument("--ddccontrol-version", help="Override detected ddccontrol tag")
    parser.add_argument("--database-version", help="Override detected database tag")
    parser.add_argument("--ddccontrol-release-json", type=Path, help="GitHub release API response")
    parser.add_argument("--database-release-json", type=Path, help="GitHub release API response")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    ddccontrol_repo = args.ddccontrol.resolve()
    database_repo = args.database.resolve()
    output = args.output.resolve()

    ddc_version = args.ddccontrol_version or latest_tag(
        ddccontrol_repo, re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
    )
    db_version = args.database_version or latest_tag(database_repo, re.compile(r"[0-9]{8}"))
    ddc_release = build_release(
        "DDCcontrol", ddccontrol_repo, ddc_version, PROJECT_REPO, args.ddccontrol_release_json
    )
    db_release = build_release(
        "Monitor database", database_repo, db_version, DATABASE_REPO, args.database_release_json
    )
    monitors = load_monitors(database_repo, db_version)

    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    copy_legacy(output)
    docs_built = build_docbook(ddccontrol_repo, output, ddc_version)
    render_site(
        output,
        ddccontrol_repo,
        database_repo,
        ddc_release,
        db_release,
        monitors,
        docs_built,
    )
    write_redirect(output, "download.html", "/download/")
    write_redirect(output, "doc/index.html", "/documentation/")
    write_redirect(output, "doc/latest.html", "/docs/ddccontrol/latest/")

    print(f"Built {output} with DDCcontrol {ddc_version}, database {db_version}, {len(monitors)} profiles")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
