"""Runtime-neutrality gate for groundhog-agency central tools, runtime, templates, and installer."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "harness"
ENV_PY = (HARNESS / "runtime" / "env.py").resolve()
CODEOWNERS = (HARNESS / "templates" / "CODEOWNERS").resolve()

SCAN_DIRS: tuple[Path, ...] = (
    HARNESS / "tools",
    HARNESS / "runtime",
    HARNESS / "core",
    HARNESS / "templates",
)
SCAN_FILES: tuple[Path, ...] = (ROOT / "install.py",)
SCAN_SUFFIXES: frozenset[str] = frozenset({".py", ".json", ".md", ".tmpl"})

VENDOR_RE = re.compile(
    r"(?i)(?:\b(?:agy|antigravity|claude|codex)\b|(?:agy|antigravity|claude|codex)[_-]|[_-](?:agy|antigravity|claude|codex))"
)


def _iter_target_files() -> list[Path]:
    files: list[Path] = []
    for base in SCAN_DIRS:
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or path.suffix not in SCAN_SUFFIXES:
                continue
            resolved = path.resolve()
            if resolved in {ENV_PY, CODEOWNERS}:
                continue
            files.append(path)
    for path in SCAN_FILES:
        if path.is_file():
            files.append(path)
    return files


def test_target_discovery_excludes_env_and_codeowners() -> None:
    targets = {path.resolve() for path in _iter_target_files()}
    assert ENV_PY not in targets
    assert CODEOWNERS not in targets
    assert (ROOT / "install.py").resolve() in targets
    assert (HARNESS / "tools" / "ops.py").resolve() in targets
    assert (HARNESS / "runtime" / "hooks.py").resolve() in targets
    assert (HARNESS / "runtime" / "hooks.json").resolve() in targets
    assert (HARNESS / "runtime" / "workflows" / "next_batch.py.tmpl").resolve() in targets
    assert (HARNESS / "core" / "orchestrator.md").resolve() in targets
    assert (HARNESS / "templates" / "agents-block.md").resolve() in targets


def test_central_files_contain_no_vendor_references() -> None:
    targets = _iter_target_files()
    assert targets, "expected files to scan under harness/ and install.py"
    violations: list[str] = []
    for path in targets:
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            match = VENDOR_RE.search(line)
            if match:
                violations.append(f"{rel}:{lineno}: matched {match.group(0)!r} in {line.strip()!r}")
    assert not violations, "Vendor references found outside harness/runtime/env.py:\n" + "\n".join(violations)
