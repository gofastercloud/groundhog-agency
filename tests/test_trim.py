"""Tests for the CLI output compressor (harness/.claude/hooks/trim.py)."""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

TRIM_PATH = Path(__file__).resolve().parents[1] / "harness" / ".claude" / "hooks" / "trim.py"


def _load_trim() -> ModuleType:
    spec = importlib.util.spec_from_file_location("trim", TRIM_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["trim"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_trim_parses_with_python39_syntax_and_is_stdlib_only() -> None:
    source = TRIM_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(TRIM_PATH), feature_version=(3, 9))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= sys.stdlib_module_names


@pytest.mark.parametrize("tool", ["pytest", "git", "gh", "ruff", "cargo", "npm"])
def test_rtk_delegation_for_supported_commands(
    tool: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    trim = _load_trim()
    calls: list[list[str]] = []

    def fake_which(name: str) -> str | None:
        return "/usr/local/bin/rtk" if name == "rtk" else None

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=f"rtk:{tool} ok\n", stderr="")

    monkeypatch.setattr(trim.shutil, "which", fake_which)
    monkeypatch.setattr(trim.subprocess, "run", fake_run)

    rc = trim.main(["--", tool, "--version"])
    assert rc == 0
    assert calls == [["/usr/local/bin/rtk", tool, "--version"]]
    captured = capsys.readouterr()
    assert f"rtk:{tool} ok" in captured.out


def test_rtk_delegation_preserves_nonzero_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    trim = _load_trim()
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 7, stdout="1 failed\n", stderr="rtk err\n")

    monkeypatch.setattr(trim.shutil, "which", lambda name: "/opt/bin/rtk" if name == "rtk" else None)
    monkeypatch.setattr(trim.subprocess, "run", fake_run)

    rc = trim.main(["--", "pytest", "-q"])
    assert rc == 7
    assert len(calls) == 1
    assert calls[0][0] == "/opt/bin/rtk"
    captured = capsys.readouterr()
    assert "1 failed" in captured.out
    assert "rtk err" in captured.err


def test_rtk_not_used_for_unsupported_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    trim = _load_trim()
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="hello\n", stderr="")

    monkeypatch.setattr(trim.shutil, "which", lambda name: "/opt/bin/rtk" if name == "rtk" else None)
    monkeypatch.setattr(trim.subprocess, "run", fake_run)

    rc = trim.main(["--", "echo", "hello"])
    assert rc == 0
    assert calls == [["echo", "hello"]]
    assert capsys.readouterr().out.strip() == "hello"


def test_stdlib_fallback_when_rtk_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    trim = _load_trim()
    calls: list[list[str]] = []
    passing_pytest = (
        "============================= test session starts ==============================\n"
        "platform darwin -- Python 3.13.1, pytest-8.4.2, pluggy-1.6.0\n"
        "rootdir: /tmp/repo\n"
        "collected 12 items\n\n"
        "tests/test_a.py ............                                             [100%]\n\n"
        "============================== 12 passed in 0.14s ==============================\n"
    )

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=passing_pytest, stderr="")

    monkeypatch.setattr(trim.shutil, "which", lambda _name: None)
    monkeypatch.setattr(trim.subprocess, "run", fake_run)

    rc = trim.main(["--", "pytest"])
    assert rc == 0
    assert calls == [["pytest"]]
    out = capsys.readouterr().out.strip()
    assert len(out.splitlines()) == 1
    assert "12 passed in 0.14s" in out


def test_strip_ansi_and_spinners() -> None:
    trim = _load_trim()
    raw = (
        "\x1b[?25l\x1b[36m⠋ Installing...\x1b[0m\r"
        "\x1b[2K\x1b[36m⠙ Installing...\x1b[0m\r"
        "\x1b[2K\x1b[32mDone!\x1b[0m\x1b[?25h\n"
        "\x1b]8;;https://example.com\x07link\x1b]8;;\x07\n"
        "|\x08/\x08-\x08\\\x08ready\n"
    )
    cleaned = trim.strip_ansi_and_spinners(raw)
    assert "\x1b" not in cleaned
    assert "\r" not in cleaned
    assert "\x08" not in cleaned
    assert "Installing..." not in cleaned
    assert "Done!" in cleaned
    assert "link" in cleaned
    assert "ready" in cleaned


def test_pytest_passing_collapses_to_one_line() -> None:
    trim = _load_trim()
    raw = (
        "============================= test session starts ==============================\n"
        "platform darwin -- Python 3.9.6, pytest-8.0.0\n"
        "rootdir: /repo\n"
        "configfile: pyproject.toml\n"
        "collected 42 items\n\n"
        "tests/test_one.py::test_alpha PASSED                                     [  2%]\n"
        "tests/test_one.py::test_beta PASSED                                      [  4%]\n"
        "tests/test_two.py ........................................               [100%]\n\n"
        "======================== 41 passed, 1 skipped in 1.23s =========================\n"
    )
    out = trim.compress_output(raw, ["pytest", "-v"], returncode=0)
    lines = [line for line in out.splitlines() if line.strip()]
    assert len(lines) == 1
    assert "41 passed, 1 skipped in 1.23s" in lines[0]


def test_pytest_failing_preserves_failure_names_and_concise_tracebacks() -> None:
    trim = _load_trim()
    passing_lines = "\n".join(
        f"tests/test_suite.py::test_ok_{i} PASSED                                  [ 50%]" for i in range(40)
    )
    raw = (
        "============================= test session starts ==============================\n"
        "platform darwin -- Python 3.13.1, pytest-8.4.2\n"
        "rootdir: /repo\n"
        "configfile: pyproject.toml\n"
        "collected 42 items\n\n"
        f"{passing_lines}\n"
        "tests/test_suite.py::TestAuth::test_rejects_expired_token FAILED         [ 97%]\n"
        "tests/test_suite.py::test_rate_limit FAILED                              [100%]\n\n"
        "=================================== FAILURES ===================================\n"
        "___________________ TestAuth.test_rejects_expired_token ____________________\n\n"
        "    def test_rejects_expired_token(self):\n"
        "        token = make_expired()\n"
        ">       assert verify(token) is False\n"
        "E       AssertionError: assert True is False\n\n"
        "tests/test_suite.py:88: AssertionError\n"
        "_______________________________ test_rate_limit ________________________________\n\n"
        "    def test_rate_limit():\n"
        ">       assert limit() == 10\n"
        "E       assert 11 == 10\n\n"
        "tests/test_suite.py:104: AssertionError\n"
        "=========================== short test summary info ============================ \n"
        "FAILED tests/test_suite.py::TestAuth::test_rejects_expired_token"
        " - AssertionError: assert True is False\n"
        "FAILED tests/test_suite.py::test_rate_limit - assert 11 == 10\n"
        "========================= 2 failed, 40 passed in 0.85s =========================\n"
    )
    out = trim.compress_output(raw, ["pytest", "-v"], returncode=1)
    assert "test_ok_0" not in out
    assert "platform darwin" not in out
    assert "tests/test_suite.py::TestAuth::test_rejects_expired_token" in out
    assert "tests/test_suite.py::test_rate_limit" in out
    assert "AssertionError: assert True is False" in out
    assert "assert 11 == 10" in out
    assert "tests/test_suite.py:88: AssertionError" in out
    assert "2 failed, 40 passed in 0.85s" in out


def test_git_status_and_diff_boilerplate_trimmed() -> None:
    trim = _load_trim()
    status_raw = (
        "On branch agent/implementer/t-35-trim-py\n"
        "Changes to be committed:\n"
        '  (use "git restore --staged <file>..." to unstage)\n\n'
        "\tmodified:   harness/.claude/hooks/trim.py\n\n"
        "Changes not staged for commit:\n"
        '  (use "git add <file>..." to update what will be committed)\n'
        '  (use "git restore <file>..." to discard changes)\n\n'
        "\tmodified:   tests/test_trim.py\n\n"
        "Untracked files:\n"
        '  (use "git add <file>..." to include in what will be committed)\n\n'
        "\tscratch.txt\n"
    )
    status_out = trim.compress_output(status_raw, ["git", "status"], returncode=0)
    assert '(use "git ' not in status_out
    assert "On branch agent/implementer/t-35-trim-py" in status_out
    assert "harness/.claude/hooks/trim.py" in status_out
    assert "tests/test_trim.py" in status_out
    assert "scratch.txt" in status_out

    diff_raw = (
        "diff --git a/foo.py b/foo.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/foo.py\n"
        "+++ b/foo.py\n"
        "@@ -1,3 +1,3 @@\n"
        "-old_val = 1\n"
        "+new_val = 2\n"
        "diff --git a/added.py b/added.py\n"
        "new file mode 100644\n"
        "index 0000000..3333333\n"
        "--- /dev/null\n"
        "+++ b/added.py\n"
        "@@ -0,0 +1 @@\n"
        "+print('hi')\n"
    )
    diff_out = trim.compress_output(diff_raw, ["git", "diff"], returncode=0)
    assert "index 1111111..2222222" not in diff_out
    assert "index 0000000..3333333" not in diff_out
    assert "--- a/foo.py" not in diff_out
    assert "+++ b/foo.py" not in diff_out
    assert "diff --git a/foo.py b/foo.py" in diff_out
    assert "-old_val = 1" in diff_out
    assert "+new_val = 2" in diff_out
    assert "--- /dev/null" in diff_out
    assert "+print('hi')" in diff_out


def test_truncation_caps_at_4000_chars_with_head_and_tail() -> None:
    trim = _load_trim()
    lines = ["HEAD_MARKER_LINE"] + [f"middle noise line {i:04d} " + ("x" * 60) for i in range(150)]
    lines.append("TAIL_MARKER_LINE")
    raw = "\n".join(lines) + "\n"
    assert len(raw) > 8000

    out = trim.compress_output(raw, ["cat", "big.log"], returncode=0)
    assert len(out) <= 4000
    assert "HEAD_MARKER_LINE" in out
    assert "TAIL_MARKER_LINE" in out
    assert "truncated" in out


def test_nonzero_exit_preserves_exit_code_and_error_lines_under_truncation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    trim = _load_trim()
    noise = "\n".join(f"info line {i:04d} " + ("." * 60) for i in range(120))
    stdout_payload = (
        f"START_LINE\n{noise[: len(noise) // 2]}\n"
        "ERROR: critical failure in step 42\n"
        "Traceback (most recent call last):\n"
        "ValueError: invalid configuration\n"
        f"{noise[len(noise) // 2 :]}\nEND_LINE\n"
    )
    assert len(stdout_payload) > 8000

    monkeypatch.setattr(trim.shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        trim.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(
            cmd, 42, stdout=stdout_payload, stderr="fatal: stderr failure\n"
        ),
    )

    rc = trim.main(["--", "custom-tool", "--run"])
    assert rc == 42
    captured = capsys.readouterr()
    assert len(captured.out) + len(captured.err) <= 4000
    assert "ERROR: critical failure in step 42" in captured.out
    assert "ValueError: invalid configuration" in captured.out
    assert "fatal: stderr failure" in captured.err


def test_pytest_failing_trims_long_traceback_concisely() -> None:
    trim = _load_trim()
    frames = "\n".join(f"    x = step_{i}(x)  # frame {i}" for i in range(40))
    raw = (
        "=================================== FAILURES ===================================\n"
        "_________________________________ test_deep ____________________________________\n\n"
        "    def test_deep():\n"
        f"{frames}\n"
        ">       assert x == 1\n"
        "E       AssertionError: assert 0 == 1\n\n"
        "tests/test_deep.py:55: AssertionError\n"
        "=========================== short test summary info ============================\n"
        "FAILED tests/test_deep.py::test_deep - AssertionError: assert 0 == 1\n"
        "============================== 1 failed in 0.12s ===============================\n"
    )
    out = trim.compress_output(raw, ["uv", "run", "pytest"], returncode=1)
    assert "traceback lines trimmed" in out
    assert ">       assert x == 1" in out
    assert "E       AssertionError: assert 0 == 1" in out
    assert "tests/test_deep.py:55: AssertionError" in out
    assert "FAILED tests/test_deep.py::test_deep" in out


def test_git_dash_c_status_and_boundary_error_preservation() -> None:
    trim = _load_trim()
    status = 'On branch main\n  (use "git add <file>..." to update)\n\tmodified:   a.py\n'
    out = trim.compress_output(status, ["git", "-C", "/tmp/repo", "status"], returncode=0)
    assert '(use "git ' not in out
    assert "modified:   a.py" in out

    # Error line placed near the head/tail cutoff must still be preserved under truncation.
    lines = [f"info {i:04d} " + ("a" * 60) for i in range(40)]
    lines.insert(22, "tests/test_x.py:12: AssertionError")
    lines.append("TAIL_OK")
    raw = "\n".join(lines) + "\n"
    trimmed = trim.truncate_head_tail(raw, max_chars=1200, preserve_errors=True)
    assert len(trimmed) <= 1200
    assert "tests/test_x.py:12: AssertionError" in trimmed
    assert "info 0000" in trimmed
    assert "TAIL_OK" in trimmed


def test_cli_subprocess_invocation_and_error_exit_codes() -> None:
    ok = subprocess.run(
        [sys.executable, str(TRIM_PATH), "--", sys.executable, "-c", "print('\\x1b[31mhi\\x1b[0m')"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0
    assert ok.stdout.strip() == "hi"

    fail = subprocess.run(
        [
            sys.executable,
            str(TRIM_PATH),
            "--",
            sys.executable,
            "-c",
            "import sys; sys.stderr.write('boom\\n'); sys.exit(3)",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert fail.returncode == 3
    assert "boom" in fail.stderr

    missing = subprocess.run(
        [sys.executable, str(TRIM_PATH), "--", "nonexistent-command-xyz-35"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing.returncode == 127

    no_cmd = subprocess.run(
        [sys.executable, str(TRIM_PATH), "--"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert no_cmd.returncode == 2


def test_diagnostic_lines_preserved_and_capped_for_ruff_pyright_ty_and_npm_test() -> None:
    trim = _load_trim()
    noise = "\n".join(f"checking module {i:04d} " + ("." * 60) for i in range(120))
    half = len(noise) // 2

    ruff_raw = (
        f"{noise[:half]}\n"
        "src/app.py:12:5: F401 [*] `os` imported but unused\n"
        "E501 Line too long (125 > 100)\n"
        " --> src/app.py:44:101\n"
        f"{noise[half:]}\n"
        "Found 2 errors.\n"
    )
    ruff_out = trim.compress_output(ruff_raw, ["ruff", "check", "."], returncode=1)
    assert len(ruff_out) <= 4000
    assert "src/app.py:12:5: F401" in ruff_out
    assert "E501 Line too long" in ruff_out
    assert "--> src/app.py:44:101" in ruff_out
    assert "Found 2 errors." in ruff_out

    pyright_raw = (
        f"{noise[:half]}\n"
        '  src/app.py:42:10 - error: Argument of type "str" cannot be assigned '
        'to parameter "x" (reportArgumentType)\n'
        f"{noise[half:]}\n"
        "1 error, 0 warnings, 0 informations\n"
    )
    pyright_out = trim.compress_output(pyright_raw, ["pyright"], returncode=1)
    assert len(pyright_out) <= 4000
    assert "src/app.py:42:10 - error:" in pyright_out
    assert "1 error, 0 warnings" in pyright_out

    ty_raw = (
        f"{noise[:half]}\n"
        "error[invalid-assignment]: Object of type `str` is not assignable to `int`\n"
        " --> src/app.py:19:5\n"
        f"{noise[half:]}\n"
        "Found 1 diagnostic\n"
    )
    ty_out = trim.compress_output(ty_raw, ["ty", "check"], returncode=1)
    assert len(ty_out) <= 4000
    assert "error[invalid-assignment]:" in ty_out
    assert "--> src/app.py:19:5" in ty_out
    assert "Found 1 diagnostic" in ty_out

    npm_raw = (
        f"{noise[:half]}\n"
        "FAIL src/widget.test.ts\n"
        "  ● Widget > renders label\n"
        "    AssertionError: expected 'foo' to equal 'bar'\n"
        f"{noise[half:]}\n"
        "Tests:       1 failed, 14 passed, 15 total\n"
        "npm ERR! Test failed.\n"
    )
    npm_out = trim.compress_output(npm_raw, ["npm", "test"], returncode=1)
    assert len(npm_out) <= 4000
    assert "FAIL src/widget.test.ts" in npm_out
    assert "● Widget > renders label" in npm_out
    assert "AssertionError:" in npm_out
    assert "Tests:       1 failed" in npm_out
    assert "npm ERR! Test failed." in npm_out


def test_many_diagnostic_lines_still_capped_at_4000_chars() -> None:
    trim = _load_trim()
    many_diags = (
        "\n".join(
            f"src/mod_{i:03d}.py:{i + 1}:1: F401 `unused_{i:03d}` imported but unused in module"
            for i in range(150)
        )
        + "\nFound 150 errors.\n"
    )
    assert len(many_diags) > 8000

    out = trim.compress_output(many_diags, ["uv", "run", "ruff", "check", "."], returncode=1)
    assert len(out) <= 4000
    assert "src/mod_000.py:1:1: F401" in out
    assert "Found 150 errors." in out


def test_trim_logs_trim_saved_event_to_agency_events_jsonl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    trim = _load_trim()
    non_git = tmp_path / "plain"
    non_git.mkdir()
    monkeypatch.chdir(non_git)
    monkeypatch.setattr(trim.shutil, "which", lambda _name: None)

    passing_pytest = (
        "============================= test session starts ==============================\n"
        "platform darwin -- Python 3.13.1, pytest-8.4.2\n"
        "collected 12 items\n\n"
        "tests/test_a.py ............                                             [100%]\n\n"
        "============================== 12 passed in 0.14s ==============================\n"
    )
    monkeypatch.setattr(
        trim.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout=passing_pytest, stderr=""),
    )
    assert trim.main(["--", "pytest", "-q"]) == 0
    capsys.readouterr()

    events_file = non_git / ".agency" / "events.jsonl"
    assert events_file.is_file()
    records = [
        json.loads(line) for line in events_file.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    assert len(records) == 1
    rec = records[0]
    assert rec["event"] == "trim_saved"
    assert rec["raw_chars"] == len(passing_pytest)
    assert rec["trimmed_chars"] < rec["raw_chars"]
    assert rec["saved_chars"] == rec["raw_chars"] - rec["trimmed_chars"]
    assert rec["saved_chars"] > 0
    assert rec["cmd"] == "pytest -q"

    # Zero savings -> must not append an event.
    monkeypatch.setattr(
        trim.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr=""),
    )
    assert trim.main(["--", "echo", "ok"]) == 0
    capsys.readouterr()
    after_zero = [line for line in events_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(after_zero) == 1

    # Best-effort: symlinked/unwritable events.jsonl must never break tool execution or exit code.
    events_file.unlink()
    events_file.symlink_to(tmp_path / "nowhere")
    monkeypatch.setattr(
        trim.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 5, stdout=passing_pytest, stderr=""),
    )
    assert trim.main(["--", "pytest", "-q"]) == 5


def test_trim_resolves_worktree_events_to_primary_repo_agency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json
    import os

    trim = _load_trim()
    env = os.environ | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    primary = tmp_path / "primary"
    primary.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=primary, check=True, env=env)
    (primary / "a.txt").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=primary, check=True, env=env)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=primary, check=True, env=env)
    wt = tmp_path / "wt"
    subprocess.run(
        ["git", "worktree", "add", "-q", "-b", "t-109-trim", str(wt)], cwd=primary, check=True, env=env
    )

    monkeypatch.chdir(wt)
    monkeypatch.setattr(trim.shutil, "which", lambda _name: None)
    verbose = "\n".join(f"line {i:04d} " + ("x" * 60) for i in range(120)) + "\n"
    monkeypatch.setattr(
        trim.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout=verbose, stderr=""),
    )
    assert trim.main(["--", "cat", "big.log"]) == 0
    capsys.readouterr()

    assert not (wt / ".agency").exists()
    events_file = primary / ".agency" / "events.jsonl"
    assert events_file.is_file()
    records = [
        json.loads(line) for line in events_file.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    assert len(records) == 1
    assert records[0]["event"] == "trim_saved"
    assert records[0]["saved_chars"] > 0
