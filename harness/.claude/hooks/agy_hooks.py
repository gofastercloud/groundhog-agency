#!/usr/bin/env python3
"""Antigravity (.agents/hooks.json) adapter for groundhog-agency guards and token controls.

Implements Antigravity's camelCase stdin/stdout JSON contract for:
  pretool-command  PreToolUse on run_command: safety guards + trim.py overwrite wrapping
  pretool-read     PreToolUse on read_file: deny unbounded reads >250 lines with repomap outline
  posttool         PostToolUse on edit_file|write_file: fast ruff check --fix + ruff format
  preinvocation    PreInvocation: per-ticket turn circuit breaker (warn + clean stop)
  pretool          Generic PreToolUse dispatcher routing by toolCall.name

Stdlib only (Python 3.9+). Works under ``python3 -I`` isolated mode.
"""

from __future__ import annotations

import sys

if sys.version_info < (3, 9):  # noqa: UP036 (hooks may run on any python3 on PATH)
    print('{"decision":"deny","reason":"groundhog-agency hooks require Python 3.9 or later"}')
    sys.exit(0)

import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from contextlib import suppress
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent

READ_LINE_LIMIT = 250
DEFAULT_TURN_WARN = 25
DEFAULT_TURN_STOP = 40
_MAX_OUTLINE_LINES = 40
_MAX_OUTLINE_CHARS = 1500
_MAX_RUFF_CHARS = 1500

_SHELL_OPERATORS = frozenset({";", "|", "||", "&", "&&", ">", ">>", "<", "<<", "(", ")"})
_GIT_VAL_FLAGS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix"})
_WORKTREE_MARKER_RE = re.compile(
    r"(?:^|/)(?:\.gemini/antigravity/worktrees|\.claude/worktrees|\.worktrees)(?:/|$)|(?:^|/)subagent-"
)


def _load_sibling(name: str, filename: str) -> ModuleType:
    mod_name = f"{name}_for_agy_hooks"
    existing = sys.modules.get(mod_name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(mod_name, HERE / filename)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


gtq = _load_sibling("gtq", "gtq.py")
repomap = _load_sibling("repomap", "repomap.py")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _read_stdin_json() -> dict[str, object]:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("hook stdin payload must be a JSON object")
    return parsed


def _resolve_project(data: dict[str, object]) -> Path:
    roots = data.get("workspaceRoots")
    if isinstance(roots, list):
        for entry in roots:
            if isinstance(entry, str) and entry.strip():
                return Path(os.path.expanduser(entry.strip()))
    for key in ("workingDirectory", "cwd"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return Path(os.path.expanduser(val.strip()))
    return Path.cwd()


def _extract_tool_call(data: dict[str, object]) -> tuple[str, dict[str, object]]:
    tool_call = data.get("toolCall")
    if isinstance(tool_call, dict):
        name = str(tool_call.get("name") or "")
        raw_args = tool_call.get("args")
        args: dict[str, object] = raw_args if isinstance(raw_args, dict) else {}
        return name, args
    name = str(data.get("toolName") or data.get("tool_name") or "")
    raw_args = data.get("toolInput") or data.get("tool_input") or data.get("args")
    args = raw_args if isinstance(raw_args, dict) else {}
    return name, args


def _extract_command(args: dict[str, object]) -> tuple[str, str]:
    for key in ("CommandLine", "commandLine", "command"):
        val = args.get(key)
        if isinstance(val, str):
            return key, val
    return "CommandLine", ""


def _extract_path(args: dict[str, object]) -> str:
    for key in ("Path", "path", "filePath", "file_path", "TargetFile"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _extract_line_bound(args: dict[str, object], keys: tuple[str, ...]) -> int | str | None:
    for key in keys:
        if key in args:
            val = args[key]
            if val is None or val == "":
                continue
            if isinstance(val, (int, str)):
                return val
    return None


def is_agy_subagent(data: dict[str, object]) -> bool:
    """Return True when the hook payload or workspace identifies a subagent run."""
    if data.get("isSubagent") is True or data.get("is_subagent") is True:
        return True
    for key in ("agentId", "agent_id", "parentConversationId", "parent_conversation_id", "parentSessionId"):
        if data.get(key):
            return True
    for key in ("agentType", "agent_type", "agentName"):
        val = str(data.get(key) or "").strip().lower()
        if val in gtq.SUBAGENT_TYPES:
            return True
    if os.environ.get("AGY_SUBAGENT", "").strip().lower() in {"1", "true", "yes"}:
        return True
    for env_key in ("AGENT_ROLE", "AGENT_NAME"):
        if os.environ.get(env_key, "").strip().lower() in gtq.SUBAGENT_TYPES:
            return True
    project = _resolve_project(data)
    return bool(_WORKTREE_MARKER_RE.search(project.as_posix()))


def _git_subcommand(tokens: list[str]) -> str | None:
    if not tokens or Path(tokens[0]).name not in {"git", "agent-git"}:
        return None
    skip_next = False
    for tok in tokens[1:]:
        if skip_next:
            skip_next = False
            continue
        if tok in _GIT_VAL_FLAGS:
            skip_next = True
            continue
        if tok.startswith("-"):
            continue
        return tok
    return None


def _should_wrap_trim(cmd: str) -> bool:
    stripped = cmd.strip()
    if not stripped or "\n" in stripped or "`" in stripped or "$(" in stripped:
        return False
    try:
        lexer = shlex.shlex(stripped, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return False
    if not tokens:
        return False
    for tok in tokens:
        if tok in _SHELL_OPERATORS or tok.endswith((";", "&", "|")):
            return False
        name = Path(tok).name
        if name in {"trim.py", "agency-trim"}:
            return False

    head = Path(tokens[0]).name
    if head == "pytest" or head.startswith("pytest-"):
        return True
    if head == "uv" and tokens[1:3] == ["run", "pytest"]:
        return True
    if head.startswith("python") and tokens[1:3] == ["-m", "pytest"]:
        return True
    if head == "make" and "verify" in tokens[1:]:
        return True
    return _git_subcommand(tokens) in {"diff", "status"}


def _trim_script_ref(project: Path) -> str:
    trim_path = HERE / "trim.py"
    with suppress(ValueError):
        return trim_path.relative_to(project).as_posix()
    return str(trim_path)


def handle_pretool_command(data: dict[str, object]) -> dict[str, object]:
    """Handle Antigravity PreToolUse on ``run_command``."""
    _name, args = _extract_tool_call(data)
    cmd_key, cmd = _extract_command(args)
    if not cmd.strip():
        return {"decision": "allow"}

    project = _resolve_project(data)

    if gtq.CRED_IN_CMD.search(cmd):
        return {
            "decision": "deny",
            "reason": "groundhog-agency: subagents may not read credentials or the environment",
        }

    if is_agy_subagent(data):
        reason = gtq.subagent_tool_denial("Bash", {"command": cmd})
    else:
        reason = gtq.main_tool_denial("Bash", {"command": cmd}, project)

    if reason:
        return {"decision": "deny", "reason": f"groundhog-agency: {reason}"}

    if _should_wrap_trim(cmd):
        trim_ref = _trim_script_ref(project)
        return {
            "decision": "allow",
            "overwrite": {cmd_key: f"python3 -I {shlex.quote(trim_ref)} -- {cmd.strip()}"},
        }

    return {"decision": "allow"}


def _resolve_target_path(raw_path: str, project: Path) -> Path:
    expanded = os.path.expanduser(raw_path)
    p = Path(expanded)
    if not p.is_absolute():
        p = project / p
    return p


def _path_candidates(raw_path: str, project: Path) -> list[str]:
    expanded = os.path.expanduser(raw_path)
    candidates: list[str] = []
    for base in (Path(expanded), _resolve_target_path(raw_path, project)):
        norm = os.path.normpath(str(base))
        if norm not in candidates:
            candidates.append(norm)
        with suppress(OSError, ValueError):
            real = os.path.realpath(base)
            if real not in candidates:
                candidates.append(real)
    return candidates


def _count_text_lines(path: Path) -> int | None:
    """Return line count for text files, or None for binary/unreadable files."""
    try:
        with path.open("rb") as fh:
            head = fh.read(8192)
            if b"\x00" in head:
                return None
            fh.seek(0)
            return sum(1 for _ in fh)
    except OSError:
        return None


def _format_outline(target: Path) -> str:
    spans = repomap.extract_outline(target)
    if not spans:
        return "(no symbols extracted; specify StartLine and EndLine)"
    lines: list[str] = []
    total_chars = 0
    for idx, span in enumerate(spans):
        entry = span.format()
        if idx >= _MAX_OUTLINE_LINES or total_chars + len(entry) + 1 > _MAX_OUTLINE_CHARS:
            lines.append(f"... (+{len(spans) - idx} more symbols)")
            break
        lines.append(entry)
        total_chars += len(entry) + 1
    return "\n".join(lines)


def handle_pretool_read(data: dict[str, object]) -> dict[str, object]:
    """Handle Antigravity PreToolUse on ``read_file``."""
    _name, args = _extract_tool_call(data)
    raw_path = _extract_path(args)
    if not raw_path:
        return {"decision": "allow"}

    project = _resolve_project(data)
    for cand in _path_candidates(raw_path, project):
        if gtq.CRED_PATH.search(cand):
            return {
                "decision": "deny",
                "reason": f"groundhog-agency: cannot read credentials ({raw_path})",
            }

    start_line = _extract_line_bound(args, ("StartLine", "startLine", "start_line"))
    end_line = _extract_line_bound(args, ("EndLine", "endLine", "end_line"))
    if start_line is not None or end_line is not None:
        return {"decision": "allow"}

    target = _resolve_target_path(raw_path, project)
    if not target.is_file():
        return {"decision": "allow"}

    line_count = _count_text_lines(target)
    if line_count is None or line_count <= READ_LINE_LIMIT:
        return {"decision": "allow"}

    outline = _format_outline(target)
    reason = (
        f"groundhog-agency: {raw_path} is {line_count} lines (>{READ_LINE_LIMIT}). "
        f"Re-call read_file with StartLine and EndLine.\n"
        f"repomap.py outline {raw_path}:\n{outline}"
    )
    return {"decision": "deny", "reason": reason}


def _truncate_text(text: str, max_chars: int) -> str:
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 18].rstrip() + "\n... [truncated]"


def handle_posttool(data: dict[str, object]) -> dict[str, object]:
    """Handle Antigravity PostToolUse on ``edit_file|write_file``."""
    _name, args = _extract_tool_call(data)
    raw_path = _extract_path(args)
    if not raw_path:
        return {}

    project = _resolve_project(data)
    target = _resolve_target_path(raw_path, project)
    if target.suffix != ".py" or not target.is_file():
        return {}

    ruff_bin = shutil.which("ruff")
    if not ruff_bin:
        return {}

    diagnostics: list[str] = []
    for subcmd in (["check", "--fix", str(target)], ["format", str(target)]):
        try:
            proc = subprocess.run(
                [ruff_bin, *subcmd],
                cwd=project,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {}
        if proc.returncode != 0:
            msg = (proc.stdout or proc.stderr or f"ruff {subcmd[0]} failed").strip()
            if msg:
                diagnostics.append(msg)

    if not diagnostics:
        return {}

    summary = _truncate_text("\n".join(diagnostics), _MAX_RUFF_CHARS)
    return {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": f"ruff issues in {raw_path}:\n{summary}",
        }
    }


def _current_branch(project: Path) -> str:
    git_bin = shutil.which("git") or shutil.which("agent-git")
    if not git_bin:
        return ""
    try:
        proc = subprocess.run(
            [git_bin, "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=project,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def _ticket_key(data: dict[str, object], project: Path) -> tuple[str, str]:
    raw_ticket = data.get("ticket")
    if isinstance(raw_ticket, (int, str)) and str(raw_ticket).strip().lstrip("#").isdigit():
        num = str(raw_ticket).strip().lstrip("#")
        return f"ticket-{num}", f"t-{num}"

    branch = _current_branch(project)
    ticket = gtq.ticket_of(branch) if branch else ""
    if ticket:
        return f"ticket-{ticket}", f"t-{ticket}"

    for key in ("conversationId", "sessionId", "session_id"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            safe = re.sub(r"[^A-Za-z0-9_-]", "", val.strip())[:64]
            if safe:
                return f"conv-{safe}", f"session {safe[:12]}"

    return "default", "session"


def _read_turn_count(state_path: Path) -> int:
    try:
        loaded = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    if isinstance(loaded, dict):
        turns = loaded.get("turns")
        if isinstance(turns, int) and not isinstance(turns, bool) and turns >= 0:
            return turns
    return 0


def handle_preinvocation(data: dict[str, object]) -> dict[str, object]:
    """Handle Antigravity PreInvocation per-ticket turn circuit breaker."""
    project = _resolve_project(data)
    warn_threshold = max(1, _env_int("AGY_TURN_WARN", DEFAULT_TURN_WARN))
    stop_threshold = max(1, _env_int("AGY_TURN_STOP", DEFAULT_TURN_STOP))

    state_key, label = _ticket_key(data, project)
    filename = f"agy-turns-{state_key}.json"
    agency = gtq.agency_dir(project)
    prev_turns = _read_turn_count(agency / filename) if agency is not None else 0

    turns = prev_turns + 1
    raw_turn_count = data.get("turnCount")
    if isinstance(raw_turn_count, int) and not isinstance(raw_turn_count, bool) and raw_turn_count > turns:
        turns = raw_turn_count

    if agency is not None:
        payload = json.dumps(
            {"turns": turns, "label": label, "updatedAt": round(time.time(), 3)},
            separators=(",", ":"),
        )
        with suppress(OSError):
            gtq._write_atomic(agency, filename, payload)

    if turns >= stop_threshold:
        return {
            "decision": "deny",
            "reason": (
                f"groundhog-agency: circuit breaker tripped at turn {turns}/{stop_threshold} "
                f"for {label}; stop and report progress or blockers to the maintainer."
            ),
        }

    if turns >= warn_threshold:
        msg = (
            f"groundhog-agency: turn {turns}/{stop_threshold} for {label} — "
            "wrap up verification and commit, or report blockers."
        )
        return {
            "decision": "allow",
            "systemMessage": msg,
            "hookSpecificOutput": {
                "hookEventName": "PreInvocation",
                "additionalContext": msg,
            },
        }

    return {"decision": "allow"}


def handle_pretool(data: dict[str, object]) -> dict[str, object]:
    """Dispatch generic PreToolUse event based on ``toolCall.name``."""
    tool_name, _args = _extract_tool_call(data)
    if tool_name == "run_command":
        return handle_pretool_command(data)
    if tool_name == "read_file":
        return handle_pretool_read(data)
    return {"decision": "allow"}


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="agy_hooks",
        description="Antigravity (.agents/hooks.json) hook handlers for groundhog-agency.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pretool", help="Generic PreToolUse dispatcher")
    sub.add_parser("pretool-command", help="PreToolUse handler for run_command")
    sub.add_parser("pretool-read", help="PreToolUse handler for read_file")
    sub.add_parser("posttool", help="PostToolUse handler for edit_file|write_file")
    sub.add_parser("preinvocation", help="PreInvocation per-ticket turn circuit breaker")
    return p


_HANDLERS = {
    "pretool": handle_pretool,
    "pretool-command": handle_pretool_command,
    "pretool-read": handle_pretool_read,
    "posttool": handle_posttool,
    "preinvocation": handle_preinvocation,
}


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for Antigravity hook handlers."""
    args = _build_parser().parse_args(argv)
    is_pretool = args.cmd.startswith("pretool")
    try:
        data = _read_stdin_json()
        result = _HANDLERS[args.cmd](data)
    except Exception as exc:
        if is_pretool:
            result = {
                "decision": "deny",
                "reason": f"groundhog-agency: pretool hook failed ({type(exc).__name__}: {exc})",
            }
        else:
            result = {}
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
