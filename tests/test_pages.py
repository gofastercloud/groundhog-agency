"""Automated verification tests for the groundhog-agency GitHub Pages site (`docs/`)."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
INDEX_HTML = DOCS_DIR / "index.html"
DEMOS_DIR = DOCS_DIR / "assets" / "demos"

VOID_ELEMENTS: frozenset[str] = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

ASSET_ATTRS: frozenset[str] = frozenset({"href", "src", "poster", "data"})
CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)([^)'\"]+)\1\s*\)")


class _StrictHTMLAuditParser(HTMLParser):
    """Audit HTML structure, tag balance, ids, and local asset references."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, int]] = []
        self.errors: list[str] = []
        self.tags_seen: set[str] = set()
        self.ids: set[str] = set()
        self.refs: list[tuple[str, str, str]] = []
        self.meta_viewport = False
        self._in_svg = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        self.tags_seen.add(lower)
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if lower == "svg":
            self._in_svg += 1

        if lower == "meta" and attr_map.get("name", "").lower() == "viewport":
            self.meta_viewport = True

        elem_id = attr_map.get("id", "").strip()
        if elem_id:
            if elem_id in self.ids:
                self.errors.append(f"duplicate id={elem_id!r} at line {self.getpos()[0]}")
            self.ids.add(elem_id)

        for attr_name in ASSET_ATTRS:
            if attr_name in attr_map and attr_map[attr_name].strip():
                self.refs.append((lower, attr_name, attr_map[attr_name].strip()))

        if lower not in VOID_ELEMENTS and self._in_svg == 0:
            self.stack.append((lower, self.getpos()[0]))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        self.tags_seen.add(lower)
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if lower == "meta" and attr_map.get("name", "").lower() == "viewport":
            self.meta_viewport = True
        for attr_name in ASSET_ATTRS:
            if attr_name in attr_map and attr_map[attr_name].strip():
                self.refs.append((lower, attr_name, attr_map[attr_name].strip()))

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower == "svg" and self._in_svg > 0:
            self._in_svg -= 1
            if self.stack and self.stack[-1][0] == "svg":
                self.stack.pop()
            return
        if self._in_svg > 0 or lower in VOID_ELEMENTS:
            return
        if not self.stack:
            self.errors.append(f"unexpected closing </{lower}> at line {self.getpos()[0]}")
            return
        top_tag, open_line = self.stack.pop()
        if top_tag != lower:
            self.errors.append(
                f"mismatched </{lower}> at line {self.getpos()[0]}; "
                f"expected </{top_tag}> (opened line {open_line})"
            )


def _is_external_or_special(ref: str) -> bool:
    if ref.startswith(("#", "mailto:", "tel:", "data:", "javascript:")):
        return True
    parsed = urlparse(ref)
    return parsed.scheme in {"http", "https"}


def _resolve_local_ref(base_file: Path, ref: str) -> Path:
    parsed = urlparse(ref)
    rel = parsed.path
    if rel.startswith("/"):
        return (DOCS_DIR / rel.lstrip("/")).resolve()
    return (base_file.parent / rel).resolve()


def _parse_index() -> tuple[str, _StrictHTMLAuditParser]:
    assert INDEX_HTML.is_file(), f"Missing {INDEX_HTML}"
    text = INDEX_HTML.read_text(encoding="utf-8")
    parser = _StrictHTMLAuditParser()
    parser.feed(text)
    parser.close()
    return text, parser


def test_docs_index_exists_and_is_well_formed_html() -> None:
    text, parser = _parse_index()
    assert text.lstrip().lower().startswith("<!doctype html>"), (
        "docs/index.html must start with <!DOCTYPE html>"
    )
    assert not parser.errors, f"HTML structure errors: {parser.errors}"
    assert not parser.stack, f"Unclosed HTML tags: {parser.stack}"
    for required_tag in ("html", "head", "title", "body", "header", "main", "footer"):
        assert required_tag in parser.tags_seen, f"Missing <{required_tag}> in docs/index.html"
    assert parser.meta_viewport, "docs/index.html must include <meta name='viewport' ...>"


def test_all_local_links_assets_and_anchors_resolve() -> None:
    docs_root = DOCS_DIR.resolve()
    html_files = sorted(DOCS_DIR.rglob("*.html"))
    assert html_files, "Expected at least docs/index.html"

    for html_file in html_files:
        parser = _StrictHTMLAuditParser()
        parser.feed(html_file.read_text(encoding="utf-8"))
        parser.close()
        assert not parser.errors, f"{html_file}: {parser.errors}"
        assert not parser.stack, f"{html_file}: unclosed tags {parser.stack}"

        for tag, attr, ref in parser.refs:
            if ref.startswith("#"):
                target_id = ref[1:]
                if target_id:
                    assert target_id in parser.ids, (
                        f"{html_file.name}: broken in-page anchor {ref!r} on <{tag} {attr}>"
                    )
                continue
            if _is_external_or_special(ref):
                continue

            resolved = _resolve_local_ref(html_file, ref)
            assert resolved.is_relative_to(docs_root), (
                f"{html_file.name}: relative reference {ref!r} escapes docs/"
            )
            assert resolved.is_file(), (
                f"{html_file.name}: broken local reference {ref!r} on <{tag} {attr}> (expected {resolved})"
            )
            assert resolved.stat().st_size > 0, f"Referenced asset is empty: {resolved}"

    for css_file in sorted(DOCS_DIR.rglob("*.css")):
        css_text = css_file.read_text(encoding="utf-8")
        for _quote, raw_url in CSS_URL_RE.findall(css_text):
            ref = raw_url.strip()
            if not ref or _is_external_or_special(ref):
                continue
            resolved = _resolve_local_ref(css_file, ref)
            assert resolved.is_relative_to(docs_root), f"{css_file.name}: CSS url({ref!r}) escapes docs/"
            assert resolved.is_file(), f"{css_file.name}: broken CSS url({ref!r})"


def test_demo_assets_exist_are_valid_and_referenced() -> None:
    assert DEMOS_DIR.is_dir(), f"Missing demos directory: {DEMOS_DIR}"
    _, parser = _parse_index()
    referenced_demos = {
        _resolve_local_ref(INDEX_HTML, ref)
        for _tag, _attr, ref in parser.refs
        if not _is_external_or_special(ref) and "assets/demos/" in ref
    }
    assert referenced_demos, "docs/index.html must reference demo assets under docs/assets/demos/"

    posters = [p for p in referenced_demos if p.suffix.lower() in {".png", ".svg"}]
    assert posters, "Expected at least one poster PNG or SVG walkthrough in docs/assets/demos/"

    for asset in referenced_demos:
        assert asset.is_file(), f"Referenced demo asset missing: {asset}"
        header = asset.read_bytes()[:16]
        assert len(header) > 0, f"Demo asset is empty: {asset}"
        suffix = asset.suffix.lower()
        if suffix == ".png":
            assert header.startswith(b"\x89PNG\r\n\x1a\n"), f"Invalid PNG header in {asset.name}"
        elif suffix == ".mp4":
            assert b"ftyp" in header, f"Invalid MP4 header in {asset.name}"
        elif suffix == ".webm":
            assert header.startswith(b"\x1a\x45\xdf\xa3"), f"Invalid WebM header in {asset.name}"


def test_pages_content_covers_spec_117_and_124_capabilities() -> None:
    text, _ = _parse_index()
    lower = text.lower()

    required_phrases = [
        ".ws/t-",
        "agency-ops ws",
        "createcommitonbranch",
        "--migrate-workspaces",
        "antigravity",
        "agency-ops board",
        "board.db",
        "agent-box",
        "github pages",
    ]
    missing = [phrase for phrase in required_phrases if phrase not in lower]
    assert not missing, f"docs/index.html is missing required capability coverage: {missing}"


def test_pages_content_covers_single_runtime_and_streaming_dag() -> None:
    index_text, _ = _parse_index()
    infographic_text = (DOCS_DIR / "infographic.js").read_text(encoding="utf-8")
    combined_lower = (index_text + "\n" + infographic_text).lower()

    required_phrases = [
        ".ws/t-",
        "agency-ops ws",
        "createcommitonbranch",
        "--migrate-workspaces",
        "antigravity",
        "harness/tools/",
        "harness/runtime/",
        "agency-board",
        "agency-ops board",
        "board.db",
        "agent-box",
        "github pages",
        "streaming dag",
        "concurrency",
        "dynamic unblocking",
        "serialised",
    ]
    missing = [phrase for phrase in required_phrases if phrase not in combined_lower]
    assert not missing, f"docs/ is missing required single-runtime / streaming DAG coverage: {missing}"


def test_pages_removes_legacy_multi_vendor_and_dash_references() -> None:
    forbidden = [
        "claude code",
        "codex",
        "--vendors",
        "agency-dash",
        "dash.py",
        ".claude/",
        "3-vendor",
    ]
    doc_files = [
        DOCS_DIR / "index.html",
        DOCS_DIR / "app.js",
        DOCS_DIR / "infographic.js",
        DOCS_DIR / "styles.css",
        DOCS_DIR / "infographic.css",
    ]
    hits: list[str] = []
    for path in doc_files:
        lower = path.read_text(encoding="utf-8").lower()
        for term in forbidden:
            if term in lower:
                hits.append(f"{path.name}: {term!r}")
    assert not hits, f"docs/ still contains removed multi-vendor or dash references: {hits}"


def test_pages_contains_nojekyll_for_clean_github_pages_serving() -> None:
    assert (DOCS_DIR / ".nojekyll").is_file(), (
        "docs/.nojekyll should exist for clean static GitHub Pages serving"
    )


def test_pages_aligns_with_groundhog_and_mounts_infographic_and_captions() -> None:
    text, parser = _parse_index()
    assert "https://groundhog.davebarton.cc/" in text
    assert "agency-infographic-root" in parser.ids
    assert (DOCS_DIR / "infographic.js").is_file()
    assert (DOCS_DIR / "infographic.css").is_file()
    assert (DOCS_DIR / "assets" / "agency-mascot.jpg").is_file()
    vtt = DEMOS_DIR / "agency-showcase.vtt"
    assert vtt.is_file() and vtt.read_text(encoding="utf-8").startswith("WEBVTT")
