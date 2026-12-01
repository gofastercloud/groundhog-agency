"""Tests for stdlib CoW workspace engine (workspace.py), ops.py ws subcommands, and install.py integration."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_PATH = ROOT / "harness" / ".claude" / "hooks" / "workspace.py"
OPS_PATH = ROOT / "harness" / ".claude" / "hooks" / "ops.py"
INSTALL_PATH = ROOT / "install.py"


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_workspace() -> ModuleType:
    return _load_module("workspace_under_test", WORKSPACE_PATH)


def _load_ops() -> ModuleType:
    return _load_module("ops_for_ws_test", OPS_PATH)


def _load_installer() -> ModuleType:
    return _load_module("installer_for_ws_test", INSTALL_PATH)


def _git(repo: Path, *args: str) -> str:
    env = os.environ | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    proc = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True, env=env)
    return proc.stdout.strip()


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("# Demo\nline 2\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("def main() -> int:\n    return 1\n", encoding="utf-8")
    (repo / "scripts").mkdir()
    script = repo / "scripts" / "run.sh"
    script.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
    script.chmod(0o644)
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n.venv/\n", encoding="utf-8")
    # Excluded runtime dirs that must NOT be copied into .ws/t-<N>
    (repo / ".agency").mkdir()
    (repo / ".agency" / "secret.log").write_text("runtime\n", encoding="utf-8")
    (repo / ".worktrees").mkdir()
    (repo / ".worktrees" / "old").mkdir()
    (repo / ".worktrees" / "old" / "file.txt").write_text("wt\n", encoding="utf-8")
    _git(repo, "add", "README.md", "src/app.py", "scripts/run.sh", ".gitignore")
    _git(repo, "commit", "-qm", "initial commit")
    return repo


def test_workspace_parses_with_python39_syntax_and_stdlib_only() -> None:
    assert WORKSPACE_PATH.is_file(), "harness/.claude/hooks/workspace.py must exist"
    tree = ast.parse(
        WORKSPACE_PATH.read_text(encoding="utf-8"),
        filename=str(WORKSPACE_PATH),
        feature_version=(3, 9),
    )
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in sys.stdlib_module_names
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] in sys.stdlib_module_names


def test_create_workspace_excludes_internal_dirs_and_records_meta(tmp_path: Path) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)
    head_sha = _git(repo, "rev-parse", "HEAD")

    result = ws.create_workspace(repo, 118)
    ws_dir = Path(result["ws_dir"])

    assert ws_dir == (repo / ".ws" / "t-118").resolve()
    assert ws_dir.is_dir()
    assert (ws_dir / "README.md").read_text(encoding="utf-8") == "# Demo\nline 2\n"
    assert (ws_dir / "src" / "app.py").is_file()

    # Excluded directories must not exist in workspace
    for excluded in (".git", ".ws", ".worktrees", ".agency"):
        assert not (ws_dir / excluded).exists(), f"{excluded} must be excluded"

    # Metadata file must be recorded accurately
    meta_path = ws_dir / ".ws-meta.json"
    assert meta_path.is_file()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["ticket"] == 118
    assert meta["base_commit"] == head_sha
    assert meta["base_branch"] == "main"
    assert isinstance(meta["created_at"], str) and "T" in meta["created_at"]


def test_create_workspace_uses_platform_cow_flags_and_falls_back_to_stdlib(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)

    # 1. Verify macOS invokes `cp -c -R`
    seen_cmds: list[list[str]] = []
    real_run = subprocess.run

    def fake_darwin_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        if cmd and cmd[0] == "cp":
            seen_cmds.append(list(cmd))
            # Simulate failure so fallback is also exercised on the next check
            return subprocess.CompletedProcess(
                args=cmd, returncode=1, stdout="", stderr="clone not supported"
            )
        return real_run(cmd, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ws.sys, "platform", "darwin")
    monkeypatch.setattr(ws.subprocess, "run", fake_darwin_run)

    res_fallback = ws.create_workspace(repo, 10)
    assert seen_cmds, "expected cp invocation on darwin"
    assert seen_cmds[0][:3] == ["cp", "-c", "-R"]
    assert res_fallback["copy_mode"] == "stdlib"
    ws_dir_10 = Path(res_fallback["ws_dir"])
    assert (ws_dir_10 / "src" / "app.py").is_file()
    assert not (ws_dir_10 / ".git").exists()

    # 2. Verify Linux invokes `cp --reflink=auto -R`
    seen_cmds.clear()
    monkeypatch.setattr(ws.sys, "platform", "linux")
    res_linux_fallback = ws.create_workspace(repo, 11)
    assert seen_cmds, "expected cp invocation on linux"
    assert seen_cmds[0][:3] == ["cp", "--reflink=auto", "-R"]
    assert res_linux_fallback["copy_mode"] == "stdlib"
    assert (Path(res_linux_fallback["ws_dir"]) / "README.md").is_file()


def test_diff_workspace_detects_added_modified_deleted_binary_symlink_and_mode(tmp_path: Path) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)

    res = ws.create_workspace(repo, 42)
    ws_dir = Path(res["ws_dir"])
    repo_status_after_create = _git(repo, "status", "--porcelain")

    # Clean workspace right after creation should have empty diff (and exclude .ws-meta.json)
    clean_diff = ws.diff_workspace(repo, ws_dir)
    assert clean_diff["changed_files"] == []
    assert clean_diff["unified_diff"] == ""
    assert ".ws-meta.json" not in clean_diff["changed_files"]

    # 1. Added text file
    (ws_dir / "src" / "new_mod.py").write_text("VALUE = 42\n", encoding="utf-8")
    # 2. Modified text file
    (ws_dir / "src" / "app.py").write_text("def main() -> int:\n    return 2\n", encoding="utf-8")
    # 3. Deleted text file
    (ws_dir / "README.md").unlink()
    # 4. Binary file
    (ws_dir / "logo.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    # 5. Symlink
    (ws_dir / "link.py").symlink_to("src/app.py")
    # 6. Mode change (make scripts/run.sh executable)
    run_sh = ws_dir / "scripts" / "run.sh"
    run_sh.chmod(run_sh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    # 7. Gitignored file must be ignored by diff
    (ws_dir / "__pycache__").mkdir()
    (ws_dir / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"\x00\x01")

    diff1 = ws.diff_workspace(repo, ws_dir)
    diff2 = ws.diff_workspace(repo, ws_dir)

    # Deterministic output
    assert diff1 == diff2

    assert diff1["additions"] == ["link.py", "logo.bin", "src/new_mod.py"]
    assert diff1["deletions"] == ["README.md"]
    assert diff1["binary_paths"] == ["logo.bin"]
    assert diff1["symlinks"] == ["link.py"]
    assert diff1["mode_changes"] == [{"path": "scripts/run.sh", "old_mode": "100644", "new_mode": "100755"}]
    assert diff1["changed_files"] == [
        "README.md",
        "link.py",
        "logo.bin",
        "scripts/run.sh",
        "src/app.py",
        "src/new_mod.py",
    ]
    assert "diff --git a/src/app.py b/src/app.py" in diff1["unified_diff"]
    assert "-    return 1" in diff1["unified_diff"]
    assert "+    return 2" in diff1["unified_diff"]
    assert "diff --git a/src/new_mod.py b/src/new_mod.py" in diff1["unified_diff"]
    assert "diff --git a/README.md b/README.md" in diff1["unified_diff"]
    assert "Binary files" in diff1["unified_diff"]
    assert ".ws-meta.json" not in diff1["unified_diff"]

    # Main repo checkout must remain untouched
    assert _git(repo, "status", "--porcelain") == repo_status_after_create
    assert _git(repo, "diff", "HEAD") == ""
    assert (repo / "README.md").is_file()
    assert not (repo / "src" / "new_mod.py").exists()


def test_clean_workspace_refuses_paths_outside_dot_ws(tmp_path: Path) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("safe\n", encoding="utf-8")

    # Refuse outside path
    with pytest.raises(ValueError, match=r"outside"):
        ws.clean_workspace(repo, outside)
    assert (outside / "keep.txt").is_file()

    # Refuse .ws root itself
    (repo / ".ws").mkdir(exist_ok=True)
    with pytest.raises(ValueError, match=r"outside"):
        ws.clean_workspace(repo, repo / ".ws")

    # Refuse symlink inside .ws pointing outside
    evil_link = repo / ".ws" / "t-999"
    evil_link.symlink_to(outside)
    with pytest.raises(ValueError, match=r"symlink|outside"):
        ws.clean_workspace(repo, evil_link)
    assert (outside / "keep.txt").is_file()
    evil_link.unlink()

    # Safe cleanup removes valid .ws/t-7
    created = ws.create_workspace(repo, 7)
    ws_dir = Path(created["ws_dir"])
    assert ws_dir.is_dir()
    cleaned = ws.clean_workspace(repo, ws_dir)
    assert cleaned["cleaned"] is True
    assert not ws_dir.exists()


def test_ops_ws_subcommands_create_status_diff_clean(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    repo = _make_repo(tmp_path)

    # create
    rc = ops.main(["ws", "create", "118", "--project", str(repo)])
    assert rc == 0
    created = json.loads(capsys.readouterr().out)
    assert created["ticket"] == 118
    ws_dir = Path(created["ws_dir"])
    assert ws_dir.is_dir()

    # modify a file in workspace
    (ws_dir / "src" / "app.py").write_text("def main() -> int:\n    return 99\n", encoding="utf-8")

    # status (single ticket)
    rc = ops.main(["ws", "status", "118", "--project", str(repo)])
    assert rc == 0
    st = json.loads(capsys.readouterr().out)
    assert st["ticket"] == 118
    assert st["dirty"] is True
    assert st["changed_files"] == ["src/app.py"]

    # status (all)
    rc = ops.main(["ws", "status", "--project", str(repo)])
    assert rc == 0
    st_all = json.loads(capsys.readouterr().out)
    assert len(st_all["workspaces"]) == 1
    assert st_all["workspaces"][0]["ticket"] == 118

    # diff
    rc = ops.main(["ws", "diff", "118", "--project", str(repo)])
    assert rc == 0
    diff_out = json.loads(capsys.readouterr().out)
    assert diff_out["changed_files"] == ["src/app.py"]
    assert "+    return 99" in diff_out["unified_diff"]

    # clean refuses outside path
    outside = tmp_path / "outside-cli"
    outside.mkdir()
    rc = ops.main(["ws", "clean", "--path", str(outside), "--project", str(repo)])
    assert rc == 1
    assert "outside" in capsys.readouterr().err
    assert outside.is_dir()

    # clean valid ticket
    rc = ops.main(["ws", "clean", "118", "--project", str(repo)])
    assert rc == 0
    clean_out = json.loads(capsys.readouterr().out)
    assert clean_out["cleaned"] is True
    assert not ws_dir.exists()


def test_install_bundles_workspace_py_and_excludes_dot_ws(tmp_path: Path) -> None:
    installer = _load_installer()
    repo = _make_repo(tmp_path)

    res = installer.install(repo, owner="@alice")
    assert (repo / ".claude" / "hooks" / "workspace.py").is_file()
    assert (repo / ".agents" / "workspace.py").is_file()
    assert ".claude/hooks/workspace.py" in res.written
    assert ".agents/workspace.py" in res.written

    exclude_lines = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()
    assert ".ws/" in exclude_lines


def test_create_workspace_rejects_existing_without_force_and_replaces_with_force(tmp_path: Path) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)

    res1 = ws.create_workspace(repo, 55)
    ws_dir = Path(res1["ws_dir"])
    (ws_dir / "marker.txt").write_text("stale\n", encoding="utf-8")

    with pytest.raises(ValueError, match="already exists"):
        ws.create_workspace(repo, 55)

    res2 = ws.create_workspace(repo, 55, force=True)
    assert Path(res2["ws_dir"]) == ws_dir
    assert not (ws_dir / "marker.txt").exists()


def test_clean_workspace_refuses_relative_traversal_outside_dot_ws(tmp_path: Path) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)
    (repo / ".ws").mkdir(exist_ok=True)
    with pytest.raises(ValueError, match="outside"):
        ws.clean_workspace(repo, Path(".ws/../src"))
    assert (repo / "src" / "app.py").is_file()
