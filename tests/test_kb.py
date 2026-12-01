"""Tests for the cross-project BM25 knowledge base (kb.py) and factory metrics (gtq.py)."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest
from test_gtq import gtq

KB_PATH = Path(__file__).resolve().parents[1] / "harness" / ".claude" / "hooks" / "kb.py"


def _load_kb() -> ModuleType:
    spec = importlib.util.spec_from_file_location("kb", KB_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["kb"] = mod
    spec.loader.exec_module(mod)
    return mod


kb = _load_kb()


def test_kb_add_and_bm25_search(tmp_path: Path) -> None:
    p1 = kb.add_note(
        tmp_path,
        kind="library",
        title="vhs terminal recorder with Catppuccin Mocha",
        tags=["vhs", "cli", "video"],
        project="demo-builder",
        body="Use Set Theme Catppuccin Mocha and Sleep 500ms after Enter.",
    )
    kb.add_note(
        tmp_path,
        kind="pitfall",
        title="ffmpeg sidechain ducking filter ordering",
        tags=["ffmpeg", "audio"],
        project="demo-builder",
        body="Always normalise sample rates before sidechaincompress.",
    )
    assert p1.is_file()
    notes = kb.load_notes(tmp_path)
    assert len(notes) == 2

    hits = kb.search_notes(notes, "sidechaincompress audio ffmpeg")
    assert hits and hits[0][1].kind == "pitfall" and "sidechain" in hits[0][1].title

    lib_hits = kb.search_notes(notes, "terminal catppuccin", kind="library")
    assert len(lib_hits) == 1 and lib_hits[0][1].project == "demo-builder"


def test_kb_cli_search_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        kb.main(
            [
                "--kb-dir",
                str(tmp_path),
                "add",
                "--kind",
                "pattern",
                "--title",
                "Worktree TDD loop",
                "--tags",
                "git,tdd",
                "--project",
                "groundhog-agency",
                "--body",
                "Isolate every ticket in its own git worktree.",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert kb.main(["--kb-dir", str(tmp_path), "search", "worktree", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1 and rows[0]["title"] == "Worktree TDD loop"


def test_verdict_logging_and_metrics(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        gtq.main(
            ["verdict", "--project", str(tmp_path), "--ticket", "#1", "--attempt", "1", "--result", "PASS"]
        )
        == 0
    )
    assert (
        gtq.main(
            [
                "verdict",
                "--project",
                str(tmp_path),
                "--ticket",
                "2",
                "--attempt",
                "1",
                "--result",
                "FAIL",
                "--reason",
                "missing edge-case test",
            ]
        )
        == 0
    )
    assert (
        gtq.main(
            ["verdict", "--project", str(tmp_path), "--ticket", "2", "--attempt", "2", "--result", "PASS"]
        )
        == 0
    )
    assert (
        gtq.main(
            ["verdict", "--project", str(tmp_path), "--ticket", "3", "--attempt", "1", "--result", "FAIL"]
        )
        == 0
    )
    capsys.readouterr()

    assert gtq.main(["metrics", "--project", str(tmp_path), "--json"]) == 0
    m = json.loads(capsys.readouterr().out)
    assert m["tickets_reviewed"] == 3
    assert m["first_pass"] == 1
    assert m["retry_pass"] == 1
    assert m["escalated"] == 1
    assert m["first_pass_rate"] == pytest.approx(0.333, abs=0.002)


def test_kb_add_note_sanitises_tags_and_frontmatter(tmp_path: Path) -> None:
    path = kb.add_note(
        tmp_path,
        kind="pattern",
        title="Safe title --- line1\nline2",
        tags=["python", "evil]\n---\nkind: retro", "bad\"tag'[x]", "\r\n---", "a---b"],
        project="proj\r\n---",
        body="Body text stays intact.",
    )
    raw = path.read_text(encoding="utf-8")
    # Frontmatter has exactly two `---` delimiter lines.
    assert raw.startswith("---\n")
    parts = raw.split("---\n", 2)
    assert len(parts) == 3
    fm_lines = parts[1].splitlines()
    tags_line = next(line for line in fm_lines if line.startswith("tags: "))
    assert tags_line.startswith("tags: [") and tags_line.endswith("]")
    inner = tags_line[len("tags: [") : -1]
    assert not any(ch in inner for ch in ("\n", "\r", "[", "]", '"', "'"))
    assert "---" not in inner
    assert not any(line.startswith("kind: retro") for line in fm_lines)

    notes = kb.load_notes(tmp_path)
    assert len(notes) == 1
    note = notes[0]
    assert note.kind == "pattern"
    assert "python" in note.tags
    assert "a-b" in note.tags
    assert note.body == "Body text stays intact."


def test_kb_add_and_load_allows_symlinked_kb_root_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    real_kb = tmp_path / "real-kb"
    real_kb.mkdir()
    sym_root = tmp_path / "sym-root"
    sym_root.symlink_to(real_kb)

    note_path = kb.add_note(
        sym_root,
        kind="retro",
        title="Symlinked KB Root Works",
        tags=["kb", "retro"],
        project="groundhog-agency",
        body="Writes cleanly when ~/.agency-kb is a symlink to a real directory.",
    )
    assert note_path.is_file()
    assert note_path.parent == real_kb.resolve() / "retros"

    notes = kb.load_notes(sym_root)
    assert len(notes) == 1
    assert notes[0].title == "Symlinked KB Root Works"

    assert kb.main(["--kb-dir", str(sym_root), "search", "symlinked", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1 and rows[0]["kind"] == "retro"


def test_kb_add_note_refuses_symlink_targets(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()

    # Dangling symlinked KB root.
    dangling_root_target = tmp_path / "missing-kb"
    dangling_root = tmp_path / "dangling-root"
    dangling_root.symlink_to(dangling_root_target)
    with pytest.raises(ValueError, match="symlink"):
        kb.add_note(dangling_root, kind="pattern", title="Blocked", body="nope")
    assert not dangling_root_target.exists()

    # Symlinked KB root pointing to a regular file instead of a directory.
    file_target = outside / "not-a-dir.txt"
    file_target.write_text("keep", encoding="utf-8")
    file_root = tmp_path / "file-root"
    file_root.symlink_to(file_target)
    with pytest.raises(ValueError, match="symlink"):
        kb.add_note(file_root, kind="pattern", title="Blocked", body="nope")
    assert file_target.read_text(encoding="utf-8") == "keep"

    # Symlinked kind subfolder (both direct root and symlinked root).
    root = tmp_path / "kb"
    root.mkdir()
    (root / "patterns").symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        kb.add_note(root, kind="pattern", title="Blocked", body="nope")
    assert list(outside.iterdir()) == [file_target]

    sym_to_root = tmp_path / "sym-to-kb"
    sym_to_root.symlink_to(root)
    with pytest.raises(ValueError, match="symlink"):
        kb.add_note(sym_to_root, kind="pattern", title="Blocked", body="nope")
    assert list(outside.iterdir()) == [file_target]

    # Symlinked note destination (both existing target and dangling symlink).
    clean_root = tmp_path / "kb-clean"
    patterns_dir = clean_root / "patterns"
    patterns_dir.mkdir(parents=True)
    stamp = kb.datetime.now().strftime("%Y-%m-%d")
    victim = outside / "victim.md"
    victim.write_text("keep", encoding="utf-8")
    (patterns_dir / f"{stamp}-target-note.md").symlink_to(victim)
    with pytest.raises(ValueError, match="symlink"):
        kb.add_note(clean_root, kind="pattern", title="Target Note", body="overwrite")
    assert victim.read_text(encoding="utf-8") == "keep"

    dangling_target = outside / "dangling.md"
    (patterns_dir / f"{stamp}-dangling-note.md").symlink_to(dangling_target)
    with pytest.raises(ValueError, match="symlink"):
        kb.add_note(clean_root, kind="pattern", title="Dangling Note", body="escape")
    assert not dangling_target.exists()


def test_kb_add_note_writes_atomically(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    real_mkstemp = kb.tempfile.mkstemp
    real_replace = kb.os.replace

    def spy_mkstemp(*args: object, **kwargs: object) -> tuple[int, str]:
        events.append("mkstemp")
        return real_mkstemp(*args, **kwargs)  # type: ignore[arg-type]

    def spy_replace(src: object, dst: object) -> None:
        events.append("replace")
        real_replace(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(kb.tempfile, "mkstemp", spy_mkstemp)
    monkeypatch.setattr(kb.os, "replace", spy_replace)
    note_path = kb.add_note(tmp_path, kind="library", title="Atomic Write", body="Safe write.")
    assert events == ["mkstemp", "replace"]
    assert list((tmp_path / "librarys").iterdir()) == [note_path]


def test_kb_parses_with_python39_syntax() -> None:
    ast.parse(KB_PATH.read_text(encoding="utf-8"), filename=str(KB_PATH), feature_version=(3, 9))
