"""Tests for cross-vendor runtime ergonomics across skills, orchestrator, and USAGE.md."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "harness"
SKILLS = HARNESS / "core" / "skills"
ORCHESTRATOR = HARNESS / "core" / "orchestrator.md"
USAGE = ROOT / "USAGE.md"

_ALLOWLISTED_CLI_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:agent-git|agent-gh|agency-kb|agency-gtq|agency-ops|agency-install|make\s+verify)(?![A-Za-z0-9_-])"
)
_FULL_PATH_CLI_RE = re.compile(
    r"(?:^|\s|[\"'])(?:~|\.\.?|/\S*|\S+)?/(?:agent-git|agent-gh|agency-kb|agency-gtq|agency-ops|agency-install)(?![A-Za-z0-9_-])"
    r"|(?:/Users/|~/\.local/bin/)"
)
_ENV_PREFIX_RE = re.compile(r"(?:^|\s)[A-Za-z_][A-Za-z0-9_]*=")
_PLACEHOLDER_RE = re.compile(r"<[^<>\s]+>")


def _extract_code_snippets(text: str) -> list[tuple[int, str]]:
    snippets: list[tuple[int, str]] = []
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            if stripped and not stripped.startswith("#"):
                snippets.append((lineno, stripped))
            continue
        for match in re.finditer(r"(`+)(.+?)\1", line):
            code = match.group(2).strip()
            if code:
                snippets.append((lineno, code))
    return snippets


def _cli_violations(snippet: str) -> list[str]:
    cli_match = _ALLOWLISTED_CLI_RE.search(snippet)
    if not cli_match:
        return []
    violations: list[str] = []
    if _ENV_PREFIX_RE.search(snippet[: cli_match.start()]):
        violations.append("VAR= prefix")
    if "&&" in snippet or "||" in snippet or ";" in snippet:
        violations.append("command chain (&&, ||, or ;)")
    if "|" in _PLACEHOLDER_RE.sub("", snippet).replace("||", ""):
        violations.append("pipe (|)")
    if "$(" in snippet:
        violations.append("command substitution $(...)")
    if _FULL_PATH_CLI_RE.search(snippet):
        violations.append("full path prefix")
    return violations


def test_spec_skill_documents_structured_questioning_by_vendor() -> None:
    text = (SKILLS / "spec" / "SKILL.md").read_text(encoding="utf-8")
    lower = text.lower()
    assert "Antigravity" in text
    assert "Claude Code" in text
    assert "Codex" in text
    assert "ask_question" in text
    assert "/grill-me" in text
    assert "AskUserQuestion" in text
    assert "one question at a time" in lower or "one-at-a-time" in lower
    assert "multiple-choice" in lower


def test_frontend_design_skill_documents_runtime_native_visual_capture() -> None:
    text = (SKILLS / "frontend-design" / "SKILL.md").read_text(encoding="utf-8")
    lower = text.lower()
    assert "Antigravity" in text
    assert "Claude Code" in text
    assert "Codex" in text
    assert "/browser" in text
    assert "Playwright" in text
    assert "Chrome DevTools MCP" in text
    assert "headless" in lower


def test_full_auto_skill_documents_goal_pairing_and_post_ship_watch() -> None:
    text = (SKILLS / "full-auto" / "SKILL.md").read_text(encoding="utf-8")
    assert "Antigravity" in text
    assert "Claude Code" in text
    assert "Codex" in text
    assert "/goal" in text
    assert "agency-ops watch" in text
    assert "python3 -I .agents/ops.py" in text
    assert "/schedule" in text
    assert "/loop" in text
    assert "agency-ops" in text


def test_orchestrator_and_usage_document_watch_digest_scheduling_and_swarm_vs_next_batch() -> None:
    for path in (ORCHESTRATOR, USAGE):
        text = path.read_text(encoding="utf-8")
        lower = text.lower()
        assert "Antigravity" in text, path.name
        assert "Claude Code" in text, path.name
        assert "Codex" in text, path.name
        assert "agency-ops watch" in text, path.name
        assert "agency-ops digest" in text, path.name
        assert "/schedule" in text, path.name
        assert "/automation" in text, path.name
        assert "/loop" in text, path.name
        assert "cron" in lower, path.name
        assert "/swarm" in text, path.name
        assert "next_batch.py" in text, path.name
        assert "tightly coupled" in lower and "single-pr" in lower, path.name
        assert "disjoint" in lower and "vertical-slice" in lower, path.name


@pytest.mark.parametrize(
    "skill_name",
    ["spec", "frontend-design", "full-auto", "next", "next-all", "research", "architect"],
)
def test_runtime_routed_skills_cover_all_three_vendors_and_allowlist_rules(skill_name: str) -> None:
    path = SKILLS / skill_name / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    assert "Antigravity" in text, skill_name
    assert "Claude Code" in text, skill_name
    assert "Codex" in text, skill_name
    assert ".claude/hooks/" not in text, skill_name

    failures: list[str] = []
    for lineno, snippet in _extract_code_snippets(text):
        violations = _cli_violations(snippet)
        if violations:
            failures.append(f"{path.name}:{lineno}: {', '.join(violations)} -> `{snippet}`")
    assert not failures, "\n".join(failures)


def test_orchestrator_and_cli_skills_preserve_bare_allowlist_command_rules() -> None:
    for path in (ORCHESTRATOR, SKILLS / "spec" / "SKILL.md", SKILLS / "full-auto" / "SKILL.md"):
        text = path.read_text(encoding="utf-8")
        assert "bare standalone commands" in text, path.name
        assert "VAR=" in text, path.name
        failures = [
            f"{path.name}:{lineno}: {', '.join(v)} -> `{snippet}`"
            for lineno, snippet in _extract_code_snippets(text)
            if (v := _cli_violations(snippet))
        ]
        assert not failures, "\n".join(failures)

    usage = USAGE.read_text(encoding="utf-8")
    assert "agency-ops" in usage
    assert "Allowlist-Friendly CLI Wrappers" in usage
    assert "python3 -I .agents/ops.py" in usage
    assert "python3 -I .claude/hooks/ops.py" in usage
