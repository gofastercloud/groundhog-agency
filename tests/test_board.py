"""Tests for central SQLite telemetry ledger (board.py), repo registry, and emitters."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOKS_DIR = ROOT / "harness" / ".claude" / "hooks"
BOARD_PATH = HOOKS_DIR / "board.py"
OPS_PATH = HOOKS_DIR / "ops.py"
GTQ_PATH = HOOKS_DIR / "gtq.py"
AGY_HOOKS_PATH = HOOKS_DIR / "agy_hooks.py"
INSTALL_PATH = ROOT / "install.py"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _git(repo: Path, *args: str) -> None:
    env = os.environ | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)


def _make_repo(path: Path, slug: str = "alice/demo-repo") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    (path / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-qm", "init")
    _git(path, "remote", "add", "origin", f"git@github.com:{slug}.git")
    _git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    (path / ".git" / "refs" / "remotes" / "origin" / "HEAD").write_text(
        "ref: refs/remotes/origin/main\n", encoding="utf-8"
    )
    return path


def _proc(stdout: str = "", stderr: str = "", returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


# ------------------------------------------------------------------ board.py core


def test_board_parses_with_python39_stdlib_only() -> None:
    tree = ast.parse(BOARD_PATH.read_text(encoding="utf-8"), filename=str(BOARD_PATH), feature_version=(3, 9))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in sys.stdlib_module_names
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] in sys.stdlib_module_names


def test_schema_wal_and_permissions(tmp_path: Path) -> None:
    board = _load("board_schema", BOARD_PATH)
    agency = tmp_path / ".agency"

    conn = board.open_db(agency_dir=agency)
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(mode).lower() == "wal"

        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {"repos", "tickets", "events"}.issubset(tables)
    finally:
        conn.close()

    assert stat.S_IMODE(agency.stat().st_mode) == 0o700
    assert stat.S_IMODE((agency / "board.db").stat().st_mode) == 0o600


def test_record_event_lifecycle_and_upsert(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "AGENCY_HARNESS",
        "ANTIGRAVITY_CONVERSATION_ID",
        "ANTIGRAVITY_AGENT",
        "AGY_CONVERSATION_ID",
        "CLAUDE_PROJECT_DIR",
        "CLAUDE_CODE_ENTRYPOINT",
        "CLAUDECODE",
        "CODEX_CI",
        "CODEX_SANDBOX",
        "CODEX_THREAD_ID",
    ):
        monkeypatch.delenv(var, raising=False)
    board = _load("board_events", BOARD_PATH)
    agency = tmp_path / ".agency"

    all_events = (
        "ready",
        "claimed",
        "implementing",
        "precheck_fail",
        "precheck_pass",
        "review_pass",
        "review_fail",
        "shipped",
        "needs_human",
        "merged",
    )
    for idx, ev in enumerate(all_events, start=1):
        ok = board.record_event(
            repo_slug="alice/demo",
            ticket=42,
            event=ev,
            title="Build board ledger" if idx == 1 else "",
            harness="claude" if idx == 1 else None,
            model="claude-sonnet-5-5" if idx == 1 else "",
            attempt=1 if ev.startswith("review_") else None,
            turns=idx if ev == "implementing" else None,
            pr_url="https://github.com/alice/demo/pull/99" if ev == "shipped" else "",
            agency_dir=agency,
        )
        assert ok is True

    conn = board.open_db(agency_dir=agency)
    try:
        ev_rows = conn.execute(
            "SELECT event, recorded_at FROM events WHERE repo_slug = ? AND ticket = ? ORDER BY id",
            ("alice/demo", 42),
        ).fetchall()
        assert [r[0] for r in ev_rows] == list(all_events)
        assert all(str(r[1]).endswith("Z") for r in ev_rows)

        t_row = conn.execute(
            'SELECT title, "column", last_event, harness, model, attempt, turns, pr_url, updated_at '
            "FROM tickets WHERE repo_slug = ? AND ticket = ?",
            ("alice/demo", 42),
        ).fetchone()
        assert t_row is not None
        assert t_row[0] == "Build board ledger"
        assert t_row[1] == "merged"
        assert t_row[2] == "merged"
        assert t_row[3] == "claude"
        assert t_row[4] == "claude-sonnet-5-5"
        assert t_row[5] == 1
        assert t_row[6] == 3
        assert t_row[7] == "https://github.com/alice/demo/pull/99"
        assert str(t_row[8]).endswith("Z")
    finally:
        conn.close()


def test_concurrent_wal_writes(tmp_path: Path) -> None:
    board = _load("board_concurrent", BOARD_PATH)
    agency = tmp_path / ".agency"
    board.open_db(agency_dir=agency).close()

    errors: list[Exception] = []
    results: list[bool] = []
    lock = threading.Lock()

    def worker(worker_id: int) -> None:
        try:
            for step in range(10):
                ok = board.record_event(
                    repo_slug="alice/concurrent",
                    ticket=worker_id * 100 + step + 1,
                    event="implementing",
                    harness="agy",
                    turns=step + 1,
                    agency_dir=agency,
                )
                with lock:
                    results.append(ok)
        except Exception as exc:  # pragma: no cover
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(results) == 60
    assert all(results)

    conn = board.open_db(agency_dir=agency)
    try:
        count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert count == 60
    finally:
        conn.close()


def test_symlink_refusal(tmp_path: Path) -> None:
    board = _load("board_symlinks", BOARD_PATH)

    # 1. Symlinked ~/.agency directory
    real_dir = tmp_path / "real_agency"
    real_dir.mkdir()
    link_dir = tmp_path / "link_agency"
    link_dir.symlink_to(real_dir)

    with pytest.raises(board.UnsafeBoardPath):
        board.open_db(agency_dir=link_dir)
    with pytest.raises(board.UnsafeBoardPath):
        board.register_repo(tmp_path, slug="alice/repo", agency_dir=link_dir)
    # record_event is best-effort and refuses silently without writing through the symlink
    assert board.record_event(repo_slug="alice/repo", ticket=1, event="ready", agency_dir=link_dir) is False
    assert not (real_dir / "board.db").exists()

    # 2. Symlinked board.db target
    agency = tmp_path / "safe_agency"
    agency.mkdir(mode=0o700)
    outside_db = tmp_path / "outside.db"
    outside_db.write_bytes(b"")
    (agency / "board.db").symlink_to(outside_db)

    with pytest.raises(board.UnsafeBoardPath):
        board.open_db(agency_dir=agency)
    assert board.record_event(repo_slug="alice/repo", ticket=1, event="ready", agency_dir=agency) is False

    # 3. Symlinked repos.json target
    agency2 = tmp_path / "safe_agency2"
    agency2.mkdir(mode=0o700)
    outside_json = tmp_path / "outside.json"
    outside_json.write_text("{}", encoding="utf-8")
    (agency2 / "repos.json").symlink_to(outside_json)

    with pytest.raises(board.UnsafeBoardPath):
        board.register_repo(tmp_path, slug="alice/repo", agency_dir=agency2)
    with pytest.raises(board.UnsafeBoardPath):
        board.load_repos(agency_dir=agency2)


def test_best_effort_when_sqlite_locked(tmp_path: Path) -> None:
    board = _load("board_locked", BOARD_PATH)
    agency = tmp_path / ".agency"
    conn = board.open_db(agency_dir=agency)
    try:
        # Hold an exclusive write lock on a separate connection.
        conn.execute("BEGIN EXCLUSIVE")
        ok = board.record_event(
            repo_slug="alice/locked",
            ticket=7,
            event="claimed",
            agency_dir=agency,
            busy_timeout_ms=25,
        )
        assert ok is False
    finally:
        conn.rollback()
        conn.close()


def test_harness_attribution(monkeypatch: pytest.MonkeyPatch) -> None:
    board = _load("board_harness", BOARD_PATH)
    for var in (
        "AGENCY_HARNESS",
        "ANTIGRAVITY_CONVERSATION_ID",
        "ANTIGRAVITY_AGENT",
        "AGY_CONVERSATION_ID",
        "CLAUDE_PROJECT_DIR",
        "CLAUDE_CODE_ENTRYPOINT",
        "CLAUDECODE",
        "CODEX_CI",
        "CODEX_SANDBOX",
        "CODEX_THREAD_ID",
    ):
        monkeypatch.delenv(var, raising=False)

    assert board.detect_harness() == "unknown"
    assert board.detect_harness("claude") == "claude"
    assert board.detect_harness("antigravity") == "agy"
    assert board.detect_harness("codex") == "codex"
    assert board.detect_harness("bogus") == "unknown"

    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/tmp/proj")
    assert board.detect_harness() == "claude"
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")

    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", "conv-123")
    assert board.detect_harness() == "agy"
    monkeypatch.delenv("ANTIGRAVITY_CONVERSATION_ID")

    monkeypatch.setenv("CODEX_THREAD_ID", "thread-1")
    assert board.detect_harness() == "codex"
    monkeypatch.delenv("CODEX_THREAD_ID")

    monkeypatch.setenv("AGENCY_HARNESS", "agy")
    assert board.detect_harness() == "agy"


# ------------------------------------------------------------------ install.py


def test_install_bundles_board_and_registers_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agency = tmp_path / ".agency"
    monkeypatch.setenv("AGENCY_HOME", str(agency))

    installer = _load("install_for_board", INSTALL_PATH)
    board = _load("board_for_install", BOARD_PATH)
    repo = _make_repo(tmp_path / "demo", slug="alice/demo-app")

    res = installer.install(repo, owner="@alice")
    assert (repo / ".agents" / "board.py").is_file()
    assert (repo / ".claude" / "hooks" / "board.py").is_file()
    assert ".agents/board.py" in res.written
    assert ".claude/hooks/board.py" in res.written

    repos = board.load_repos(agency_dir=agency)
    assert len(repos) == 1
    assert repos[0]["slug"] == "alice/demo-app"
    assert Path(repos[0]["path"]).resolve() == repo.resolve()
    assert stat.S_IMODE((agency / "repos.json").stat().st_mode) == 0o600


# ------------------------------------------------------------------ ops.py


def test_ops_claim_ship_and_sync_all_emit_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    agency = tmp_path / ".agency"
    monkeypatch.setenv("AGENCY_HOME", str(agency))
    monkeypatch.setenv("AGENCY_HARNESS", "claude")

    board = _load("board_for_ops", BOARD_PATH)
    ops = _load("ops_for_board", OPS_PATH)

    repo1 = _make_repo(tmp_path / "repo1", slug="alice/repo-one")
    repo2 = _make_repo(tmp_path / "repo2", slug="alice/repo-two")
    _git(repo1, "switch", "-c", "agent/implementer/t-12-feature")
    (repo1 / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo1, "add", "app.py")
    _git(repo1, "commit", "-qm", "feat #12")
    board.register_repo(repo1, slug="alice/repo-one", policy="autonomous", agency_dir=agency)
    board.register_repo(repo2, slug="alice/repo-two", policy="human-review", agency_dir=agency)

    monkeypatch.setattr(
        ops.shutil,
        "which",
        lambda name: f"/usr/local/bin/{name}" if name in {"agent-git", "agent-gh"} else None,
    )

    real_run = subprocess.run

    def fake_run(
        cmd: list[str], cwd: Path | None = None, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        bin_name = Path(cmd[0]).name
        if bin_name == "git":
            return real_run(cmd, cwd=cwd, **kwargs)  # type: ignore[arg-type,call-overload]
        if bin_name == "agent-git" and cmd[1] == "pull":
            return _proc("Already up to date.\n")
        if bin_name == "agent-git" and cmd[1] == "push":
            return _proc("")
        if bin_name == "agent-gh" and cmd[1:3] == ["issue", "edit"]:
            return _proc("")
        if bin_name == "agent-gh" and cmd[1:3] == ["pr", "create"]:
            return _proc("https://github.com/alice/repo-one/pull/88\n")
        if bin_name == "agent-gh" and cmd[1:3] == ["pr", "merge"]:
            return _proc("")
        if bin_name == "agent-gh" and cmd[1:3] == ["pr", "list"]:
            if cwd is not None and Path(cwd).resolve() == repo1.resolve():
                return _proc(
                    json.dumps(
                        [
                            {
                                "number": 10,
                                "title": "Failing PR",
                                "headRefName": "agent/implementer/t-5-bad",
                                "body": "Closes #5",
                                "isDraft": False,
                                "statusCheckRollup": [{"name": "verify", "conclusion": "FAILURE"}],
                            }
                        ]
                    )
                )
            return _proc("[]")
        if bin_name == "agent-gh" and cmd[1:3] == ["issue", "list"]:
            if cwd is not None and Path(cwd).resolve() == repo2.resolve():
                return _proc(json.dumps([{"number": 9, "title": "Repo two task"}]))
            return _proc("[]")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ops.subprocess, "run", fake_run)

    # 1. ops claim
    assert ops.main(["claim", "12", "--project", str(repo1)]) == 0
    capsys.readouterr()

    # 2. ops ship (using ticket branch created before monkeypatching subprocess.run)
    assert (
        ops.main(
            [
                "ship",
                "12",
                "agent/implementer/t-12-feature",
                "--project",
                str(repo1),
                "--title",
                "Add feature",
                "--policy",
                "autonomous",
            ]
        )
        == 0
    )
    capsys.readouterr()

    # 3. ops sync --all
    assert ops.main(["sync", "--all"]) == 0
    out = json.loads(capsys.readouterr().out.strip())
    assert out["all"] is True
    assert out["repo_count"] == 2
    assert {r["slug"] for r in out["repos"]} == {"alice/repo-one", "alice/repo-two"}
    assert all(r["ok"] for r in out["repos"])

    conn = board.open_db(agency_dir=agency)
    try:
        tickets = {
            (r[0], r[1]): (r[2], r[3], r[4], r[5])
            for r in conn.execute(
                'SELECT repo_slug, ticket, last_event, "column", harness, pr_url FROM tickets'
            ).fetchall()
        }
        assert tickets[("alice/repo-one", 12)] == (
            "shipped",
            "shipped",
            "claude",
            "https://github.com/alice/repo-one/pull/88",
        )
        assert tickets[("alice/repo-one", 5)][0] == "needs_human"
        assert tickets[("alice/repo-two", 9)][0] == "claimed"
    finally:
        conn.close()


# ------------------------------------------------------------------ gtq.py & agy_hooks.py


def test_gtq_verdict_and_agy_preinvocation_emit_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agency = tmp_path / ".agency"
    monkeypatch.setenv("AGENCY_HOME", str(agency))
    monkeypatch.setenv("AGENCY_HARNESS", "codex")

    board = _load("board_for_hooks", BOARD_PATH)
    gtq = _load("gtq_for_board", GTQ_PATH)
    agy = _load("agy_for_board", AGY_HOOKS_PATH)

    repo = _make_repo(tmp_path / "proj", slug="alice/hooks-repo")
    _git(repo, "switch", "-c", "agent/implementer/t-77-demo")

    # 1. gtq verdict
    assert gtq._load_board() is not None
    assert gtq.append_verdict(repo, ticket="77", attempt=2, result="PASS", reason="looks good") is not None

    # 2. agy_hooks preinvocation
    res = agy.handle_preinvocation(
        {
            "workspaceRoots": [str(repo)],
            "turnCount": 4,
            "model": "gemini-3-pro",
        }
    )
    assert res["decision"] == "allow"

    conn = board.open_db(agency_dir=agency)
    try:
        events = conn.execute(
            "SELECT event, harness, attempt, turns, model FROM events "
            "WHERE repo_slug = ? AND ticket = ? ORDER BY id",
            ("alice/hooks-repo", 77),
        ).fetchall()
        assert events[0] == ("review_pass", "codex", 2, 0, "")
        assert events[1] == ("implementing", "agy", 0, 4, "gemini-3-pro")
    finally:
        conn.close()


def test_agency_home_isolated_by_conftest(tmp_path: Path) -> None:
    board = _load("board_iso", BOARD_PATH)
    resolved = board.agency_home().resolve()
    assert resolved == (tmp_path / ".agency").resolve()
    assert resolved != (Path.home() / ".agency").resolve()


def test_record_event_reads_agy_turns_and_cli_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "AGENCY_HARNESS",
        "AGENCY_TURNS",
        "ANTIGRAVITY_CONVERSATION_ID",
        "ANTIGRAVITY_AGENT",
        "AGY_CONVERSATION_ID",
        "CLAUDE_PROJECT_DIR",
        "CLAUDE_CODE_ENTRYPOINT",
        "CLAUDECODE",
        "CODEX_CI",
        "CODEX_SANDBOX",
        "CODEX_THREAD_ID",
    ):
        monkeypatch.delenv(var, raising=False)

    board = _load("board_turns", BOARD_PATH)
    agency = tmp_path / ".agency"
    repo = _make_repo(tmp_path / "repo", slug="alice/turns-repo")
    repo_agency = repo / ".agency"
    repo_agency.mkdir(parents=True)
    (repo_agency / "agy-turns-ticket-55.json").write_text(
        json.dumps({"turns": 7, "label": "t-55", "updatedAt": 100.0}),
        encoding="utf-8",
    )

    # Reading turns automatically from <project>/.agency/agy-turns-ticket-55.json
    assert board.read_ticket_turns(repo, 55) == 7
    assert (
        board.record_event(
            repo_slug="alice/turns-repo",
            ticket=55,
            event="shipped",
            harness="agy",
            project=repo,
            agency_dir=agency,
        )
        is True
    )

    # Refuses symlinked turn files
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"turns": 99}), encoding="utf-8")
    (repo_agency / "agy-turns-ticket-56.json").symlink_to(outside)
    assert board.read_ticket_turns(repo, 56) is None

    # Reads conversation-scoped turn file when ANTIGRAVITY_CONVERSATION_ID matches
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", "conv-abc-123")
    (repo_agency / "agy-turns-conv-conv-abc-123.json").write_text(
        json.dumps({"turns": 11, "label": "session conv-abc-123", "updatedAt": 200.0}),
        encoding="utf-8",
    )
    assert board.read_ticket_turns(repo, 57) == 11
    monkeypatch.delenv("ANTIGRAVITY_CONVERSATION_ID")

    # CLI record subcommand supports --harness and --turns
    rc = board.main(
        [
            "record",
            "--repo",
            "alice/turns-repo",
            "--ticket",
            "58",
            "--event",
            "shipped",
            "--harness",
            "agy",
            "--turns",
            "9",
            "--agency-dir",
            str(agency),
        ]
    )
    assert rc == 0

    # AGENCY_TURNS env fallback when turns is omitted
    monkeypatch.setenv("AGENCY_HARNESS", "agy")
    monkeypatch.setenv("AGENCY_TURNS", "6")
    assert board.record_event(repo_slug="alice/turns-repo", ticket=59, event="review_pass", agency_dir=agency)

    conn = board.open_db(agency_dir=agency)
    try:
        rows = {
            r[0]: (r[1], r[2])
            for r in conn.execute(
                "SELECT ticket, harness, turns FROM tickets WHERE repo_slug = ?",
                ("alice/turns-repo",),
            ).fetchall()
        }
        assert rows[55] == ("agy", 7)
        assert rows[58] == ("agy", 9)
        assert rows[59] == ("agy", 6)
    finally:
        conn.close()


def test_mark_repo_synced_and_register_repo_preserve_and_backfill_policy(tmp_path: Path) -> None:
    board = _load("board_policy", BOARD_PATH)
    agency = tmp_path / ".agency"
    repo = _make_repo(tmp_path / "polrepo", slug="alice/pol-repo")

    board.register_repo(repo, slug="alice/pol-repo", policy="unknown", agency_dir=agency)
    assert board.get_repo_policy("alice/pol-repo", agency_dir=agency) == "unknown"

    # mark_repo_synced with a real policy backfills DB and repos.json
    assert board.mark_repo_synced("alice/pol-repo", repo, policy="human-review", agency_dir=agency) is True
    assert board.get_repo_policy("alice/pol-repo", agency_dir=agency) == "human-review"

    # Re-registering with policy="unknown" preserves existing real policy in both repos.json and DB
    entry = board.register_repo(repo, slug="alice/pol-repo", policy="unknown", agency_dir=agency)
    assert entry["policy"] == "human-review"
    assert board.get_repo_policy("alice/pol-repo", agency_dir=agency) == "human-review"
    repos = board.load_repos(agency_dir=agency)
    assert repos[0]["policy"] == "human-review"


def test_read_ticket_turns_falls_back_to_freshest_recent_conv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    board = _load("board_recent_conv", BOARD_PATH)
    monkeypatch.delenv("ANTIGRAVITY_CONVERSATION_ID", raising=False)
    monkeypatch.delenv("AGY_CONVERSATION_ID", raising=False)
    repo = _make_repo(tmp_path / "recent_repo", slug="alice/recent-repo")
    repo_agency = repo / ".agency"
    repo_agency.mkdir()
    now = board.datetime.now(board.timezone.utc).timestamp()
    (repo_agency / "agy-turns-conv-older.json").write_text(
        json.dumps({"turns": 12, "label": "session older", "updatedAt": now - 300.0}),
        encoding="utf-8",
    )
    (repo_agency / "agy-turns-conv-freshest.json").write_text(
        json.dumps({"turns": 31, "label": "session freshest", "updatedAt": now - 10.0}),
        encoding="utf-8",
    )
    (repo_agency / "agy-turns-conv-stale.json").write_text(
        json.dumps({"turns": 99, "label": "session stale", "updatedAt": now - 10000.0}),
        encoding="utf-8",
    )
    assert board.read_ticket_turns(repo, 11) == 31
