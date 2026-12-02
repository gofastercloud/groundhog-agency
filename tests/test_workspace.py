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
WORKSPACE_PATH = ROOT / "harness" / "tools" / "workspace.py"
OPS_PATH = ROOT / "harness" / "tools" / "ops.py"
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
    assert (repo / ".agents" / "workspace.py").is_file()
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


def test_create_workspace_overlays_clean_base_files_when_parent_is_dirty(tmp_path: Path) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)

    # Track STATUS.md, an executable script, and a symlink in base_commit
    (repo / "STATUS.md").write_text("# Status\nbase state\n", encoding="utf-8")
    exec_script = repo / "scripts" / "deploy.sh"
    exec_script.write_text("#!/bin/sh\necho deploy\n", encoding="utf-8")
    exec_script.chmod(0o755)
    (repo / "app_link.py").symlink_to("src/app.py")
    _git(repo, "add", "STATUS.md", "scripts/deploy.sh", "app_link.py")
    _git(repo, "commit", "-qm", "add status, executable script, and symlink")

    # Add an untracked gitignored cache (.venv) that must be preserved via CoW
    (repo / ".venv").mkdir()
    (repo / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")

    # Dirty the parent working tree:
    # 1. Modified tracked file (STATUS.md, unstaged)
    (repo / "STATUS.md").write_text("# Status\nuncommitted local edit\n", encoding="utf-8")
    # 2. Modified tracked file (src/app.py, staged)
    (repo / "src" / "app.py").write_text("def main() -> int:\n    return 999\n", encoding="utf-8")
    _git(repo, "add", "src/app.py")
    # 3. Deleted tracked file (README.md, unstaged)
    (repo / "README.md").unlink()
    # 4. Deleted executable tracked file (scripts/deploy.sh, staged via rm)
    _git(repo, "rm", "-q", "scripts/deploy.sh")
    # 5. Modified symlink replaced by regular file
    (repo / "app_link.py").unlink()
    (repo / "app_link.py").write_text("not a symlink\n", encoding="utf-8")
    # 6. Staged new file not in base_commit (in a new subdirectory)
    (repo / "staged_dir").mkdir()
    (repo / "staged_dir" / "new_staged.txt").write_text("staged only\n", encoding="utf-8")
    _git(repo, "add", "staged_dir/new_staged.txt")

    parent_status_before = _git(repo, "status", "--porcelain", "--", ".", ":!.ws")

    res = ws.create_workspace(repo, 142)
    ws_dir = Path(res["ws_dir"])

    # Workspace tracked files match base_commit
    assert (ws_dir / "STATUS.md").read_text(encoding="utf-8") == "# Status\nbase state\n"
    assert (ws_dir / "src" / "app.py").read_text(encoding="utf-8") == "def main() -> int:\n    return 1\n"
    assert (ws_dir / "README.md").read_text(encoding="utf-8") == "# Demo\nline 2\n"
    ws_deploy = ws_dir / "scripts" / "deploy.sh"
    assert ws_deploy.read_text(encoding="utf-8") == "#!/bin/sh\necho deploy\n"
    assert ws_deploy.stat().st_mode & 0o111, "executable bit must be restored from base_commit"
    assert (ws_dir / "app_link.py").is_symlink()
    assert os.readlink(ws_dir / "app_link.py") == "src/app.py"
    assert not (ws_dir / "staged_dir" / "new_staged.txt").exists()

    # Untracked gitignored cache (.venv) is preserved
    assert (ws_dir / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8") == "home = /usr/bin\n"

    # diff_workspace reports zero changes immediately after create_workspace
    diff = ws.diff_workspace(repo, ws_dir)
    assert diff["changed_files"] == []
    assert diff["unified_diff"] == ""

    # Parent working tree and index remain completely untouched
    assert _git(repo, "status", "--porcelain", "--", ".", ":!.ws") == parent_status_before
    assert (repo / "STATUS.md").read_text(encoding="utf-8") == "# Status\nuncommitted local edit\n"
    assert (repo / "src" / "app.py").read_text(encoding="utf-8") == "def main() -> int:\n    return 999\n"
    assert not (repo / "README.md").exists()
    assert not (repo / "scripts" / "deploy.sh").exists()
    assert not (repo / "app_link.py").is_symlink()
    assert (repo / "staged_dir" / "new_staged.txt").read_text(encoding="utf-8") == "staged only\n"


def test_create_workspace_with_explicit_base_ref_overlays_target_commit(tmp_path: Path) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    # Make a second commit on main that modifies, deletes, and adds files
    (repo / "README.md").write_text("# Demo v2\n", encoding="utf-8")
    (repo / "scripts" / "run.sh").unlink()
    (repo / "later.txt").write_text("added in second commit\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "second commit")

    # Also add an uncommitted edit on top of HEAD
    (repo / "src" / "app.py").write_text("def main() -> int:\n    return 77\n", encoding="utf-8")
    parent_status_before = _git(repo, "status", "--porcelain", "--", ".", ":!.ws")

    res = ws.create_workspace(repo, 143, base=base_sha)
    ws_dir = Path(res["ws_dir"])

    assert res["base_commit"] == base_sha
    assert (ws_dir / "README.md").read_text(encoding="utf-8") == "# Demo\nline 2\n"
    assert (ws_dir / "scripts" / "run.sh").read_text(encoding="utf-8") == "#!/bin/sh\necho hi\n"
    assert (ws_dir / "src" / "app.py").read_text(encoding="utf-8") == "def main() -> int:\n    return 1\n"
    assert not (ws_dir / "later.txt").exists()

    diff = ws.diff_workspace(repo, ws_dir)
    assert diff["changed_files"] == []
    assert diff["unified_diff"] == ""

    # Parent repo remains at second commit with uncommitted edit intact
    assert _git(repo, "status", "--porcelain", "--", ".", ":!.ws") == parent_status_before
    assert (repo / "README.md").read_text(encoding="utf-8") == "# Demo v2\n"
    assert (repo / "later.txt").is_file()
    assert not (repo / "scripts" / "run.sh").exists()
    assert (repo / "src" / "app.py").read_text(encoding="utf-8") == "def main() -> int:\n    return 77\n"


def test_create_workspace_clean_repo_skips_blob_extraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)

    real_read_blobs = ws._read_git_blobs
    blob_calls: list[list[str]] = []

    def spy_read_blobs(project: Path, oids: object) -> dict[str, bytes]:
        oid_list = list(oids)  # type: ignore[arg-type]
        blob_calls.append(oid_list)
        return real_read_blobs(project, oid_list)

    monkeypatch.setattr(ws, "_read_git_blobs", spy_read_blobs)

    res = ws.create_workspace(repo, 144)
    assert blob_calls == [], "clean repo should not extract any blobs during create_workspace()"
    ws_dir = Path(res["ws_dir"])
    assert (ws_dir / "README.md").read_text(encoding="utf-8") == "# Demo\nline 2\n"
    diff = ws.diff_workspace(repo, ws_dir)
    assert diff["changed_files"] == []


def test_create_workspace_prunes_untracked_non_ignored_files_and_preserves_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)

    # Untracked non-ignored files and symlinks at root, in tracked dir, and in untracked dir
    (repo / "scratch.txt").write_text("do not leak\n", encoding="utf-8")
    (repo / "src" / "temp_helper.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "untracked_dir").mkdir()
    (repo / "untracked_dir" / "leak.txt").write_text("nested leak\n", encoding="utf-8")
    (repo / "untracked_link.txt").symlink_to("README.md")
    (repo / "untracked_dir_link").symlink_to("src")

    # Gitignored caches that MUST be preserved (including inside untracked_dir)
    (repo / ".venv").mkdir()
    (repo / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
    (repo / "untracked_dir" / "keep.pyc").write_bytes(b"\x00\x01cached")
    (repo / "src" / "__pycache__").mkdir()
    (repo / "src" / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"\x00\x02pyc")

    real_read_blobs = ws._read_git_blobs
    blob_calls: list[list[str]] = []

    def spy_read_blobs(project: Path, oids: object) -> dict[str, bytes]:
        oid_list = list(oids)  # type: ignore[arg-type]
        blob_calls.append(oid_list)
        return real_read_blobs(project, oid_list)

    monkeypatch.setattr(ws, "_read_git_blobs", spy_read_blobs)
    parent_status_before = _git(repo, "status", "--porcelain", "--", ".", ":!.ws")

    res = ws.create_workspace(repo, 191)
    ws_dir = Path(res["ws_dir"])

    # No tracked diff => blob extraction is still skipped
    assert blob_calls == []

    # Untracked non-ignored files/symlinks do not leak into ws_dir
    assert not (ws_dir / "scratch.txt").exists()
    assert not (ws_dir / "src" / "temp_helper.py").exists()
    assert not (ws_dir / "untracked_dir" / "leak.txt").exists()
    assert not (ws_dir / "untracked_link.txt").is_symlink()
    assert not (ws_dir / "untracked_dir_link").is_symlink()

    # Gitignored caches remain preserved in ws_dir
    assert (ws_dir / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8") == "home = /usr/bin\n"
    assert (ws_dir / "untracked_dir" / "keep.pyc").read_bytes() == b"\x00\x01cached"
    assert (ws_dir / "src" / "__pycache__" / "app.cpython-312.pyc").read_bytes() == b"\x00\x02pyc"

    # diff_workspace reports zero changes
    diff = ws.diff_workspace(repo, ws_dir)
    assert diff["changed_files"] == []
    assert diff["unified_diff"] == ""

    # Project working tree remains completely untouched
    assert _git(repo, "status", "--porcelain", "--", ".", ":!.ws") == parent_status_before
    assert (repo / "scratch.txt").read_text(encoding="utf-8") == "do not leak\n"
    assert (repo / "src" / "temp_helper.py").read_text(encoding="utf-8") == "x = 1\n"
    assert (repo / "untracked_dir" / "leak.txt").read_text(encoding="utf-8") == "nested leak\n"
    assert (repo / "untracked_link.txt").is_symlink()
    assert (repo / "untracked_dir_link").is_symlink()
    assert (repo / "src" / "app.py").is_file()


def test_create_workspace_prunes_untracked_when_empty_parent_dir_removed_and_keeps_cached_rm(
    tmp_path: Path,
) -> None:
    ws = _load_workspace()
    repo = _make_repo(tmp_path)

    # Purely untracked subdir with no ignored files should be pruned cleanly
    (repo / "temp_only" / "nested").mkdir(parents=True)
    (repo / "temp_only" / "nested" / "junk.txt").write_text("junk\n", encoding="utf-8")
    # Tracked file removed from index via `git rm --cached` remains in base_commit
    _git(repo, "rm", "-q", "--cached", "README.md")

    res = ws.create_workspace(repo, 192)
    ws_dir = Path(res["ws_dir"])

    assert not (ws_dir / "temp_only").exists()
    assert (ws_dir / "README.md").read_text(encoding="utf-8") == "# Demo\nline 2\n"
    diff = ws.diff_workspace(repo, ws_dir)
    assert diff["changed_files"] == []
    assert (repo / "temp_only" / "nested" / "junk.txt").is_file()
