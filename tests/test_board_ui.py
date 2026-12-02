"""Tests for local multi-project Kanban UI and CLI (board_ui.py + agency-ops board)."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOKS_DIR = ROOT / "harness" / ".claude" / "hooks"
BOARD_PATH = HOOKS_DIR / "board.py"
BOARD_UI_PATH = HOOKS_DIR / "board_ui.py"
OPS_PATH = HOOKS_DIR / "ops.py"
INSTALL_PATH = ROOT / "install.py"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _seed_board(agency: Path) -> None:
    board = _load("board_for_ui_test", BOARD_PATH)
    repo_a = agency.parent / "repo-a"
    repo_b = agency.parent / "repo-b"
    repo_a.mkdir(parents=True, exist_ok=True)
    repo_b.mkdir(parents=True, exist_ok=True)

    board.register_repo(repo_a, slug="alice/alpha", policy="autonomous", agency_dir=agency)
    board.register_repo(repo_b, slug="bob/beta", policy="human-review", agency_dir=agency)

    board.record_event(
        repo_slug="alice/alpha",
        ticket=10,
        event="ready",
        title="Add caching layer",
        harness="agy",
        recorded_at="2026-12-02T08:00:00Z",
        agency_dir=agency,
    )
    board.record_event(
        repo_slug="alice/alpha",
        ticket=11,
        event="implementing",
        title="Fix OAuth token refresh",
        harness="claude",
        model="claude-sonnet-4-6",
        attempt=2,
        turns=14,
        recorded_at="2026-12-02T09:10:00Z",
        agency_dir=agency,
    )
    board.record_event(
        repo_slug="bob/beta",
        ticket=22,
        event="shipped",
        title="Add webhook retries",
        harness="codex",
        model="gpt-5-codex",
        attempt=1,
        turns=8,
        pr_url="https://github.com/bob/beta/pull/44",
        recorded_at="2026-12-02T09:15:00Z",
        agency_dir=agency,
    )
    board.record_event(
        repo_slug="bob/beta",
        ticket=23,
        event="needs_human",
        title="Approve production IAM policy",
        harness="agy",
        model="gemini-2.5-pro",
        attempt=1,
        turns=5,
        recorded_at="2026-12-02T09:00:00Z",
        agency_dir=agency,
    )
    board.record_event(
        repo_slug="alice/alpha",
        ticket=9,
        event="merged",
        title="Initial CI workflow",
        harness="claude",
        model="claude-sonnet-4-6",
        attempt=1,
        turns=6,
        pr_url="https://github.com/alice/alpha/pull/19",
        recorded_at="2026-12-01T12:00:00Z",
        agency_dir=agency,
    )


def test_board_ui_parses_with_python39_stdlib_only() -> None:
    tree = ast.parse(
        BOARD_UI_PATH.read_text(encoding="utf-8"),
        filename=str(BOARD_UI_PATH),
        feature_version=(3, 9),
    )
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in sys.stdlib_module_names
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] in sys.stdlib_module_names


def test_cli_groups_by_column_and_filters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    agency = tmp_path / ".agency"
    _seed_board(agency)
    monkeypatch.setenv("AGENCY_HOME", str(agency))
    ops = _load("ops_board_cli_test", OPS_PATH)

    rc = ops.main(["board", "--cli"])
    assert rc == 0
    out = capsys.readouterr().out

    for heading in ("Ready", "In Progress", "In Review / CI", "Needs Human", "Done"):
        assert heading in out
    assert "alice/alpha" in out
    assert "bob/beta" in out
    assert "#10" in out and "Add caching layer" in out
    assert "#11" in out and "Fix OAuth token refresh" in out
    assert "#22" in out and "Add webhook retries" in out
    assert "#23" in out and "Approve production IAM policy" in out
    assert "#9" in out and "Initial CI workflow" in out
    assert "claude" in out and "agy" in out and "codex" in out

    # Filter by repo
    rc_repo = ops.main(["board", "--cli", "--repo", "bob/beta"])
    assert rc_repo == 0
    out_repo = capsys.readouterr().out
    assert "#22" in out_repo and "#23" in out_repo
    assert "#11" not in out_repo and "#10" not in out_repo

    # Filter by harness
    rc_harness = ops.main(["board", "--cli", "--harness", "claude"])
    assert rc_harness == 0
    out_harness = capsys.readouterr().out
    assert "#11" in out_harness and "#9" in out_harness
    assert "#22" not in out_harness and "#23" not in out_harness


def test_cli_handles_empty_board_without_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    agency = tmp_path / ".agency"
    monkeypatch.setenv("AGENCY_HOME", str(agency))
    ops = _load("ops_board_empty_test", OPS_PATH)

    rc = ops.main(["board", "--cli"])
    assert rc == 0
    out = capsys.readouterr().out
    for heading in ("Ready", "In Progress", "In Review / CI", "Needs Human", "Done"):
        assert heading in out


def test_server_binds_strictly_to_loopback_and_serves_html_and_api(tmp_path: Path) -> None:
    agency = tmp_path / ".agency"
    _seed_board(agency)
    board_ui = _load("board_ui_srv_test", BOARD_UI_PATH)

    assert board_ui.BIND_HOST == "127.0.0.1"
    server = board_ui.create_server(port=0, agency_dir=agency)
    host, port = server.server_address[:2]
    assert host == "127.0.0.1"
    assert port > 0

    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        # GET /
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            assert resp.status == 200
            assert "text/html" in resp.headers.get("Content-Type", "")
            csp = resp.headers.get("Content-Security-Policy", "")
            assert "default-src 'none'" in csp
            html_body = resp.read().decode("utf-8")

        # No external CDN, font, or framework links
        assert not re.search(r'<link[^>]+href=["\']https?://', html_body, re.IGNORECASE)
        assert not re.search(r'<script[^>]+src=["\']https?://', html_body, re.IGNORECASE)
        assert "/api/board" in html_body
        assert "5000" in html_body
        for label in ("Ready", "In Progress", "In Review / CI", "Needs Human", "Done"):
            assert label in html_body

        # GET /api/board
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/board", timeout=5) as resp:
            assert resp.status == 200
            assert "application/json" in resp.headers.get("Content-Type", "")
            payload = json.loads(resp.read().decode("utf-8"))

        assert payload["poll_interval_seconds"] == 5
        assert payload["filters"] == {"repo": None, "harness": None}
        assert {r["slug"] for r in payload["repos"]} == {"alice/alpha", "bob/beta"}
        assert [c["id"] for c in payload["columns"]] == [
            "ready",
            "in_progress",
            "review",
            "needs_human",
            "done",
        ]
        assert [c["label"] for c in payload["columns"]] == [
            "Ready",
            "In Progress",
            "In Review / CI",
            "Needs Human",
            "Done",
        ]
        assert payload["counts"] == {
            "ready": 1,
            "in_progress": 1,
            "review": 1,
            "needs_human": 1,
            "done": 1,
            "total": 5,
        }

        cards_by_key = {(c["repo_slug"], c["ticket"]): c for c in payload["tickets"]}
        card_22 = cards_by_key[("bob/beta", 22)]
        assert card_22["column"] == "review"
        assert card_22["harness"] == "codex"
        assert card_22["model"] == "gpt-5-codex"
        assert card_22["attempt"] == 1
        assert card_22["turns"] == 8
        assert card_22["issue_url"] == "https://github.com/bob/beta/issues/22"
        assert card_22["pr_url"] == "https://github.com/bob/beta/pull/44"
        assert card_22["age"]

        # GET unknown path -> 404
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/does-not-exist", timeout=5)
        assert exc_info.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_api_board_query_param_filters(tmp_path: Path) -> None:
    agency = tmp_path / ".agency"
    _seed_board(agency)
    board_ui = _load("board_ui_filter_test", BOARD_UI_PATH)

    server = board_ui.create_server(port=0, agency_dir=agency)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/board?repo=alice/alpha&harness=claude", timeout=5
        ) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        assert payload["filters"] == {"repo": "alice/alpha", "harness": "claude"}
        assert payload["counts"]["total"] == 2
        assert {(c["repo_slug"], c["ticket"]) for c in payload["tickets"]} == {
            ("alice/alpha", 11),
            ("alice/alpha", 9),
        }
        # Repos list remains unfiltered so UI repo dropdown keeps all options
        assert {r["slug"] for r in payload["repos"]} == {"alice/alpha", "bob/beta"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_xss_escaping_on_untrusted_titles_and_urls(tmp_path: Path) -> None:
    agency = tmp_path / ".agency"
    board = _load("board_xss_seed", BOARD_PATH)
    board_ui = _load("board_ui_xss_test", BOARD_UI_PATH)

    malicious_title = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
    board.record_event(
        repo_slug="alice/alpha",
        ticket=99,
        event="implementing",
        title=malicious_title,
        harness="agy",
        model='<b onmouseover="evil()">m</b>',
        attempt=1,
        turns=3,
        pr_url="javascript:alert(1)",
        agency_dir=agency,
    )

    state = board_ui.load_board_state(agency_dir=agency)
    assert len(state["tickets"]) == 1
    card = state["tickets"][0]
    assert card["pr_url"] == ""

    rendered = board_ui.render_card_html(card)
    assert "<script>" not in rendered
    assert "<img " not in rendered
    assert "<b " not in rendered
    assert "javascript:" not in rendered
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in rendered


def test_ops_board_rejects_conflicting_cli_and_serve_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AGENCY_HOME", str(tmp_path / ".agency"))
    ops = _load("ops_board_conflict_test", OPS_PATH)
    rc = ops.main(["board", "--cli", "--serve"])
    assert rc == 1
    assert "cannot combine" in capsys.readouterr().err.lower()


def test_install_copies_board_ui_for_agents_and_claude(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENCY_HOME", str(tmp_path / ".agency"))
    install_mod = _load("install_board_ui_test", INSTALL_PATH)

    repo = tmp_path / "demo"
    repo.mkdir()
    (repo / ".git").mkdir()

    res = install_mod.install(repo, owner="@alice")
    assert (repo / ".agents" / "board_ui.py").is_file()
    assert (repo / ".claude" / "hooks" / "board_ui.py").is_file()
    assert ".agents/board_ui.py" in res.written
    assert ".claude/hooks/board_ui.py" in res.written


def _free_loopback_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_board_daemon_lifecycle_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    board_ui = _load("board_ui_daemon_test", BOARD_UI_PATH)
    agency = tmp_path / ".agency"
    port = _free_loopback_port()

    assert board_ui.daemon_status(agency_dir=agency)["running"] is False
    assert board_ui.main(["status", "--agency-dir", str(agency)]) == 1
    assert "stopped" in capsys.readouterr().out

    try:
        started = board_ui.start_daemon(port=port, agency_dir=agency)
        assert started["running"] is True
        assert started["already_running"] is False
        assert started["port"] == port
        assert started["url"] == f"http://127.0.0.1:{port}/"
        assert (agency / "board.pid").is_file()
        assert (agency / "board.log").is_file()

        # Idempotent re-start returns already_running=True with same PID.
        again = board_ui.start_daemon(port=port, agency_dir=agency)
        assert again["running"] is True
        assert again["already_running"] is True
        assert again["pid"] == started["pid"]

        # Verify live HTTP endpoint responds on loopback.
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/board", timeout=3) as resp:
            assert resp.status == 200
            payload = json.loads(resp.read().decode("utf-8"))
            assert payload["counts"]["total"] == 0

        # CLI status reports running.
        assert board_ui.main(["status", "--agency-dir", str(agency)]) == 0
        assert f"http://127.0.0.1:{port}/" in capsys.readouterr().out

        # CLI down stops daemon cleanly and removes board.pid.
        assert board_ui.main(["down", "--agency-dir", str(agency)]) == 0
        assert "stopped" in capsys.readouterr().out
        assert not (agency / "board.pid").exists()
        assert board_ui.daemon_status(agency_dir=agency)["running"] is False
    finally:
        board_ui.stop_daemon(agency_dir=agency)


def test_board_daemon_status_prunes_stale_pid_file(tmp_path: Path) -> None:
    board_ui = _load("board_ui_stale_pid_test", BOARD_UI_PATH)
    agency = tmp_path / ".agency"
    agency.mkdir(parents=True)
    pid_file = agency / "board.pid"
    pid_file.write_text(json.dumps({"pid": 999999, "port": 59999}), encoding="utf-8")

    st = board_ui.daemon_status(agency_dir=agency)
    assert st["running"] is False
    assert not pid_file.exists()
