"""Tests for the zero-token deterministic pre-review gate (harness/.claude/hooks/precheck.py)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

PRECHECK_PATH = Path(__file__).resolve().parents[1] / "harness" / "tools" / "precheck.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("precheck", PRECHECK_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["precheck"] = mod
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
    (r / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n")
    (r / "tests").mkdir()
    (r / "tests" / "test_app.py").write_text(
        "from app import add\n\ndef test_add() -> None:\n    assert add(1, 2) == 3\n\n"
        "def test_zero() -> None:\n    assert add(0, 0) == 0\n"
    )
    _git(r, "add", ".")
    _git(r, "commit", "-qm", "init")
    _git(r, "update-ref", "refs/remotes/origin/main", "HEAD")
    (r / ".git" / "refs" / "remotes" / "origin" / "HEAD").write_text("ref: refs/remotes/origin/main\n")
    return r


def test_pass_path_emits_compact_json_and_trimmed_diff(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    precheck = _load()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    _git(repo, "switch", "-qc", "agent/implementer/t-10-feature")
    (repo / "app.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n\n# " + ("x" * 300) + "\n"
    )
    _git(repo, "commit", "-qam", "feat")
    _git(repo, "switch", "-q", "main")

    ticket_body = "## Expected files\n- `app.py`\n"
    rc = precheck.main(
        [
            "--project",
            str(repo),
            "--ticket",
            "10",
            "--branch",
            "agent/implementer/t-10-feature",
            "--verify",
            "python3 -c 'import pathlib; assert pathlib.Path(\"app.py\").is_file()'",
            "--max-diff-chars",
            "120",
        ],
        ticket_body=ticket_body,
    )
    assert rc == 0
    raw = capsys.readouterr().out.strip()
    assert "\n" not in raw  # compact single-line JSON
    data = json.loads(raw)
    assert data["passed"] is True
    assert data["verify_ok"] is True
    assert data["blockers"] == []
    assert "app.py" in data["diff_stat"]
    assert len(data["diff"]) < 250
    assert "truncated" in data["diff"]
    assert not (repo / ".worktrees" / "review-t-10").exists()


def test_protected_path_failure(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    precheck = _load()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    _git(repo, "switch", "-qc", "agent/implementer/t-11-protected")
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "touch workflow")
    _git(repo, "switch", "-q", "main")

    res = precheck.run_precheck(
        11,
        "agent/implementer/t-11-protected",
        project=repo,
        verify="true",
        expected_files=[".github/workflows/ci.yml"],
    )
    assert res["passed"] is False
    assert any(".github/workflows/ci.yml" in b for b in res["blockers"])
    assert res["diff"] == ""


def test_expected_files_drift_failure(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    precheck = _load()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    _git(repo, "switch", "-qc", "agent/implementer/t-12-drift")
    (repo / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b + 0\n")
    (repo / "extra.py").write_text("y = 1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qam", "drift")
    _git(repo, "switch", "-q", "main")

    body = "## Behaviour\nUpdate add.\n\n## Expected files\n<!-- comment -->\n- `app.py`\n\n## Size\nS\n"
    res = precheck.run_precheck(
        12,
        "agent/implementer/t-12-drift",
        project=repo,
        verify="true",
        ticket_body=body,
    )
    assert res["passed"] is False
    assert any("extra.py" in b for b in res["blockers"])


@pytest.mark.parametrize(
    ("kind", "new_test"),
    [
        (
            "pytest.mark.skip",
            "import pytest\nfrom app import add\n\n@pytest.mark.skip(reason='later')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "pytest.mark.skipif(True)",
            "import pytest\nfrom app import add\n\n"
            "@pytest.mark.skipif(True, reason='disabled')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "pytest.mark.skipif_no_reason",
            "import shutil\nimport pytest\nfrom app import add\n\n"
            "@pytest.mark.skipif(shutil.which('missing') is None)\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "xfail",
            "import pytest\nfrom app import add\n\n@pytest.mark.xfail\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "unittest.skip",
            "import unittest\nfrom app import add\n\n@unittest.skip('no')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "deleted test_zero",
            "from app import add\n\ndef test_add() -> None:\n    assert add(1, 2) == 3\n",
        ),
    ],
)
def test_skipped_or_deleted_test_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch, kind: str, new_test: str
) -> None:
    precheck = _load()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    branch = "agent/implementer/t-13-skips"
    _git(repo, "switch", "-qc", branch)
    (repo / "tests" / "test_app.py").write_text(new_test)
    _git(repo, "commit", "-qam", f"weaken {kind}")
    _git(repo, "switch", "-q", "main")

    res = precheck.run_precheck(13, branch, project=repo, verify="true")
    assert res["passed"] is False
    assert res["blockers"], f"expected blocker for {kind}"
    if kind != "deleted test_zero":
        joined = " ".join(res["blockers"])
        assert "runtime capability guard" in joined
        assert "shutil.which" in joined
        assert "@pytest.mark.skipif" in joined


def test_editing_test_or_string_literal_is_not_false_positive(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    branch = "agent/implementer/t-14-edit-test"
    _git(repo, "switch", "-qc", branch)
    (repo / "tests" / "test_app.py").write_text(
        "from app import add\n\n"
        "def test_add() -> None:\n    sample = '@pytest.mark.skip'\n    assert sample and add(2, 3) == 5\n\n"
        "def test_zero() -> None:\n    assert add(0, 0) == 0\n"
    )
    _git(repo, "commit", "-qam", "strengthen test")
    _git(repo, "switch", "-q", "main")

    res = precheck.run_precheck(14, branch, project=repo, verify="true")
    assert res["passed"] is True, res["blockers"]


def test_worktree_created_during_verify_and_cleaned_up_on_failure(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    branch = "agent/implementer/t-15-cleanup"
    _git(repo, "switch", "-qc", branch)
    (repo / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n")
    _git(repo, "commit", "-qam", "break")
    _git(repo, "switch", "-q", "main")

    seen_cwds: list[Path] = []
    real_run = precheck.subprocess.run

    def spy_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if (isinstance(cmd, list) and cmd[:2] == ["sh", "-c"]) or (cmd and cmd[0] == "pytest"):
            cwd = Path(str(kwargs.get("cwd")))
            seen_cwds.append(cwd)
            assert cwd == repo / ".worktrees" / "review-t-15"
            assert cwd.is_dir()
            return subprocess.CompletedProcess(cmd, 1, "", "AssertionError\n")
        return real_run(cmd, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(precheck.subprocess, "run", spy_run)

    res = precheck.run_precheck(15, branch, project=repo, verify="pytest -q")
    assert seen_cwds
    assert res["verify_ok"] is False
    assert res["passed"] is False
    assert not (repo / ".worktrees" / "review-t-15").exists()


def test_agent_box_used_when_available_and_falls_back_on_uv_eacces(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()

    branch = "agent/implementer/t-16-box"
    _git(repo, "switch", "-qc", branch)
    (repo / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\n# ok\n")
    _git(repo, "commit", "-qam", "ok")
    _git(repo, "switch", "-q", "main")

    calls: list[list[str]] = []
    real_run = precheck.subprocess.run

    monkeypatch.setattr(
        precheck.shutil,
        "which",
        lambda name: "/usr/local/bin/agent-box" if name == "agent-box" else None,
    )

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd and cmd[0] == "/usr/local/bin/agent-box":
            calls.append(list(cmd))
            return subprocess.CompletedProcess(
                cmd,
                2,
                "",
                "failed to read directory `/home/agent/.local/share/uv/python`: "
                "Permission denied (os error 13)\n",
            )
        if cmd == ["make", "verify"]:
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")
        return real_run(cmd, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(precheck.subprocess, "run", fake_run)

    res = precheck.run_precheck(16, branch, project=repo, verify="make verify")
    assert res["passed"] is True
    assert res["verify_ok"] is True
    assert calls[0][:4] == [
        "/usr/local/bin/agent-box",
        "--dir",
        str(repo / ".worktrees" / "review-t-16"),
        "--",
    ]
    assert calls[0][4:] == ["make", "verify"]
    assert calls[1] == ["make", "verify"]
    assert any("Permission denied" in n or "agent-box" in n for n in res["notes"])
    assert not (repo / ".worktrees" / "review-t-16").exists()


def test_agent_box_success_and_genuine_failure_do_not_fallback(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    branch = "agent/implementer/t-17-box-direct"
    _git(repo, "switch", "-qc", branch)
    (repo / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\n# box\n")
    _git(repo, "commit", "-qam", "ok")
    _git(repo, "switch", "-q", "main")

    monkeypatch.setattr(
        precheck.shutil,
        "which",
        lambda name: "/usr/local/bin/agent-box" if name == "agent-box" else None,
    )
    real_run = precheck.subprocess.run

    def box_pass(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd and cmd[0] == "/usr/local/bin/agent-box":
            return subprocess.CompletedProcess(cmd, 0, "all green\n", "")
        return real_run(cmd, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(precheck.subprocess, "run", box_pass)
    ok_res = precheck.run_precheck(17, branch, project=repo, verify="make verify")
    assert ok_res["passed"] is True
    assert ok_res["verify_runner"] == "agent-box"

    def box_fail(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd and cmd[0] == "/usr/local/bin/agent-box":
            return subprocess.CompletedProcess(cmd, 1, "1 failed in 0.2s\n", "")
        if cmd == ["make", "verify"]:
            raise AssertionError(f"unexpected host fallback: {cmd}")
        return real_run(cmd, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(precheck.subprocess, "run", box_fail)
    fail_res = precheck.run_precheck(17, branch, project=repo, verify="make verify")
    assert fail_res["passed"] is False
    assert fail_res["verify_ok"] is False
    assert fail_res["verify_runner"] == "agent-box"
    assert not (repo / ".worktrees" / "review-t-17").exists()


@pytest.mark.parametrize(
    ("stderr", "expected_reason"),
    [
        (
            "  x Failed to download `ruff==0.14.4`\n"
            "  Network connectivity is disabled, but the requested data wasn't found in the cache",
            "offline package cache miss",
        ),
        (
            "/bin/sh: 1: pyright: not found\nmake: *** [Makefile:9: verify] Error 127",
            "toolchain unavailable in container",
        ),
        (
            "make: pyright: Command not found\nmake: *** [verify] Error 127",
            "toolchain unavailable in container",
        ),
    ],
)
def test_agent_box_offline_cache_miss_and_missing_toolchain_fall_back(
    stderr: str, expected_reason: str
) -> None:
    precheck = _load()
    assert precheck._is_agent_box_infra_failure(2, stderr) == expected_reason


def test_agent_box_genuine_not_found_assertion_does_not_fallback() -> None:
    precheck = _load()
    test_err = "E   AssertionError: ValueError: config.json: not found\n1 failed in 0.2s"
    assert precheck._is_agent_box_infra_failure(1, test_err) is None


@pytest.mark.parametrize(
    ("returncode", "output"),
    [
        (127, 'exec: "npm": executable file not found in $PATH'),
        (127, 'exec: "cargo": not found'),
        (127, "sh: npm: command not found"),
        (127, "bash: cargo: command not found"),
        (127, "zsh:1: command not found: go"),
        (127, "/usr/bin/env: 'node': No such file or directory"),
        (127, "make: execvp: cargo: No such file or directory"),
        (2, "make: execvp: cargo: No such file or directory\nmake: *** [Makefile:9: verify] Error 127"),
        (127, 'exec: "go": stat go: no such file or directory'),
    ],
)
def test_agent_box_exit_127_missing_toolchain_variants_detected(returncode: int, output: str) -> None:
    precheck = _load()
    assert precheck._is_agent_box_infra_failure(returncode, output) == "toolchain unavailable in container"


@pytest.mark.parametrize(
    "output",
    [
        "E   AssertionError: ValueError: config.json: not found\n1 failed in 0.2s",
        "E   FileNotFoundError: [Errno 2] No such file or directory: 'foo.txt'\n1 failed in 0.2s",
        "FileNotFoundError: [Errno 2] No such file or directory: 'foo.txt'",
    ],
)
def test_agent_box_genuine_exit_1_not_found_does_not_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, output: str
) -> None:
    precheck = _load()
    assert precheck._is_agent_box_infra_failure(1, output) is None

    monkeypatch.setattr(
        precheck.shutil,
        "which",
        lambda name: "/usr/local/bin/agent-box" if name == "agent-box" else None,
    )
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, "", output)

    monkeypatch.setattr(precheck.subprocess, "run", fake_run)
    ok, runner, tail, notes = precheck._run_verify(tmp_path, "pytest -q")
    assert ok is False
    assert runner == "agent-box"
    assert "not found" in tail.lower() or "no such file or directory" in tail.lower()
    assert not any("fell back to host" in n for n in notes)
    assert len(calls) == 1


def test_fetches_expected_files_via_agent_gh_and_cleans_up_on_exception(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    branch = "agent/implementer/t-18-gh"
    _git(repo, "switch", "-qc", branch)
    (repo / "extra.py").write_text("z = 1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qam", "extra")
    _git(repo, "switch", "-q", "main")

    monkeypatch.setattr(
        precheck.shutil,
        "which",
        lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None,
    )
    real_run = precheck.subprocess.run

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd and cmd[0] == "/usr/local/bin/agent-gh":
            return subprocess.CompletedProcess(cmd, 0, "## Expected files\n- `app.py`\n", "")
        return real_run(cmd, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(precheck.subprocess, "run", fake_run)
    res = precheck.run_precheck(18, branch, project=repo, verify="true")
    assert res["passed"] is False
    assert any("outside expected files: extra.py" in b for b in res["blockers"])

    def boom(*_args: object, **_kwargs: object) -> tuple[bool, str, str, list[str]]:
        raise ValueError("unexpected crash")

    monkeypatch.setattr(precheck, "_run_verify", boom)
    with pytest.raises(ValueError, match="unexpected crash"):
        precheck.run_precheck(18, branch, project=repo, verify="true")
    assert not (repo / ".worktrees" / "review-t-18").exists()


def test_cli_isolated_subprocess_execution(repo: Path) -> None:
    branch = "agent/implementer/t-19-cli"
    _git(repo, "switch", "-qc", branch)
    (repo / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\n# cli\n")
    _git(repo, "commit", "-qam", "cli")
    _git(repo, "switch", "-q", "main")

    body_file = repo / "ticket.md"
    body_file.write_text("## Expected files\n- `app.py`\n")
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(PRECHECK_PATH),
            "--project",
            str(repo),
            "--ticket",
            "#19",
            "--branch",
            branch,
            "--verify",
            "python3 -c 'import sys; sys.exit(0)'",
            "--ticket-body-file",
            str(body_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip())
    assert data["passed"] is True
    assert data["ticket"] == "19"


def test_tdd_test_file_outside_expected_files_is_allowed_with_note(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    branch = "agent/implementer/t-20-tdd"
    _git(repo, "switch", "-qc", branch)
    (repo / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\n# tdd\n")
    (repo / "tests" / "test_docs_site.py").write_text("def test_hero() -> None:\n    assert True\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qam", "feat with tdd test")
    _git(repo, "switch", "-q", "main")

    body = "## Expected files\n- `app.py`\n"
    res = precheck.run_precheck(20, branch, project=repo, verify="true", ticket_body=body)
    assert res["passed"] is True, res["blockers"]
    assert res["blockers"] == []
    assert any("tests/test_docs_site.py" in n for n in res["notes"])


WORKSPACE_PATH = Path(__file__).resolve().parents[1] / "harness" / "tools" / "workspace.py"


def _load_workspace() -> ModuleType:
    spec = importlib.util.spec_from_file_location("workspace_for_precheck_test", WORKSPACE_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["workspace_for_precheck_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_ws_pass_path_runs_verify_in_workspace_without_worktree(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    precheck = _load()
    ws_mod = _load_workspace()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    created = ws_mod.create_workspace(repo, 120)
    ws_dir = Path(created["ws_dir"])
    (ws_dir / "app.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n\n# " + ("x" * 300) + "\n"
    )

    seen_cwds: list[Path] = []
    real_run = precheck.subprocess.run

    def spy_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if (isinstance(cmd, list) and cmd[:2] == ["sh", "-c"]) or (cmd and cmd[0] == "python3"):
            seen_cwds.append(Path(str(kwargs.get("cwd"))))
        return real_run(cmd, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(precheck.subprocess, "run", spy_run)

    ticket_body = "## Expected files\n- `app.py`\n"
    rc = precheck.main(
        [
            "--project",
            str(repo),
            "--ticket",
            "120",
            "--ws",
            str(ws_dir),
            "--verify",
            "python3 -c 'import pathlib; assert pathlib.Path(\"app.py\").is_file()'",
            "--max-diff-chars",
            "120",
        ],
        ticket_body=ticket_body,
    )
    assert rc == 0
    raw = capsys.readouterr().out.strip()
    assert "\n" not in raw
    data = json.loads(raw)
    assert data["passed"] is True
    assert data["verify_ok"] is True
    assert data["blockers"] == []
    assert data["ws"] == str(ws_dir)
    assert "app.py" in data["diff_stat"]
    assert len(data["diff"]) < 250
    assert "truncated" in data["diff"]
    assert seen_cwds == [ws_dir]
    assert not (repo / ".worktrees").exists()


def test_ws_protected_path_symlink_and_mode_failures(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    precheck = _load()
    ws_mod = _load_workspace()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    # Protected path
    ws1 = Path(ws_mod.create_workspace(repo, 121)["ws_dir"])
    (ws1 / ".github" / "workflows").mkdir(parents=True)
    (ws1 / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
    res1 = precheck.run_precheck(
        121, ws=ws1, project=repo, verify="true", expected_files=[".github/workflows/ci.yml"]
    )
    assert res1["passed"] is False
    assert any(".github/workflows/ci.yml" in b for b in res1["blockers"])
    assert res1["diff"] == ""

    # Symlink
    ws2 = Path(ws_mod.create_workspace(repo, 122)["ws_dir"])
    (ws2 / "badlink").symlink_to("/etc/passwd")
    res2 = precheck.run_precheck(122, ws=ws2, project=repo, verify="true", expected_files=["badlink"])
    assert res2["passed"] is False
    assert any("120000" in b or "symlink" in b for b in res2["blockers"])

    # Mode change: 100644 -> 100755 (chmod +x) is permitted
    ws3 = Path(ws_mod.create_workspace(repo, 123)["ws_dir"])
    os.chmod(ws3 / "app.py", 0o755)
    res3 = precheck.run_precheck(123, ws=ws3, project=repo, verify="true", expected_files=["app.py"])
    assert res3["passed"] is True, res3["blockers"]
    assert not any("mode change" in b for b in res3["blockers"])


def test_ws_expected_files_drift_and_tdd_test_allowance(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    precheck = _load()
    ws_mod = _load_workspace()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    ws_dir = Path(ws_mod.create_workspace(repo, 124)["ws_dir"])
    (ws_dir / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b + 0\n")
    (ws_dir / "tests" / "test_extra.py").write_text("def test_ok() -> None:\n    assert True\n")

    body = "## Expected files\n- `app.py`\n"
    res_ok = precheck.run_precheck(124, ws=ws_dir, project=repo, verify="true", ticket_body=body)
    assert res_ok["passed"] is True, res_ok["blockers"]
    assert any("tests/test_extra.py" in n for n in res_ok["notes"])

    (ws_dir / "extra.py").write_text("y = 1\n")
    res_drift = precheck.run_precheck(124, ws=ws_dir, project=repo, verify="true", ticket_body=body)
    assert res_drift["passed"] is False
    assert any("outside expected files: extra.py" in b for b in res_drift["blockers"])


def test_ws_ast_test_regression_detection(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    precheck = _load()
    ws_mod = _load_workspace()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    ws_dir = Path(ws_mod.create_workspace(repo, 125)["ws_dir"])
    (ws_dir / "tests" / "test_app.py").write_text(
        "import pytest\nfrom app import add\n\n@pytest.mark.skip(reason='no')\n"
        "def test_add() -> None:\n    assert add(1, 2) == 3\n"
    )
    res = precheck.run_precheck(125, ws=ws_dir, project=repo, verify="true")
    assert res["passed"] is False
    assert any("skip" in b and "shutil.which" in b for b in res["blockers"])
    assert any("test_zero" in b for b in res["blockers"])


def test_fallback_diff_skip_blocker_includes_actionable_hint() -> None:
    precheck = _load()
    diff_text = "+@pytest.mark.skipif(True, reason='no tool')\n+def test_bad():\n"
    problems = precheck._fallback_diff_test_scan(diff_text, "tests/test_app.py")
    assert problems
    assert "runtime capability guard" in problems[0]
    assert "shutil.which" in problems[0]
    assert "@pytest.mark.skipif" in problems[0]


def test_cli_branch_and_ws_are_mutually_exclusive(repo: Path) -> None:
    precheck = _load()
    with pytest.raises(SystemExit) as exc_none:
        precheck.main(["--project", str(repo), "--ticket", "126"])
    assert exc_none.value.code != 0

    with pytest.raises(SystemExit) as exc_both:
        precheck.main(["--project", str(repo), "--ticket", "126", "--branch", "main", "--ws", ".ws/t-126"])
    assert exc_both.value.code != 0


def test_detect_default_verify_prefers_package_json_ci_when_no_makefile(tmp_path: Path) -> None:
    precheck = _load()
    node_repo = tmp_path / "node_repo"
    node_repo.mkdir()
    (node_repo / "package.json").write_text(
        json.dumps({"scripts": {"test": "node --test", "ci": "npm test && npm run build"}}),
        encoding="utf-8",
    )
    assert precheck._detect_default_verify(node_repo, "make verify") == "npm run ci"
    assert precheck._detect_default_verify(node_repo, "npm test") == "npm test"

    # Makefile wins when present.
    (node_repo / "Makefile").write_text("verify:\n\t@true\n", encoding="utf-8")
    assert precheck._detect_default_verify(node_repo, "make verify") == "make verify"


def test_agent_box_exec_not_found_triggers_host_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    monkeypatch.setattr(
        precheck.shutil,
        "which",
        lambda name: "/usr/local/bin/agent-box" if name == "agent-box" else None,
    )
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if Path(cmd[0]).name == "agent-box":
            return subprocess.CompletedProcess(
                cmd, 127, "", 'exec: "npm": executable file not found in $PATH'
            )
        return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

    monkeypatch.setattr(precheck.subprocess, "run", fake_run)
    ok, runner, tail, notes = precheck._run_verify(tmp_path, "npm run ci")
    assert ok is True
    assert runner == "host"
    assert tail == ""
    assert any("fell back to host" in n for n in notes)
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("verify_cmd", "stderr"),
    [
        ("npm run ci", "/usr/bin/env: 'node': No such file or directory"),
        ("npm test", "sh: npm: command not found"),
        ("go test ./...", 'exec: "go": stat go: no such file or directory'),
        ("cargo test", "make: execvp: cargo: No such file or directory"),
        ("cargo test", 'exec: "cargo": not found'),
    ],
)
def test_agent_box_missing_toolchain_exit_127_falls_back_with_explicit_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verify_cmd: str, stderr: str
) -> None:
    precheck = _load()
    monkeypatch.setattr(
        precheck.shutil,
        "which",
        lambda name: "/usr/local/bin/agent-box" if name == "agent-box" else None,
    )
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kw: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if Path(cmd[0]).name == "agent-box":
            return subprocess.CompletedProcess(cmd, 127, "", stderr)
        return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

    monkeypatch.setattr(precheck.subprocess, "run", fake_run)
    ok, runner, tail, notes = precheck._run_verify(tmp_path, verify_cmd)
    assert ok is True
    assert runner == "host"
    assert tail == ""
    assert "agent-box unavailable (toolchain unavailable in container); fell back to host" in notes
    assert len(calls) == 2


def test_allow_test_deletion_downgrades_deleted_tests_but_blocks_skips(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    ws_mod = _load_workspace()
    ws_dir = Path(ws_mod.create_workspace(repo, 154)["ws_dir"])
    (ws_dir / "tests" / "test_app.py").unlink()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    blocked = precheck.run_precheck(
        154,
        ws=ws_dir,
        project=repo,
        verify="true",
        expected_files=["tests/test_app.py"],
        allow_test_deletion=False,
    )
    assert blocked["passed"] is False
    assert any("deleted test function" in b for b in blocked["blockers"])

    allowed = precheck.run_precheck(
        154,
        ws=ws_dir,
        project=repo,
        verify="true",
        expected_files=["tests/test_app.py"],
        allow_test_deletion=True,
    )
    assert allowed["passed"] is True
    assert not allowed["blockers"]
    assert any("intentional test deletion allowed" in n for n in allowed["notes"])

    blockers: list[str] = []
    notes: list[str] = []
    precheck._apply_test_regressions(
        ["deleted test function test_old in tests/test_x.py", "added pytest.mark.skip in tests/test_x.py"],
        allow_test_deletion=True,
        blockers=blockers,
        notes=notes,
    )
    assert blockers == ["added pytest.mark.skip in tests/test_x.py"]
    assert len(notes) == 1


def test_fetch_ticket_metadata_parses_body_and_allow_test_deletion_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    monkeypatch.setattr(
        precheck.shutil,
        "which",
        lambda name: "/usr/local/bin/agent-gh" if name == "agent-gh" else None,
    )
    payload = json.dumps(
        {
            "body": "## Expected files\n- tests/test_old.py\n",
            "labels": [{"name": "ready-for-agent"}, {"name": "allow-test-deletion"}],
        }
    )
    monkeypatch.setattr(
        precheck.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, payload, ""),
    )
    body, labels, note = precheck.fetch_ticket_metadata("154", tmp_path)
    assert note is None
    assert body is not None and "tests/test_old.py" in body
    assert "allow-test-deletion" in labels


def test_workspace_diff_problems_hints_mcp_config_for_dot_mcp_json() -> None:
    precheck = _load()
    problems = precheck._workspace_diff_problems({"changed_files": [".mcp.json", "mcp_config.json"]})
    assert len(problems) == 1
    assert problems[0].startswith("protected path .mcp.json (")
    assert "mcp_config.json" in problems[0]
    assert "plugin.json" in problems[0]


@pytest.mark.parametrize(
    ("kind", "new_test"),
    [
        (
            "pytest.mark.skipif_env",
            "import shutil\nimport pytest\nfrom app import add\n\n"
            "@pytest.mark.skipif(shutil.which('missing') is None, reason='requires missing tool')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "pytest.mark.skipif_platform",
            "import sys\nimport pytest\nfrom app import add\n\n"
            "@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX only')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "unittest.skipIf_kw_reason",
            "import sys\nimport unittest\nfrom app import add\n\n"
            "@unittest.skipIf(sys.platform == 'win32', reason='POSIX only')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "unittest.skipIf_pos_reason",
            "import sys\nimport unittest\nfrom app import add\n\n"
            "@unittest.skipIf(sys.platform == 'win32', 'POSIX only')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "unittest.skipUnless",
            "import sys\nimport unittest\nfrom app import add\n\n"
            "@unittest.skipUnless(sys.platform.startswith('linux'), reason='Linux only')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "pytestmark_conditional",
            "import sys\nimport pytest\nfrom app import add\n\n"
            "pytestmark = pytest.mark.skipif(sys.platform == 'win32', reason='POSIX only')\n\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
    ],
)
def test_conditional_skipif_with_non_constant_condition_and_reason_is_allowed(
    repo: Path, monkeypatch: pytest.MonkeyPatch, kind: str, new_test: str
) -> None:
    precheck = _load()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    branch = f"agent/implementer/t-192-allow-{kind.replace('.', '-')}"
    _git(repo, "switch", "-qc", branch)
    (repo / "tests" / "test_app.py").write_text(new_test)
    _git(repo, "commit", "-qam", f"allow {kind}")
    _git(repo, "switch", "-q", "main")

    res = precheck.run_precheck(192, branch, project=repo, verify="true")
    assert res["passed"] is True, f"{kind} unexpectedly blocked: {res['blockers']}"
    assert res["blockers"] == []


@pytest.mark.parametrize(
    ("kind", "new_test"),
    [
        (
            "skipif_false_const",
            "import pytest\nfrom app import add\n\n"
            "@pytest.mark.skipif(False, reason='const')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "skipif_not_false_const",
            "import pytest\nfrom app import add\n\n"
            "@pytest.mark.skipif(not False, reason='const')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "skipif_empty_reason",
            "import sys\nimport pytest\nfrom app import add\n\n"
            "@pytest.mark.skipif(sys.platform == 'win32', reason='   ')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "unittest_skipIf_true",
            "import unittest\nfrom app import add\n\n"
            "@unittest.skipIf(True, reason='const')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "unittest_skipIf_no_reason",
            "import sys\nimport unittest\nfrom app import add\n\n"
            "@unittest.skipIf(sys.platform == 'win32')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "unittest_skipUnless_false",
            "import unittest\nfrom app import add\n\n"
            "@unittest.skipUnless(False, reason='const')\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "pytest_skip_call",
            "import pytest\nfrom app import add\n\n"
            "def test_add() -> None:\n    pytest.skip('later')\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
        (
            "pytestmark_list_skipif_true",
            "import pytest\nfrom app import add\n\n"
            "pytestmark = [pytest.mark.skipif(True, reason='const')]\n\n"
            "def test_add() -> None:\n    assert add(1, 2) == 3\n\n"
            "def test_zero() -> None:\n    assert add(0, 0) == 0\n",
        ),
    ],
)
def test_constant_or_unreasoned_skipif_and_unconditional_skips_remain_blocked(
    repo: Path, monkeypatch: pytest.MonkeyPatch, kind: str, new_test: str
) -> None:
    precheck = _load()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    branch = f"agent/implementer/t-192-block-{kind}"
    _git(repo, "switch", "-qc", branch)
    (repo / "tests" / "test_app.py").write_text(new_test)
    _git(repo, "commit", "-qam", f"block {kind}")
    _git(repo, "switch", "-q", "main")

    res = precheck.run_precheck(192, branch, project=repo, verify="true")
    assert res["passed"] is False, f"{kind} should be blocked"
    assert res["blockers"], f"expected blocker for {kind}"


def test_fallback_diff_test_scan_allows_conditional_skipif_and_blocks_constant_or_unreasoned() -> None:
    precheck = _load()
    allowed_diff = "+@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX only')\n+def test_ok():\n"
    assert precheck._fallback_diff_test_scan(allowed_diff, "tests/test_app.py") == []

    no_reason_diff = "+@pytest.mark.skipif(sys.platform == 'win32')\n+def test_bad():\n"
    assert precheck._fallback_diff_test_scan(no_reason_diff, "tests/test_app.py")


def test_test_regression_scan_ignores_non_test_python_files(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    ws_mod = _load_workspace()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    (repo / "helper.py").write_text("def test_helper() -> int:\n    return 1\n")
    _git(repo, "add", "helper.py")
    _git(repo, "commit", "-qm", "add non-test helper")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    branch = "agent/implementer/t-192-nontest-branch"
    _git(repo, "switch", "-qc", branch)
    (repo / "helper.py").write_text(
        "import pytest\n\n@pytest.mark.skip(reason='not a test')\ndef helper() -> int:\n    return 2\n"
    )
    _git(repo, "commit", "-qam", "edit non-test helper")
    _git(repo, "switch", "-q", "main")

    res_branch = precheck.run_precheck(192, branch, project=repo, verify="true", expected_files=["helper.py"])
    assert res_branch["passed"] is True, res_branch["blockers"]

    ws_dir = Path(ws_mod.create_workspace(repo, 192)["ws_dir"])
    (ws_dir / "helper.py").write_text(
        "import pytest\n\n@pytest.mark.skip(reason='not a test')\ndef helper() -> int:\n    return 2\n"
    )
    res_ws = precheck.run_precheck(192, ws=ws_dir, project=repo, verify="true", expected_files=["helper.py"])
    assert res_ws["passed"] is True, res_ws["blockers"]


def test_fetch_ticket_metadata_falls_back_to_gh_when_agent_gh_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    ws_mod = _load_workspace()

    monkeypatch.setattr(
        precheck.shutil,
        "which",
        lambda name: f"/usr/local/bin/{name}" if name in {"agent-gh", "gh"} else None,
    )
    payload = json.dumps(
        {
            "body": "## Expected files\n- `tests/test_app.py`\n",
            "labels": [{"name": "allow-test-deletion"}],
        }
    )

    seen_clis: list[str] = []
    real_run = precheck.subprocess.run

    def fake_run_nonzero(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        cli = Path(cmd[0]).name if cmd else ""
        if cli not in {"agent-gh", "gh"}:
            return real_run(cmd, **kw)  # type: ignore[arg-type]
        seen_clis.append(cli)
        if cli == "agent-gh":
            return subprocess.CompletedProcess(cmd, 1, "", "agent-gh: token rejected")
        return subprocess.CompletedProcess(cmd, 0, payload, "")

    monkeypatch.setattr(precheck.subprocess, "run", fake_run_nonzero)
    body, labels, note = precheck.fetch_ticket_metadata("192", repo)
    assert seen_clis == ["agent-gh", "gh"]
    assert note is None
    assert body is not None and "tests/test_app.py" in body
    assert "allow-test-deletion" in labels

    # Also test OSError / TimeoutExpired fallback and end-to-end allow-test-deletion resolution
    def fake_run_oserror(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        cli = Path(cmd[0]).name if cmd else ""
        if cli not in {"agent-gh", "gh"}:
            return real_run(cmd, **kw)  # type: ignore[arg-type]
        if cli == "agent-gh":
            raise OSError("exec failed")
        return subprocess.CompletedProcess(cmd, 0, payload, "")

    monkeypatch.setattr(precheck.subprocess, "run", fake_run_oserror)
    body2, labels2, note2 = precheck.fetch_ticket_metadata("192", repo)
    assert note2 is None
    assert body2 is not None and "tests/test_app.py" in body2
    assert "allow-test-deletion" in labels2

    ws_dir = Path(ws_mod.create_workspace(repo, 192)["ws_dir"])
    (ws_dir / "tests" / "test_app.py").unlink()
    res = precheck.run_precheck(192, ws=ws_dir, project=repo, verify="true")
    assert res["passed"] is True, res["blockers"]
    assert any("intentional test deletion allowed" in n for n in res["notes"])

    # When both fail, an error note is returned
    def fake_run_both_fail(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        cli = Path(cmd[0]).name if cmd else ""
        if cli not in {"agent-gh", "gh"}:
            return real_run(cmd, **kw)  # type: ignore[arg-type]
        return subprocess.CompletedProcess(cmd, 1, "", f"{cli} failed")

    monkeypatch.setattr(precheck.subprocess, "run", fake_run_both_fail)
    body3, labels3, note3 = precheck.fetch_ticket_metadata("192", repo)
    assert body3 is None
    assert labels3 == frozenset()
    assert note3 is not None and "gh failed" in note3


def test_workspace_diff_problems_permits_exec_bit_and_blocks_other_modes(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    precheck = _load()
    ws_mod = _load_workspace()
    monkeypatch.setattr(precheck.shutil, "which", lambda _name: None)

    # 100755 -> 100644 in real workspace
    script = repo / "run.sh"
    script.write_text("#!/bin/sh\necho hi\n")
    os.chmod(script, 0o755)
    _git(repo, "add", "run.sh")
    _git(repo, "commit", "-qm", "add executable script")

    ws_dir = Path(ws_mod.create_workspace(repo, 192)["ws_dir"])
    os.chmod(ws_dir / "run.sh", 0o644)
    res = precheck.run_precheck(192, ws=ws_dir, project=repo, verify="true", expected_files=["run.sh"])
    assert res["passed"] is True, res["blockers"]

    # Unit-level checks on _workspace_diff_problems
    assert (
        precheck._workspace_diff_problems(
            {
                "changed_files": ["a.sh", "b.sh"],
                "mode_changes": [
                    {"path": "a.sh", "old_mode": "100644", "new_mode": "100755"},
                    {"path": "b.sh", "old_mode": "100755", "new_mode": "100644"},
                ],
            }
        )
        == []
    )
    problems = precheck._workspace_diff_problems(
        {
            "changed_files": ["link", "sub", "weird"],
            "symlinks": ["link"],
            "mode_changes": [
                {"path": "link", "old_mode": "100644", "new_mode": "120000"},
                {"path": "sub", "old_mode": "100644", "new_mode": "160000"},
                {"path": "weird", "old_mode": "100644", "new_mode": "100664"},
            ],
        }
    )
    assert len(problems) == 4
    assert any("120000" in p and "link" in p for p in problems)
    assert any("160000" in p and "sub" in p for p in problems)
    assert any("100664" in p and "weird" in p for p in problems)
