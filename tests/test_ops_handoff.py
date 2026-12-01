"""Tests for ops.py handoff subcommand (Antigravity continuation session spawning)."""

from __future__ import annotations

import http.server
import importlib.util
import io
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

OPS_PATH = Path(__file__).resolve().parents[1] / "harness" / ".claude" / "hooks" / "ops.py"


def _load_ops() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ops", OPS_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ops"] = mod
    spec.loader.exec_module(mod)
    return mod


def _clear_handoff_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "ANTIGRAVITY_LS_ADDRESS",
        "ANTIGRAVITY_CSRF_TOKEN",
        "ANTIGRAVITY_PROJECT_ID",
        "ANTIGRAVITY_CONVERSATION_ID",
        "AGENCY_HANDOFF_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)


def _write_status(project: Path, content: str, name: str = "STATUS.md") -> Path:
    path = project / name
    path.write_text(content, encoding="utf-8")
    return path


def _forbid_urlopen(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("network call should not have been attempted")

    monkeypatch.setattr(urllib.request, "urlopen", _boom)


def test_handoff_missing_status_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)
    _forbid_urlopen(monkeypatch)

    rc = ops.main(["handoff", "--project", str(tmp_path)])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "spawned": False,
        "reason": "STATUS.md missing or empty",
        "status_path": str(tmp_path / "STATUS.md"),
    }


def test_handoff_empty_status_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)
    _forbid_urlopen(monkeypatch)
    status = _write_status(tmp_path, "   \n\t\n  ")

    rc = ops.main(["handoff", "--project", str(tmp_path)])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "spawned": False,
        "reason": "STATUS.md missing or empty",
        "status_path": str(status),
    }


def test_handoff_dry_run_prints_request_and_payload_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)
    _forbid_urlopen(monkeypatch)
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:42424")
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "super-secret-token")
    monkeypatch.setenv("ANTIGRAVITY_PROJECT_ID", "proj-123")
    monkeypatch.setenv("AGENCY_HANDOFF_MODEL", "claude-sonnet-4-5")

    long_goal = (
        "Ship deterministic Antigravity handoff continuation sessions across long "
        "autonomous runs without losing state"
    )
    status = _write_status(
        tmp_path,
        f"# Status\n\n## Goal\n\n{long_goal}\n\n## Next\n- Continue ticket #74\n",
    )

    rc = ops.main(["handoff", "--project", str(tmp_path), "--dry-run"])
    assert rc == 0
    raw = capsys.readouterr().out
    assert "super-secret-token" not in raw  # never leak CSRF token on stdout

    out = json.loads(raw)
    assert out["dry_run"] is True
    assert out["spawned"] is False
    assert out["url"] == "http://127.0.0.1:42424/product.v1.ConversationService/CreateConversation"
    assert out["status_path"] == str(status)

    payload = out["payload"]
    assert payload["title"] == f"Handoff: {long_goal}"[:80]
    assert len(payload["title"]) == 80
    assert payload["tags"] == ["groundhog-agency", "handoff"]
    assert payload["projectId"] == "proj-123"
    assert payload["model"] == "claude-sonnet-4-5"
    assert isinstance(payload["prompt"], list) and len(payload["prompt"]) == 1
    prompt_text = payload["prompt"][0]["text"]
    assert "STATUS.md" in prompt_text
    assert "## Next" in prompt_text


def test_handoff_dry_run_defaults_and_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)
    _forbid_urlopen(monkeypatch)
    custom = _write_status(tmp_path, "## State\nAll green.\n", name="CUSTOM_STATUS.md")

    # Without ## Goal, falls back to project name; without model/projectId, omits those keys.
    rc = ops.main(
        [
            "handoff",
            "--project",
            str(tmp_path),
            "--status",
            str(custom),
            "--dry-run",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["payload"]["title"] == f"Handoff: {tmp_path.name}"
    assert "projectId" not in out["payload"]
    assert "model" not in out["payload"]

    # Explicit --title, --model, and --prompt override defaults.
    rc = ops.main(
        [
            "handoff",
            "--project",
            str(tmp_path),
            "--status",
            "CUSTOM_STATUS.md",
            "--title",
            "Custom Title",
            "--model",
            "gemini-2.5-pro",
            "--prompt",
            "Resume immediately.",
            "--dry-run",
        ]
    )
    assert rc == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["payload"]["title"] == "Custom Title"
    assert out2["payload"]["model"] == "gemini-2.5-pro"
    assert out2["payload"]["prompt"] == [{"text": "Resume immediately."}]


@pytest.mark.parametrize(
    ("addr", "token"),
    [
        (None, None),
        ("127.0.0.1:42424", None),
        (None, "tok-123"),
        ("   ", "tok-123"),
        ("127.0.0.1:42424", "   "),
    ],
)
def test_handoff_non_antigravity_exits_0(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    addr: str | None,
    token: str | None,
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)
    _forbid_urlopen(monkeypatch)
    if addr is not None:
        monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", addr)
    if token is not None:
        monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", token)
    status = _write_status(tmp_path, "## Goal\nFinish batch.\n")

    rc = ops.main(["handoff", "--project", str(tmp_path)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "spawned": False,
        "runtime": "non-antigravity",
        "status_path": str(status),
        "reason": (
            "ANTIGRAVITY_LS_ADDRESS/ANTIGRAVITY_CSRF_TOKEN not set; start a fresh session from STATUS.md"
        ),
    }


@pytest.mark.parametrize(
    "bad_addr",
    [
        "http://127.0.0.1:42424",
        "https://localhost:443",
        "127.0.0.1:42424/extra",
        "user@127.0.0.1:42424",
        "127.0.0.1:42424?x=1",
        "127.0.0.1:42424#frag",
        "127.0.0.1:42424 evil",
        " 127.0.0.1:42424",
        "127.0.0.1:42424\n",
        "127.0.0.1",
        ":42424",
        "127.0.0.1:0",
        "127.0.0.1:65536",
        "127.0.0.1:abc",
    ],
)
def test_handoff_rejects_malformed_ls_address(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bad_addr: str,
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)
    _forbid_urlopen(monkeypatch)
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", bad_addr)
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "tok-123")
    _write_status(tmp_path, "## Goal\nTest address validation.\n")

    rc = ops.main(["handoff", "--project", str(tmp_path)])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["spawned"] is False
    assert "error" in out
    assert out["status_path"] == str(tmp_path / "STATUS.md")


def test_handoff_local_http_200_spawns_and_updates_guard_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)

    received: dict[str, Any] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            received["path"] = self.path
            received["headers"] = {k.lower(): v for k, v in self.headers.items()}
            received["body"] = json.loads(raw_body.decode("utf-8"))
            resp = json.dumps({"conversation": {"id": "conv-new-999"}}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", f"127.0.0.1:{port}")
        monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "csrf-xyz")
        monkeypatch.setenv("ANTIGRAVITY_PROJECT_ID", "proj-abc")
        monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", "../conv_old-1")

        # Seed existing guard state to verify existing keys are preserved.
        agency = tmp_path / ".agency"
        agency.mkdir(mode=0o700)
        guard_file = agency / "agy-guards-conv_old-1.json"
        guard_file.write_text(
            json.dumps({"ctx_warned": True, "cold_resume_steps": ["4"]}),
            encoding="utf-8",
        )

        status = _write_status(tmp_path, "## Goal\nComplete sprint 4.\n\n## Next\n- Ship #74\n")

        rc = ops.main(
            [
                "handoff",
                "--project",
                str(tmp_path),
                "--model",
                "claude-opus-4-6",
            ]
        )
        assert rc == 0
    finally:
        server.shutdown()
        server.server_close()

    assert received["path"] == "/product.v1.ConversationService/CreateConversation"
    assert received["headers"]["content-type"] == "application/json"
    assert received["headers"]["connect-protocol-version"] == "1"
    assert received["headers"]["x-antigravity-csrf-token"] == "csrf-xyz"
    assert received["body"]["title"] == "Handoff: Complete sprint 4."
    assert received["body"]["tags"] == ["groundhog-agency", "handoff"]
    assert received["body"]["projectId"] == "proj-abc"
    assert received["body"]["model"] == "claude-opus-4-6"
    assert len(received["body"]["prompt"]) == 1
    assert "STATUS.md" in received["body"]["prompt"][0]["text"]

    out = json.loads(capsys.readouterr().out)
    assert out == {
        "spawned": True,
        "conversation_id": "conv-new-999",
        "title": "Handoff: Complete sprint 4.",
        "status_path": str(status),
        "marked_complete": True,
    }

    saved = json.loads(guard_file.read_text(encoding="utf-8"))
    assert saved == {
        "ctx_warned": True,
        "cold_resume_steps": ["4"],
        "ctx_handoff_completed": True,
        "ctx_handoff_successor_id": "conv-new-999",
    }


def test_handoff_http_200_without_conversation_id_or_writable_agency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "[::1]:42424")
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "tok-1")
    status = _write_status(tmp_path, "## Goal\nVerify IPv6 and missing conv id.\n")

    class _FakeResp:
        status = 200

        def read(self) -> bytes:
            return json.dumps({"conversation": {"id": "conv-ipv6"}}).encode("utf-8")

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=10: _FakeResp())

    rc = ops.main(["handoff", "--project", str(tmp_path)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "spawned": True,
        "conversation_id": "conv-ipv6",
        "title": "Handoff: Verify IPv6 and missing conv id.",
        "status_path": str(status),
        "marked_complete": False,
    }

    # Symlinked .agency must be refused safely, leaving marked_complete=False.
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / ".agency").symlink_to(outside)
    rc2 = ops.main(["handoff", "--project", str(tmp_path), "--conversation-id", "conv-1"])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["spawned"] is True
    assert out2["marked_complete"] is False


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.HTTPError(
            "http://127.0.0.1:42424/product.v1.ConversationService/CreateConversation",
            500,
            "Internal Server Error",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b"boom"),
        ),
        urllib.error.URLError("connection refused"),
        TimeoutError("timed out"),
    ],
)
def test_handoff_handles_http_and_network_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    exc: Exception,
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:42424")
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "tok-1")
    status = _write_status(tmp_path, "## Goal\nError handling.\n")

    def _raise(req: urllib.request.Request, timeout: int = 10) -> Any:
        raise exc

    monkeypatch.setattr(urllib.request, "urlopen", _raise)

    rc = ops.main(["handoff", "--project", str(tmp_path)])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["spawned"] is False
    assert out["status_path"] == str(status)
    assert out["error"]


@pytest.mark.parametrize("raw_body", [b"not-json", b'{"conversation": {}}', b"{}"])
def test_handoff_handles_invalid_response_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    raw_body: bytes,
) -> None:
    ops = _load_ops()
    _clear_handoff_env(monkeypatch)
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:42424")
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "tok-1")
    status = _write_status(tmp_path, "## Goal\nBad response.\n")

    class _BadResp:
        status = 200

        def read(self) -> bytes:
            return raw_body

        def __enter__(self) -> _BadResp:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=10: _BadResp())

    rc = ops.main(["handoff", "--project", str(tmp_path)])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["spawned"] is False
    assert out["status_path"] == str(status)
    assert out["error"]
