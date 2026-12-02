"""Tests for the Antigravity hooks adapter (agy_hooks.py and harness/core/hooks.json)."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
from datetime import UTC
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "harness"
AGY_HOOKS_PATH = HARNESS / "runtime" / "hooks.py"
HOOKS_JSON_PATH = HARNESS / "runtime" / "hooks.json"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("agy_hooks", AGY_HOOKS_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["agy_hooks"] = mod
    spec.loader.exec_module(mod)
    return mod


def _git(repo: Path, *args: str) -> str:
    env = os.environ | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    res = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True, env=env)
    return res.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(r, "add", ".")
    _git(r, "commit", "-qm", "init")
    _git(r, "update-ref", "refs/remotes/origin/main", "HEAD")
    (r / ".git" / "refs" / "remotes" / "origin" / "HEAD").write_text("ref: refs/remotes/origin/main\n")
    _git(r, "switch", "-qc", "agent/implementer/t-36-feature")
    (r / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(r, "commit", "-qam", "work")
    return r


# ------------------------------------------------------------------ compatibility & schema


def test_agy_hooks_parses_with_python39_syntax_and_is_stdlib_only() -> None:
    source = AGY_HOOKS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(AGY_HOOKS_PATH), feature_version=(3, 9))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= sys.stdlib_module_names


def test_hooks_json_schema_matches_antigravity_contract() -> None:
    assert HOOKS_JSON_PATH.is_file()
    raw = json.loads(HOOKS_JSON_PATH.read_text(encoding="utf-8"))
    assert isinstance(raw, dict) and raw
    assert "groundhog-agency" in raw
    group = raw["groundhog-agency"]
    assert isinstance(group, dict)
    assert group.get("enabled") is True

    # Matcher-based events: PreToolUse and PostToolUse
    pre_tool = group["PreToolUse"]
    assert isinstance(pre_tool, list) and len(pre_tool) == 3
    matchers = {entry["matcher"]: entry for entry in pre_tool}
    assert set(matchers) == {"run_command", "read_file", "edit_file|write_file"}
    write_entry = matchers["edit_file|write_file"]
    assert write_entry["hooks"][0]["command"] == "python3 -I ./hooks.py pretool-write"
    assert write_entry["hooks"][0]["timeout"] == 10
    for entry in pre_tool:
        assert isinstance(entry["hooks"], list) and entry["hooks"]
        for handler in entry["hooks"]:
            assert handler["type"] == "command"
            assert handler["command"].startswith("python3 -I ./hooks.py ")
            assert ".agents/hooks.py" not in handler["command"]
            assert ".claude/hooks/" not in handler["command"]
            assert isinstance(handler["timeout"], int) and handler["timeout"] > 0

    post_tool = group["PostToolUse"]
    assert isinstance(post_tool, list) and len(post_tool) == 2
    post_matchers = {entry["matcher"]: entry for entry in post_tool}
    assert set(post_matchers) == {"edit_file|write_file", "read_file"}
    assert post_matchers["edit_file|write_file"]["hooks"][0]["command"].endswith(" posttool")
    assert post_matchers["read_file"]["hooks"][0]["command"].endswith(" posttool-read")
    for entry in post_tool:
        assert isinstance(entry["hooks"], list) and entry["hooks"]
        for handler in entry["hooks"]:
            assert handler["type"] == "command"
            assert handler["command"].startswith("python3 -I ./hooks.py ")
            assert ".agents/hooks.py" not in handler["command"]
            assert ".claude/hooks/" not in handler["command"]
            assert isinstance(handler["timeout"], int) and handler["timeout"] > 0

    # Non-matcher lifecycle event: PreInvocation must be a flat array of command handlers
    pre_inv = group["PreInvocation"]
    assert isinstance(pre_inv, list) and len(pre_inv) == 1
    assert "matcher" not in pre_inv[0]
    assert "hooks" not in pre_inv[0]
    assert pre_inv[0]["type"] == "command"
    assert pre_inv[0]["command"].startswith("python3 -I ./hooks.py ")
    assert ".agents/hooks.py" not in pre_inv[0]["command"]
    assert ".claude/hooks/" not in pre_inv[0]["command"]
    assert isinstance(pre_inv[0]["timeout"], int) and pre_inv[0]["timeout"] > 0


def test_hooks_json_commands_resolve_from_agents_cwd(tmp_path: Path) -> None:
    agents_dir = tmp_path / ".agents"
    agents_dir.mkdir()
    runtime_dir = HARNESS / "runtime"
    tools_dir = HARNESS / "tools"
    shutil.copy2(HOOKS_JSON_PATH, agents_dir / "hooks.json")
    for script_name in ("hooks.py", "env.py"):
        shutil.copy2(runtime_dir / script_name, agents_dir / script_name)
    for script_name in ("guards.py", "gtq.py", "repomap.py"):
        shutil.copy2(tools_dir / script_name, agents_dir / script_name)
    raw = json.loads((agents_dir / "hooks.json").read_text(encoding="utf-8"))
    group = raw["groundhog-agency"]

    handlers: list[dict[str, Any]] = []
    for entry in group["PreToolUse"] + group["PostToolUse"]:
        handlers.extend(entry["hooks"])
    handlers.extend(group["PreInvocation"])

    for handler in handlers:
        parts = shlex.split(handler["command"])
        script_args = [tok for tok in parts[1:] if not tok.startswith("-")]
        assert script_args
        assert (agents_dir / script_args[0]).is_file(), f"missing {script_args[0]} relative to .agents/"

    payload = json.dumps(
        {
            "cwd": str(tmp_path),
            "workspacePaths": [str(tmp_path)],
            "toolCall": {"name": "read_file", "args": {"Path": "missing.py"}},
        }
    )
    read_cmd = next(e["hooks"][0]["command"] for e in group["PreToolUse"] if e["matcher"] == "read_file")
    proc = subprocess.run(
        read_cmd,
        shell=True,
        cwd=agents_dir,
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["decision"] == "allow"


# ------------------------------------------------------------------ PreToolUse: run_command


@pytest.mark.parametrize(
    "cmd",
    [
        "git push -u origin agent/implementer/t-36-feature",
        "agent-git push -u origin agent/implementer/t-36-feature",
        "gh pr merge 36 --squash",
        "agent-gh issue create --title x",
        "cat ~/.ssh/id_rsa",
        "printenv",
        "echo x > .github/workflows/ci.yml",
        "rm -rf .agents/hooks.py",
    ],
)
def test_pretool_command_enforces_subagent_guards(repo: Path, cmd: str) -> None:
    agy = _load()
    payload = {
        "hookEventName": "PreToolUse",
        "cwd": str(repo),
        "agentType": "implementer",
        "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
    }
    res = agy.handle_pretool_command(payload)
    assert res["decision"] == "deny"
    assert res.get("reason")


def test_pretool_command_allows_nested_template_paths_but_denies_root_protected(repo: Path) -> None:
    """Repo-relative command guard allows harness/ templates while blocking root protected paths."""
    agy = _load()
    allowed_cmds = [
        (
            "touch harness/.claude/hooks/workspace.py "
            "harness/.claude/hooks/ops.py install.py tests/test_workspace.py"
        ),
        f"cp /tmp/a.py {repo}/harness/.claude/hooks/workspace.py",
        "python3 -m pytest tests/test_agy_hooks.py",
    ]
    for cmd in allowed_cmds:
        res = agy.handle_pretool_command(
            {
                "hookEventName": "PreToolUse",
                "cwd": str(repo),
                "agentType": "implementer",
                "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
            }
        )
        assert res["decision"] == "allow", f"unexpectedly denied: {cmd} -> {res}"

    denied_cmds = [
        "rm -rf .agents/hooks.json",
        "rm -rf .agents/hooks.py",
        "cp foo harness/../.agents/hooks.json",
        "rm -rf .worktrees/t-1/.agents/hooks.json",
        "rm -rf .ws/t-1/.agents/hooks.json",
        f"cp foo {repo}/.agents/hooks.json",
        "cp foo /Users/someone/.agents/hooks.json",
        "python3 -c \"open('.agents/hooks.json', 'w').write('x')\"",
        "echo hi >.agents/x",
    ]
    for cmd in denied_cmds:
        res = agy.handle_pretool_command(
            {
                "hookEventName": "PreToolUse",
                "cwd": str(repo),
                "agentType": "implementer",
                "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
            }
        )
        assert res["decision"] == "deny", f"unexpectedly allowed: {cmd} -> {res}"


@pytest.mark.parametrize(
    "cmd",
    [
        "git switch -c agent/implementer/t-123-x",
        "agent-git switch main",
        "git checkout -- a.py",
        "agent-git add harness/.claude/hooks/gtq.py",
        "git commit -m 'msg'",
        "agent-git commit -m 'fix #123'",
        "git push -u origin feat",
        "agent-git branch -D old",
        "agent-git worktree add .worktrees/t-1",
        "git reset --hard",
        "git rebase main",
        "agent-git merge main",
        "git stash",
        "git cherry-pick abc123",
        "agent-git tag v1",
        "agent-git -C .ws/t-123 commit -m 'x'",
    ],
)
def test_pretool_command_denies_subagent_git_mutations(repo: Path, cmd: str) -> None:
    agy = _load()
    res = agy.handle_pretool_command(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(repo),
            "agentType": "implementer",
            "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
        }
    )
    assert res["decision"] == "deny", f"expected deny for {cmd}, got {res}"


@pytest.mark.parametrize(
    "cmd",
    [
        "git status",
        "agent-git status --short",
        "git diff",
        "agent-git diff --stat",
        "git log -n 5 --oneline",
        "agent-git show HEAD",
    ],
)
def test_pretool_command_allows_subagent_readonly_git(repo: Path, cmd: str) -> None:
    agy = _load()
    res = agy.handle_pretool_command(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(repo),
            "agentType": "reviewer",
            "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
        }
    )
    assert res["decision"] == "allow", f"expected allow for {cmd}, got {res}"


def test_pretool_command_main_session_allows_safe_push_denies_main_push(repo: Path) -> None:
    agy = _load()
    ok = agy.handle_pretool_command(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(repo),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "agent-git push -u origin agent/implementer/t-36-feature"},
            },
        }
    )
    assert ok == {"decision": "allow"}

    bad = agy.handle_pretool_command(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(repo),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git push origin main"}},
        }
    )
    assert bad["decision"] == "deny"


def test_pretool_command_main_session_honours_minus_c_for_push_diff_check(repo: Path, tmp_path: Path) -> None:
    agy = _load()

    # In the hook's current workspace (`repo`), `agent/foo-clean` touches a protected path
    # and `agent/foo-dirty` is clean — the exact inverse of `other`.
    _git(repo, "switch", "-qc", "agent/foo-clean", "main")
    (repo / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    (repo / ".github" / "workflows" / "local_bad.yml").write_text("bad\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "local protected change")
    _git(repo, "switch", "-qc", "agent/foo-dirty", "main")
    (repo / "local_ok.py").write_text("ok = True\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "local clean change")
    _git(repo, "switch", "-q", "main")

    # Separate target repo `other` where `agent/foo-clean` is safe and `agent/foo-dirty` touches CI.
    other_bare = tmp_path / "other-remote.git"
    other = tmp_path / "other-repo"
    _git(tmp_path, "init", "--bare", str(other_bare))
    _git(tmp_path, "clone", str(other_bare), str(other))
    _git(other, "config", "user.email", "test@example.com")
    _git(other, "config", "user.name", "Test")
    _git(other, "checkout", "-b", "main")
    (other / "README.md").write_text("other\n", encoding="utf-8")
    _git(other, "add", ".")
    _git(other, "commit", "-qm", "init")
    _git(other, "push", "-u", "origin", "main")

    _git(other, "switch", "-qc", "agent/foo-clean", "main")
    (other / "src.py").write_text("x = 1\n", encoding="utf-8")
    _git(other, "add", ".")
    _git(other, "commit", "-qm", "clean change")

    _git(other, "switch", "-qc", "agent/foo-dirty", "main")
    (other / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    (other / ".github" / "workflows" / "ci.yml").write_text("evil\n", encoding="utf-8")
    _git(other, "add", ".")
    _git(other, "commit", "-qm", "protected change")
    _git(other, "switch", "-q", "main")

    for flag in (f"-C {other}", f"-C{other}"):
        allow_res = agy.handle_pretool_command(
            {
                "hookEventName": "PreToolUse",
                "cwd": str(repo),
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": f"agent-git {flag} push -u origin agent/foo-clean"},
                },
            }
        )
        assert allow_res == {"decision": "allow"}

        deny_res = agy.handle_pretool_command(
            {
                "hookEventName": "PreToolUse",
                "cwd": str(repo),
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": f"agent-git {flag} push -u origin agent/foo-dirty"},
                },
            }
        )
        assert deny_res["decision"] == "deny"
        assert ".github/workflows/ci.yml" in str(deny_res["reason"])

    chained_allow = agy.handle_pretool_command(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(repo),
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": f"echo ok && agent-git -C {other} push -u origin agent/foo-clean"},
            },
        }
    )
    assert chained_allow == {"decision": "allow"}


def test_pretool_command_detects_antigravity_worktree_as_subagent(tmp_path: Path) -> None:
    agy = _load()
    wt = tmp_path / ".gemini" / "antigravity" / "worktrees" / "abc" / "subagent-Implementer-36"
    wt.mkdir(parents=True)
    res = agy.handle_pretool_command(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(wt),
            "toolCall": {"name": "run_command", "args": {"CommandLine": "agent-git push -u origin t-36"}},
        }
    )
    assert res["decision"] == "deny"


@pytest.mark.parametrize(
    "cmd",
    [
        "pytest",
        "pytest -q tests/test_agy_hooks.py",
        "uv run pytest -q",
        "python3 -m pytest -q",
        "make verify",
        "git diff",
        "git diff main...HEAD",
        "agent-git diff --stat",
        "git -C sub diff",
        "git status",
        "git status --short",
        "agent-git status",
        "ruff check .",
        "uv run ruff check .",
        "pyright",
        "uv run pyright src/",
        "ty check",
        "uv run ty check",
        "npm test",
        "git log -n 20 --oneline",
        "git show HEAD",
        "agent-git log -n 10",
        "agent-git show HEAD --stat",
    ],
)
def test_pretool_command_wraps_verbose_commands_via_overwrite(repo: Path, cmd: str) -> None:
    agy = _load()
    res = agy.handle_pretool_command(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(repo),
            "agentType": "implementer",
            "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
        }
    )
    assert res["decision"] == "allow"
    overwrite = res.get("overwrite")
    assert isinstance(overwrite, dict)
    rewritten = overwrite["CommandLine"]
    assert "trim.py -- " in rewritten
    assert rewritten.endswith(f"-- {cmd}")


@pytest.mark.parametrize(
    ("cmd", "agent_type"),
    [
        ("echo hello", "implementer"),
        ("ls -la", "implementer"),
        ("agency-trim -- pytest -q", "implementer"),
        ("python3 -I .agents/trim.py -- pytest -q", None),
        ("git diff | head -n 5", "implementer"),
        ("pytest -q && echo ok", "implementer"),
        ("ruff check . | head -n 10", "implementer"),
        ("git log > /tmp/log.txt", "implementer"),
        ("npm test && echo done", "implementer"),
    ],
)
def test_pretool_command_does_not_wrap_non_verbose_or_chained_commands(
    repo: Path, cmd: str, agent_type: str | None
) -> None:
    agy = _load()
    payload: dict[str, Any] = {
        "hookEventName": "PreToolUse",
        "cwd": str(repo),
        "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}},
    }
    if agent_type is not None:
        payload["agentType"] = agent_type
    res = agy.handle_pretool_command(payload)
    assert res == {"decision": "allow"}


def test_pretool_command_overwrite_preserves_command_key(repo: Path) -> None:
    agy = _load()
    res = agy.handle_pretool_command(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(repo),
            "toolCall": {"name": "run_command", "args": {"command": "git status"}},
        }
    )
    assert res["decision"] == "allow"
    assert "command" in res["overwrite"]
    assert res["overwrite"]["command"].endswith("trim.py -- git status")


def test_trim_script_ref_returns_resolved_path_across_cwds(repo: Path) -> None:
    agents_dir = repo / ".agents"
    agents_dir.mkdir(exist_ok=True)
    for src in (
        HARNESS / "runtime" / "hooks.py",
        HARNESS / "runtime" / "env.py",
        HARNESS / "tools" / "guards.py",
        HARNESS / "tools" / "gtq.py",
        HARNESS / "tools" / "repomap.py",
        HARNESS / "tools" / "trim.py",
    ):
        shutil.copy2(src, agents_dir / src.name)

    spec = importlib.util.spec_from_file_location("installed_hooks_trim_test", agents_dir / "hooks.py")
    assert spec and spec.loader
    installed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installed)

    expected_trim = (agents_dir / "trim.py").resolve()
    trim_ref = installed._trim_script_ref(repo)
    assert Path(trim_ref).is_absolute()
    assert Path(trim_ref) == expected_trim
    assert installed._trim_script_ref() == str(expected_trim)

    for work_dir in (repo / ".ws" / "t-193", repo / "nested" / "subdir"):
        work_dir.mkdir(parents=True, exist_ok=True)
        for base_payload in (
            {"cwd": str(work_dir), "workspacePaths": [str(repo)]},
            {"cwd": str(work_dir)},
        ):
            res = installed.handle_pretool_command(
                base_payload
                | {
                    "hookEventName": "PreToolUse",
                    "agentType": "implementer",
                    "toolCall": {"name": "run_command", "args": {"CommandLine": "git status --short"}},
                }
            )
            assert res["decision"] == "allow"
            rewritten = res["overwrite"]["CommandLine"]
            assert rewritten == f"python3 -I {shlex.quote(str(expected_trim))} -- git status --short"
            proc = subprocess.run(
                rewritten,
                shell=True,
                cwd=work_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, proc.stderr


# ------------------------------------------------------------------ PreToolUse: read_file


def _make_python_file(path: Path, n_funcs: int) -> Path:
    lines: list[str] = []
    for idx in range(n_funcs):
        lines.extend([f"def fn_{idx}(x: int) -> int:", "    y = x + 1", "    return y", ""])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_pretool_read_allows_small_files_without_bounds(tmp_path: Path) -> None:
    agy = _load()
    small = tmp_path / "small.py"
    small.write_text("".join(f"x_{i} = {i}\n" for i in range(250)), encoding="utf-8")

    res = agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "read_file", "args": {"Path": str(small)}},
        }
    )
    assert res == {"decision": "allow"}


def test_pretool_read_allows_large_files_when_bounded(tmp_path: Path) -> None:
    agy = _load()
    large = _make_python_file(tmp_path / "large.py", 70)  # 280 lines
    assert len(large.read_text().splitlines()) > 250

    res = agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {
                "name": "read_file",
                "args": {"Path": str(large), "StartLine": 1, "EndLine": 40},
            },
        }
    )
    assert res == {"decision": "allow"}

    res_start_only = agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "read_file", "args": {"Path": str(large), "StartLine": 251}},
        }
    )
    assert res_start_only == {"decision": "allow"}


def test_pretool_read_denies_large_file_when_startline_or_span_exceeds_limit(tmp_path: Path) -> None:
    agy = _load()
    large = _make_python_file(tmp_path / "large.py", 70)  # 281 lines
    line_count = len(large.read_text(encoding="utf-8").splitlines())
    assert line_count > agy.READ_LINE_LIMIT

    for args in (
        {"Path": "large.py", "StartLine": 1},
        {"Path": "large.py", "StartLine": 2},
        {"Path": "large.py", "startLine": 30},
        {"Path": "large.py", "StartLine": 1, "EndLine": 251},
        {"Path": "large.py", "StartLine": 10, "EndLine": 265},
        {"Path": "large.py", "EndLine": 260},
    ):
        res = agy.handle_pretool_read(
            {
                "hookEventName": "PreToolUse",
                "cwd": str(tmp_path),
                "conversationId": "conv-bypass",
                "toolCall": {"name": "read_file", "args": args},
            }
        )
        assert res["decision"] == "deny", f"expected deny for {args}"
        reason = str(res["reason"])
        assert str(line_count) in reason
        assert "StartLine" in reason and "EndLine" in reason
        assert "fn_0:1-3" in reason

    assert not (tmp_path / ".agency" / "reads-conv-bypass.json").exists()

    # Exact 250-line window and small-file over-end reads are still allowed.
    assert agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "read_file", "args": {"Path": "large.py", "StartLine": 1, "EndLine": 250}},
        }
    ) == {"decision": "allow"}
    small = tmp_path / "small.py"
    small.write_text("".join(f"x_{i} = {i}\n" for i in range(100)), encoding="utf-8")
    assert agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "read_file", "args": {"Path": "small.py", "StartLine": 1, "EndLine": 400}},
        }
    ) == {"decision": "allow"}


def test_pretool_read_denies_large_plain_text_without_symbols(tmp_path: Path) -> None:
    agy = _load()
    txt = tmp_path / "log.txt"
    txt.write_text("".join(f"line {i}\n" for i in range(260)), encoding="utf-8")
    res = agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "read_file", "args": {"Path": "log.txt"}},
        }
    )
    assert res["decision"] == "deny"
    assert "StartLine" in str(res["reason"]) and "260" in str(res["reason"])


def test_pretool_read_denies_large_unbounded_file_with_repomap_outline(tmp_path: Path) -> None:
    agy = _load()
    _make_python_file(tmp_path / "large.py", 70)  # 280 lines

    res = agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "read_file", "args": {"Path": "large.py"}},
        }
    )
    assert res["decision"] == "deny"
    reason = str(res["reason"])
    assert "280" in reason
    assert "StartLine" in reason and "EndLine" in reason
    assert "fn_0:1-3" in reason


def test_pretool_read_denies_credential_paths(tmp_path: Path) -> None:
    agy = _load()
    res = agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "read_file", "args": {"Path": "~/.ssh/id_rsa"}},
        }
    )
    assert res["decision"] == "deny"


def test_pretool_read_denies_duplicate_full_file_and_isolates_conversations(tmp_path: Path) -> None:
    agy = _load()
    small = tmp_path / "small.py"
    small.write_text("".join(f"x_{i} = {i}\n" for i in range(40)), encoding="utf-8")

    payload_a = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-a",
        "toolCall": {"name": "read_file", "args": {"Path": "small.py"}},
    }
    assert agy.handle_pretool_read(payload_a) == {"decision": "allow"}

    state_file = tmp_path / ".agency" / "reads-conv-a.json"
    assert not state_file.exists()

    post_a = payload_a | {"hookEventName": "PostToolUse"}
    assert agy.handle_posttool_read(post_a) == {}
    assert state_file.is_file()
    saved = json.loads(state_file.read_text(encoding="utf-8"))
    records = saved["records"]
    assert len(records) == 1
    assert records[0]["resolved_path"] == "small.py"
    assert str(tmp_path) not in state_file.read_text(encoding="utf-8")
    assert records[0]["start_line"] == 1
    assert records[0]["end_line"] is None
    assert records[0]["mtime_ns"] == small.stat().st_mtime_ns

    # Exact duplicate full-file read in same conversation is denied.
    dup = agy.handle_pretool_read(payload_a)
    assert dup["decision"] == "deny"
    assert "already read" in str(dup["reason"]).lower()
    assert "lines" in str(dup["reason"]).lower()

    # Different conversation is allowed to read the same file.
    payload_b = payload_a | {"conversationId": "conv-b"}
    assert agy.handle_pretool_read(payload_b) == {"decision": "allow"}


def test_read_dedup_hashes_external_paths_and_matches_legacy_absolute_records(tmp_path: Path) -> None:
    agy = _load()
    repo = tmp_path / "repo"
    repo.mkdir()
    outside_dir = tmp_path / "secret-user-dir"
    outside_dir.mkdir()
    ext_file = outside_dir / "notes.md"
    ext_file.write_text("hello\nworld\n", encoding="utf-8")

    payload = {
        "hookEventName": "PostToolUse",
        "cwd": str(repo),
        "conversationId": "conv-ext",
        "toolCall": {"name": "read_file", "args": {"Path": str(ext_file)}},
    }
    assert agy.handle_posttool_read(payload) == {}
    state_file = repo / ".agency" / "reads-conv-ext.json"
    raw_text = state_file.read_text(encoding="utf-8")
    assert str(tmp_path) not in raw_text
    assert "secret-user-dir" not in raw_text
    saved = json.loads(raw_text)
    assert saved["records"][0]["resolved_path"].startswith("ext:")
    assert saved["records"][0]["resolved_path"].endswith(":notes.md")

    # Duplicate read of the external file is still denied.
    pre_payload = payload | {"hookEventName": "PreToolUse"}
    assert agy.handle_pretool_read(pre_payload)["decision"] == "deny"

    # Legacy absolute-path records written by older versions still match on lookup.
    inside = repo / "legacy.py"
    inside.write_text("a = 1\n", encoding="utf-8")
    legacy_state = repo / ".agency" / "reads-conv-legacy.json"
    legacy_state.write_text(
        json.dumps(
            {
                "records": [
                    {
                        "resolved_path": str(inside.resolve()),
                        "start_line": 1,
                        "end_line": None,
                        "mtime_ns": inside.stat().st_mtime_ns,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    legacy_pre = {
        "hookEventName": "PreToolUse",
        "cwd": str(repo),
        "conversationId": "conv-legacy",
        "toolCall": {"name": "read_file", "args": {"Path": "legacy.py"}},
    }
    assert agy.handle_pretool_read(legacy_pre)["decision"] == "deny"


def test_pretool_read_denies_covered_subrange_and_merged_ranges(tmp_path: Path) -> None:
    agy = _load()
    large = _make_python_file(tmp_path / "large.py", 70)  # 280 lines

    def _payload(
        event: str, path: str | Path, start: int | None = None, end: int | None = None
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"Path": str(path)}
        if start is not None:
            args["StartLine"] = start
        if end is not None:
            args["EndLine"] = end
        return {
            "hookEventName": event,
            "cwd": str(tmp_path),
            "conversationId": "conv-sub",
            "toolCall": {"name": "read_file", "args": args},
        }

    assert agy.handle_pretool_read(_payload("PreToolUse", "large.py", 1, 50)) == {"decision": "allow"}
    assert agy.handle_posttool_read(_payload("PostToolUse", "large.py", 1, 50)) == {}
    assert agy.handle_pretool_read(_payload("PreToolUse", "large.py", 51, 100)) == {"decision": "allow"}
    assert agy.handle_posttool_read(_payload("PostToolUse", "large.py", 51, 100)) == {}

    # Covered sub-range across merged [1, 100] via resolved absolute path is denied.
    sub = agy.handle_pretool_read(_payload("PreToolUse", large.resolve(), 25, 75))
    assert sub["decision"] == "deny"
    assert "already read" in str(sub["reason"]).lower()
    assert "25-75" in str(sub["reason"])

    # Full-file read on a small file also covers bounded sub-ranges.
    small = tmp_path / "small.py"
    small.write_text("".join(f"line_{i}\n" for i in range(30)), encoding="utf-8")
    assert agy.handle_pretool_read(_payload("PreToolUse", "small.py")) == {"decision": "allow"}
    assert agy.handle_posttool_read(_payload("PostToolUse", "small.py")) == {}
    sub_small = agy.handle_pretool_read(_payload("PreToolUse", "small.py", 5, 15))
    assert sub_small["decision"] == "deny"
    assert "already read" in str(sub_small["reason"]).lower()


def test_pretool_read_allows_uncovered_range_and_does_not_record_line_limit_denials(tmp_path: Path) -> None:
    agy = _load()
    _make_python_file(tmp_path / "large.py", 70)  # 280 lines

    # Line-limit denial on unbounded large file must not record it as read.
    unbounded = agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "conversationId": "conv-uncov",
            "toolCall": {"name": "read_file", "args": {"Path": "large.py"}},
        }
    )
    assert unbounded["decision"] == "deny"
    assert not (tmp_path / ".agency" / "reads-conv-uncov.json").exists()

    def _payload(event: str, start: int, end: int) -> dict[str, Any]:
        return {
            "hookEventName": event,
            "cwd": str(tmp_path),
            "conversationId": "conv-uncov",
            "toolCall": {
                "name": "read_file",
                "args": {"Path": "large.py", "StartLine": start, "EndLine": end},
            },
        }

    assert agy.handle_pretool_read(_payload("PreToolUse", 1, 50)) == {"decision": "allow"}
    assert agy.handle_posttool_read(_payload("PostToolUse", 1, 50)) == {}
    # Partially overlapping range with uncovered lines [51, 100] is allowed and merges.
    assert agy.handle_pretool_read(_payload("PreToolUse", 40, 100)) == {"decision": "allow"}
    assert agy.handle_posttool_read(_payload("PostToolUse", 40, 100)) == {}
    # Disjoint uncovered range is allowed.
    assert agy.handle_pretool_read(_payload("PreToolUse", 150, 200)) == {"decision": "allow"}
    assert agy.handle_posttool_read(_payload("PostToolUse", 150, 200)) == {}
    # Now [10, 90] is covered by the merged [1, 100] range and denied.
    assert agy.handle_pretool_read(_payload("PreToolUse", 10, 90))["decision"] == "deny"


def test_pretool_read_allows_reread_after_mtime_change_and_updates_state(tmp_path: Path) -> None:
    agy = _load()
    target = tmp_path / "mod.py"
    target.write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    os.utime(target, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))

    pre_payload = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-edit",
        "toolCall": {"name": "read_file", "args": {"Path": str(target), "StartLine": 1, "EndLine": 3}},
    }
    post_payload = pre_payload | {"hookEventName": "PostToolUse"}
    assert agy.handle_pretool_read(pre_payload) == {"decision": "allow"}
    assert agy.handle_posttool_read(post_payload) == {}
    assert agy.handle_pretool_read(pre_payload)["decision"] == "deny"

    # Simulate file edit changing mtime_ns.
    target.write_text("a = 1\nb = 20\nc = 3\n", encoding="utf-8")
    new_mtime = 1_700_000_001_000_000_000
    os.utime(target, ns=(new_mtime, new_mtime))

    assert agy.handle_pretool_read(pre_payload) == {"decision": "allow"}
    assert agy.handle_posttool_read(post_payload) == {}
    saved = json.loads((tmp_path / ".agency" / "reads-conv-edit.json").read_text(encoding="utf-8"))
    assert len(saved["records"]) == 1
    assert saved["records"][0]["mtime_ns"] == new_mtime
    # Second read at the new mtime_ns is denied again.
    assert agy.handle_pretool_read(pre_payload)["decision"] == "deny"


def test_pretool_read_fails_open_on_missing_file_stat_error_or_unwritable_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()

    # Missing file -> allow on pretool, {} on posttool.
    missing_payload = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-failopen",
        "toolCall": {"name": "read_file", "args": {"Path": "missing.py"}},
    }
    assert agy.handle_pretool_read(missing_payload) == {"decision": "allow"}
    assert agy.handle_posttool_read(missing_payload | {"hookEventName": "PostToolUse"}) == {}
    assert agy.handle_pretool_read(missing_payload) == {"decision": "allow"}

    # Non-regular file (directory) & invalid line bounds -> fail open returning {}.
    subdir = tmp_path / "subdir"
    subdir.mkdir()
    dir_payload = {
        "hookEventName": "PostToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-failopen",
        "toolCall": {"name": "read_file", "args": {"Path": str(subdir)}},
    }
    assert agy.handle_posttool_read(dir_payload) == {}

    # stat() failure -> allow / {}.
    existing = tmp_path / "app.py"
    existing.write_text("x = 1\n", encoding="utf-8")
    invalid_bounds_payload = {
        "hookEventName": "PostToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-failopen",
        "toolCall": {"name": "read_file", "args": {"Path": str(existing), "StartLine": 10, "EndLine": 5}},
    }
    assert agy.handle_posttool_read(invalid_bounds_payload) == {}
    assert not (tmp_path / ".agency" / "reads-conv-failopen.json").exists()

    orig_stat = Path.stat

    def flaky_stat(self: Path, *args: Any, **kwargs: Any) -> os.stat_result:
        if self.name == "app.py":
            raise OSError("stat failed")
        return orig_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", flaky_stat)
    existing_payload = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-failopen",
        "toolCall": {"name": "read_file", "args": {"Path": str(existing)}},
    }
    assert agy.handle_pretool_read(existing_payload) == {"decision": "allow"}
    assert agy.handle_posttool_read(existing_payload | {"hookEventName": "PostToolUse"}) == {}
    monkeypatch.undo()

    # State write failure -> fail open (both via _save_guard_state failure and symlinked .agency).
    monkeypatch.setattr(agy, "_save_guard_state", lambda *_a, **_kw: False)
    assert agy.handle_pretool_read(existing_payload) == {"decision": "allow"}
    assert agy.handle_posttool_read(existing_payload | {"hookEventName": "PostToolUse"}) == {}
    assert agy.handle_pretool_read(existing_payload) == {"decision": "allow"}
    monkeypatch.undo()

    sym_proj = tmp_path / "sym_proj"
    sym_proj.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (sym_proj / ".agency").symlink_to(outside)
    sym_file = sym_proj / "app.py"
    sym_file.write_text("x = 1\n", encoding="utf-8")
    sym_payload = {
        "hookEventName": "PreToolUse",
        "cwd": str(sym_proj),
        "conversationId": "conv-failopen",
        "toolCall": {"name": "read_file", "args": {"Path": str(sym_file)}},
    }
    assert agy.handle_pretool_read(sym_payload) == {"decision": "allow"}
    assert agy.handle_posttool_read(sym_payload | {"hookEventName": "PostToolUse"}) == {}
    assert agy.handle_pretool_read(sym_payload) == {"decision": "allow"}


def test_pretool_read_caps_and_prunes_recorded_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agy = _load()
    monkeypatch.setattr(agy, "_MAX_READ_RECORDS", 3)

    for idx in range(5):
        f = tmp_path / f"f{idx}.py"
        f.write_text(f"x = {idx}\n", encoding="utf-8")
        pre_payload = {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "conversationId": "conv-cap",
            "toolCall": {"name": "read_file", "args": {"Path": str(f)}},
        }
        assert agy.handle_pretool_read(pre_payload) == {"decision": "allow"}
        assert agy.handle_posttool_read(pre_payload | {"hookEventName": "PostToolUse"}) == {}

    saved = json.loads((tmp_path / ".agency" / "reads-conv-cap.json").read_text(encoding="utf-8"))
    records = saved["records"]
    assert len(records) == 3
    assert [Path(r["resolved_path"]).name for r in records] == ["f2.py", "f3.py", "f4.py"]


# ------------------------------------------------------------------ PostToolUse: edit_file|write_file


def test_posttool_ignores_non_python_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agy = _load()
    md = tmp_path / "notes.md"
    md.write_text("# Notes\n", encoding="utf-8")

    called = False

    def fail_if_called(*args: Any, **kwargs: Any) -> Any:
        nonlocal called
        called = True
        raise AssertionError("ruff should not run on non-py files")

    monkeypatch.setattr(agy.subprocess, "run", fail_if_called)
    res = agy.handle_posttool(
        {
            "hookEventName": "PostToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "write_file", "args": {"Path": str(md)}},
        }
    )
    assert res == {}
    assert not called


def test_posttool_returns_empty_when_ruff_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    py = tmp_path / "mod.py"
    py.write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(agy.shutil, "which", lambda _name: None)

    res = agy.handle_posttool(
        {
            "hookEventName": "PostToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "edit_file", "args": {"Path": str(py)}},
        }
    )
    assert res == {}


def test_posttool_runs_ruff_check_fix_and_format_and_returns_empty_when_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    py = tmp_path / "mod.py"
    py.write_text("x=1\n", encoding="utf-8")
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(agy.shutil, "which", lambda name: "/usr/bin/ruff" if name == "ruff" else None)
    monkeypatch.setattr(agy.subprocess, "run", fake_run)

    res = agy.handle_posttool(
        {
            "hookEventName": "PostToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "edit_file", "args": {"Path": str(py)}},
        }
    )
    assert res == {}
    assert calls == [
        ["/usr/bin/ruff", "check", "--fix", str(py)],
        ["/usr/bin/ruff", "format", str(py)],
    ]


def test_posttool_reports_unfixable_ruff_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agy = _load()
    py = tmp_path / "broken.py"
    py.write_text("print(unknown_var)\n", encoding="utf-8")

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if cmd[1] == "check":
            return subprocess.CompletedProcess(
                cmd, 1, stdout="broken.py:1:7: F821 Undefined name `unknown_var`\n", stderr=""
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(agy.shutil, "which", lambda name: "/usr/bin/ruff" if name == "ruff" else None)
    monkeypatch.setattr(agy.subprocess, "run", fake_run)

    res = agy.handle_posttool(
        {
            "hookEventName": "PostToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "write_file", "args": {"Path": str(py)}},
        }
    )
    hook_out = res["hookSpecificOutput"]
    assert isinstance(hook_out, dict)
    assert hook_out["hookEventName"] == "PostToolUse"
    assert "F821" in hook_out["additionalContext"]


# ------------------------------------------------------------------ PreInvocation: circuit breaker


def test_preinvocation_warns_and_breaks_per_ticket(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agy = _load()
    monkeypatch.setenv("AGY_TURN_WARN", "3")
    monkeypatch.setenv("AGY_TURN_STOP", "5")

    payload = {"hookEventName": "PreInvocation", "cwd": str(repo), "conversationId": "conv-1"}

    assert agy.handle_preinvocation(payload) == {"decision": "allow"}  # turn 1
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}  # turn 2

    warn = agy.handle_preinvocation(payload)  # turn 3 -> warn
    assert warn["decision"] == "allow"
    assert "3/5" in str(warn.get("systemMessage", ""))
    assert "3/5" in str(warn["hookSpecificOutput"]["additionalContext"])

    warn2 = agy.handle_preinvocation(payload)  # turn 4 -> warn
    assert warn2["decision"] == "allow"

    stop = agy.handle_preinvocation(payload)  # turn 5 -> stop cleanly
    assert stop["decision"] == "deny"
    assert "5/5" in str(stop["reason"])
    assert "t-36" in str(stop["reason"])

    # Switching to another ticket branch uses an independent turn counter.
    _git(repo, "switch", "-qc", "agent/implementer/t-37-other")
    other = agy.handle_preinvocation(payload)
    assert other == {"decision": "allow"}


def test_preinvocation_falls_back_to_conversation_and_recovers_corrupt_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    monkeypatch.setenv("AGY_TURN_WARN", "2")
    monkeypatch.setenv("AGY_TURN_STOP", "3")
    agency = tmp_path / ".agency"
    agency.mkdir()
    (agency / "turns-conv-c1.json").write_text("{corrupt", encoding="utf-8")

    p1 = {"hookEventName": "PreInvocation", "cwd": str(tmp_path), "conversationId": "c1"}
    p2 = {"hookEventName": "PreInvocation", "cwd": str(tmp_path), "conversationId": "c2"}
    assert agy.handle_preinvocation(p1) == {"decision": "allow"}
    assert agy.handle_preinvocation(p2) == {"decision": "allow"}
    warn = agy.handle_preinvocation(p1)
    assert warn["decision"] == "allow" and "2/3" in str(warn.get("systemMessage", ""))
    stop = agy.handle_preinvocation(p1)
    assert stop["decision"] == "deny" and "3/3" in str(stop["reason"])


def test_cli_isolated_mode_and_fail_closed_on_bad_json(repo: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-I", str(AGY_HOOKS_PATH), "pretool-command"],
        input="{not valid json",
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert out["decision"] == "deny"

    read_proc = subprocess.run(
        [sys.executable, "-I", str(AGY_HOOKS_PATH), "pretool"],
        input=json.dumps({"toolCall": {"name": "read_file", "args": {"Path": "app.py"}}}),
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert read_proc.returncode == 0
    assert json.loads(read_proc.stdout) == {"decision": "allow"}

    post_proc = subprocess.run(
        [sys.executable, "-I", str(AGY_HOOKS_PATH), "posttool"],
        input=json.dumps({"toolCall": {"name": "write_file", "args": {"Path": "README.md"}}}),
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert post_proc.returncode == 0
    assert json.loads(post_proc.stdout) == {}

    post_read_proc = subprocess.run(
        [sys.executable, "-I", str(AGY_HOOKS_PATH), "posttool-read"],
        input=json.dumps({"toolCall": {"name": "read_file", "args": {"Path": "app.py"}}}),
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert post_read_proc.returncode == 0
    assert json.loads(post_read_proc.stdout) == {}

    post_read_bad = subprocess.run(
        [sys.executable, "-I", str(AGY_HOOKS_PATH), "posttool-read"],
        input="{not valid json",
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert post_read_bad.returncode == 0
    assert json.loads(post_read_bad.stdout) == {}

    inv_proc = subprocess.run(
        [sys.executable, "-I", str(AGY_HOOKS_PATH), "preinvocation"],
        input=json.dumps({"conversationId": "cli-test"}),
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert inv_proc.returncode == 0
    assert json.loads(inv_proc.stdout) == {"decision": "allow"}


# ------------------------------------------------------------------ PreInvocation: transcript guards


def _write_transcript(path: Path, entries: list[dict[str, Any] | str]) -> Path:
    lines = [e if isinstance(e, str) else json.dumps(e) for e in entries]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path


def _iso_ago(now: float, seconds_ago: float) -> str:
    from datetime import datetime

    return datetime.fromtimestamp(now - seconds_ago, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_read_latest_planner_response_parses_latest_and_fails_open(tmp_path: Path) -> None:
    agy = _load()

    assert agy.read_latest_planner_response(None) == {}
    assert agy.read_latest_planner_response("") == {}
    assert agy.read_latest_planner_response(tmp_path / "missing.jsonl") == {}
    assert agy.read_latest_planner_response(tmp_path) == {}

    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    assert agy.read_latest_planner_response(empty) == {}

    bad = tmp_path / "bad.jsonl"
    bad.write_text('{corrupt\n[1,2,3]\n{"type":"GENERIC"}\n', encoding="utf-8")
    assert agy.read_latest_planner_response(bad) == {}

    tr = _write_transcript(
        tmp_path / "transcript.jsonl",
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-01T08:00:00Z",
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 1000,
                "cache_read_tokens": 2000,
            },
            {
                "step_index": 4,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-01T08:01:00Z",
                "model": "gemini-4-hydrogen-high",
                "input_tokens": 2500,
                "cache_read_tokens": 90000,
            },
            {"step_index": 5, "type": "GENERIC", "content": "tool output"},
            "{partial trailing line",
        ],
    )
    info = agy.read_latest_planner_response(tr)
    assert info["tokens"] == 92500
    assert info["input_tokens"] == 2500
    assert info["cache_read_tokens"] == 90000
    assert info["created_at"] == "2026-12-01T08:01:00Z"
    assert info["model"] == "gemini-4-hydrogen-high"
    assert info["step_index"] == 4


def test_read_latest_planner_response_tail_window_and_null_tokens(tmp_path: Path) -> None:
    agy = _load()
    padding = "x" * 600
    tr = _write_transcript(
        tmp_path / "big.jsonl",
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-01T08:00:00Z",
                "model": "old-model",
                "input_tokens": 999,
                "cache_read_tokens": 999,
            },
            {"step_index": 2, "type": "GENERIC", "content": padding},
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": "not-a-timestamp",
                "model": "new-model",
                "input_tokens": None,
                "cache_read_tokens": True,
            },
        ],
    )
    info = agy.read_latest_planner_response(tr, max_bytes=400)
    assert info["step_index"] == 3
    assert info["model"] == "new-model"
    assert info["tokens"] == 0
    assert info["created_ts"] == 0.0


def test_preinvocation_context_ceiling_warns_once_and_hard_halts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    assert agy.DEFAULT_CTX_HALT_MODE == "handoff"
    assert agy.DEFAULT_CTX_HANDOFF_GRACE_TURNS == 3
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)

    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 2,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 10),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 5_000,
                "cache_read_tokens": 114_999,
            }
        ],
    )
    payload = {
        "hookEventName": "PreInvocation",
        "cwd": str(tmp_path),
        "conversationId": "conv-ctx",
        "transcriptPath": str(tr),
        "modelName": "gemini-4-hydrogen-medium",
    }
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # Cross 120_000 -> warn once via injected systemMessage advising /handoff.
    _write_transcript(
        tr,
        [
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 10),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 5_000,
                "cache_read_tokens": 115_000,
            }
        ],
    )
    warn = agy.handle_preinvocation(payload)
    assert warn.get("terminationBehavior", "") == ""
    steps = warn.get("injectSteps")
    assert isinstance(steps, list) and len(steps) == 1
    sys_msg = steps[0]["systemMessage"]["systemMessage"]
    assert "/handoff" in sys_msg
    assert "STATUS.md" in sys_msg
    assert "agency-ops handoff" in sys_msg
    assert "python3 -I .agents/ops.py handoff" in sys_msg
    assert "run /handoff" not in sys_msg.lower()

    # Second call in same conversation does not re-warn.
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # Different conversation still gets warned once.
    other_warn = agy.handle_preinvocation(payload | {"conversationId": "conv-ctx-2"})
    assert "/handoff" in other_warn["injectSteps"][0]["systemMessage"]["systemMessage"]

    # Explicit legacy terminate mode hard-halts every time via terminationBehavior: terminate + errorMessage.
    monkeypatch.setenv("AGENCY_CTX_HALT_MODE", "terminate")
    _write_transcript(
        tr,
        [
            {
                "step_index": 4,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 10),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 10_000,
                "cache_read_tokens": 170_000,
            }
        ],
    )
    for _ in range(2):
        halt = agy.handle_preinvocation(payload)
        assert halt.get("terminationBehavior") == "terminate"
        err_msg = halt["injectSteps"][0]["errorMessage"]["userMessage"]
        assert "/handoff" in err_msg and "STATUS.md" in err_msg


def test_preinvocation_context_ceiling_auto_handoff_and_grace_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)

    # Cross 180_000 in default mode -> invisible auto-handoff flow (never terminates or emits errorMessage).
    # Also include stale timestamp + different modelName to verify early return suppresses them.
    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 4,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 500),
                "model": "gemini-4-hydrogen-high",
                "input_tokens": 10_000,
                "cache_read_tokens": 170_000,
            }
        ],
    )
    payload = {
        "hookEventName": "PreInvocation",
        "cwd": str(tmp_path),
        "conversationId": "conv-handoff",
        "transcriptPath": str(tr),
        "modelName": "gemini-4-hydrogen-medium",
    }
    first_handoff = agy.handle_preinvocation(payload)
    assert first_handoff.get("terminationBehavior") == ""
    assert len(first_handoff["injectSteps"]) == 1
    assert "errorMessage" not in first_handoff["injectSteps"][0]
    handoff_msg = first_handoff["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "/handoff" in handoff_msg
    assert "STATUS.md" in handoff_msg
    assert "agency-ops handoff" in handoff_msg
    assert "python3 -I .agents/ops.py handoff" in handoff_msg

    # Subsequent turns within grace window (default 3: turns 1 and 2) silently allow.
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # Past grace window (handoff_turns >= 3) -> re-inject non-locking reminder, still never terminate.
    for _ in range(2):
        overdue = agy.handle_preinvocation(payload)
        assert overdue.get("terminationBehavior") == ""
        assert len(overdue["injectSteps"]) == 1
        assert "errorMessage" not in overdue["injectSteps"][0]
        overdue_msg = overdue["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "grace" in overdue_msg.lower()
        assert "STATUS.md" in overdue_msg
        assert "agency-ops handoff" in overdue_msg

    # Marking ctx_handoff_completed in guard state suppresses further handoff prompts.
    state_path = tmp_path / ".agency" / "guards-conv-handoff.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["ctx_warned"] is True
    assert state["ctx_handoff_turns"] == 5
    state["ctx_handoff_completed"] = True
    state_path.write_text(json.dumps(state), encoding="utf-8")
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}


def test_preinvocation_skips_context_and_auto_handoff_for_subagents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Subagents skip cold-resume and auto-handoff prompts while enforcing wrap-up guards."""
    agy = _load()
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)

    # Stale transcript below ctx_warn (90k > 80k idle threshold): main session receives cold-resume
    # /handoff warning, whereas all subagent identification paths skip cold-resume context-reset.
    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 500),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 5_000,
                "cache_read_tokens": 85_000,
            }
        ],
    )
    wt = tmp_path / ".worktrees" / "t-105"
    wt.mkdir(parents=True)
    ws = tmp_path / ".ws" / "t-193"
    ws.mkdir(parents=True)
    subagent_payloads: list[dict[str, Any]] = [
        {
            "hookEventName": "PreInvocation",
            "cwd": str(tmp_path),
            "conversationId": "sub-skip-1",
            "transcriptPath": str(tr),
            "modelName": "gemini-4-hydrogen-medium",
            "agentType": "implementer",
        },
        {
            "hookEventName": "PreInvocation",
            "cwd": str(tmp_path),
            "conversationId": "sub-skip-2",
            "transcriptPath": str(tr),
            "modelName": "gemini-4-hydrogen-medium",
            "isSubagent": True,
        },
        {
            "hookEventName": "PreInvocation",
            "cwd": str(wt),
            "conversationId": "sub-skip-3",
            "transcriptPath": str(tr),
            "modelName": "gemini-4-hydrogen-medium",
        },
        {
            "hookEventName": "PreInvocation",
            "cwd": str(ws),
            "conversationId": "sub-skip-4",
            "transcriptPath": str(tr),
            "modelName": "gemini-4-hydrogen-medium",
        },
    ]

    main_res = agy.handle_preinvocation(
        {
            "hookEventName": "PreInvocation",
            "cwd": str(tmp_path),
            "conversationId": "main-cold-check",
            "transcriptPath": str(tr),
            "modelName": "gemini-4-hydrogen-medium",
        }
    )
    assert "STATUS.md" in main_res["injectSteps"][0]["systemMessage"]["systemMessage"]

    for payload in subagent_payloads:
        assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # Model switch guard still applies to subagents (without injecting handoff).
    switched = agy.handle_preinvocation(subagent_payloads[0] | {"modelName": "claude-sonnet-5-5"})
    assert switched.get("terminationBehavior") == ""
    msg = switched["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "pinned" in msg.lower()
    assert "STATUS.md" not in msg and "agency-ops handoff" not in msg and "/handoff" not in msg

    # Even at >=180k in default or terminate mode, subagents skip auto-handoff prompts.
    _write_transcript(
        tr,
        [
            {
                "step_index": 4,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 500),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 10_000,
                "cache_read_tokens": 175_000,
            }
        ],
    )
    default_halt = agy.handle_preinvocation(subagent_payloads[1])
    default_msg = default_halt["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "STATUS.md" not in default_msg
    assert "agency-ops handoff" not in default_msg
    assert "/handoff" not in default_msg

    monkeypatch.setenv("AGENCY_CTX_HALT_MODE", "terminate")
    term_halt = agy.handle_preinvocation(subagent_payloads[2])
    assert term_halt.get("terminationBehavior") == "terminate"
    term_msg = term_halt["injectSteps"][0]["errorMessage"]["userMessage"]
    assert "STATUS.md" not in term_msg
    assert "agency-ops handoff" not in term_msg
    assert "/handoff" not in term_msg


def test_preinvocation_enforces_context_guards_without_handoff_for_subagents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)

    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 500),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 5_000,
                "cache_read_tokens": 115_000,
            }
        ],
    )

    wt = tmp_path / ".worktrees" / "t-105"
    wt.mkdir(parents=True)
    ws = tmp_path / ".ws" / "t-193"
    ws.mkdir(parents=True)
    subagent_payloads: list[dict[str, Any]] = [
        {
            "hookEventName": "PreInvocation",
            "cwd": str(tmp_path),
            "conversationId": "sub-conv-1",
            "transcriptPath": str(tr),
            "modelName": "gemini-4-hydrogen-medium",
            "agentType": "implementer",
        },
        {
            "hookEventName": "PreInvocation",
            "cwd": str(tmp_path),
            "conversationId": "sub-conv-2",
            "transcriptPath": str(tr),
            "modelName": "gemini-4-hydrogen-medium",
            "isSubagent": True,
        },
        {
            "hookEventName": "PreInvocation",
            "cwd": str(wt),
            "conversationId": "sub-conv-3",
            "transcriptPath": str(tr),
            "modelName": "gemini-4-hydrogen-medium",
        },
        {
            "hookEventName": "PreInvocation",
            "cwd": str(ws),
            "conversationId": "sub-conv-4",
            "transcriptPath": str(tr),
            "modelName": "gemini-4-hydrogen-medium",
        },
    ]

    # At 120k, all subagent identification paths receive a single subagent wrap-up warning
    # (and cold-resume is still skipped despite stale timestamp).
    for payload in subagent_payloads:
        warn = agy.handle_preinvocation(payload)
        assert warn.get("terminationBehavior") == ""
        steps = warn.get("injectSteps")
        assert isinstance(steps, list) and len(steps) == 1
        msg = steps[0]["systemMessage"]["systemMessage"]
        assert "120,000" in msg
        assert "return" in msg.lower() or "wrap up" in msg.lower()
        assert "STATUS.md" not in msg
        assert "agency-ops handoff" not in msg
        assert "/handoff" not in msg
        assert "cold-cache" not in msg.lower()
        # Second call in same conversation does not re-warn.
        assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # At 180k in default mode, subagents receive a wrap-up/return prompt, grace window, then overdue reminder.
    _write_transcript(
        tr,
        [
            {
                "step_index": 4,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 500),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 10_000,
                "cache_read_tokens": 170_000,
            }
        ],
    )
    halt_warn = agy.handle_preinvocation(subagent_payloads[0])
    assert halt_warn.get("terminationBehavior") == ""
    assert len(halt_warn["injectSteps"]) == 1
    assert "errorMessage" not in halt_warn["injectSteps"][0]
    halt_msg = halt_warn["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "180,000" in halt_msg
    assert "return" in halt_msg.lower()
    assert "STATUS.md" not in halt_msg
    assert "agency-ops handoff" not in halt_msg
    assert "/handoff" not in halt_msg

    # Grace turns (default 3: turns 1 and 2) silently allow, then turn 3 emits overdue wrap-up reminder.
    assert agy.handle_preinvocation(subagent_payloads[0]) == {"decision": "allow"}
    assert agy.handle_preinvocation(subagent_payloads[0]) == {"decision": "allow"}
    overdue = agy.handle_preinvocation(subagent_payloads[0])
    assert overdue.get("terminationBehavior") == ""
    overdue_msg = overdue["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "grace" in overdue_msg.lower()
    assert "return" in overdue_msg.lower()
    assert "STATUS.md" not in overdue_msg
    assert "agency-ops handoff" not in overdue_msg
    assert "/handoff" not in overdue_msg

    # In terminate mode at >=180k, subagent terminates with a subagent-appropriate message.
    monkeypatch.setenv("AGENCY_CTX_HALT_MODE", "terminate")
    term = agy.handle_preinvocation(subagent_payloads[1])
    assert term.get("terminationBehavior") == "terminate"
    err_msg = term["injectSteps"][0]["errorMessage"]["userMessage"]
    assert "180,000" in err_msg
    assert "return" in err_msg.lower()
    assert "STATUS.md" not in err_msg
    assert "agency-ops handoff" not in err_msg
    assert "/handoff" not in err_msg

    # Model switch guard still applies to subagents below halt ceiling (without injecting handoff).
    _write_transcript(
        tr,
        [
            {
                "step_index": 5,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 500),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 5_000,
                "cache_read_tokens": 120_000,
            }
        ],
    )
    switched = agy.handle_preinvocation(subagent_payloads[0] | {"modelName": "claude-sonnet-5-5"})
    assert switched.get("terminationBehavior") == ""
    msg = switched["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "pinned" in msg.lower()
    assert "STATUS.md" not in msg and "agency-ops handoff" not in msg


def test_preinvocation_context_ceiling_env_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agy = _load()
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)
    monkeypatch.setenv("AGENCY_CTX_WARN_TOKENS", "1000")
    monkeypatch.setenv("AGENCY_CTX_HALT_TOKENS", "2000")
    monkeypatch.setenv("AGENCY_CTX_HANDOFF_GRACE_TURNS", "2")

    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 5),
                "model": "m",
                "input_tokens": 400,
                "cache_read_tokens": 600,
            }
        ],
    )
    payload = {"cwd": str(tmp_path), "conversationId": "env-ctx", "transcriptPath": str(tr)}
    warn = agy.handle_preinvocation(payload)
    assert "/handoff" in warn["injectSteps"][0]["systemMessage"]["systemMessage"]

    _write_transcript(
        tr,
        [
            {
                "step_index": 2,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 5),
                "model": "m",
                "input_tokens": 1000,
                "cache_read_tokens": 1000,
            }
        ],
    )
    first = agy.handle_preinvocation(payload)
    assert first.get("terminationBehavior") == ""
    assert "agency-ops handoff" in first["injectSteps"][0]["systemMessage"]["systemMessage"]
    # With grace_turns=2: turn 1 allows, turn 2 re-injects overdue reminder.
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}
    overdue = agy.handle_preinvocation(payload)
    assert overdue.get("terminationBehavior") == ""
    assert "grace" in overdue["injectSteps"][0]["systemMessage"]["systemMessage"].lower()

    # Legacy terminate mode preserves hard-halt behaviour.
    monkeypatch.setenv("AGENCY_CTX_HALT_MODE", "terminate")
    halt = agy.handle_preinvocation(payload | {"conversationId": "env-ctx-term"})
    assert halt["terminationBehavior"] == "terminate"
    err_msg = halt["injectSteps"][0]["errorMessage"]["userMessage"]
    assert "/handoff" in err_msg and "STATUS.md" in err_msg


def test_preinvocation_cold_resume_terminates_once_per_step_and_allows_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)
    monkeypatch.setenv("AGENCY_IDLE_RESET_MODE", "terminate")

    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 10,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 301),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 1_000,
                "cache_read_tokens": 80_000,
            }
        ],
    )
    payload = {
        "hookEventName": "PreInvocation",
        "cwd": str(tmp_path),
        "conversationId": "conv-idle-term",
        "transcriptPath": str(tr),
        "modelName": "gemini-4-hydrogen-medium",
    }

    first = agy.handle_preinvocation(payload)
    assert first.get("terminationBehavior") == "terminate"
    err = first["injectSteps"][0]["errorMessage"]["userMessage"]
    assert "STATUS.md" in err

    # Immediate retry on same (conversationId, step_index) proceeds without looping.
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # Next step_index going idle again triggers once more.
    _write_transcript(
        tr,
        [
            {
                "step_index": 12,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 350),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 1_000,
                "cache_read_tokens": 85_000,
            }
        ],
    )
    second = agy.handle_preinvocation(payload)
    assert second.get("terminationBehavior") == "terminate"
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}


def test_preinvocation_cold_resume_warns_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agy = _load()
    assert agy.DEFAULT_IDLE_RESET_MODE == "warn"
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)

    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 10,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 301),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 1_000,
                "cache_read_tokens": 80_000,
            }
        ],
    )
    payload = {
        "hookEventName": "PreInvocation",
        "cwd": str(tmp_path),
        "conversationId": "conv-idle",
        "transcriptPath": str(tr),
        "modelName": "gemini-4-hydrogen-medium",
    }

    # Default "warn" mode emits systemMessage without terminating, once per (conv, step_index).
    first = agy.handle_preinvocation(payload)
    assert first.get("terminationBehavior") == ""
    assert "errorMessage" not in first["injectSteps"][0]
    warn_msg = first["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "STATUS.md" in warn_msg
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # Next step_index going idle again warns once more.
    _write_transcript(
        tr,
        [
            {
                "step_index": 12,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 350),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 1_000,
                "cache_read_tokens": 85_000,
            }
        ],
    )
    second = agy.handle_preinvocation(payload)
    assert second.get("terminationBehavior") == ""
    assert "STATUS.md" in second["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}


def test_preinvocation_cold_resume_thresholds_and_env_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)

    # Under default thresholds (elapsed == 300 or tokens == 80_000) -> allow.
    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 300),
                "model": "m",
                "input_tokens": 5_000,
                "cache_read_tokens": 76_000,
            }
        ],
    )
    payload = {"cwd": str(tmp_path), "conversationId": "c-idle-edge", "transcriptPath": str(tr)}
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # Env override lowers thresholds -> warns in default mode, terminates when opted in.
    monkeypatch.setenv("AGENCY_IDLE_RESET_SECS", "10")
    monkeypatch.setenv("AGENCY_IDLE_CTX_TOKENS", "500")
    res = agy.handle_preinvocation(payload)
    assert res.get("terminationBehavior") == ""
    assert "STATUS.md" in res["injectSteps"][0]["systemMessage"]["systemMessage"]

    monkeypatch.setenv("AGENCY_IDLE_RESET_MODE", "terminate")
    term = agy.handle_preinvocation(payload | {"conversationId": "c-idle-edge-term"})
    assert term.get("terminationBehavior") == "terminate"


def test_preinvocation_model_switch_terminate_and_warn_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    assert agy.DEFAULT_MODEL_SWITCH_MODE == "warn"
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)

    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 7,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 15),
                "model": "gemini-4-hydrogen-high",
                "input_tokens": 1_000,
                "cache_read_tokens": 50_000,
            }
        ],
    )
    base = {
        "hookEventName": "PreInvocation",
        "cwd": str(tmp_path),
        "conversationId": "conv-switch",
        "transcriptPath": str(tr),
    }

    # Ignored when modelName is empty or "auto", or matches prev model.
    assert agy.handle_preinvocation(base | {"modelName": ""}) == {"decision": "allow"}
    assert agy.handle_preinvocation(base | {"modelName": "auto"}) == {"decision": "allow"}
    assert agy.handle_preinvocation(base | {"modelName": "gemini-4-hydrogen-high"}) == {"decision": "allow"}

    # Default mode warns once via systemMessage without terminating, then retry proceeds.
    switched = base | {"modelName": "claude-sonnet-5-5"}
    warn = agy.handle_preinvocation(switched)
    assert warn.get("terminationBehavior") == ""
    assert "errorMessage" not in warn["injectSteps"][0]
    msg = warn["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "pinned" in msg.lower()
    assert agy.handle_preinvocation(switched) == {"decision": "allow"}

    # Opt-in terminate mode still terminates once per step.
    monkeypatch.setenv("AGENCY_MODEL_SWITCH_MODE", "terminate")
    monkeypatch.setenv("AGENCY_MODEL_SWITCH_CTX_TOKENS", "1000")
    _write_transcript(
        tr,
        [
            {
                "step_index": 8,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 15),
                "model": "claude-sonnet-5-5",
                "input_tokens": 500,
                "cache_read_tokens": 600,
            }
        ],
    )
    term_payload = base | {"modelName": "gemini-4-hydrogen-medium"}
    halt = agy.handle_preinvocation(term_payload)
    assert halt.get("terminationBehavior") == "terminate"
    err = halt["injectSteps"][0]["errorMessage"]["userMessage"]
    assert "pinned" in err.lower()
    assert agy.handle_preinvocation(term_payload) == {"decision": "allow"}


def test_preinvocation_cold_resume_does_not_swallow_ctx_warning_on_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)

    tr = _write_transcript(
        tmp_path / "tr.jsonl",
        [
            {
                "step_index": 20,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 400),
                "model": "gemini-4-hydrogen-medium",
                "input_tokens": 5_000,
                "cache_read_tokens": 125_000,
            }
        ],
    )
    payload = {
        "cwd": str(tmp_path),
        "conversationId": "conv-both",
        "transcriptPath": str(tr),
        "modelName": "gemini-4-hydrogen-medium",
    }
    # In default warn mode, cold-resume and 120k warnings are both emitted together.
    combined = agy.handle_preinvocation(payload)
    assert combined.get("terminationBehavior") == ""
    assert len(combined["injectSteps"]) == 2
    joined = " ".join(s["systemMessage"]["systemMessage"] for s in combined["injectSteps"])
    assert "cold-cache" in joined.lower() and "/handoff" in joined
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # In terminate mode, immediate retry bypasses cold-resume and surfaces the 120k /handoff warning once.
    monkeypatch.setenv("AGENCY_IDLE_RESET_MODE", "terminate")
    term_payload = payload | {"conversationId": "conv-both-term"}
    first = agy.handle_preinvocation(term_payload)
    assert first.get("terminationBehavior") == "terminate"
    assert "STATUS.md" in first["injectSteps"][0]["errorMessage"]["userMessage"]

    retry = agy.handle_preinvocation(term_payload)
    assert retry.get("terminationBehavior", "") == ""
    assert "/handoff" in retry["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert agy.handle_preinvocation(term_payload) == {"decision": "allow"}


def test_preinvocation_guard_edge_cases_and_cli_fail_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    now = 1_800_000_000.0
    monkeypatch.setattr(agy.time, "time", lambda: now)

    # Bad created_at fails open for cold-resume; tokens == 50_000 fails open for model switch.
    tr = _write_transcript(
        tmp_path / "edge.jsonl",
        [
            {
                "type": "PLANNER_RESPONSE",
                "created_at": "bad-date",
                "model": "gemini-4-hydrogen-high",
                "input_tokens": 10_000,
                "cache_read_tokens": 40_000,
            }
        ],
    )
    payload = {
        "cwd": str(tmp_path),
        "conversationId": "conv-edge",
        "transcriptPath": str(tr),
        "modelName": "claude-sonnet-5-5",
    }
    assert agy.handle_preinvocation(payload) == {"decision": "allow"}

    # Combined warnings: >=120k + model switch in default warn mode emits both systemMessages.
    _write_transcript(
        tr,
        [
            {
                "step_index": 2,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 10),
                "model": "gemini-4-hydrogen-high",
                "input_tokens": 5_000,
                "cache_read_tokens": 115_000,
            }
        ],
    )
    combined = agy.handle_preinvocation(payload)
    assert len(combined["injectSteps"]) == 2
    joined = " ".join(s["systemMessage"]["systemMessage"] for s in combined["injectSteps"])
    assert "pinned" in joined.lower() and "/handoff" in joined

    # CLI isolated mode: bad JSON fails open ({}), >=180k transcript triggers non-locking handoff.
    bad_cli = subprocess.run(
        [sys.executable, "-I", str(AGY_HOOKS_PATH), "preinvocation"],
        input="{bad json",
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_cli.returncode == 0
    assert json.loads(bad_cli.stdout) == {}

    _write_transcript(
        tr,
        [
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": _iso_ago(now, 10),
                "model": "gemini-4-hydrogen-high",
                "input_tokens": 10_000,
                "cache_read_tokens": 175_000,
            }
        ],
    )
    halt_cli = subprocess.run(
        [sys.executable, "-I", str(AGY_HOOKS_PATH), "preinvocation"],
        input=json.dumps({"cwd": str(tmp_path), "conversationId": "cli-halt", "transcriptPath": str(tr)}),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert halt_cli.returncode == 0
    halt_out = json.loads(halt_cli.stdout)
    assert halt_out["terminationBehavior"] == ""
    assert "agency-ops handoff" in halt_out["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_pretool_read_is_idempotent_for_same_tool_call_id(tmp_path: Path) -> None:
    agy = _load()
    target = tmp_path / "doc.md"
    target.write_text("# Hello\nworld\n", encoding="utf-8")

    pre_payload = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-call-id",
        "toolCall": {"id": "toolu_01", "name": "read_file", "args": {"Path": str(target)}},
    }
    post_payload = pre_payload | {"hookEventName": "PostToolUse"}
    # PreToolUse allows without recording; PostToolUse records the read and toolCall.id.
    assert agy.handle_pretool_read(pre_payload) == {"decision": "allow"}
    assert agy.handle_posttool_read(post_payload) == {}
    # Repeated invocation with the exact same toolCall.id (e.g. duplicate hook or retry) still allows.
    assert agy.handle_pretool_read(pre_payload) == {"decision": "allow"}
    assert agy.handle_posttool_read(post_payload) == {}

    # A subsequent read with a new toolCall.id is denied as a duplicate.
    second = {
        **pre_payload,
        "toolCall": {"id": "toolu_02", "name": "read_file", "args": {"Path": str(target)}},
    }
    dup = agy.handle_pretool_read(second)
    assert dup["decision"] == "deny"
    assert "already read" in str(dup["reason"]).lower()


def test_multiroot_workspace_only_runs_primary_hook_instance(tmp_path: Path) -> None:
    agy = _load()
    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    repo_plain = tmp_path / "repo_plain"
    for r in (repo_a, repo_b, repo_plain):
        r.mkdir()

    # Copy hooks.py, env.py, sibling tools, and hooks.json into both repo_a/.agents and repo_b/.agents.
    runtime_dir = HARNESS / "runtime"
    tools_dir = HARNESS / "tools"
    hooks_json_src = HOOKS_JSON_PATH
    for r in (repo_a, repo_b):
        agents = r / ".agents"
        agents.mkdir()
        for fname in ("hooks.py", "env.py"):
            (agents / fname).write_text((runtime_dir / fname).read_text(encoding="utf-8"), encoding="utf-8")
        for fname in ("guards.py", "gtq.py", "repomap.py", "trim.py"):
            (agents / fname).write_text((tools_dir / fname).read_text(encoding="utf-8"), encoding="utf-8")
        (agents / "hooks.json").write_text(hooks_json_src.read_text(encoding="utf-8"), encoding="utf-8")

    # Helper unit check: repo_a owns multi-root [repo_a, repo_b]; repo_b is secondary.
    multi_data: dict[str, object] = {
        "cwd": str(repo_a),
        "workspacePaths": [str(repo_a), str(repo_b)],
    }
    assert (
        agy._is_duplicate_workspace_hook(multi_data, repo_a, script_path=repo_a / ".agents" / "hooks.py")
        is False
    )
    assert (
        agy._is_duplicate_workspace_hook(multi_data, repo_a, script_path=repo_b / ".agents" / "hooks.py")
        is True
    )

    # When repo_plain has no .agents/hooks.json, repo_b becomes the primary owner.
    fallback_data: dict[str, object] = {
        "cwd": str(repo_plain),
        "workspacePaths": [str(repo_plain), str(repo_b)],
    }
    assert (
        agy._is_duplicate_workspace_hook(
            fallback_data, repo_plain, script_path=repo_b / ".agents" / "hooks.py"
        )
        is False
    )

    # End-to-end subprocess check: firing both repo_a and repo_b hooks on the same read_file
    # (even without toolCall.id) must allow the first read, record once in PostToolUse,
    # deny the second read, and only count 1 turn on PreInvocation.
    doc = repo_a / "README.md"
    doc.write_text("# Groundhog\n", encoding="utf-8")
    read_base = {
        "cwd": str(repo_a),
        "workspacePaths": [str(repo_a), str(repo_b)],
        "conversationId": "conv-multi",
        "toolCall": {"name": "read_file", "args": {"Path": str(doc)}},
    }
    pre_read_payload = json.dumps(read_base | {"hookEventName": "PreToolUse"})
    post_read_payload = json.dumps(read_base | {"hookEventName": "PostToolUse"})

    def _run_hook(repo: Path, subcmd: str, payload_json: str) -> dict[str, object]:
        proc = subprocess.run(
            [sys.executable, "-I", "./hooks.py", subcmd],
            input=payload_json,
            cwd=repo / ".agents",
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    # First read: both pretool-read hooks allow without writing state; posttool-read records once.
    assert _run_hook(repo_a, "pretool-read", pre_read_payload) == {"decision": "allow"}
    assert _run_hook(repo_b, "pretool-read", pre_read_payload) == {"decision": "allow"}
    assert not (repo_a / ".agency" / "reads-conv-multi.json").exists()
    assert _run_hook(repo_a, "posttool-read", post_read_payload) == {}
    assert _run_hook(repo_b, "posttool-read", post_read_payload) == {}
    assert (repo_a / ".agency" / "reads-conv-multi.json").is_file()

    # Second read: repo_a denies as duplicate.
    second_res = _run_hook(repo_a, "pretool-read", pre_read_payload)
    assert second_res["decision"] == "deny"
    assert "already read" in str(second_res["reason"]).lower()

    # PreInvocation: both hooks fire, but only repo_a increments the turn counter (turns == 1, not 2).
    preinv_payload = json.dumps(
        {
            "hookEventName": "PreInvocation",
            "cwd": str(repo_a),
            "workspacePaths": [str(repo_a), str(repo_b)],
            "conversationId": "conv-multi",
        }
    )
    assert _run_hook(repo_a, "preinvocation", preinv_payload) == {"decision": "allow"}
    assert _run_hook(repo_b, "preinvocation", preinv_payload) == {"decision": "allow"}
    turns_state = json.loads((repo_a / ".agency" / "turns-conv-conv-multi.json").read_text(encoding="utf-8"))
    assert turns_state["turns"] == 1


def test_pretool_read_is_strictly_read_only(tmp_path: Path) -> None:
    agy = _load()
    target = tmp_path / "mod.py"
    target.write_text("x = 1\n", encoding="utf-8")

    payload = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-ro",
        "toolCall": {"id": "call-1", "name": "read_file", "args": {"Path": str(target)}},
    }
    # Repeated pretool-read calls on a clean project must never create .agency/ or state files.
    assert agy.handle_pretool_read(payload) == {"decision": "allow"}
    assert agy.handle_pretool_read(payload) == {"decision": "allow"}
    assert not (tmp_path / ".agency").exists()

    # Once state exists, pretool-read (both allow and deny paths) must never mutate it.
    assert agy.handle_posttool_read(payload | {"hookEventName": "PostToolUse"}) == {}
    state_file = tmp_path / ".agency" / "reads-conv-ro.json"
    before_text = state_file.read_text(encoding="utf-8")
    before_mtime = state_file.stat().st_mtime_ns

    other = tmp_path / "other.py"
    other.write_text("y = 2\n", encoding="utf-8")
    allow_other = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-ro",
        "toolCall": {"id": "call-2", "name": "read_file", "args": {"Path": str(other)}},
    }
    deny_same = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-ro",
        "toolCall": {"id": "call-3", "name": "read_file", "args": {"Path": str(target)}},
    }
    assert agy.handle_pretool_read(allow_other) == {"decision": "allow"}
    assert agy.handle_pretool_read(deny_same)["decision"] == "deny"
    assert state_file.read_text(encoding="utf-8") == before_text
    assert state_file.stat().st_mtime_ns == before_mtime


def test_posttool_read_skips_error_payloads(tmp_path: Path) -> None:
    agy = _load()
    target = tmp_path / "mod.py"
    target.write_text("x = 1\n", encoding="utf-8")

    base = {
        "hookEventName": "PostToolUse",
        "cwd": str(tmp_path),
        "conversationId": "conv-err",
        "toolCall": {"name": "read_file", "args": {"Path": str(target)}},
    }
    error_variants = [
        base | {"isError": True},
        base | {"is_error": True},
        base | {"error": "permission denied"},
        base | {"error": {"message": "boom"}},
        base | {"toolResult": {"isError": True, "content": "failed"}},
        base | {"toolResult": {"is_error": True}},
        base | {"toolResult": {"error": "failed"}},
        base | {"toolOutput": {"isError": True}},
        base | {"toolOutput": {"error": "io error"}},
    ]
    state_file = tmp_path / ".agency" / "reads-conv-err.json"
    for variant in error_variants:
        assert agy.handle_posttool_read(variant) == {}
        assert not state_file.exists()

    # Non-error payloads (falsy error flags / empty error string) record normally.
    ok_payload = base | {
        "isError": False,
        "error": "",
        "toolResult": {"isError": False, "content": "x = 1\n"},
    }
    assert agy.handle_posttool_read(ok_payload) == {}
    assert state_file.is_file()
    saved = json.loads(state_file.read_text(encoding="utf-8"))
    assert len(saved["records"]) == 1


def test_posttool_read_deduplicates_multiroot_and_seen_call_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    for r in (repo_a, repo_b):
        agents = r / ".agents"
        agents.mkdir(parents=True)
        (agents / "hooks.py").write_text("# stub\n", encoding="utf-8")
        (agents / "hooks.json").write_text("{}\n", encoding="utf-8")

    doc = repo_a / "notes.md"
    doc.write_text("line1\nline2\nline3\n", encoding="utf-8")

    # Secondary root no-ops on posttool-read and does not write state.
    multi_payload = {
        "hookEventName": "PostToolUse",
        "cwd": str(repo_a),
        "workspacePaths": [str(repo_a), str(repo_b)],
        "conversationId": "conv-post-dedup",
        "toolCall": {"id": "call-a", "name": "read_file", "args": {"Path": str(doc)}},
    }
    monkeypatch.setattr(agy, "_is_duplicate_workspace_hook", lambda _d, _p: True)
    assert agy.handle_posttool_read(multi_payload) == {}
    assert not (repo_a / ".agency").exists()
    monkeypatch.undo()

    # Primary root records once and deduplicates repeated toolCall.id + caps seen_call_ids.
    monkeypatch.setattr(agy, "_MAX_SEEN_CALL_IDS", 2)
    save_calls = 0
    orig_save = agy._save_guard_state

    def counting_save(*args: Any, **kwargs: Any) -> bool:
        nonlocal save_calls
        save_calls += 1
        return orig_save(*args, **kwargs)

    monkeypatch.setattr(agy, "_save_guard_state", counting_save)
    assert agy.handle_posttool_read(multi_payload) == {}
    assert save_calls == 1
    # Same toolCall.id is a no-op (no extra write).
    assert agy.handle_posttool_read(multi_payload) == {}
    assert save_calls == 1

    # Additional distinct call IDs respect _MAX_SEEN_CALL_IDS cap.
    for cid in ("call-b", "call-c"):
        p = multi_payload | {
            "toolCall": {"id": cid, "name": "read_file", "args": {"Path": str(doc)}},
        }
        assert agy.handle_posttool_read(p) == {}
    saved = json.loads((repo_a / ".agency" / "reads-conv-post-dedup.json").read_text(encoding="utf-8"))
    assert saved["seen_call_ids"] == ["call-b", "call-c"]


def test_mixed_version_multiroot_read_does_not_self_deny(tmp_path: Path) -> None:
    agy = _load()
    repo_primary = tmp_path / "repo_primary"
    repo_legacy = tmp_path / "repo_legacy"
    for r in (repo_primary, repo_legacy):
        (r / ".agents").mkdir(parents=True)

    doc = repo_primary / "guide.md"
    doc.write_text("# Guide\nbody\n", encoding="utf-8")

    # Simulate a legacy secondary workspace hook that still writes read state during PreToolUse.
    def _legacy_pretool_read(payload: dict[str, object]) -> dict[str, object]:
        project = agy._resolve_project(payload)
        _name, args = agy._extract_tool_call(payload)
        target = agy._resolve_target_path(agy._extract_path(args), project)
        st = target.stat()
        resolved = target.resolve()
        deny = agy._check_duplicate_read(
            payload,
            project,
            raw_path=agy._extract_path(args),
            resolved=resolved,
            mtime_ns=st.st_mtime_ns,
            req_start=1,
            req_end=None,
            is_full_file=True,
            line_count=None,
        )
        if deny is not None:
            return {"decision": "deny", "reason": deny}
        agy._record_read(
            payload,
            project,
            resolved=resolved,
            mtime_ns=st.st_mtime_ns,
            req_start=1,
            req_end=None,
        )
        return {"decision": "allow"}

    # Order 1: primary (read-only) runs first, then legacy secondary runs (even without toolCall.id).
    payload_no_id: dict[str, object] = {
        "hookEventName": "PreToolUse",
        "cwd": str(repo_primary),
        "workspacePaths": [str(repo_primary), str(repo_legacy)],
        "conversationId": "conv-mixed-1",
        "toolCall": {"name": "read_file", "args": {"Path": str(doc)}},
    }
    assert agy.handle_pretool_read(payload_no_id) == {"decision": "allow"}
    assert _legacy_pretool_read(payload_no_id) == {"decision": "allow"}

    # Order 2: legacy secondary runs first (writing seen_call_ids), then primary runs with same toolCall.id.
    payload_with_id: dict[str, object] = {
        "hookEventName": "PreToolUse",
        "cwd": str(repo_primary),
        "workspacePaths": [str(repo_primary), str(repo_legacy)],
        "conversationId": "conv-mixed-2",
        "toolCall": {"id": "toolu_mixed_1", "name": "read_file", "args": {"Path": str(doc)}},
    }
    assert _legacy_pretool_read(payload_with_id) == {"decision": "allow"}
    assert agy.handle_pretool_read(payload_with_id) == {"decision": "allow"}


# ------------------------------------------------------------------ PreToolUse: edit_file|write_file


@pytest.mark.parametrize("tool_name", ["edit_file", "write_file"])
@pytest.mark.parametrize("is_subagent", [False, True])
@pytest.mark.parametrize("cred_path", ["~/.ssh/id_rsa", "~/.aws/credentials", "/home/u/.netrc"])
def test_pretool_write_denies_credential_paths_for_all_sessions(
    tmp_path: Path,
    tool_name: str,
    is_subagent: bool,
    cred_path: str,
) -> None:
    agy = _load()
    payload: dict[str, object] = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "isSubagent": is_subagent,
        "toolCall": {"name": tool_name, "args": {"Path": cred_path}},
    }
    res = agy.handle_pretool_write(payload)
    assert res["decision"] == "deny"
    assert "credential" in str(res["reason"]).lower()


@pytest.mark.parametrize("tool_name", ["edit_file", "write_file"])
@pytest.mark.parametrize(
    "protected",
    [
        ".agents/hooks.py",
        ".agents/hooks.json",
        ".github/workflows/ci.yml",
        ".git/config",
        ".agency/state.json",
        ".mcp.json",
        "AGENTS.md",
        "STATUS.md",
    ],
)
def test_pretool_write_denies_protected_paths_for_subagent_allows_for_main(
    tmp_path: Path,
    tool_name: str,
    protected: str,
) -> None:
    agy = _load()
    sub_payload: dict[str, object] = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "isSubagent": True,
        "toolCall": {"name": tool_name, "args": {"Path": str(tmp_path / protected)}},
    }
    sub_res = agy.handle_pretool_write(sub_payload)
    assert sub_res["decision"] == "deny"
    assert "maintainer" in str(sub_res["reason"]).lower()

    main_payload: dict[str, object] = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "toolCall": {"name": tool_name, "args": {"Path": str(tmp_path / protected)}},
    }
    assert agy.handle_pretool_write(main_payload) == {"decision": "allow"}


@pytest.mark.parametrize("tool_name", ["edit_file", "write_file"])
def test_pretool_write_allows_normal_project_files_for_subagent(
    tmp_path: Path,
    tool_name: str,
) -> None:
    agy = _load()
    payload: dict[str, object] = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "isSubagent": True,
        "toolCall": {"name": tool_name, "args": {"Path": str(tmp_path / "src" / "app.py")}},
    }
    assert agy.handle_pretool_write(payload) == {"decision": "allow"}


@pytest.mark.parametrize(
    "template_path",
    [
        "harness/.claude/hooks/agy_hooks.py",
        "harness/.claude/hooks/gtq.py",
        "harness/.agents/hooks.json",
        "harness/.github/workflows/ci.yml",
        ".worktrees/t-105/harness/.claude/hooks/agy_hooks.py",
    ],
)
def test_pretool_write_allows_nested_template_paths_for_subagent(
    tmp_path: Path,
    template_path: str,
) -> None:
    """Repo-relative DIFF_PROTECTED_PATH allows template sources under harness/."""
    agy = _load()
    for path_arg in (template_path, str(tmp_path / template_path)):
        payload: dict[str, object] = {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "isSubagent": True,
            "toolCall": {"name": "edit_file", "args": {"Path": path_arg}},
        }
        assert agy.handle_pretool_write(payload) == {"decision": "allow"}


@pytest.mark.parametrize(
    "nested_protected",
    [
        "packages/app/AGENTS.md",
        ".worktrees/t-105/.agents/hooks.json",
        ".ws/t-105/.agents/hooks.py",
        "../outside-repo/.github/workflows/ci.yml",
    ],
)
def test_pretool_write_still_denies_nested_instructions_and_worktree_protected(
    tmp_path: Path,
    nested_protected: str,
) -> None:
    agy = _load()
    payload: dict[str, object] = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "isSubagent": True,
        "toolCall": {"name": "edit_file", "args": {"Path": nested_protected}},
    }
    res = agy.handle_pretool_write(payload)
    assert res["decision"] == "deny"


def test_pretool_write_normalises_traversal_and_symlinks(tmp_path: Path) -> None:
    agy = _load()
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    agents_md = tmp_path / "AGENTS.md"
    agents_md.write_text("# rules\n", encoding="utf-8")
    link_to_protected = src_dir / "notes.md"
    link_to_protected.symlink_to(agents_md)

    fake_ssh = tmp_path / "home" / ".ssh"
    fake_ssh.mkdir(parents=True)
    key_file = fake_ssh / "id_ed25519"
    key_file.write_text("secret\n", encoding="utf-8")
    link_to_cred = src_dir / "pub.txt"
    link_to_cred.symlink_to(key_file)

    # Path traversal to protected file denied for subagent.
    trav = agy.handle_pretool_write(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "isSubagent": True,
            "toolCall": {"name": "edit_file", "args": {"Path": "src/../.github/workflows/ci.yml"}},
        }
    )
    assert trav["decision"] == "deny"

    # Symlink to protected file denied for subagent, allowed for main.
    sym_sub = agy.handle_pretool_write(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "isSubagent": True,
            "toolCall": {"name": "write_file", "args": {"Path": str(link_to_protected)}},
        }
    )
    assert sym_sub["decision"] == "deny"
    sym_main = agy.handle_pretool_write(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "write_file", "args": {"Path": str(link_to_protected)}},
        }
    )
    assert sym_main == {"decision": "allow"}

    # Symlink to credential path denied even for main orchestrator.
    sym_cred = agy.handle_pretool_write(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "toolCall": {"name": "write_file", "args": {"Path": str(link_to_cred)}},
        }
    )
    assert sym_cred["decision"] == "deny"
    assert "credential" in str(sym_cred["reason"]).lower()


def test_pretool_write_honours_duplicate_workspace_hook(tmp_path: Path) -> None:
    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    runtime_dir = HARNESS / "runtime"
    tools_dir = HARNESS / "tools"
    hooks_json_src = HOOKS_JSON_PATH
    for r in (repo_a, repo_b):
        agents = r / ".agents"
        agents.mkdir(parents=True)
        for fname in ("hooks.py", "env.py"):
            (agents / fname).write_text((runtime_dir / fname).read_text(encoding="utf-8"), encoding="utf-8")
        for fname in ("guards.py", "gtq.py", "repomap.py", "trim.py"):
            (agents / fname).write_text((tools_dir / fname).read_text(encoding="utf-8"), encoding="utf-8")
        (agents / "hooks.json").write_text(hooks_json_src.read_text(encoding="utf-8"), encoding="utf-8")

    payload = json.dumps(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(repo_a),
            "workspacePaths": [str(repo_a), str(repo_b)],
            "isSubagent": True,
            "toolCall": {"name": "edit_file", "args": {"Path": str(repo_a / "AGENTS.md")}},
        }
    )
    primary = subprocess.run(
        [sys.executable, "-I", "./hooks.py", "pretool-write"],
        input=payload,
        cwd=repo_a / ".agents",
        capture_output=True,
        text=True,
        check=False,
    )
    secondary = subprocess.run(
        [sys.executable, "-I", "./hooks.py", "pretool-write"],
        input=payload,
        cwd=repo_b / ".agents",
        capture_output=True,
        text=True,
        check=False,
    )
    assert primary.returncode == 0, primary.stderr
    assert secondary.returncode == 0, secondary.stderr
    assert json.loads(primary.stdout)["decision"] == "deny"
    assert json.loads(secondary.stdout) == {"decision": "allow"}


@pytest.mark.parametrize("tool_name", ["edit_file", "write_file"])
def test_generic_pretool_dispatches_edit_and_write(tmp_path: Path, tool_name: str) -> None:
    agy = _load()
    denied = agy.handle_pretool(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "isSubagent": True,
            "toolCall": {"name": tool_name, "args": {"Path": str(tmp_path / "AGENTS.md")}},
        }
    )
    assert denied["decision"] == "deny"

    allowed = agy.handle_pretool(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(tmp_path),
            "isSubagent": True,
            "toolCall": {"name": tool_name, "args": {"Path": str(tmp_path / "src" / "ok.py")}},
        }
    )
    assert allowed == {"decision": "allow"}


def test_pretool_write_cli_fails_closed_on_bad_input_and_unexpected_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    proc = subprocess.run(
        [sys.executable, "-I", str(AGY_HOOKS_PATH), "pretool-write"],
        input="{not valid json",
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert out["decision"] == "deny"

    agy = _load()

    def _boom(_data: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("boom")

    monkeypatch.setitem(agy._HANDLERS, "pretool-write", _boom)
    monkeypatch.setattr(agy, "_read_stdin_json", lambda: {"toolCall": {"name": "write_file", "args": {}}})
    assert agy.main(["pretool-write"]) == 0
    err_out = json.loads(capsys.readouterr().out)
    assert err_out["decision"] == "deny"
    assert "RuntimeError" in str(err_out["reason"])


# ------------------------------------------------------------------ worktree .agency & telemetry


def test_worktree_resolves_agency_dir_via_git_common_dir_and_falls_back_in_non_git(
    repo: Path, tmp_path: Path
) -> None:
    agy = _load()
    wt = tmp_path / "linked-wt"
    _git(repo, "worktree", "add", "-q", "-b", "agent/implementer/t-109-wt", str(wt))

    resolved_wt = agy._safe_agency_dir(wt)
    assert resolved_wt == (repo / ".agency").resolve()
    assert (repo / ".agency").is_dir()
    assert not (wt / ".agency").exists()
    assert agy._existing_agency_dir(wt) == (repo / ".agency").resolve()

    # Non-git directory falls back cleanly to <dir>/.agency.
    non_git = tmp_path / "plain-dir"
    non_git.mkdir()
    assert agy._existing_agency_dir(non_git) is None
    resolved_plain = agy._safe_agency_dir(non_git)
    assert resolved_plain == (non_git / ".agency").resolve()
    assert agy._existing_agency_dir(non_git) == (non_git / ".agency").resolve()


def test_pretool_read_logs_limit_and_dedup_blocks_to_primary_events_jsonl(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agy = _load()
    wt = tmp_path / "wt-events"
    _git(repo, "worktree", "add", "-q", "-b", "agent/implementer/t-109-events", str(wt))

    _make_python_file(wt / "big.py", 70)  # 280 lines
    small = wt / "small.py"
    small.write_text("x = 1\ny = 2\n", encoding="utf-8")

    # 1. >250-line unbounded read -> read_limit_block logged in primary repo's .agency/events.jsonl
    limit_res = agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(wt),
            "conversationId": "conv-telemetry",
            "toolCall": {"name": "read_file", "args": {"Path": "big.py"}},
        }
    )
    assert limit_res["decision"] == "deny"
    assert not (wt / ".agency").exists()

    # 2. First read of small.py allowed & recorded, second read denied -> read_dedup_block logged.
    small_pre = {
        "hookEventName": "PreToolUse",
        "cwd": str(wt),
        "conversationId": "conv-telemetry",
        "toolCall": {"name": "read_file", "args": {"Path": "small.py"}},
    }
    assert agy.handle_pretool_read(small_pre) == {"decision": "allow"}
    assert agy.handle_posttool_read(small_pre | {"hookEventName": "PostToolUse"}) == {}
    dedup_res = agy.handle_pretool_read(small_pre)
    assert dedup_res["decision"] == "deny"

    events_file = repo / ".agency" / "events.jsonl"
    assert events_file.is_file()
    records = [
        json.loads(line) for line in events_file.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    assert [r["event"] for r in records] == ["read_limit_block", "read_dedup_block"]
    assert records[0]["path"] == "big.py"
    assert records[0]["lines"] == 280
    assert records[1]["path"] == "small.py"

    # 3. Best-effort: I/O error during event logging must never break pretool-read denial.
    monkeypatch.setattr(agy.gtq, "agency_dir", lambda _p: (_ for _ in ()).throw(OSError("disk full")))
    still_denied = agy.handle_pretool_read(
        {
            "hookEventName": "PreToolUse",
            "cwd": str(wt),
            "conversationId": "conv-telemetry",
            "toolCall": {"name": "read_file", "args": {"Path": "big.py"}},
        }
    )
    assert still_denied["decision"] == "deny"


def test_handoff_rules_name_bare_agency_ops_handoff_and_status_md() -> None:
    for rel in ("core/orchestrator.md", "templates/agents-block.md"):
        text = (HARNESS / rel).read_text(encoding="utf-8")
        assert "STATUS.md" in text, rel
        assert "agency-ops handoff" in text, rel
        assert "python3 -I .agents/ops.py handoff" in text, rel
