"""Structural checks on the harness files, the brief hook and the installer."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "harness"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


guards = _load("guards_h", HARNESS / "tools" / "guards.py")
gtq = _load("gtq_h", HARNESS / "tools" / "gtq.py")
installer = _load("install", ROOT / "install.py")


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text()
    assert text.startswith("---\n"), f"{path}: frontmatter must start on line 1"
    block = text.split("---\n", 2)[1]
    out: dict[str, str] = {}
    for line in block.splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


# ------------------------------------------------------------------ guards & roles


def test_denied_commands_match_pretool_guard() -> None:
    """Dangerous git/gh commands must be denied to subagents by the guard."""
    for cmd in ("gh pr merge 3", "gh api repos/x", "git push --force", "git push origin main"):
        assert guards.subagent_tool_denial("Bash", {"command": cmd}), cmd


def test_ticket_template_has_optional_fast_verify() -> None:
    ticket_tpl = (HARNESS / "templates" / "ticket.md").read_text(encoding="utf-8")
    assert "## Verify" in ticket_tpl
    assert "## Fast verify" in ticket_tpl
    assert "optional" in ticket_tpl.lower()


def test_implementer_roles_use_two_tier_verify_and_lower_turn_limit() -> None:
    text = (HARNESS / "core" / "roles" / "implementer.md").read_text(encoding="utf-8")
    assert "Fast verify" in text
    assert "once" in text.lower() and "commit" in text.lower()


def test_reviewer_roles_use_precheck_receipt_and_lower_turn_limit() -> None:
    text = (HARNESS / "core" / "roles" / "reviewer.md").read_text(encoding="utf-8")
    assert "precheck.py" in text
    assert "1\u20132 turn" in text or "1-2 turn" in text
    assert "skip" in text.lower() and "worktree" in text.lower()


def test_next_and_next_all_skills_route_workflows_and_cascade_models() -> None:
    for name in ("agency-next", "agency-next-all"):
        text = (HARNESS / "core" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert "run_workflow" in text, name
        assert ".agents/workflows/next_batch.py" in text, name
        assert "agency-ops" in text, name
        assert "concurrency" in text, name
        for step in ("pick", "pack", "precheck", "ship"):
            assert step in text, f"{name}/SKILL.md missing {step!r}"
        for token in ("flash", "inherit", "pro", "retry"):
            assert token in text, f"{name}/SKILL.md missing {token!r}"


def test_researcher_role_and_skill_present() -> None:
    assert "researcher" in (HARNESS / "core" / "skills" / "agency-research" / "SKILL.md").read_text()
    assert (HARNESS / "core" / "roles" / "researcher.md").is_file()


def test_backlog_skills_never_trigger_on_casual_words() -> None:
    for name in ("agency-next", "agency-next-all"):
        desc = frontmatter(HARNESS / "core" / "skills" / name / "SKILL.md")["description"]
        assert '"go"' not in desc and "never start it on your own initiative" in desc


@pytest.mark.parametrize("name", ["agency-spec", "agency-full-auto", "agency-architect"])
def test_user_only_skills_disable_model_invocation(name: str) -> None:
    fm = frontmatter(HARNESS / "core" / "skills" / name / "SKILL.md")
    assert fm["disable-model-invocation"] == "true"
    assert not (HARNESS / "core" / "skills" / name / "agents" / "openai.yaml").exists()


@pytest.mark.parametrize(
    "name",
    [
        "agency-spec",
        "agency-next",
        "agency-next-all",
        "agency-full-auto",
        "agency-architect",
        "agency-frontend-design",
        "agency-humanizer",
        "agency-research",
        "agency-retro",
        "agency-handoff",
    ],
)
def test_skill_frontmatter(name: str) -> None:
    fm = frontmatter(HARNESS / "core" / "skills" / name / "SKILL.md")
    assert fm["name"] == name and fm["description"]


def test_only_agency_prefixed_skill_directories_exist() -> None:
    skills_dir = HARNESS / "core" / "skills"
    dirs = sorted(p.name for p in skills_dir.iterdir() if p.is_dir())
    assert dirs == [
        "agency-architect",
        "agency-frontend-design",
        "agency-full-auto",
        "agency-handoff",
        "agency-humanizer",
        "agency-next",
        "agency-next-all",
        "agency-research",
        "agency-retro",
        "agency-spec",
    ]
    for name in dirs:
        assert not (skills_dir / name.removeprefix("agency-")).exists()


def _labels_in(text: str) -> set[str]:
    import re

    return set(re.findall(r"(?:--label|--add-label|--remove-label)\s+([a-z][a-z-]+)", text)) | set(
        re.findall(r"`(ready-for-agent|in-progress|needs-human|spec)`", text)
    )


def test_every_label_used_is_created_by_the_installer() -> None:
    used: set[str] = set()
    for f in [*(HARNESS / "core" / "skills").rglob("SKILL.md"), HARNESS / "core" / "orchestrator.md"]:
        used |= _labels_in(f.read_text())
    used.discard("needs-human-review")  # created only on human-review repos
    created = set(__import__("re").findall(r"(?:agent-)?gh label create (\S+)", installer.NEXT_STEPS))
    assert {"ready-for-agent", "in-progress", "needs-human", "agent-authored"} <= used
    assert used <= created, used - created


def test_next_claims_tickets_and_uses_agent_git_tools() -> None:
    text = (HARNESS / "core" / "skills" / "agency-next" / "SKILL.md").read_text()
    assert "agent-gh" in text and "agent-git" in text
    assert "ready-for-agent" in text and "in-progress" in text
    assert "ready-for-agent,needs-human" not in (HARNESS / "core" / "orchestrator.md").read_text()


def test_no_personal_names_in_harness() -> None:
    for f in HARNESS.rglob("*"):
        if f.is_file() and f.suffix in {".md", ".json", ".py"}:
            assert "Dave" not in f.read_text(), f


def test_no_trailing_whitespace_in_harness() -> None:
    for f in HARNESS.rglob("*"):
        if f.is_file() and f.suffix in {".md", ".json", ".py"}:
            for lineno, line in enumerate(f.read_text().splitlines(), 1):
                assert not line.endswith((" ", "\t")), f"{f}:{lineno} has trailing whitespace"


# ------------------------------------------------------------------ installer


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    return repo


def test_install_fresh_repo(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    installer.install(repo)
    for rel in [
        ".agents/orchestrator.md",
        ".agents/roles/implementer.md",
        ".agents/skills/agency-spec/SKILL.md",
        ".agents/skills/agency-next/SKILL.md",
        ".agents/skills/agency-next-all/SKILL.md",
        ".agents/skills/agency-full-auto/SKILL.md",
        ".agents/skills/agency-architect/SKILL.md",
        ".agents/skills/agency-frontend-design/SKILL.md",
        ".agents/skills/agency-humanizer/SKILL.md",
        ".agents/skills/agency-research/SKILL.md",
        ".agents/skills/agency-retro/SKILL.md",
        ".agents/skills/agency-handoff/SKILL.md",
        ".agents/guards.py",
        ".agents/kb.py",
        ".agents/gtq.py",
        ".agents/board.py",
        ".agents/board_ui.py",
        ".agents/ops.py",
        ".agents/workspace.py",
        ".agents/precheck.py",
        ".agents/repomap.py",
        ".agents/trim.py",
        ".agents/env.py",
        ".agents/hooks.py",
        ".agents/plugins.py",
        ".agents/hooks.json",
        ".agents/workflows/next_batch.py",
        ".agents/workflows/research_batch.py",
        ".agents/workflows/architect_audit.py",
        ".github/ISSUE_TEMPLATE/ticket.md",
        "STATUS.md",
    ]:
        assert (repo / rel).exists(), rel
    assert not (repo / ".claude").exists()
    assert not (repo / "CLAUDE.md").exists()
    assert (repo / ".agents" / "hooks.json").read_bytes() == (HARNESS / "runtime" / "hooks.json").read_bytes()
    assert (repo / ".agents" / "workflows" / "next_batch.py").read_bytes() == (
        HARNESS / "runtime" / "workflows" / "next_batch.py.tmpl"
    ).read_bytes()
    assert installer.MARKER in (repo / "AGENTS.md").read_text()
    gitignore_lines = (repo / ".gitignore").read_text().splitlines()
    assert ".agency/" in gitignore_lines
    assert ".worktrees/" in gitignore_lines


def test_next_batch_workflow_template_compiles_with_top_level_await() -> None:
    tmpl = HARNESS / "runtime" / "workflows" / "next_batch.py.tmpl"
    assert tmpl.is_file()
    src = tmpl.read_text(encoding="utf-8")
    assert "Dave" not in src
    for lineno, line in enumerate(src.splitlines(), 1):
        assert not line.endswith((" ", "\t")), f"{tmpl}:{lineno} has trailing whitespace"
    code = compile(src, str(tmpl), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    assert code is not None
    assert "ops.py" in src and "pick" in src and "ship" in src
    assert "precheck.py" in src
    assert "parallel(" in src and 'workspace="inherit"' in src
    assert "schema=" in src and "PASS" in src and "FAIL" in src


def test_next_batch_workflow_executes_tiering_retry_and_ship(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    repo = make_repo(tmp_path)
    installer.install(repo)
    workflow_path = repo / ".agents" / "workflows" / "next_batch.py"
    code = compile(
        workflow_path.read_text(encoding="utf-8"), str(workflow_path), "exec", ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
    )

    monkeypatch.setenv("AGENCY_PROJECT_DIR", str(repo))
    monkeypatch.setenv("AGENCY_RUN_ALL", "0")

    agent_calls: list[dict[str, object]] = []
    cmd_calls: list[list[str]] = []
    ticket1_reviews = 0

    async def fake_agent(prompt: str, **kwargs: object) -> dict[str, object]:
        nonlocal ticket1_reviews
        agent_calls.append({"prompt": prompt, **kwargs})
        role = kwargs.get("role")
        if role == "implementer":
            num = 1 if "#1" in prompt else 2
            return {
                "ticket": num,
                "workspace": str(repo / ".ws" / f"t-{num}"),
                "verify": "pass",
                "changed": ["app.py"],
            }
        assert role == "reviewer"
        if "#1" in prompt:
            ticket1_reviews += 1
            if ticket1_reviews == 1:
                return {
                    "verdict": "FAIL",
                    "reason": "missing edge test",
                    "findings": [{"severity": "major", "location": "app.py:1", "problem": "p", "fix": "f"}],
                }
        return {"verdict": "PASS", "reason": "ok", "findings": []}

    async def fake_parallel(items: list[object], fn: object) -> list[object]:
        return [await fn(item) for item in items]  # type: ignore[operator]

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        cmd_calls.append(cmd)
        joined = " ".join(cmd)
        if "ops.py" in joined and "sync" in cmd:
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"pulled": True, "failed_prs": []}), "")
        if "ops.py" in joined and "pick" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                0,
                json.dumps(
                    {
                        "selected": [
                            {"number": 1, "title": "Small", "size": "S", "expected_files": ["a.py"]},
                            {"number": 2, "title": "Med", "size": "M", "expected_files": ["b.py"]},
                        ]
                    }
                ),
                "",
            )
        if "ops.py" in joined and "claim" in cmd:
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"claimed": int(cmd[4])}), "")
        if "ops.py" in joined and "ws" in cmd and "create" in cmd:
            t_num = int(cmd[cmd.index("create") + 1])
            return subprocess.CompletedProcess(
                cmd, 0, json.dumps({"ticket": t_num, "ws_dir": str(repo / ".ws" / f"t-{t_num}")}), ""
            )
        if "repomap.py" in joined and "pack" in cmd:
            return subprocess.CompletedProcess(cmd, 0, f"# #{cmd[4]}: packed", "")
        if "precheck.py" in joined:
            return subprocess.CompletedProcess(
                cmd, 0, json.dumps({"passed": True, "verify_ok": True, "diff": "+x"}), ""
            )
        if "ops.py" in joined and "ship" in cmd:
            return subprocess.CompletedProcess(
                cmd, 0, json.dumps({"ticket": int(cmd[4]), "pr_url": "https://example.invalid/pr/1"}), ""
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    ns: dict[str, object] = {"agent": fake_agent, "parallel": fake_parallel, "phase": lambda _n: None}
    asyncio.run(eval(code, ns))

    summary = ns["WORKFLOW_SUMMARY"]
    assert isinstance(summary, dict)
    assert summary["processed"] == 2
    assert summary["stop_reason"] == "batch-complete"

    impl_calls = [c for c in agent_calls if c["role"] == "implementer"]
    assert len(impl_calls) == 3  # 2 initial + 1 escalated retry for #1
    assert all(c["workspace"] == "inherit" for c in impl_calls)
    t1_initial = next(
        c for c in impl_calls if "ticket #1" in str(c["prompt"]) and "Retry #2:" not in str(c["prompt"])
    )
    t2_initial = next(
        c for c in impl_calls if "ticket #2" in str(c["prompt"]) and "Retry #2:" not in str(c["prompt"])
    )
    t1_retry = next(
        c for c in impl_calls if "ticket #1" in str(c["prompt"]) and "Retry #2:" in str(c["prompt"])
    )
    assert t1_initial["model"] == "flash"  # Size S
    assert t2_initial["model"] == "inherit"  # Size M
    assert t1_retry["model"] == "pro"  # Escalated retry on FAIL
    assert "1. [major] app.py:1 - p - f" in str(t1_retry["prompt"])

    rev_calls = [c for c in agent_calls if c["role"] == "reviewer"]
    assert len(rev_calls) == 3
    assert all(c["model"] == "inherit" for c in rev_calls)
    assert all(isinstance(c["schema"], dict) for c in rev_calls)
    assert any("ops.py" in " ".join(c) and "ship" in c for c in cmd_calls)


def test_agents_gtq_verdict_and_metrics_work_without_claude_dir(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    installer.install(repo)
    agents_gtq = repo / ".agents" / "gtq.py"
    canonical_gtq = HARNESS / "tools" / "gtq.py"
    assert agents_gtq.read_text(encoding="utf-8") == canonical_gtq.read_text(encoding="utf-8")

    # Python 3.9 syntax compatibility for shipped .agents/gtq.py.
    ast.parse(agents_gtq.read_text(encoding="utf-8"), filename=str(agents_gtq), feature_version=(3, 9))

    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "AGENCY_HOME": str(tmp_path / ".agency"),
    }
    verdict_cmd = [
        sys.executable,
        str(agents_gtq),
        "verdict",
        "--ticket",
        "28",
        "--attempt",
        "1",
        "--result",
        "PASS",
        "--reason",
        "ok",
    ]
    v_res = subprocess.run(verdict_cmd, cwd=repo, env=env, capture_output=True, text=True, check=True)
    assert "recorded: #28 attempt 1 -> PASS" in v_res.stdout

    m_res = subprocess.run(
        [sys.executable, str(agents_gtq), "metrics", "--json"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    metrics = json.loads(m_res.stdout)
    assert metrics["tickets_reviewed"] == 1
    assert metrics["first_pass"] == 1


def test_install_is_idempotent(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    installer.install(repo)
    agents_md = (repo / "AGENTS.md").read_text()
    res = installer.install(repo)
    assert res.written == [] and res.skipped == []
    assert (repo / "AGENTS.md").read_text() == agents_md


def test_install_writes_codeowners_with_owner(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    installer.install(repo, owner="@octo-cat")
    text = (repo / ".github" / "CODEOWNERS").read_text()
    assert "/.agents/ @octo-cat" in text and "/.github/ @octo-cat" in text and "/.mcp.json" in text
    assert "{owner}" not in text


def test_install_without_owner_notes_codeowners(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    res = installer.install(repo)
    assert not (repo / ".github" / "CODEOWNERS").exists()
    assert any("--owner" in n for n in res.notes)


def test_install_keeps_existing_codeowners(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    (repo / ".github").mkdir()
    (repo / ".github" / "CODEOWNERS").write_text("* @someone\n")
    res = installer.install(repo, owner="@me")
    assert (repo / ".github" / "CODEOWNERS").read_text() == "* @someone\n"
    assert any("CODEOWNERS left unchanged" in n for n in res.notes)


@pytest.mark.parametrize("owner", ["me", "@", "@bad owner", "@x; rm -rf /"])
def test_install_rejects_bad_owner(tmp_path: Path, owner: str) -> None:
    with pytest.raises(SystemExit):
        installer.install(make_repo(tmp_path), owner=owner)


def test_ruleset_template_blocks_force_push_and_direct_push() -> None:
    rules = json.loads((HARNESS / "templates" / "ruleset.json").read_text())["rules"]
    types = {r["type"] for r in rules}
    assert {"deletion", "non_fast_forward", "pull_request"} <= types


@pytest.mark.parametrize("line", [".agency", ".agency/", "/.agency", "/.agency/"])
def test_install_recognises_existing_gitignore_entry(tmp_path: Path, line: str) -> None:
    repo = make_repo(tmp_path)
    (repo / ".gitignore").write_text(f"node_modules/\n{line}\n.worktrees/\n")
    installer.install(repo)
    assert (repo / ".gitignore").read_text() == f"node_modules/\n{line}\n.worktrees/\n"


def test_install_updates_git_info_exclude_and_keeps_it_out_of_tracked_paths(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    res = installer.install(repo)
    exclude = repo / ".git" / "info" / "exclude"
    assert exclude.is_file()
    lines = exclude.read_text(encoding="utf-8").splitlines()
    assert ".agency/" in lines
    assert ".worktrees/" in lines
    assert any(entry.startswith(".git/info/exclude") for entry in res.written)
    assert ".git/info/exclude" not in res.paths

    # Idempotent on re-run.
    res2 = installer.install(repo)
    assert not any(entry.startswith(".git/info/exclude") for entry in res2.written)
    assert exclude.read_text(encoding="utf-8").splitlines().count(".agency/") == 1


def test_install_skips_git_info_exclude_when_dot_git_is_file(tmp_path: Path) -> None:
    repo = tmp_path / "worktree"
    repo.mkdir()
    (repo / ".git").write_text("gitdir: /nonexistent/worktrees/wt\n", encoding="utf-8")
    res = installer.install(repo)
    assert not any(entry.startswith(".git/info/exclude") for entry in res.written)
    assert ".agency/" in (repo / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_install_refuses_symlinked_git_info_exclude(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep\n", encoding="utf-8")
    exclude = repo / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.unlink(missing_ok=True)
    exclude.symlink_to(outside)
    with pytest.raises(installer.UnsafePath):
        installer.install(repo)
    assert outside.read_text(encoding="utf-8") == "keep\n"


def test_harness_prompts_avoid_inline_agent_name_prefixes() -> None:
    for f in HARNESS.rglob("*.md"):
        assert "AGENT_NAME=" not in f.read_text(encoding="utf-8"), f


_ALLOWLISTED_CLI_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:agent-git|agent-gh|agency-kb|agency-gtq|agency-install|make\s+verify)(?![A-Za-z0-9_-])"
)
_FULL_PATH_CLI_RE = re.compile(
    r"(?:^|\s|[\"'])(?:~|\.\.?|/\S*|\S+)?/(?:agent-git|agent-gh|agency-kb|agency-gtq|agency-install)(?![A-Za-z0-9_-])"
    r"|(?:/Users/|~/\.local/bin/)"
)
_ENV_PREFIX_RE = re.compile(r"(?:^|\s)[A-Za-z_][A-Za-z0-9_]*=")
_PLACEHOLDER_RE = re.compile(r"<[^<>\s]+>")


def _extract_markdown_code_snippets(text: str) -> list[tuple[int, str]]:
    """Return (1-based lineno, snippet) for every fenced line and inline code span."""
    snippets: list[tuple[int, str]] = []
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            if stripped:
                snippets.append((lineno, stripped))
            continue
        for match in re.finditer(r"(`+)(.+?)\1", line):
            code = match.group(2).strip()
            if code:
                snippets.append((lineno, code))
    return snippets


def _allowlist_cli_violations(snippet: str) -> list[str]:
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


def test_allowlist_cli_violation_detector() -> None:
    assert _allowlist_cli_violations("FOO=1 agent-git status") == ["VAR= prefix"]
    assert _allowlist_cli_violations("cd repo && agent-git status") == ["command chain (&&, ||, or ;)"]
    assert _allowlist_cli_violations("agent-git add a; agent-git commit -m x") == [
        "command chain (&&, ||, or ;)"
    ]
    assert _allowlist_cli_violations("agent-gh issue view 1 | grep -i blocked") == ["pipe (|)"]
    assert _allowlist_cli_violations("make verify | tail -50") == ["pipe (|)"]
    assert _allowlist_cli_violations('agent-gh pr create --body "$(cat f)"') == [
        "command substitution $(...)"
    ]
    assert _allowlist_cli_violations("/Users/someone/.local/bin/agent-git status") == ["full path prefix"]
    assert _allowlist_cli_violations("~/.local/bin/agency-kb search foo") == ["full path prefix"]
    assert _allowlist_cli_violations("/usr/local/bin/agency-install .") == ["full path prefix"]
    assert _allowlist_cli_violations("~/.local/bin/agency-gtq metrics") == ["full path prefix"]
    assert _allowlist_cli_violations("/agent-git status") == ["full path prefix"]

    # Valid bare allowlist-friendly commands (including <A|B> placeholders and --flag=val).
    assert _allowlist_cli_violations("agent-git -C .worktrees/t-1 status") == []
    assert _allowlist_cli_violations("agent-gh issue view <N> --json body -q .body") == []
    assert (
        _allowlist_cli_violations(
            'agency-gtq verdict --ticket <N> --attempt <1|2> --result <PASS|FAIL> --reason "<summary>"'
        )
        == []
    )
    assert _allowlist_cli_violations('agency-kb search "<keywords>" --top 5') == []
    assert _allowlist_cli_violations("agency-install --offline .") == []
    assert _allowlist_cli_violations("make verify") == []


def test_harness_cli_commands_are_allowlist_friendly() -> None:
    targets = sorted(
        {
            *(HARNESS / "core").rglob("*.md"),
            HARNESS / "templates" / "agents-block.md",
        }
    )
    assert targets
    failures: list[str] = []
    for path in targets:
        rel = path.relative_to(ROOT)
        for lineno, snippet in _extract_markdown_code_snippets(path.read_text(encoding="utf-8")):
            violations = _allowlist_cli_violations(snippet)
            if violations:
                failures.append(f"{rel}:{lineno}: {', '.join(violations)} -> `{snippet}`")
    assert not failures, "Non-allowlist-friendly CLI commands found:\n" + "\n".join(failures)


def test_roles_and_skills_enforce_bare_allowlist_clis() -> None:
    next_skill = (HARNESS / "core" / "skills" / "agency-next" / "SKILL.md").read_text(encoding="utf-8")
    assert "| grep" not in next_skill
    assert "agency-gtq verdict" in next_skill

    retro_skill = (HARNESS / "core" / "skills" / "agency-retro" / "SKILL.md").read_text(encoding="utf-8")
    assert "agency-gtq metrics" in retro_skill and "agency-kb add" in retro_skill

    handoff_skill = (HARNESS / "core" / "skills" / "agency-handoff" / "SKILL.md").read_text(encoding="utf-8")
    assert "agency-gtq metrics" in handoff_skill
    assert "agency-gtq report" not in handoff_skill

    full_auto = (HARNESS / "core" / "skills" / "agency-full-auto" / "SKILL.md").read_text(encoding="utf-8")
    assert "agency-gtq verdict" in full_auto and "agency-gtq metrics" in full_auto
    assert "agency-kb search" in full_auto

    orchestrator = (HARNESS / "core" / "orchestrator.md").read_text(encoding="utf-8")
    assert "agency-gtq metrics" in orchestrator
    assert "agency-gtq report" not in orchestrator
    assert "agency-gtq" in orchestrator and "agency-kb" in orchestrator and "agency-install" in orchestrator

    agents_block = (HARNESS / "templates" / "agents-block.md").read_text(encoding="utf-8")
    assert "agency-gtq" in agents_block and "agency-kb" in agents_block and "agency-install" in agents_block

    # researcher has no shell, so CLI rules don't apply to it.
    role_files = [p for p in (HARNESS / "core" / "roles").glob("*.md") if p.stem != "researcher"]
    assert len(role_files) == 3
    for path in role_files:
        text = path.read_text(encoding="utf-8")
        assert "| tail -50" not in text, path
        assert "-C <dir>" in text and "--repo <owner/repo>" in text and "--body-file <file>" in text, path


def test_shared_skills_do_not_hardcode_claude_hooks() -> None:
    skill_files = sorted((HARNESS / "core" / "skills").glob("*/SKILL.md"))
    assert skill_files
    for path in skill_files:
        text = path.read_text(encoding="utf-8")
        assert ".claude/hooks/" not in text, f"{path.relative_to(ROOT)} still references .claude/hooks/"

    expectations: dict[str, tuple[str, ...]] = {
        "agency-spec": ("agency-kb", "python3 .agents/kb.py"),
        "agency-next": ("agency-gtq verdict", "python3 .agents/gtq.py verdict"),
        "agency-full-auto": (
            "agency-kb",
            "python3 .agents/kb.py",
            "agency-gtq verdict",
            "python3 .agents/gtq.py verdict",
        ),
        "agency-retro": (
            "agency-gtq metrics",
            "python3 .agents/gtq.py metrics",
            "agency-kb",
            "python3 .agents/kb.py",
        ),
        "agency-handoff": (
            "agency-gtq metrics",
            "python3 .agents/gtq.py metrics",
            "agency-ops handoff",
            "python3 -I .agents/ops.py handoff",
        ),
    }
    for name, markers in expectations.items():
        text = (HARNESS / "core" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        for marker in markers:
            assert marker in text, f"{name}/SKILL.md missing {marker!r}"
    handoff_text = (HARNESS / "core" / "skills" / "agency-handoff" / "SKILL.md").read_text(encoding="utf-8")
    assert "gtq.py report" not in handoff_text
    assert "--by agent_type" not in handoff_text


def test_frontend_design_skill_is_auto_applied_on_ui_work() -> None:
    orchestrator = (HARNESS / "core" / "orchestrator.md").read_text(encoding="utf-8")
    assert ".agents/skills/agency-frontend-design/SKILL.md" in orchestrator
    assert ".agents/skills/frontend-design/SKILL.md" not in orchestrator
    assert ".claude/skills/frontend-design/SKILL.md" not in orchestrator
    assert "brief" in orchestrator.lower()

    for rel in (
        "core/skills/agency-spec/SKILL.md",
        "core/skills/agency-full-auto/SKILL.md",
    ):
        text = (HARNESS / rel).read_text(encoding="utf-8")
        assert ".agents/skills/agency-frontend-design/SKILL.md" in text, rel
        assert "desktop" in text.lower() and "mobile" in text.lower(), rel
        assert "screenshot" in text.lower(), rel

    for rel in ("core/roles/implementer.md",):
        text = (HARNESS / rel).read_text(encoding="utf-8")
        assert "frontend-design" in text, rel
        assert "NOTES" in text and "screenshot" in text.lower(), rel

    for rel in ("core/roles/reviewer.md",):
        text = (HARNESS / rel).read_text(encoding="utf-8")
        assert "frontend-design" in text, rel
        assert "FAIL" in text, rel
        assert "contrast" in text.lower() and "hero" in text.lower(), rel

    ticket_tpl = (HARNESS / "templates" / "ticket.md").read_text(encoding="utf-8")
    assert "UI / frontend-design" in ticket_tpl
    assert ".agents/skills/agency-frontend-design/SKILL.md" in ticket_tpl

    agents_block = (HARNESS / "templates" / "agents-block.md").read_text(encoding="utf-8")
    assert ".agents/skills/agency-frontend-design/SKILL.md" in agents_block

    skill = (HARNESS / "core" / "skills" / "agency-frontend-design" / "SKILL.md").read_text(encoding="utf-8")
    assert "DeepMind" in skill and "demolab" in skill
    assert "auto-applied" in skill.lower() or "automatically" in skill.lower()


def test_install_refuses_symlinked_destination(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".agents").symlink_to(outside)
    with pytest.raises(installer.UnsafePath):
        installer.install(repo)
    assert list(outside.iterdir()) == []
    assert installer.main([str(repo)]) == 1


def test_install_refuses_hardlinked_destination(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    victim = tmp_path / "victim.md"
    victim.write_text("keep")
    (repo / "AGENTS.md").hardlink_to(victim)
    with pytest.raises(installer.UnsafePath):
        installer.install(repo)
    assert victim.read_text() == "keep"


def test_install_refuses_symlinked_agents_md(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    victim = tmp_path / "victim.md"
    victim.write_text("keep")
    (repo / "AGENTS.md").symlink_to(victim)
    with pytest.raises(installer.UnsafePath):
        installer.install(repo)
    assert victim.read_text() == "keep"


def test_install_skips_changed_files_without_force(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    installer.install(repo)
    role = repo / ".agents" / "roles" / "implementer.md"
    role.write_text("customised")
    res = installer.install(repo)
    assert role.read_text() == "customised" and res.skipped
    installer.install(repo, force=True)
    assert role.read_text() != "customised"


def test_install_dry_run_writes_nothing(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    res = installer.install(repo, dry=True)
    assert res.written and not (repo / ".agents").exists() and not (repo / "AGENTS.md").exists()


def test_install_rejects_non_repo(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        installer.install(tmp_path)


def test_create_labels_dry_run_and_human_review(tmp_path: Path) -> None:
    base = installer.create_labels(tmp_path, dry=True)
    assert set(base) == {"agent-authored", "ready-for-agent", "in-progress", "needs-human", "spec"}
    with_hr = installer.create_labels(tmp_path, dry=True, human_review=True)
    assert "needs-human-review" in with_hr


def test_create_labels_prefers_agent_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return "/usr/local/bin/agent-gh" if name == "agent-gh" else "/usr/bin/gh"

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)
    created = installer.create_labels(tmp_path)
    assert len(created) == 5
    assert all(c[0] == "/usr/local/bin/agent-gh" and "--force" in c for c in calls)


def test_parse_github_url_and_policy() -> None:
    assert installer.parse_github_url("git@github.com:org/repo.git") == "org/repo"
    assert installer.parse_github_url("https://github.com/org/repo.git") == "org/repo"
    assert installer.parse_github_url("https://example.com/org/repo") is None
    cfg = {"repo_policies": {"org/Strict": "human-review"}}
    assert installer.detect_repo_policy("org/strict", cfg) == "human-review"
    assert installer.detect_repo_policy("org/other", cfg) == "autonomous"
    assert installer.detect_repo_policy("org/other", cfg, human_review=True) == "human-review"


def test_ruleset_payload_autonomous_vs_human_review() -> None:
    auto = installer.ruleset_payload("autonomous")
    hr = installer.ruleset_payload("human-review")
    assert auto["name"] == "main-autonomous" and hr["name"] == "main-human-review"
    for payload, expected_approvals, expected_co in ((auto, 0, False), (hr, 1, True)):
        rules = {r["type"]: r for r in payload["rules"]}  # type: ignore[index]
        assert {"deletion", "non_fast_forward", "required_signatures", "pull_request"} <= set(rules)
        params = rules["pull_request"]["parameters"]
        assert params["required_approving_review_count"] == expected_approvals
        assert params["require_code_owner_review"] is expected_co


def test_ensure_ruleset_creates_and_updates_idempotently(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd == ["/usr/bin/gh", "api", "repos/org/r/rulesets"]:
            body = json.dumps([{"id": 42, "name": "main-autonomous"}]) if len(calls) > 2 else "[]"
            return subprocess.CompletedProcess(cmd, 0, body, "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"id": 42}), "")

    monkeypatch.setattr(installer.shutil, "which", lambda n: "/usr/bin/gh" if n == "gh" else None)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)
    assert "created ruleset main-autonomous (#42)" in installer.ensure_ruleset("org/r", "autonomous")
    assert "updated ruleset main-human-review (#42)" in installer.ensure_ruleset("org/r", "human-review")
    assert calls[1][3:5] == ["POST", "repos/org/r/rulesets"]
    assert calls[3][3:5] == ["PUT", "repos/org/r/rulesets/42"]


def test_check_readiness_detects_makefile_and_missing_verify(tmp_path: Path) -> None:
    empty = make_repo(tmp_path / "empty")
    checks = dict(installer.check_readiness(empty))
    assert "warn" in checks

    ready = make_repo(tmp_path / "ready")
    (ready / "Makefile").write_text("verify:\n\tpytest\n")
    (ready / ".worktreeinclude").write_text(".env.example\n")
    r_checks = installer.check_readiness(ready)
    assert any(lvl == "ok" and "Makefile" in msg for lvl, msg in r_checks)
    assert any(lvl == "ok" and ".worktreeinclude" in msg for lvl, msg in r_checks)


def test_ship_install_pr_surfaces_full_hook_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = make_repo(tmp_path)

    def fake_which(name: str) -> str | None:
        return f"/usr/bin/{name}" if name in {"git", "gh"} else None

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, 0, "A  AGENTS.md\n", "")
        if cmd[1] == "commit":
            return subprocess.CompletedProcess(
                cmd,
                2,
                "eslint: AGENTS.md formatting error\n",
                "husky - pre-commit script failed (code 2)\n",
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError) as exc_info:
        installer.ship_install_pr(repo, "human-review")
    msg = str(exc_info.value)
    assert "eslint: AGENTS.md formatting error" in msg
    assert "husky - pre-commit script failed (code 2)" in msg


def test_ship_install_pr_stages_only_written_paths_in_real_git_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    repo = tmp_path / "repo"
    repo.mkdir()
    real_run = subprocess.run

    def git(*args: str) -> str:
        proc = real_run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
        return proc.stdout.rstrip("\r\n")

    git("init", "-b", "main")
    git("config", "user.name", "Test User")
    git("config", "user.email", "test@example.com")
    git("config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    (repo / "unrelated.txt").write_text("clean\n", encoding="utf-8")
    git("add", "README.md", "unrelated.txt")
    git("commit", "-m", "initial")

    # Dirty tracked file and untracked scratch file that must never be staged or committed.
    (repo / "unrelated.txt").write_text("dirty local edits\n", encoding="utf-8")
    (repo / "scratch.tmp").write_text("untracked\n", encoding="utf-8")

    res = installer.install(repo, owner="@octo-cat")
    assert "AGENTS.md" in res.paths
    assert ".gitignore" in res.paths
    assert ".github/CODEOWNERS" in res.paths
    assert all("(" not in p for p in res.paths)

    recorded_cmds: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        if name == "git":
            return "/usr/bin/git"
        if name == "gh":
            return "/usr/bin/gh"
        return None

    def intercept_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        recorded_cmds.append(cmd)
        if cmd[0] == "/usr/bin/git" and cmd[1] == "push":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[0] == "/usr/bin/gh":
            return subprocess.CompletedProcess(cmd, 0, "https://github.com/org/repo/pull/1\n", "")
        return real_run(cmd, **kw)  # type: ignore[call-overload]

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", intercept_run)

    summary = installer.ship_install_pr(repo, "human-review", paths=res.paths)
    assert "opened draft PR" in summary
    assert not any(c[1:3] == ["add", "-A"] for c in recorded_cmds)

    committed = set(git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines())
    assert committed == set(res.paths)
    assert "unrelated.txt" not in committed
    assert "scratch.tmp" not in committed

    porcelain = git("status", "--porcelain")
    assert " M unrelated.txt" in porcelain
    assert "?? scratch.tmp" in porcelain


def test_ship_install_pr_returns_nothing_for_empty_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path)
    called = False

    def boom(*_: object, **__: object) -> object:
        nonlocal called
        called = True
        raise AssertionError("subprocess.run should not be called when paths is empty")

    monkeypatch.setattr(installer.subprocess, "run", boom)
    assert installer.ship_install_pr(repo, "autonomous", paths=[]) == "nothing new to commit"
    assert not called


def test_detect_default_branch_and_ship_switches_to_master(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path)
    cmds: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, 0, "A  AGENTS.md\n", "")
        if cmd[1] == "symbolic-ref":
            return subprocess.CompletedProcess(cmd, 0, "origin/master\n", "")
        if cmd[1:3] == ["pr", "create"]:
            return subprocess.CompletedProcess(cmd, 0, "https://github.com/org/repo/pull/9\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)

    assert installer.detect_default_branch(repo, "/usr/local/bin/agent-git") == "master"
    result = installer.ship_install_pr(repo, "autonomous", paths=["AGENTS.md"])
    assert "queued auto-merge for harness PR" in result
    assert ["/usr/local/bin/agent-git", "switch", "master"] in cmds
    assert ["/usr/local/bin/agent-git", "switch", "main"] not in cmds

    # Fallback to main when origin/HEAD is unavailable.
    monkeypatch.setattr(
        installer.subprocess,
        "run",
        lambda cmd, **_: subprocess.CompletedProcess(cmd, 128, "", "fatal: ref is not a symbolic ref"),
    )
    assert installer.detect_default_branch(repo) == "main"


def test_link_user_skills_refuses_real_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    existing_dir = tmp_path / ".agents" / "skills" / "agency-spec"
    existing_dir.mkdir(parents=True)
    sentinel = existing_dir / "keep.txt"
    sentinel.write_text("important", encoding="utf-8")

    with pytest.raises(installer.UnsafePath, match="directory"):
        installer.link_user_skills()
    assert sentinel.read_text(encoding="utf-8") == "important"

    assert installer.main(["--link-skills"]) == 1
    assert "refusing to link skills" in capsys.readouterr().err


def test_link_user_skills_refuses_symlinked_parent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (home / ".agents").mkdir()
    (home / ".agents" / "skills").symlink_to(outside)
    monkeypatch.setattr(Path, "home", lambda: home)

    with pytest.raises(installer.UnsafePath, match="symlink"):
        installer.link_user_skills()
    assert list(outside.iterdir()) == []


def test_link_user_skills_refuses_foreign_symlink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / ".agents" / "skills").mkdir(parents=True)
    (tmp_path / ".agents" / "skills" / "agency-next").symlink_to(elsewhere)
    with pytest.raises(installer.UnsafePath, match="did not make"):
        installer.link_user_skills()
    assert (tmp_path / ".agents" / "skills" / "agency-next").is_symlink()


def test_link_user_skills_installs_prefixed_copies_where_each_tool_looks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    # An old install's links, including legacy folders no longer used.
    for rel in (".codex/skills", ".gemini/antigravity/skills"):
        (tmp_path / rel).mkdir(parents=True)
        (tmp_path / rel / "agency-spec").symlink_to(HARNESS / "core" / "skills" / "agency-spec")
    keep = tmp_path / ".codex" / "skills" / "mine"
    keep.mkdir()

    installer.link_user_skills()
    installer.link_user_skills()  # re-running updates its own copies

    for rel in (".gemini/config/skills", ".agents/skills"):
        for name in installer.USER_SKILL_NAMES:
            assert name.startswith("agency-")
            dst = tmp_path / rel / name
            assert dst.is_dir() and not dst.is_symlink(), dst
            assert frontmatter(dst / "SKILL.md")["name"] == name
            assert (dst / installer.USER_SKILL_MARKER).is_file()
            assert (dst / "SKILL.md").read_bytes() == (
                HARNESS / "core" / "skills" / name / "SKILL.md"
            ).read_bytes()
    assert not (tmp_path / ".claude").exists()
    assert not (tmp_path / ".codex/skills/agency-spec").exists()
    assert not (tmp_path / ".gemini/antigravity/skills/agency-spec").exists()
    assert keep.is_dir()
    assert frontmatter(HARNESS / "core" / "skills" / "agency-spec" / "SKILL.md")["name"] == "agency-spec"


def test_install_cleans_up_legacy_unprefixed_skills_safely(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    skills_dir = repo / ".agents" / "skills"
    skills_dir.mkdir(parents=True)

    # 1. Unmodified legacy unprefixed agency skill -> removed during install.
    legacy_next = skills_dir / "next"
    legacy_next.mkdir()
    unprefixed_next = installer._unprefix_skill_bytes(
        (HARNESS / "core" / "skills" / "agency-next" / "SKILL.md").read_bytes()
    )
    (legacy_next / "SKILL.md").write_bytes(unprefixed_next)

    # 2. User-customised SKILL.md under a known name -> preserved untouched.
    custom_spec = skills_dir / "spec"
    custom_spec.mkdir()
    (custom_spec / "SKILL.md").write_text("---\nname: spec\ndescription: My repo spec.\n---\nCustom.\n")

    # 3. Directory with extra user file -> preserved untouched.
    extra_retro = skills_dir / "retro"
    extra_retro.mkdir()
    (extra_retro / "SKILL.md").write_bytes(
        installer._unprefix_skill_bytes(
            (HARNESS / "core" / "skills" / "agency-retro" / "SKILL.md").read_bytes()
        )
    )
    (extra_retro / "notes.md").write_text("user notes\n")

    # 4. Symlinked skill folder -> preserved untouched.
    outside = tmp_path / "outside-skill"
    outside.mkdir()
    (outside / "SKILL.md").write_text("external\n")
    (skills_dir / "handoff").symlink_to(outside)

    # 5. Unrelated non-agency skill -> preserved untouched.
    mine = skills_dir / "my-tool"
    mine.mkdir()
    (mine / "SKILL.md").write_text("---\nname: my-tool\n---\n")

    res = installer.install(repo)
    assert not legacy_next.exists()
    assert any(".agents/skills/next" in w for w in res.written)
    assert (repo / ".agents" / "skills" / "agency-next" / "SKILL.md").is_file()
    assert (custom_spec / "SKILL.md").exists()
    assert (extra_retro / "notes.md").exists()
    assert (skills_dir / "handoff").is_symlink()
    assert (outside / "SKILL.md").exists()
    assert (mine / "SKILL.md").exists()
    assert any(".agents/skills/spec" in s for s in res.skipped)
    assert any(".agents/skills/retro" in s for s in res.skipped)
    assert any(".agents/skills/handoff" in s for s in res.skipped)
    assert installer.check_drift(repo) == []


def test_link_bin_wrappers_installs_executable_scripts_into_local_bin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    wrapper_map = dict(installer.BIN_WRAPPERS)
    assert wrapper_map["agency-ops"] == HARNESS / "tools" / "ops.py"
    assert wrapper_map["agency-board"] == HARNESS / "tools" / "board_ui.py"
    for name, script in installer.BIN_WRAPPERS:
        assert script.is_file(), f"BIN_WRAPPERS target missing for {name}: {script}"

    dry_done = installer.link_bin_wrappers(dry=True)
    assert len(dry_done) == len(installer.BIN_WRAPPERS)
    assert not (tmp_path / ".local" / "bin").exists()

    # Pre-existing Groundhog-managed wrapper pointing at legacy
    # harness/.claude/hooks/ops.py is upgraded cleanly.
    local_bin = tmp_path / ".local" / "bin"
    local_bin.mkdir(parents=True)
    legacy_ops = local_bin / "agency-ops"
    legacy_ops.write_text(
        "#!/usr/bin/env bash\n"
        "# Managed by Groundhog (ansible/roles/agency) — do not edit directly.\n"
        "set -euo pipefail\n"
        'exec python3 -I /legacy/harness/.claude/hooks/ops.py "$@"\n',
        encoding="utf-8",
    )

    done = installer.link_bin_wrappers()
    assert len(done) == len(installer.BIN_WRAPPERS)
    for name, script in installer.BIN_WRAPPERS:
        wrapper = local_bin / name
        assert wrapper.is_file()
        assert os.access(wrapper, os.X_OK)
        text = wrapper.read_text(encoding="utf-8")
        assert str(script) in text
        assert "harness/.claude/hooks/" not in text
        assert installer.BIN_WRAPPER_MARKER in text


def test_link_bin_wrappers_resolves_repo_local_tools_first(tmp_path: Path) -> None:
    local_bin = tmp_path / "bin"
    done = installer.link_bin_wrappers(bin_dir=local_bin)
    assert len(done) == len(installer.BIN_WRAPPERS)

    tool_expectations = {
        "agency-ops": ("ops.py", "usage: agency-ops"),
        "agency-kb": ("kb.py", "usage: kb"),
        "agency-gtq": ("gtq.py", "usage: gtq"),
        "agency-board": ("board_ui.py", "usage: agency-board"),
    }

    # Verify generated shim contents for tool wrappers and agency-install.
    for name, script in installer.BIN_WRAPPERS:
        text = (local_bin / name).read_text(encoding="utf-8")
        assert "harness/.claude/hooks/" not in text
        if name == "agency-install":
            assert "git rev-parse --show-toplevel" not in text
            assert f'exec python3 -I "{ROOT / "install.py"}" "$@"' in text
        else:
            tool_filename, _ = tool_expectations[name]
            assert script == HARNESS / "tools" / tool_filename
            assert "git rev-parse --show-toplevel" in text
            assert f".agents/{tool_filename}" in text
            assert f'exec python3 -I "{script}" "$@"' in text

    # (a) Git repo with regular non-symlink .agents/<tool>.py (root and subdir).
    repo_with_tools = tmp_path / "repo-with-tools"
    repo_with_tools.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo_with_tools, check=True)
    agents_dir = repo_with_tools / ".agents"
    agents_dir.mkdir()
    for tool_filename, _ in tool_expectations.values():
        (agents_dir / tool_filename).write_text(
            "import json, sys\nprint(json.dumps({'tool': sys.argv[0], 'args': sys.argv[1:]}))\n",
            encoding="utf-8",
        )
    # Even if .agents/install.py exists, agency-install must still exec <HERE>/install.py.
    (agents_dir / "install.py").write_text("print('LOCAL_INSTALL_SHOULD_NOT_RUN')\n", encoding="utf-8")
    subdir = repo_with_tools / "nested" / "sub"
    subdir.mkdir(parents=True)

    # (b) Git repo without .agents/<tool>.py, plus a repo with symlinked .agents/<tool>.py.
    repo_without_tools = tmp_path / "repo-without-tools"
    repo_without_tools.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo_without_tools, check=True)

    repo_symlink_tools = tmp_path / "repo-symlink-tools"
    repo_symlink_tools.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo_symlink_tools, check=True)
    (repo_symlink_tools / ".agents").mkdir()
    symlink_target = tmp_path / "outside-target.py"
    symlink_target.write_text("print('SYMLINK_SHOULD_NOT_RUN')\n", encoding="utf-8")
    for tool_filename, _ in tool_expectations.values():
        (repo_symlink_tools / ".agents" / tool_filename).symlink_to(symlink_target)

    # (c) Outside a git repo (ceiling stops git from discovering any parent repo).
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    run_env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path)}

    for name, (tool_filename, help_marker) in tool_expectations.items():
        shim = str(local_bin / name)
        expected_local = str((agents_dir / tool_filename).resolve())

        for cwd in (repo_with_tools, subdir):
            res = subprocess.run(
                [shim, "--flag", "arg with spaces"],
                cwd=cwd,
                env=run_env,
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(res.stdout)
            assert Path(payload["tool"]).resolve() == Path(expected_local)
            assert payload["args"] == ["--flag", "arg with spaces"]

        for fallback_cwd in (repo_without_tools, repo_symlink_tools, outside_dir):
            res = subprocess.run(
                [shim, "--help"],
                cwd=fallback_cwd,
                env=run_env,
                capture_output=True,
                text=True,
                check=True,
            )
            assert help_marker in res.stdout
            assert "SYMLINK_SHOULD_NOT_RUN" not in res.stdout

    for cwd in (repo_with_tools, outside_dir):
        res = subprocess.run(
            [str(local_bin / "agency-install"), "--help"],
            cwd=cwd,
            env=run_env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert "usage: install.py" in res.stdout
        assert "LOCAL_INSTALL_SHOULD_NOT_RUN" not in res.stdout


def test_hooks_and_installer_parse_with_python39_syntax() -> None:
    targets = [
        ROOT / "install.py",
        *sorted((HARNESS / "tools").glob("*.py")),
        *sorted((HARNESS / "runtime").glob("*.py")),
    ]
    assert targets
    for path in targets:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path), feature_version=(3, 9))


def test_invisible_auto_handoff_docs_and_skill_contract() -> None:
    handoff_skill = (HARNESS / "core" / "skills" / "agency-handoff" / "SKILL.md").read_text(encoding="utf-8")
    assert "agency-ops handoff" in handoff_skill
    assert "python3 -I .agents/ops.py handoff" in handoff_skill
    assert "ConversationService/CreateConversation" in handoff_skill
    assert "spawned: false" in handoff_skill

    orchestrator = (HARNESS / "core" / "orchestrator.md").read_text(encoding="utf-8")
    assert "agency-ops handoff" in orchestrator
    assert "context ceiling" in orchestrator.lower()

    usage = (ROOT / "USAGE.md").read_text(encoding="utf-8")
    assert "agency-ops handoff" in usage
    for env_var in (
        "AGENCY_CTX_HALT_MODE",
        "AGENCY_CTX_HANDOFF_GRACE_TURNS",
        "AGENCY_MODEL_SWITCH_MODE",
        "AGENCY_IDLE_RESET_MODE",
    ):
        assert env_var in usage, env_var


def test_ruleset_requires_named_checks() -> None:
    plain = installer.ruleset_payload("autonomous")
    assert all(r["type"] != "required_status_checks" for r in plain["rules"])
    with_checks = installer.ruleset_payload("autonomous", ["ci / verify", "lint"])
    (rsc,) = [r for r in with_checks["rules"] if r["type"] == "required_status_checks"]
    assert rsc["parameters"]["required_status_checks"] == [{"context": "ci / verify"}, {"context": "lint"}]


def _fake_cli(monkeypatch: pytest.MonkeyPatch, *, broker: bool) -> list[list[str]]:
    calls: list[list[str]] = []
    tools = {"gh", "git"} | ({"agent-gh", "agent-git"} if broker else set())
    monkeypatch.setattr(installer.shutil, "which", lambda n: f"/usr/bin/{n}" if n in tools else None)

    def run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(list(cmd))
        if cmd[:2] == ["git", "remote"]:
            return subprocess.CompletedProcess(cmd, 0, "git@github.com:o/r.git\n", "")
        if "rulesets" in " ".join(cmd) and "-X" not in cmd:
            return subprocess.CompletedProcess(cmd, 0, "[]", "")
        return subprocess.CompletedProcess(cmd, 0, '{"id": 1}', "")

    monkeypatch.setattr(installer.subprocess, "run", run)
    monkeypatch.setattr(installer, "load_agent_git_config", lambda: {})
    return calls


@pytest.mark.parametrize(
    ("broker", "args", "expect_rules"),
    [
        (True, ["--required-check", "verify"], True),
        (True, [], False),  # no required checks: GitHub wouldn't gate the merge
        (False, ["--required-check", "verify"], False),  # personal gh login
        (True, ["--required-check", "verify", "--human-review"], False),
        (True, ["--required-check", "verify", "--no-ruleset"], False),
    ],
)
def test_main_enables_auto_merge_only_for_gated_autonomous_broker_repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broker: bool, args: list[str], expect_rules: bool
) -> None:
    repo = make_repo(tmp_path)
    calls = _fake_cli(monkeypatch, broker=broker)
    installer.main([str(repo), "--no-labels", *args])
    auto = [c for c in calls if "allow_auto_merge=true" in c]
    assert bool(auto) == expect_rules


def test_required_check_names_are_validated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = make_repo(tmp_path)
    _fake_cli(monkeypatch, broker=True)
    with pytest.raises(SystemExit):
        installer.main([str(repo), "--required-check", "x; rm -rf ~"])


# ------------------------------------------------------------------ agy plugins scoping


def test_install_agy_plugins_generates_and_updates_plugins_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path)
    _fake_cli(monkeypatch, broker=False)

    # Dry-run does not write .agents/plugins.json
    rc_dry = installer.main(
        [
            str(repo),
            "--offline",
            "--dry-run",
            "--plugins",
            "cloudflare,notion",
        ]
    )
    assert rc_dry == 0
    assert not (repo / ".agents" / "plugins.json").exists()

    # Initial generation with default --plugins-dir
    rc = installer.main([str(repo), "--offline", "--plugins", "cloudflare, notion"])
    assert rc == 0
    plugins_json = repo / ".agents" / "plugins.json"
    assert plugins_json.is_file()
    assert (repo / ".agents" / "plugins.py").is_file()
    assert json.loads(plugins_json.read_text(encoding="utf-8")) == {
        "entries": [
            {
                "path": "~/.gemini/plugins-stash",
                "include_only": ["cloudflare", "notion"],
            }
        ]
    }

    # Update preserves unrelated entries/inherits and updates matching path entry
    plugins_json.write_text(
        json.dumps(
            {
                "inherits": [{"path": "shared/plugins.json"}],
                "entries": [
                    {"path": "tools/local-plugins", "exclude": ["wip-.*"]},
                    {"path": "~/.gemini/plugins-stash", "include_only": ["cloudflare", "notion"]},
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    rc2 = installer.main([str(repo), "--offline", "--plugins", "cloudflare,worldbuilder"])
    assert rc2 == 0
    updated = json.loads(plugins_json.read_text(encoding="utf-8"))
    assert updated["inherits"] == [{"path": "shared/plugins.json"}]
    assert updated["entries"] == [
        {"path": "tools/local-plugins", "exclude": ["wip-.*"]},
        {"path": "~/.gemini/plugins-stash", "include_only": ["cloudflare", "worldbuilder"]},
    ]

    # Custom --plugins-dir adds a separate entry without removing default one
    rc3 = installer.main(
        [
            str(repo),
            "--offline",
            "--plugins",
            "custom-p",
            "--plugins-dir",
            str(tmp_path / "custom-stash"),
        ]
    )
    assert rc3 == 0
    updated2 = json.loads(plugins_json.read_text(encoding="utf-8"))
    assert len(updated2["entries"]) == 3
    assert updated2["entries"][2] == {
        "path": str(tmp_path / "custom-stash"),
        "include_only": ["custom-p"],
    }


def test_install_agy_plugins_rejects_bad_names_and_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path)
    _fake_cli(monkeypatch, broker=False)
    for bad in ("", " , ", "../escape", "a/b"):
        with pytest.raises(SystemExit):
            installer.main([str(repo), "--offline", "--plugins", bad])

    (repo / ".agents").mkdir(parents=True)
    outside = tmp_path / "outside.json"
    outside.write_text("{}\n", encoding="utf-8")
    (repo / ".agents" / "plugins.json").symlink_to(outside)
    rc = installer.main([str(repo), "--offline", "--plugins", "cloudflare"])
    assert rc == 1


def test_usage_md_documents_agy_plugins_workflow() -> None:
    usage = (ROOT / "USAGE.md").read_text(encoding="utf-8")
    assert "agy_plugins.py" in usage
    assert "audit" in usage
    assert "stash" in usage
    assert "--agy-plugins" in usage
    assert "--agy-plugins-dir" in usage


def test_parallel_batch_and_no_reread_rule_present() -> None:
    rule = (
        "Batch independent read-only tool calls in one parallel turn; "
        "never re-read an unchanged file already in context"
    )
    targets = (
        HARNESS / "templates" / "agents-block.md",
        HARNESS / "core" / "orchestrator.md",
        HARNESS / "core" / "roles" / "implementer.md",
        HARNESS / "core" / "roles" / "reviewer.md",
        HARNESS / "core" / "roles" / "scout.md",
    )
    for path in targets:
        text = path.read_text(encoding="utf-8")
        assert rule in text, f"{path.relative_to(ROOT)} missing parallel-batch / no-reread rule"


def test_medium_default_model_tiering_and_50k_rule() -> None:
    tmpl = (HARNESS / "runtime" / "workflows" / "next_batch.py.tmpl").read_text(encoding="utf-8")
    assert '"M": "inherit"' in tmpl
    assert 'REVIEWER_MODEL = "inherit"' in tmpl
    assert '"M": "pro"' not in tmpl
    assert 'REVIEWER_MODEL = "pro"' not in tmpl
    assert "50k" in tmpl

    doc_targets = (
        HARNESS / "core" / "orchestrator.md",
        HARNESS / "core" / "skills" / "agency-next" / "SKILL.md",
        HARNESS / "core" / "skills" / "agency-next-all" / "SKILL.md",
        ROOT / "USAGE.md",
    )
    for path in doc_targets:
        text = path.read_text(encoding="utf-8")
        lower = text.lower()
        assert "medium" in lower, f"{path.relative_to(ROOT)} missing medium default"
        assert "inherit" in lower, f"{path.relative_to(ROOT)} missing inherit"
        assert "flash" in lower, f"{path.relative_to(ROOT)} missing flash"
        if path != ROOT / "USAGE.md":
            assert "/agency-spec" in text and "/agency-architect" in text, (
                f"{path.relative_to(ROOT)} missing /agency-spec and /agency-architect"
            )
        else:
            assert ("/agency-spec" in text or "/spec" in text) and (
                "/agency-architect" in text or "/architect" in text
            ), f"{path.relative_to(ROOT)} missing /spec and /architect"
        assert "50k" in lower and "mid-thread" in lower, (
            f"{path.relative_to(ROOT)} missing 50k mid-thread rule"
        )
        assert "`M` (or unspecified): `pro`" not in text, path
        assert "`M` → `pro`" not in text, path
        assert "M` → `sonnet`/`medium`, `pro` on Antigravity" not in text, path


def test_install_includes_guards_without_claude(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    installer.install(repo)
    guards_dst = repo / ".agents" / "guards.py"
    assert guards_dst.is_file()
    assert guards_dst.read_bytes() == (HARNESS / "tools" / "guards.py").read_bytes()
    assert not (repo / ".agents" / "dash.py").exists()
    assert not (repo / ".claude").exists()


def test_install_codeowners_warns_when_agents_missing(tmp_path: Path) -> None:
    repo_a = make_repo(tmp_path / "a")
    (repo_a / ".github").mkdir()
    (repo_a / ".github" / "CODEOWNERS").write_text("* @someone\n", encoding="utf-8")
    res_a = installer.install(repo_a, owner="@me")
    assert any("CODEOWNERS" in n and "/.agents/" in n for n in res_a.notes)

    repo_c = make_repo(tmp_path / "c")
    (repo_c / ".github").mkdir()
    (repo_c / ".github" / "CODEOWNERS").write_text("/.agents/ @me\n", encoding="utf-8")
    res_c = installer.install(repo_c, owner="@me")
    assert not any("CODEOWNERS" in n for n in res_c.notes)


def test_ship_install_pr_body_reflects_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = make_repo(tmp_path)
    cmds: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, 0, "A  .agents/hooks.py\n", "")
        if cmd[1:3] == ["pr", "create"]:
            return subprocess.CompletedProcess(cmd, 0, "https://github.com/org/repo/pull/42\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)

    res = installer.install(repo, owner="@me")
    installer.ship_install_pr(repo, "human-review", paths=res.paths)
    pr_cmd = next(c for c in cmds if c[1:3] == ["pr", "create"])
    body = pr_cmd[pr_cmd.index("--body") + 1]
    assert ".agents/" in body
    assert ".claude/" not in body


def test_install_check_mode_reports_clean_and_drift(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = make_repo(tmp_path)
    installer.install(repo)

    # Clean repo exits 0
    assert installer.main([str(repo), "--check"]) == 0
    out = capsys.readouterr().out
    assert "drift" not in out.lower() or "no drift" in out.lower()

    # Differing harness file exits 1 and is not modified
    guards_dst = repo / ".agents" / "guards.py"
    guards_dst.write_text("# modified locally\n", encoding="utf-8")
    assert installer.main([str(repo), "--check"]) == 1
    out = capsys.readouterr().out
    assert ".agents/guards.py" in out
    assert guards_dst.read_text(encoding="utf-8") == "# modified locally\n"

    # Missing harness file exits 1
    guards_dst.unlink()
    assert installer.main([str(repo), "--check"]) == 1
    out = capsys.readouterr().out
    assert ".agents/guards.py" in out
    assert not guards_dst.exists()


def test_usage_documents_agents_dash_and_check_flag() -> None:
    usage = (ROOT / "USAGE.md").read_text(encoding="utf-8")
    assert "--check" in usage


def test_install_check_and_force_refresh_managed_blocks_in_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = make_repo(tmp_path)
    (repo / "AGENTS.md").write_text(
        "# Repo Agents\n\nIntro notes.\n\n"
        "<!-- groundhog-agency:start -->\nold agents workflow\n<!-- groundhog-agency:end -->\n\n"
        "## Repo Footer\nKeep me.\n",
        encoding="utf-8",
    )
    # Install everything else cleanly first (without --force, outdated block is skipped).
    res = installer.install(repo)
    assert any("AGENTS.md" in s for s in res.skipped)
    assert "old agents workflow" in (repo / "AGENTS.md").read_text(encoding="utf-8")

    # --check must exit 1 and report outdated block.
    assert installer.main([str(repo), "--check"]) == 1
    out = capsys.readouterr().out
    assert "AGENTS.md" in out

    # --force refreshes block in place while preserving surrounding text.
    assert installer.main([str(repo), "--offline", "--force"]) == 0
    capsys.readouterr()

    agents_text = (repo / "AGENTS.md").read_text(encoding="utf-8")
    assert agents_text.startswith("# Repo Agents\n\nIntro notes.\n\n<!-- groundhog-agency:start -->\n")
    assert agents_text.endswith("<!-- groundhog-agency:end -->\n\n## Repo Footer\nKeep me.\n")
    assert "old agents workflow" not in agents_text

    # After --force, --check exits 0.
    assert installer.main([str(repo), "--check"]) == 0


def test_install_adds_agents_pycache_to_git_info_exclude_idempotently(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    res = installer.install(repo)
    exclude = repo / ".git" / "info" / "exclude"
    lines = exclude.read_text(encoding="utf-8").splitlines()
    assert ".agency/" in lines
    assert ".worktrees/" in lines
    assert ".agents/__pycache__/" in lines
    assert ".agents/__pycache__/" not in (repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert any(entry.startswith(".git/info/exclude") for entry in res.written)
    assert ".git/info/exclude" not in res.paths

    res2 = installer.install(repo)
    assert not any(entry.startswith(".git/info/exclude") for entry in res2.written)
    assert exclude.read_text(encoding="utf-8").splitlines().count(".agents/__pycache__/") == 1


def test_install_check_and_force_clean_obsolete_agents_agy_hooks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = make_repo(tmp_path)
    installer.install(repo)
    stale = repo / ".agents" / "agy_hooks.py"
    stale.write_text("# stale legacy hook\n", encoding="utf-8")

    # --check flags stale file as drift and does not delete it.
    assert installer.main([str(repo), "--check"]) == 1
    out = capsys.readouterr().out
    assert ".agents/agy_hooks.py" in out
    assert stale.exists()

    # Without --force, install skips removing it.
    res_no_force = installer.install(repo)
    assert stale.exists()
    assert any(".agents/agy_hooks.py" in s for s in res_no_force.skipped)

    # With --force, install removes it and --check passes.
    res_force = installer.install(repo, force=True)
    assert not stale.exists()
    assert any(".agents/agy_hooks.py" in w for w in res_force.written)
    assert ".agents/agy_hooks.py" in res_force.paths
    assert installer.main([str(repo), "--check"]) == 0


def test_install_refuses_symlinked_obsolete_agents_agy_hooks(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    installer.install(repo)
    outside = tmp_path / "outside.py"
    outside.write_text("keep\n", encoding="utf-8")
    stale = repo / ".agents" / "agy_hooks.py"
    stale.symlink_to(outside)

    with pytest.raises(installer.UnsafePath):
        installer.install(repo, force=True)
    assert stale.is_symlink()
    assert outside.read_text(encoding="utf-8") == "keep\n"

    with pytest.raises(installer.UnsafePath):
        installer.check_drift(repo)


def _init_git_repo(path: Path, *, default_branch: str = "main") -> Path:
    path.mkdir(parents=True, exist_ok=True)

    def git(*args: str) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=path,
            check=True,
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip()

    git("init", "-b", default_branch)
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    git("config", "commit.gpgsign", "false")
    (path / "README.md").write_text("hello\n", encoding="utf-8")
    git("add", "README.md")
    git("commit", "-m", "initial")
    return path


def _git_out(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _local_branches(repo: Path) -> set[str]:
    out = _git_out(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    return {line.strip() for line in out.splitlines() if line.strip()}


def test_migrate_workspaces_dry_run_previews_without_modifying_repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_git_repo(tmp_path / "repo")
    other_repo = _init_git_repo(tmp_path / "other-repo")
    agy_root = tmp_path / "agy-worktrees"
    agency_dir = tmp_path / "agency-home"

    # Merged agency branches + worktrees in all three legacy locations.
    wt_dot = repo / ".worktrees" / "t-1"
    wt_agency = repo / ".agency" / "wt" / "t-2"
    wt_agy = agy_root / "conv-1" / "sub-1"
    wt_other = agy_root / "conv-2" / "other-wt"

    _git_out(repo, "worktree", "add", "-b", "agent/implementer/t-1", str(wt_dot))
    _git_out(repo, "worktree", "add", "-b", "workflow-self-abc", str(wt_agency))
    _git_out(repo, "worktree", "add", "-b", "subagent-xyz", str(wt_agy))
    _git_out(other_repo, "worktree", "add", "-b", "agent/implementer/other", str(wt_other))

    # Unmerged agency branches (each has a unique commit not on main).
    for branch, filename in (
        ("agent/implementer/unmerged", "u1.txt"),
        ("workflow-self-unmerged", "u2.txt"),
        ("subagent-unmerged", "u3.txt"),
    ):
        _git_out(repo, "checkout", "-b", branch, "main")
        (repo / filename).write_text("wip\n", encoding="utf-8")
        _git_out(repo, "add", filename)
        _git_out(repo, "commit", "-m", f"wip {branch}")

    # Non-agency feature branch (merged into main, must never be deleted).
    _git_out(repo, "checkout", "main")
    _git_out(repo, "branch", "feat/human-work", "main")

    monkeypatch.setenv("AGENCY_HOME", str(agency_dir))
    monkeypatch.setattr(installer, "DEFAULT_LEGACY_WORKTREES_DIR", agy_root)

    rc = installer.main(["--migrate-workspaces", "--dry-run", str(repo)])
    assert rc == 0
    out = capsys.readouterr().out

    # Dry-run report lists all three legacy worktrees, merged branches, unmerged branches, exclude, registry.
    assert str(wt_dot.resolve()) in out
    assert str(wt_agency.resolve()) in out
    assert str(wt_agy.resolve()) in out
    assert str(wt_other.resolve()) not in out
    for b in ("agent/implementer/t-1", "workflow-self-abc", "subagent-xyz"):
        assert b in out
    for b in ("agent/implementer/unmerged", "workflow-self-unmerged", "subagent-unmerged"):
        assert b in out
    assert "feat/human-work" not in out
    assert ".ws/" in out

    # Nothing was modified on disk or in git refs.
    assert wt_dot.is_dir()
    assert wt_agency.is_dir()
    assert wt_agy.is_dir()
    assert wt_other.is_dir()
    branches = _local_branches(repo)
    assert {
        "main",
        "feat/human-work",
        "agent/implementer/t-1",
        "workflow-self-abc",
        "subagent-xyz",
        "agent/implementer/unmerged",
        "workflow-self-unmerged",
        "subagent-unmerged",
    }.issubset(branches)
    exclude = repo / ".git" / "info" / "exclude"
    assert not exclude.exists() or ".ws/" not in exclude.read_text(encoding="utf-8").splitlines()
    assert not (agency_dir / "repos.json").exists()


def test_migrate_workspaces_removes_worktrees_prunes_deletes_merged_and_is_idempotent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_git_repo(tmp_path / "repo")
    other_repo = _init_git_repo(tmp_path / "other-repo")
    agy_root = tmp_path / "agy-worktrees"
    agency_dir = tmp_path / "agency-home"

    wt_dot = repo / ".worktrees" / "t-1"
    wt_agency = repo / ".agency" / "wt" / "t-2"
    wt_agy = agy_root / "conv-1" / "sub-1"
    wt_other = agy_root / "conv-2" / "other-wt"

    _git_out(repo, "worktree", "add", "-b", "agent/implementer/t-1", str(wt_dot))
    _git_out(repo, "worktree", "add", "-b", "workflow-self-abc", str(wt_agency))
    _git_out(repo, "worktree", "add", "-b", "subagent-xyz", str(wt_agy))
    _git_out(other_repo, "worktree", "add", "-b", "agent/implementer/other", str(wt_other))

    # Add an unmerged agency branch and a human feature branch.
    _git_out(repo, "checkout", "-b", "agent/implementer/keep-me", "main")
    (repo / "keep.txt").write_text("unmerged\n", encoding="utf-8")
    _git_out(repo, "add", "keep.txt")
    _git_out(repo, "commit", "-m", "unmerged work")
    _git_out(repo, "checkout", "main")
    _git_out(repo, "branch", "feat/human-work", "main")

    monkeypatch.setenv("AGENCY_HOME", str(agency_dir))
    monkeypatch.setattr(installer, "DEFAULT_LEGACY_WORKTREES_DIR", agy_root)

    rc = installer.main(["--migrate-workspaces", str(repo)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "agent/implementer/keep-me" in out

    # Legacy worktrees belonging to repo are gone and pruned; other repo's worktree is untouched.
    assert not wt_dot.exists()
    assert not wt_agency.exists()
    assert not wt_agy.exists()
    assert wt_other.is_dir()
    wt_list = _git_out(repo, "worktree", "list", "--porcelain")
    assert wt_list.count("worktree ") == 1

    # Merged agency branches deleted; unmerged, main, and human branch preserved.
    branches = _local_branches(repo)
    assert "agent/implementer/t-1" not in branches
    assert "workflow-self-abc" not in branches
    assert "subagent-xyz" not in branches
    assert {"main", "feat/human-work", "agent/implementer/keep-me"} == branches

    # .ws/ added to .git/info/exclude and repo registered in ~/.agency/repos.json.
    exclude_lines = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()
    assert ".ws/" in exclude_lines
    repos_data = json.loads((agency_dir / "repos.json").read_text(encoding="utf-8"))
    registered_paths = [entry["path"] for entry in repos_data["repos"]]
    assert str(repo.resolve()) in registered_paths

    # Idempotent second run makes no further changes.
    res2 = installer.migrate_workspaces(
        repo,
        dry=False,
        legacy_worktrees_root=agy_root,
        agency_dir=agency_dir,
    )
    assert res2.worktrees_removed == []
    assert res2.branches_deleted == []
    assert res2.branches_preserved == ["agent/implementer/keep-me"]
    assert res2.exclude_added == []
    assert res2.repo_registered is False
    exclude_lines_2 = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()
    assert exclude_lines_2.count(".ws/") == 1


def test_migrate_workspaces_protects_checked_out_branch_and_master_default(
    tmp_path: Path,
) -> None:
    repo = _init_git_repo(tmp_path / "repo", default_branch="master")
    agy_root = tmp_path / "agy-worktrees"
    agency_dir = tmp_path / "agency-home"

    # Merged agency branch on master.
    _git_out(repo, "branch", "agent/implementer/merged-on-master", "master")
    # Human checks out a separate branch (even one matching agent/* must be protected when checked out).
    _git_out(repo, "checkout", "-b", "agent/human/current", "master")

    res = installer.migrate_workspaces(
        repo,
        dry=False,
        legacy_worktrees_root=agy_root,
        agency_dir=agency_dir,
    )
    assert res.default_branch == "master"
    assert res.branches_deleted == ["agent/implementer/merged-on-master"]
    branches = _local_branches(repo)
    assert "master" in branches
    assert "agent/human/current" in branches
    assert "agent/implementer/merged-on-master" not in branches


def test_migrate_workspaces_prunes_deleted_worktree_and_refuses_symlinked_exclude(
    tmp_path: Path,
) -> None:
    repo = _init_git_repo(tmp_path / "repo")
    agy_root = tmp_path / "agy-worktrees"
    agency_dir = tmp_path / "agency-home"

    # Create a worktree then delete its folder manually to leave a prunable entry.
    wt_gone = repo / ".worktrees" / "gone-wt"
    _git_out(repo, "worktree", "add", "-b", "agent/implementer/gone", str(wt_gone))
    import shutil

    shutil.rmtree(wt_gone)
    assert _git_out(repo, "worktree", "list", "--porcelain").count("worktree ") == 2

    res = installer.migrate_workspaces(
        repo,
        dry=False,
        legacy_worktrees_root=agy_root,
        agency_dir=agency_dir,
    )
    assert str(wt_gone.resolve()) in res.worktrees_removed
    assert res.worktrees_pruned is True
    assert _git_out(repo, "worktree", "list", "--porcelain").count("worktree ") == 1
    assert "agent/implementer/gone" not in _local_branches(repo)

    # Symlinked .git/info/exclude is refused.
    outside = tmp_path / "outside-exclude"
    outside.write_text("keep\n", encoding="utf-8")
    exclude = repo / ".git" / "info" / "exclude"
    exclude.unlink()
    exclude.symlink_to(outside)
    with pytest.raises(installer.UnsafePath):
        installer.migrate_workspaces(
            repo,
            dry=False,
            legacy_worktrees_root=agy_root,
            agency_dir=agency_dir,
        )
    assert outside.read_text(encoding="utf-8") == "keep\n"


def test_migrate_workspaces_prunes_squash_merged_gone_branches_and_preserves_unmerged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bare_remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare_remote)], check=True, capture_output=True)

    repo = _init_git_repo(tmp_path / "repo")
    _git_out(repo, "remote", "add", "origin", str(bare_remote))
    _git_out(repo, "push", "-u", "origin", "main")

    agy_root = tmp_path / "agy-worktrees"
    agency_dir = tmp_path / "agency-home"

    # Squash-merged agency branches whose remote tracking branch is deleted ([gone]).
    gone_branches = (
        ("agent/implementer/squash-1", "s1.txt"),
        ("workflow-self-squash2", "s2.txt"),
        ("subagent-squash3", "s3.txt"),
    )
    for branch, filename in gone_branches:
        _git_out(repo, "checkout", "-b", branch, "main")
        (repo / filename).write_text("squash feature\n", encoding="utf-8")
        _git_out(repo, "add", filename)
        _git_out(repo, "commit", "-m", f"feat: {branch}")
        _git_out(repo, "push", "-u", "origin", branch)
        _git_out(repo, "checkout", "main")
        _git_out(repo, "merge", "--squash", branch)
        _git_out(repo, "commit", "-m", f"squash {branch}")
        _git_out(repo, "push", "origin", f":{branch}")

    # Non-agency branch with a [gone] upstream must never be deleted.
    _git_out(repo, "checkout", "-b", "feat/human-gone", "main")
    (repo / "human.txt").write_text("human work\n", encoding="utf-8")
    _git_out(repo, "add", "human.txt")
    _git_out(repo, "commit", "-m", "human wip")
    _git_out(repo, "push", "-u", "origin", "feat/human-gone")
    _git_out(repo, "checkout", "main")
    _git_out(repo, "push", "origin", ":feat/human-gone")

    # Truly unmerged agency branches: one local-only, one whose remote still exists.
    _git_out(repo, "checkout", "-b", "agent/implementer/local-wip", "main")
    (repo / "local-wip.txt").write_text("wip\n", encoding="utf-8")
    _git_out(repo, "add", "local-wip.txt")
    _git_out(repo, "commit", "-m", "local wip")

    _git_out(repo, "checkout", "-b", "agent/implementer/open-pr", "main")
    (repo / "open-pr.txt").write_text("open\n", encoding="utf-8")
    _git_out(repo, "add", "open-pr.txt")
    _git_out(repo, "commit", "-m", "open pr")
    _git_out(repo, "push", "-u", "origin", "agent/implementer/open-pr")

    _git_out(repo, "checkout", "main")
    _git_out(repo, "fetch", "--prune")

    monkeypatch.setenv("AGENCY_HOME", str(agency_dir))
    monkeypatch.setattr(installer, "DEFAULT_LEGACY_WORKTREES_DIR", agy_root)

    # Dry-run previews deleting [gone] agency branches while preserving unmerged & human branches.
    rc_dry = installer.main(["--migrate-workspaces", "--dry-run", str(repo)])
    assert rc_dry == 0
    dry_out = capsys.readouterr().out
    for branch, _ in gone_branches:
        assert f"would delete branch: {branch}" in dry_out
    assert "preserved unmerged branch: agent/implementer/local-wip" in dry_out
    assert "preserved unmerged branch: agent/implementer/open-pr" in dry_out
    assert "feat/human-gone" not in dry_out
    for branch, _ in gone_branches:
        assert branch in _local_branches(repo)

    # Live run deletes [gone] squash-merged agency branches and preserves unmerged & human branches.
    rc_live = installer.main(["--migrate-workspaces", str(repo)])
    assert rc_live == 0
    live_out = capsys.readouterr().out
    for branch, _ in gone_branches:
        assert f"deleted branch: {branch}" in live_out
    assert "preserved unmerged branch: agent/implementer/local-wip" in live_out
    assert "preserved unmerged branch: agent/implementer/open-pr" in live_out
    assert "feat/human-gone" not in live_out

    remaining = _local_branches(repo)
    for branch, _ in gone_branches:
        assert branch not in remaining
    assert {
        "main",
        "feat/human-gone",
        "agent/implementer/local-wip",
        "agent/implementer/open-pr",
    } == remaining

    # Idempotent repeat run preserves remaining unmerged branches and deletes nothing else.
    res_repeat = installer.migrate_workspaces(
        repo,
        dry=False,
        legacy_worktrees_root=agy_root,
        agency_dir=agency_dir,
    )
    assert res_repeat.branches_deleted == []
    assert res_repeat.branches_preserved == [
        "agent/implementer/local-wip",
        "agent/implementer/open-pr",
    ]


def test_migrate_workspaces_detects_merged_prs_unless_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_git_repo(tmp_path / "repo")
    _git_out(repo, "remote", "add", "origin", "https://github.com/org/repo.git")
    agy_root = tmp_path / "agy-worktrees"
    agency_dir = tmp_path / "agency-home"

    # Branch matching a merged PR head SHA (even without [gone] upstream).
    _git_out(repo, "checkout", "-b", "agent/implementer/pr-merged", "main")
    (repo / "pr1.txt").write_text("merged via pr\n", encoding="utf-8")
    _git_out(repo, "add", "pr1.txt")
    _git_out(repo, "commit", "-m", "pr merged")
    pr_merged_sha = _git_out(repo, "rev-parse", "HEAD")

    # Branch with same name as an older merged PR, but with newer local commits (SHA mismatch -> keep).
    _git_out(repo, "checkout", "-b", "agent/implementer/pr-reused", "main")
    (repo / "pr2.txt").write_text("reused branch\n", encoding="utf-8")
    _git_out(repo, "add", "pr2.txt")
    _git_out(repo, "commit", "-m", "new work on reused name")

    # Truly unmerged branch with no merged PR.
    _git_out(repo, "checkout", "-b", "agent/implementer/unmerged-no-pr", "main")
    (repo / "pr3.txt").write_text("no pr\n", encoding="utf-8")
    _git_out(repo, "add", "pr3.txt")
    _git_out(repo, "commit", "-m", "no pr")
    _git_out(repo, "checkout", "main")

    gh_calls: list[list[str]] = []
    real_which = installer.shutil.which
    real_run = installer.subprocess.run

    def fake_which(name: str) -> str | None:
        return "/usr/local/bin/agent-gh" if name == "agent-gh" else real_which(name)

    def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd and cmd[0] == "/usr/local/bin/agent-gh":
            gh_calls.append(cmd)
            payload = json.dumps(
                [
                    {"headRefName": "agent/implementer/pr-merged", "headRefOid": pr_merged_sha},
                    {"headRefName": "agent/implementer/pr-reused", "headRefOid": "0" * 40},
                ]
            )
            return subprocess.CompletedProcess(cmd, 0, payload, "")
        return real_run(cmd, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setenv("AGENCY_HOME", str(agency_dir))
    monkeypatch.setattr(installer, "DEFAULT_LEGACY_WORKTREES_DIR", agy_root)
    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)

    # Offline skips PR lookup and preserves pr-merged since it has no [gone] upstream.
    rc_off = installer.main(["--migrate-workspaces", "--dry-run", "--offline", str(repo)])
    assert rc_off == 0
    off_out = capsys.readouterr().out
    assert gh_calls == []
    assert "preserved unmerged branch: agent/implementer/pr-merged" in off_out

    # Online queries merged PRs: pr-merged is pruned, while pr-reused (SHA mismatch) & unmerged-no-pr stay.
    rc_live = installer.main(["--migrate-workspaces", str(repo)])
    assert rc_live == 0
    live_out = capsys.readouterr().out
    assert len(gh_calls) == 1
    assert "--state" in gh_calls[0] and "merged" in gh_calls[0]
    assert "deleted branch: agent/implementer/pr-merged" in live_out
    assert "preserved unmerged branch: agent/implementer/pr-reused" in live_out
    assert "preserved unmerged branch: agent/implementer/unmerged-no-pr" in live_out
    assert {
        "main",
        "agent/implementer/pr-reused",
        "agent/implementer/unmerged-no-pr",
    } == _local_branches(repo)


def test_docs_cover_cow_workspaces_api_commits_migration_and_board() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    usage = (ROOT / "USAGE.md").read_text(encoding="utf-8")
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")

    for name, text in (("README.md", readme), ("USAGE.md", usage), ("SECURITY.md", security)):
        assert ".ws/t-<N>" in text, f"{name} missing .ws/t-<N>"
        assert "vcs-blind" in text.lower(), f"{name} missing VCS-blind subagent description"
        assert "createCommitOnBranch" in text, f"{name} missing createCommitOnBranch"
        assert "https" in text.lower() and "fallback" in text.lower(), f"{name} missing HTTPS fallback"
        assert "--migrate-workspaces" in text, f"{name} missing --migrate-workspaces"
        assert "agency-ops board" in text, f"{name} missing agency-ops board"
        assert "board.db" in text, f"{name} missing board.db"

    assert "workspace.py" in readme and "board.py" in readme and "board_ui.py" in readme
    assert "agency-ops ws" in usage and "agency-ops sync --all" in usage
    assert "--serve" in usage and "127.0.0.1" in usage
    assert "--dry-run" in usage and "repos.json" in usage
    assert "GIT_SUBAGENT_MUTATIONS" in security or "mutating" in security.lower()
    assert "127.0.0.1" in security and "0600" in security


def test_templates_and_orchestrator_reflect_cow_workspaces_and_board() -> None:
    agents_block = (HARNESS / "templates" / "agents-block.md").read_text(encoding="utf-8")
    orchestrator = (HARNESS / "core" / "orchestrator.md").read_text(encoding="utf-8")

    assert len(agents_block.splitlines()) <= 25
    assert ".ws/t-<N>" in agents_block
    assert "ws" in agents_block
    assert "board" in agents_block

    assert len(orchestrator.splitlines()) <= 45
    assert ".ws/t-<N>" in orchestrator
    assert "agency-ops ws" in orchestrator
    assert "agency-ops board" in orchestrator
    assert "agency-ops sync --all" in orchestrator
    assert "createCommitOnBranch" in orchestrator
    assert "vcs-blind" in orchestrator.lower()


def test_create_labels_and_ship_pass_explicit_repo_slug(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path)
    calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, 0, "A  AGENTS.md\n", "")
        if cmd[1] == "symbolic-ref":
            return subprocess.CompletedProcess(cmd, 0, "origin/main\n", "")
        if cmd[1:3] == ["pr", "create"]:
            return subprocess.CompletedProcess(
                cmd, 0, "https://github.com/gofastercloud/open-dejenol/pull/3\n", ""
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)

    created = installer.create_labels(repo, repo_slug="gofastercloud/open-dejenol")
    assert len(created) == 5
    label_calls = [c for c in calls if c[1:3] == ["label", "create"]]
    assert label_calls and all("--repo" in c and "gofastercloud/open-dejenol" in c for c in label_calls)

    result = installer.ship_install_pr(
        repo,
        "autonomous",
        paths=["AGENTS.md"],
        repo_slug="gofastercloud/open-dejenol",
    )
    assert "queued auto-merge for harness PR" in result
    pr_create = next(c for c in calls if c[1:3] == ["pr", "create"])
    pr_merge = next(c for c in calls if c[1:3] == ["pr", "merge"])
    assert "--auto" in pr_merge
    assert "--repo" in pr_create and "gofastercloud/open-dejenol" in pr_create
    assert "--repo" in pr_merge and "gofastercloud/open-dejenol" in pr_merge
    assert "https://github.com/gofastercloud/open-dejenol/pull/3" in pr_merge


def test_ship_install_pr_skips_gitignored_paths_in_real_git_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    repo = tmp_path / "repo"
    repo.mkdir()
    real_run = subprocess.run

    def git(*args: str) -> str:
        proc = real_run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
        return proc.stdout.rstrip("\r\n")

    git("init", "-b", "main")
    git("config", "user.name", "Test User")
    git("config", "user.email", "test@example.com")
    git("config", "commit.gpgsign", "false")
    (repo / ".gitignore").write_text(".agents/\n", encoding="utf-8")
    git("add", ".gitignore")
    git("commit", "-m", "initial")

    res = installer.install(repo, owner="@octo-cat")
    assert any(p.startswith(".agents/") for p in res.paths)
    assert "AGENTS.md" in res.paths

    def fake_which(name: str) -> str | None:
        return f"/usr/bin/{name}" if name in {"git", "gh"} else None

    def intercept_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        if cmd[0] == "/usr/bin/git" and cmd[1] == "push":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[0] == "/usr/bin/gh":
            return subprocess.CompletedProcess(cmd, 0, "https://github.com/org/repo/pull/2\n", "")
        return real_run(cmd, **kw)  # type: ignore[call-overload]

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", intercept_run)

    summary = installer.ship_install_pr(repo, "human-review", paths=res.paths)
    assert "opened draft PR" in summary
    assert "skipping" in capsys.readouterr().err
    committed = set(git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines())
    assert "AGENTS.md" in committed
    assert not any(p.startswith(".agents/") for p in committed)


def test_self_check_runs_drift_check_without_vendors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[Path] = []

    def fake_check_drift(target: Path) -> list[str]:
        seen.append(target)
        return []

    monkeypatch.setattr(installer, "check_drift", fake_check_drift)
    rc = installer.main([str(installer.HERE), "--check"])
    out = capsys.readouterr().out
    assert rc == 0
    assert seen == [installer.HERE]
    assert "ok: no drift" in out


def test_skills_single_runtime_and_token_budget() -> None:
    skill_paths = sorted((HARNESS / "core" / "skills").glob("*/SKILL.md"))
    assert len(skill_paths) == 10
    forbidden_re = re.compile(
        r"##\s*Routing by runtime|\bclaude\b|\bcodex\b|\.claude/|\bhaiku\b|\bAskUserQuestion\b",
        re.IGNORECASE,
    )
    vendored_reference_skills = {"agency-humanizer"}
    total_words = 0
    for path in skill_paths:
        text = path.read_text(encoding="utf-8")
        assert not forbidden_re.search(text), f"{path.relative_to(ROOT)} still has multi-vendor routing/terms"
        if path.parent.name not in vendored_reference_skills:
            total_words += len(text.split())

    # Baseline across the 9 core workflow skills was 4,545 words; require >=25% reduction.
    assert total_words <= 3408, f"skill word count {total_words} exceeds 3408 (>=25% reduction)"

    next_text = (HARNESS / "core" / "skills" / "agency-next" / "SKILL.md").read_text(encoding="utf-8")
    assert "concurrency" in next_text and "2" in next_text
    for name in ("agency-next-all", "agency-full-auto"):
        text = (HARNESS / "core" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert "concurrency" in text and "4" in text and "6" in text, name

    spec_text = (HARNESS / "core" / "skills" / "agency-spec" / "SKILL.md").read_text(encoding="utf-8")
    assert "ask_question" in spec_text


def test_internal_cross_references_use_agency_prefixed_skills() -> None:
    unprefixed_slash_re = re.compile(
        r"(?<![A-Za-z0-9_/-])/(?:spec|next-all|next|full-auto|architect|frontend-design|research|retro|handoff)\b"
    )
    targets = [
        *sorted((HARNESS / "core" / "skills").glob("*/SKILL.md")),
        HARNESS / "core" / "orchestrator.md",
        HARNESS / "templates" / "agents-block.md",
        HARNESS / "templates" / "ticket.md",
        HARNESS / "runtime" / "plugins.py",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        assert ".agents/skills/frontend-design/SKILL.md" not in text, path
        assert "skills/frontend-design/" not in text, path
        match = unprefixed_slash_re.search(text)
        assert match is None, f"{path.relative_to(ROOT)} has unprefixed skill ref {match.group(0)!r}"


def test_roles_orchestrator_and_templates_vendor_clean_and_preserve_invariants() -> None:
    targets = [
        HARNESS / "core" / "orchestrator.md",
        HARNESS / "core" / "roles" / "implementer.md",
        HARNESS / "core" / "roles" / "reviewer.md",
        HARNESS / "core" / "roles" / "scout.md",
        HARNESS / "core" / "roles" / "researcher.md",
        HARNESS / "templates" / "agents-block.md",
        HARNESS / "templates" / "ticket.md",
    ]
    vendor_re = re.compile(r"agy|antigravity|claude|codex|\.claude/", re.IGNORECASE)
    for path in targets:
        text = path.read_text(encoding="utf-8")
        match = vendor_re.search(text)
        assert match is None, f"{path.relative_to(ROOT)} contains vendor ref {match.group(0)!r}"

    for path in (
        HARNESS / "core" / "orchestrator.md",
        HARNESS / "core" / "roles" / "implementer.md",
        HARNESS / "core" / "roles" / "reviewer.md",
        HARNESS / "templates" / "agents-block.md",
    ):
        text = path.read_text(encoding="utf-8")
        assert ".ws/t-<N>" in text, path
        assert "vcs-blind" in text.lower(), path
        assert "250" in text, path
        assert "frontend-design" in text, path

    scout_text = (HARNESS / "core" / "roles" / "scout.md").read_text(encoding="utf-8")
    assert "250" in scout_text


def test_ship_install_pr_queues_auto_merge_without_failing_on_pull(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path)
    calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, 0, "A  AGENTS.md\n", "")
        if cmd[1] == "symbolic-ref":
            return subprocess.CompletedProcess(cmd, 0, "origin/main\n", "")
        if cmd[1:3] == ["pr", "create"]:
            return subprocess.CompletedProcess(cmd, 0, "https://github.com/org/repo/pull/12\n", "")
        if cmd[1] == "pull":
            return subprocess.CompletedProcess(cmd, 1, "", "fatal: Not possible to fast-forward, aborting.\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)

    result = installer.ship_install_pr(repo, "autonomous", paths=["AGENTS.md"], repo_slug="org/repo")
    assert result == "queued auto-merge for harness PR: https://github.com/org/repo/pull/12"
    merge_calls = [c for c in calls if c[1:3] == ["pr", "merge"]]
    assert len(merge_calls) == 1
    assert "--squash" in merge_calls[0]
    assert "--auto" in merge_calls[0]
    assert "--delete-branch" in merge_calls[0]
    assert ["/usr/local/bin/agent-git", "switch", "main"] in calls


@pytest.mark.parametrize(
    "auto_error",
    [
        "GraphQL: Auto merge is not allowed for this repository (enablePullRequestAutoMerge)",
        "GraphQL: Pull request is in clean status (enablePullRequestAutoMerge)",
    ],
)
def test_ship_install_pr_falls_back_from_auto_merge_and_pulls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, auto_error: str
) -> None:
    repo = make_repo(tmp_path)
    calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, 0, "A  AGENTS.md\n", "")
        if cmd[1] == "symbolic-ref":
            return subprocess.CompletedProcess(cmd, 0, "origin/main\n", "")
        if cmd[1:3] == ["pr", "create"]:
            return subprocess.CompletedProcess(cmd, 0, "https://github.com/org/repo/pull/15\n", "")
        if cmd[1:3] == ["pr", "merge"] and "--auto" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", auto_error)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)

    result = installer.ship_install_pr(repo, "autonomous", paths=["AGENTS.md"], repo_slug="org/repo")
    assert result == "merged harness PR: https://github.com/org/repo/pull/15"
    merge_calls = [c for c in calls if c[1:3] == ["pr", "merge"]]
    assert len(merge_calls) == 2
    assert "--auto" in merge_calls[0]
    assert "--auto" not in merge_calls[1]
    assert "--squash" in merge_calls[1] and "--delete-branch" in merge_calls[1]
    assert ["/usr/local/bin/agent-git", "switch", "main"] in calls
    assert ["/usr/local/bin/agent-git", "pull", "--ff-only", "--prune"] in calls


def test_ship_install_pr_does_not_fallback_on_unrelated_merge_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = make_repo(tmp_path)
    calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None

    def fake_run(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, 0, "A  AGENTS.md\n", "")
        if cmd[1:3] == ["pr", "create"]:
            return subprocess.CompletedProcess(cmd, 0, "https://github.com/org/repo/pull/16\n", "")
        if cmd[1:3] == ["pr", "merge"]:
            return subprocess.CompletedProcess(cmd, 1, "", "GraphQL: Merge conflict")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(installer.shutil, "which", fake_which)
    monkeypatch.setattr(installer.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="Merge conflict"):
        installer.ship_install_pr(repo, "autonomous", paths=["AGENTS.md"], repo_slug="org/repo")
    merge_calls = [c for c in calls if c[1:3] == ["pr", "merge"]]
    assert len(merge_calls) == 1
    assert "--auto" in merge_calls[0]


def test_pyproject_ruff_excludes_agency_and_workspace_dirs() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    excludes = set(data["tool"]["ruff"]["extend-exclude"])
    assert {".agency", ".worktrees", ".agents", ".ws"}.issubset(excludes)
    assert ".claude" not in excludes
