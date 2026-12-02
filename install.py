#!/usr/bin/env python3
"""Install the groundhog-agency harness into a git repository.

    python3 install.py /path/to/repo [--owner @you] [--offline] [--ship] [--force] [--dry-run] [--check]

Copies vendor-agnostic skills, roles, and templates, plus optional Claude Code
hooks/settings. When the target has a GitHub `origin` remote (and --offline is
not set), automatically detects the owner and Groundhog agent-git repo policy,
verifies GitHub App access, creates the standard labels, and reconciles the
default-branch ruleset (PR required, signed commits, no force-push/deletion).
Existing files are never overwritten without --force. An existing
.claude/settings.json is never touched, even with --force: the harness settings
are written next to it and the installer exits 2. Refuses symlinks/hardlinks.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
HARNESS = HERE / "harness"
MARKER = "<!-- groundhog-agency:start -->"
END_MARKER = "<!-- groundhog-agency:end -->"
LEGACY_MARKER = "<!-- groupthinQ:start -->"
LEGACY_END_MARKER = "<!-- groupthinQ:end -->"
_MANAGED_BLOCK_RE = re.compile(
    rf"(?:{re.escape(MARKER)}|{re.escape(LEGACY_MARKER)}).*?(?:{re.escape(END_MARKER)}|{re.escape(LEGACY_END_MARKER)})",
    re.DOTALL,
)
OWNER_RE = re.compile(r"@[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:/[A-Za-z0-9._-]+)?")
ALL_VENDORS = ("claude", "antigravity", "codex")
DEFAULT_AGY_PLUGINS_DIR = "~/.gemini/plugins-stash"
DEFAULT_ANTIGRAVITY_WORKTREES_DIR = Path.home() / ".gemini" / "antigravity" / "worktrees"
_AGENCY_BRANCH_PREFIXES: tuple[str, ...] = ("agent/", "workflow-self-", "subagent-")
_PROTECTED_BRANCHES: frozenset[str] = frozenset({"main", "master"})
_GITHUB_REMOTE_PATTERNS = (
    re.compile(r"^git@github\.com:([^/]+/[^/]+?)(?:\.git)?$"),
    re.compile(r"^https?://(?:[^@]+@)?github\.com/([^/]+/[^/]+?)(?:\.git)?/?$"),
    re.compile(r"^ssh://git@github\.com/([^/]+/[^/]+?)(?:\.git)?/?$"),
)

AGENCY_LABELS: tuple[tuple[str, str, str], ...] = (
    ("agent-authored", "0E8A16", "Authored by an autonomous agent"),
    ("ready-for-agent", "5BD4F5", "Implementer may pick this up"),
    ("in-progress", "FACC15", "Claimed by an implementer"),
    ("needs-human", "FB923C", "Waiting on the maintainer"),
    ("spec", "8B5CF6", "Specification issue"),
)
HUMAN_REVIEW_LABEL: tuple[str, str, str] = (
    "needs-human-review",
    "D93F0B",
    "Requires human review before merge",
)

# Allow rules added to .claude/settings.json only on autonomous repos that use the scoped
# agent-gh/agent-git broker and have required CI checks in the ruleset. Every `*` is trailing
# (no wildcard before the subcommand), and the pretool hook still checks each call: merges must
# be `--squash --auto` (GitHub waits for the required checks), never `--admin`, and issue edits
# are label-only.
AUTONOMOUS_ALLOW: tuple[str, ...] = (
    "Bash(agent-gh issue list *)",
    "Bash(agent-gh issue view *)",
    "Bash(agent-gh issue comment *)",
    "Bash(agent-gh issue edit --add-label *)",
    "Bash(agent-gh issue edit --remove-label *)",
    "Bash(agent-gh pr list *)",
    "Bash(agent-gh pr view *)",
    "Bash(agent-gh pr create *)",
    "Bash(agent-gh pr merge --squash --auto --delete-branch *)",
    "Bash(agent-git push -u origin agent/*)",
    "Bash(agent-git pull --ff-only --prune)",
    "Bash(agency-ops sync)",
    "Bash(agency-ops sync *)",
    "Bash(agency-ops pick)",
    "Bash(agency-ops pick *)",
    "Bash(agency-ops claim *)",
    "Bash(agency-ops ship *)",
    "Bash(agency-ops handoff)",
    "Bash(agency-ops handoff *)",
)
# Mirrors the plain-gh polling denies for the broker.
AUTONOMOUS_DENY: tuple[str, ...] = ("Bash(agent-gh pr checks --watch*)", "Bash(agent-gh run watch*)")
CHECK_NAME_RE = re.compile(r"[\w .:/()\[\]-]{1,100}")

# Shared files always installed regardless of vendor.
SHARED_FILES: list[tuple[str, str]] = [
    ("templates/ticket.md", ".github/ISSUE_TEMPLATE/ticket.md"),
]

# Vendor-agnostic .agents/ layout (used by Antigravity, Codex, and as canonical reference).
AGENTS_FILES: list[tuple[str, str]] = [
    ("core/orchestrator.md", ".agents/orchestrator.md"),
    ("core/roles/implementer.md", ".agents/roles/implementer.md"),
    ("core/roles/reviewer.md", ".agents/roles/reviewer.md"),
    ("core/roles/scout.md", ".agents/roles/scout.md"),
    ("core/roles/researcher.md", ".agents/roles/researcher.md"),
    ("core/skills/spec/SKILL.md", ".agents/skills/spec/SKILL.md"),
    ("core/skills/spec/agents/openai.yaml", ".agents/skills/spec/agents/openai.yaml"),
    ("core/skills/next/SKILL.md", ".agents/skills/next/SKILL.md"),
    ("core/skills/next-all/SKILL.md", ".agents/skills/next-all/SKILL.md"),
    ("core/skills/full-auto/SKILL.md", ".agents/skills/full-auto/SKILL.md"),
    ("core/skills/full-auto/agents/openai.yaml", ".agents/skills/full-auto/agents/openai.yaml"),
    ("core/skills/architect/SKILL.md", ".agents/skills/architect/SKILL.md"),
    ("core/skills/architect/agents/openai.yaml", ".agents/skills/architect/agents/openai.yaml"),
    ("core/skills/frontend-design/SKILL.md", ".agents/skills/frontend-design/SKILL.md"),
    ("core/skills/research/SKILL.md", ".agents/skills/research/SKILL.md"),
    ("core/skills/retro/SKILL.md", ".agents/skills/retro/SKILL.md"),
    ("core/skills/handoff/SKILL.md", ".agents/skills/handoff/SKILL.md"),
    (".claude/hooks/dash.py", ".agents/dash.py"),
    (".claude/hooks/kb.py", ".agents/kb.py"),
    (".claude/hooks/gtq.py", ".agents/gtq.py"),
    (".claude/hooks/board.py", ".agents/board.py"),
    (".claude/hooks/board_ui.py", ".agents/board_ui.py"),
    (".claude/hooks/ops.py", ".agents/ops.py"),
    (".claude/hooks/workspace.py", ".agents/workspace.py"),
    (".claude/hooks/precheck.py", ".agents/precheck.py"),
    (".claude/hooks/repomap.py", ".agents/repomap.py"),
    (".claude/hooks/trim.py", ".agents/trim.py"),
    (".claude/hooks/agy_hooks.py", ".agents/agy_hooks.py"),
    (".claude/hooks/agy_plugins.py", ".agents/agy_plugins.py"),
    ("core/hooks.json", ".agents/hooks.json"),
    ("core/workflows/next_batch.py.tmpl", ".agents/workflows/next_batch.py"),
    ("core/workflows/research_batch.py.tmpl", ".agents/workflows/research_batch.py"),
    ("core/workflows/architect_audit.py.tmpl", ".agents/workflows/architect_audit.py"),
]

# Claude Code adapter files (.claude/).
CLAUDE_FILES: list[tuple[str, str]] = [
    (".claude/agents/implementer.md", ".claude/agents/implementer.md"),
    (".claude/agents/reviewer.md", ".claude/agents/reviewer.md"),
    (".claude/agents/scout.md", ".claude/agents/scout.md"),
    (".claude/agents/researcher.md", ".claude/agents/researcher.md"),
    ("core/skills/spec/SKILL.md", ".claude/skills/spec/SKILL.md"),
    ("core/skills/next/SKILL.md", ".claude/skills/next/SKILL.md"),
    ("core/skills/next-all/SKILL.md", ".claude/skills/next-all/SKILL.md"),
    ("core/skills/full-auto/SKILL.md", ".claude/skills/full-auto/SKILL.md"),
    ("core/skills/architect/SKILL.md", ".claude/skills/architect/SKILL.md"),
    ("core/skills/frontend-design/SKILL.md", ".claude/skills/frontend-design/SKILL.md"),
    ("core/skills/research/SKILL.md", ".claude/skills/research/SKILL.md"),
    ("core/skills/retro/SKILL.md", ".claude/skills/retro/SKILL.md"),
    ("core/skills/handoff/SKILL.md", ".claude/skills/handoff/SKILL.md"),
    (".claude/hooks/gtq.py", ".claude/hooks/gtq.py"),
    (".claude/hooks/board.py", ".claude/hooks/board.py"),
    (".claude/hooks/board_ui.py", ".claude/hooks/board_ui.py"),
    (".claude/hooks/dash.py", ".claude/hooks/dash.py"),
    (".claude/hooks/kb.py", ".claude/hooks/kb.py"),
    (".claude/hooks/ops.py", ".claude/hooks/ops.py"),
    (".claude/hooks/workspace.py", ".claude/hooks/workspace.py"),
    (".claude/hooks/precheck.py", ".claude/hooks/precheck.py"),
    (".claude/hooks/repomap.py", ".claude/hooks/repomap.py"),
    (".claude/hooks/trim.py", ".claude/hooks/trim.py"),
    ("core/orchestrator.md", ".claude/groundhog-agency.md"),
]

# Obsolete Claude Code files removed in newer harness versions.
OBSOLETE_CLAUDE_FILES: tuple[str, ...] = (".claude/hooks/agy_hooks.py",)

# Backwards-compatible aggregate list for callers/tests inspecting FILES.
FILES: list[tuple[str, str]] = [*SHARED_FILES, *AGENTS_FILES, *CLAUDE_FILES]
CREATE_IF_MISSING: list[tuple[str, str]] = [("templates/STATUS.md", "STATUS.md")]


@dataclass
class Result:
    written: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    unmerged: bool = False


@dataclass
class MigrationResult:
    default_branch: str = ""
    worktrees_removed: list[str] = field(default_factory=list)
    worktrees_pruned: bool = False
    branches_deleted: list[str] = field(default_factory=list)
    branches_preserved: list[str] = field(default_factory=list)
    exclude_added: list[str] = field(default_factory=list)
    repo_registered: bool = False
    notes: list[str] = field(default_factory=list)


class UnsafePath(Exception):
    pass


def _write_atomic(dst: Path, data: bytes) -> None:
    """Write via a temp file and rename: never writes through a link or truncates in place."""
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, dst)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _check_dest(target: Path, dst: Path) -> None:
    """Refuse a destination that is, or sits under, a symlink, is hard-linked, or resolves outside target."""
    root = target.resolve()
    p = dst
    while p != target and p != p.parent:
        if p.is_symlink():
            raise UnsafePath(f"{p} is a symlink")
        p = p.parent
    if not dst.resolve().is_relative_to(root):
        raise UnsafePath(f"{dst} resolves outside {root}")
    if dst.is_file() and dst.stat().st_nlink > 1:
        raise UnsafePath(f"{dst} is hard-linked elsewhere")


def _copy(src: Path, dst: Path, rel: str, force: bool, dry: bool, res: Result, target: Path) -> None:
    _check_dest(target, dst)
    if dst.exists() and not force:
        if dst.read_bytes() != src.read_bytes():
            res.skipped.append(f"{rel} (exists and differs; --force to overwrite)")
        return
    if not dry:
        dst.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(dst, src.read_bytes())
        shutil.copymode(src, dst)
    res.written.append(rel)
    res.paths.append(rel)


def _ensure_ignore_entries(path: Path, entries: tuple[str, ...], *, dry: bool) -> list[str]:
    """Append missing ignore entries to a gitignore/exclude file atomically."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    existing = {line.strip().strip("/") for line in lines}
    added: list[str] = []
    for entry in entries:
        if entry.strip("/") not in existing:
            lines.append(entry)
            added.append(entry)
    if added and not dry:
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(path, ("\n".join(lines) + "\n").encode("utf-8"))
    return added


def _expected_block(template: str, outside_text: str) -> str:
    block = (HARNESS / "templates" / template).read_text(encoding="utf-8").strip()
    if re.search(r"^@AGENTS\.md\s*$", outside_text, re.M):
        block = re.sub(r"^@AGENTS\.md\n\n?", "", block, flags=re.M)
    return block


def _append_block(
    target: Path, rel: str, template: str, label: str, dry: bool, res: Result, *, force: bool = False
) -> None:
    dst = target / rel
    _check_dest(target, dst)
    existing = dst.read_text(encoding="utf-8") if dst.exists() else ""
    if MARKER not in existing and LEGACY_MARKER not in existing:
        block = (HARNESS / "templates" / template).read_text(encoding="utf-8")
        if re.search(r"^@AGENTS\.md\s*$", existing, re.M):
            block = re.sub(r"^@AGENTS\.md\n\n?", "", block, flags=re.M)
        if not dry:
            text = existing.rstrip() + "\n" + block if existing else block.lstrip()
            _write_atomic(dst, text.encode("utf-8"))
        res.written.append(f"{rel} ({label})")
        res.paths.append(rel)
        return
    m = _MANAGED_BLOCK_RE.search(existing)
    if m is None:
        res.skipped.append(f"{rel} (unclosed harness block; fix manually)")
        return
    outside = existing[: m.start()] + existing[m.end() :]
    expected = _expected_block(template, outside)
    if m.group(0) == expected:
        return
    if not force:
        res.skipped.append(f"{rel} (harness block differs; --force to overwrite)")
        return
    if not dry:
        updated = existing[: m.start()] + expected + existing[m.end() :]
        _write_atomic(dst, updated.encode("utf-8"))
    res.written.append(f"{rel} ({label})")
    res.paths.append(rel)


def parse_vendors(raw: str | None) -> tuple[str, ...]:
    if not raw or raw.strip().lower() == "all":
        return ALL_VENDORS
    chosen = tuple(dict.fromkeys(v.strip().lower() for v in raw.split(",") if v.strip()))
    bad = [v for v in chosen if v not in ALL_VENDORS]
    if bad or not chosen:
        raise SystemExit(
            f"--vendors must be 'all' or a comma-separated subset of {', '.join(ALL_VENDORS)}, not {raw!r}"
        )
    return chosen


def parse_agy_plugins(raw: str) -> tuple[str, ...]:
    names = tuple(dict.fromkeys(p.strip() for p in raw.split(",") if p.strip()))
    if not names:
        raise SystemExit("--agy-plugins requires at least one plugin name")
    bad = [p for p in names if p in {".", ".."} or "/" in p or "\\" in p or any(ch.isspace() for ch in p)]
    if bad:
        raise SystemExit(f"--agy-plugins contains invalid plugin name(s): {', '.join(bad)}")
    return names


def parse_github_url(url: str) -> str | None:
    cleaned = url.strip()
    for pat in _GITHUB_REMOTE_PATTERNS:
        m = pat.match(cleaned)
        if m:
            return m.group(1)
    return None


def detect_github_repo(target: Path) -> str | None:
    """Return `owner/repo` from `origin` remote, or None if absent/non-GitHub."""
    proc = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=target,
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return parse_github_url(proc.stdout)


def load_agent_git_config() -> dict[str, object]:
    env_path = os.environ.get("GROUNDHOG_AGENT_GIT_CONFIG")
    cfg_path = (
        Path(env_path).expanduser()
        if env_path
        else (Path.home() / ".config" / "groundhog" / "agent-git.json")
    )
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def detect_repo_policy(slug: str | None, cfg: dict[str, object], human_review: bool = False) -> str:
    if human_review:
        return "human-review"
    if not slug:
        return "autonomous"
    raw = cfg.get("repo_policies")
    if isinstance(raw, dict):
        pol = {str(k).lower(): str(v) for k, v in raw.items()}.get(slug.lower())
        if pol == "human-review":
            return "human-review"
    return "autonomous"


def ruleset_payload(policy: str, required_checks: Sequence[str] = ()) -> dict[str, object]:
    is_hr = policy == "human-review"
    rules: list[dict[str, object]] = [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {"type": "required_signatures"},
        {
            "type": "pull_request",
            "parameters": {
                "required_approving_review_count": 1 if is_hr else 0,
                "dismiss_stale_reviews_on_push": True,
                "require_code_owner_review": is_hr,
                "require_last_push_approval": False,
                "required_review_thread_resolution": False,
            },
        },
    ]
    if required_checks:
        rules.append(
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": False,
                    "required_status_checks": [{"context": c} for c in required_checks],
                },
            }
        )
    return {
        "name": "main-human-review" if is_hr else "main-autonomous",
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [
            {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"},
        ],
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": rules,
    }


def check_agent_app_access(target: Path, slug: str, cfg: dict[str, object]) -> tuple[bool, str]:
    agent_gh = shutil.which("agent-gh")
    if not agent_gh:
        return False, "agent-gh not found on PATH (enable agent_git_enabled in Groundhog)"
    proc = subprocess.run(
        [agent_gh, "repo", "view", slug, "--json", "nameWithOwner"],
        cwd=target,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if proc.returncode == 0:
        return True, f"agent-gh verified access to {slug}"
    inst_id = str(cfg.get("installation_id") or "").strip()
    url = f"https://github.com/settings/installations/{inst_id}" if inst_id else "GitHub App settings"
    return False, f"agent-gh cannot access {slug} yet — add it at {url}"


def create_labels(
    target: Path,
    *,
    dry: bool = False,
    human_review: bool = False,
    repo_slug: str | None = None,
) -> list[str]:
    """Create the standard agency labels on GitHub via agent-gh (or gh fallback)."""
    labels = [*AGENCY_LABELS, HUMAN_REVIEW_LABEL] if human_review else list(AGENCY_LABELS)
    if dry:
        return [name for name, _, _ in labels]
    gh_bin = shutil.which("agent-gh") or shutil.which("gh")
    if gh_bin is None:
        raise RuntimeError("neither agent-gh nor gh was found on PATH")
    created: list[str] = []
    for name, color, desc in labels:
        cmd = [gh_bin, "label", "create", name, "--color", color, "--description", desc, "--force"]
        if repo_slug:
            cmd += ["--repo", repo_slug]
        proc = subprocess.run(cmd, cwd=target, capture_output=True, text=True, timeout=30, check=False)
        if proc.returncode != 0:
            err = (proc.stderr.strip() or proc.stdout.strip() or "failed").splitlines()[-1]
            raise RuntimeError(f"{gh_bin} label create {name}: {err}")
        created.append(name)
    return created


def ensure_ruleset(slug: str, policy: str, *, dry: bool = False, required_checks: Sequence[str] = ()) -> str:
    """Create or update the default-branch ruleset via human `gh` (admin scope)."""
    payload = ruleset_payload(policy, required_checks)
    name = str(payload["name"])
    if dry:
        return f"would ensure ruleset {name} on {slug} ({policy})"
    gh_bin = shutil.which("gh")
    if gh_bin is None:
        raise RuntimeError("gh was not found on PATH (needed for branch rulesets)")
    existing_proc = subprocess.run(
        [gh_bin, "api", f"repos/{slug}/rulesets"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if existing_proc.returncode != 0:
        err = (existing_proc.stderr.strip() or existing_proc.stdout.strip() or "failed").splitlines()[-1]
        raise RuntimeError(f"gh api repos/{slug}/rulesets: {err}")
    existing = json.loads(existing_proc.stdout or "[]")
    match_id: int | None = None
    for item in existing if isinstance(existing, list) else []:
        if isinstance(item, dict) and item.get("name") in {name, "main-autonomous", "main-human-review"}:
            rid = item.get("id")
            if isinstance(rid, int):
                match_id = rid
                break
    method = "PUT" if match_id is not None else "POST"
    endpoint = f"repos/{slug}/rulesets/{match_id}" if match_id is not None else f"repos/{slug}/rulesets"
    proc = subprocess.run(
        [gh_bin, "api", "-X", method, endpoint, "--input", "-"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr.strip() or proc.stdout.strip() or "failed").splitlines()[-1]
        raise RuntimeError(f"gh api -X {method} {endpoint}: {err}")
    resp = json.loads(proc.stdout or "{}")
    rid = resp.get("id", match_id or "?")
    verb = "updated" if match_id is not None else "created"
    return f"{verb} ruleset {name} (#{rid}) on {slug}"


def enable_auto_merge(slug: str, *, dry: bool = False) -> str:
    """Turn on the repository's "Allow auto-merge" setting via human `gh` (admin scope)."""
    if dry:
        return f"would enable auto-merge on {slug}"
    gh_bin = shutil.which("gh")
    if gh_bin is None:
        raise RuntimeError("gh was not found on PATH (needed to enable auto-merge)")
    proc = subprocess.run(
        [gh_bin, "api", "-X", "PATCH", f"repos/{slug}", "-F", "allow_auto_merge=true"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr.strip() or proc.stdout.strip() or "failed").splitlines()[-1]
        raise RuntimeError(f"gh api -X PATCH repos/{slug}: {err}")
    return f"enabled auto-merge on {slug}"


def settings_bytes(merge_allow: bool) -> bytes:
    """The harness settings, plus the autonomous allow rules when merge_allow is set."""
    src = (HARNESS / ".claude" / "settings.json").read_bytes()
    if not merge_allow:
        return src
    data = json.loads(src)
    perms = data["permissions"]
    data["permissions"] = {
        "allow": list(AUTONOMOUS_ALLOW),
        "deny": [*perms["deny"], *AUTONOMOUS_DENY],
        **{k: v for k, v in perms.items() if k not in {"allow", "deny"}},
    }
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def check_readiness(target: Path) -> list[tuple[str, str]]:
    """Agent-Readiness pre-flight check on the target repository."""
    checks: list[tuple[str, str]] = []
    has_verify = False
    makefile = target / "Makefile"
    if makefile.is_file() and re.search(
        r"^(?:verify|test|check):", makefile.read_text(errors="replace"), re.M
    ):
        has_verify = True
        checks.append(("ok", "Makefile verify/test target found"))
    elif (target / "pyproject.toml").is_file() or (target / "package.json").is_file():
        has_verify = True
        checks.append(
            ("ok", "Project manifest found (ensure a fast verify command is documented in AGENTS.md)")
        )
    if not has_verify:
        checks.append(("warn", "No Makefile/pyproject.toml/package.json found — add a fast verify command"))

    if (target / ".worktreeinclude").is_file():
        checks.append(("ok", ".worktreeinclude present"))
    else:
        checks.append(("info", "No .worktreeinclude (add one if worktrees need untracked local files)"))

    if shutil.which("agent-git") and shutil.which("agent-gh"):
        checks.append(("ok", "Groundhog agent-git/agent-gh detected (scoped GitHub App mode)"))
    elif shutil.which("gh"):
        checks.append(("info", "Standalone mode (using git/gh; draft PRs recommended with personal login)"))
    else:
        checks.append(("warn", "Neither agent-gh nor gh found on PATH"))

    if shutil.which("agent-box"):
        checks.append(("ok", "Groundhog agent-box detected (offline container verification)"))
    return checks


def _check_skill_dir(home: Path, base: Path) -> None:
    """Refuse a skill directory that is, or sits under, a symlink, or resolves outside home."""
    p = base
    while p != home and p != p.parent:
        if p.is_symlink():
            raise UnsafePath(f"{p} is a symlink")
        p = p.parent
    if not base.resolve().is_relative_to(home.resolve()):
        raise UnsafePath(f"{base} resolves outside {home}")


USER_SKILL_NAMES = (
    "spec",
    "next",
    "next-all",
    "full-auto",
    "architect",
    "frontend-design",
    "research",
    "retro",
    "handoff",
)
USER_SKILL_MARKER = ".groundhog-agency"  # marks a user-level skill copy this installer owns


def _user_skill_dirs(home: Path) -> tuple[Path, ...]:
    """Personal skill folders each tool reads: Claude Code, Antigravity, Codex."""
    return (
        home / ".claude" / "skills",
        home / ".gemini" / "config" / "skills",
        home / ".agents" / "skills",
    )


def _legacy_user_skill_dirs(home: Path) -> tuple[Path, ...]:
    """Folders earlier versions linked into: Codex never read the first, and Antigravity reads the
    second as well as ~/.gemini/config/skills, so leaving links there loads every skill twice."""
    return (home / ".codex" / "skills", home / ".gemini" / "antigravity" / "skills")


def _is_our_link(path: Path) -> bool:
    if not path.is_symlink():
        return False
    try:
        return path.resolve().is_relative_to((HARNESS / "core" / "skills").resolve())
    except OSError:
        return False


def _user_skill_text(src: Path, name: str) -> bytes:
    """SKILL.md with its `name:` set to the prefixed folder name, so the personal copy is
    /agency-<name> and never shadows a repo's own /<name> skill."""
    text = src.read_text(encoding="utf-8")
    return re.sub(r"^name:.*$", f"name: agency-{name}", text, count=1, flags=re.M).encode("utf-8")


def link_user_skills(*, dry: bool = False) -> list[str]:
    """Install personal copies of the agency skills for Claude Code, Antigravity and Codex.

    Each skill lands as `agency-<name>/` with `name: agency-<name>`, so it never clashes with
    (or, in Claude Code, overrides) the repo-level copy a target repository pins. Copies rather
    than symlinks, so a `git pull` of this clone doesn't silently change active skills: re-run
    `--link-skills` to update. Replaces only folders this installer made (or its old symlinks).
    """
    home = Path.home()
    targets = _user_skill_dirs(home)
    for base in (*targets, *_legacy_user_skill_dirs(home)):
        _check_skill_dir(home, base)
    for base in targets:
        for name in USER_SKILL_NAMES:
            dst = base / f"agency-{name}"
            if dst.is_symlink() and not _is_our_link(dst):
                raise UnsafePath(f"{dst} is a symlink this installer did not make")
            if dst.is_dir() and not dst.is_symlink() and not (dst / USER_SKILL_MARKER).is_file():
                raise UnsafePath(f"{dst} is an existing directory this installer did not make")
            if dst.exists() and not dst.is_dir():
                raise UnsafePath(f"{dst} exists and is not a directory")
    done: list[str] = []
    for base in _legacy_user_skill_dirs(home):
        for name in USER_SKILL_NAMES:
            old = base / f"agency-{name}"
            if _is_our_link(old):
                if not dry:
                    old.unlink()
                done.append(f"removed legacy link {old}")
    for base in targets:
        if not dry:
            base.mkdir(parents=True, exist_ok=True)
        for name in USER_SKILL_NAMES:
            src = HARNESS / "core" / "skills" / name
            dst = base / f"agency-{name}"
            if not dry:
                tmp = Path(tempfile.mkdtemp(dir=base, prefix=f".agency-{name}."))
                try:
                    for f in src.rglob("*"):
                        if f.is_symlink() or not f.is_file():
                            continue
                        out = tmp / f.relative_to(src)
                        out.parent.mkdir(parents=True, exist_ok=True)
                        data = (
                            _user_skill_text(f, name)
                            if f.relative_to(src) == Path("SKILL.md")
                            else f.read_bytes()
                        )
                        out.write_bytes(data)
                    (tmp / USER_SKILL_MARKER).write_text("installed by groundhog-agency --link-skills\n")
                    if dst.is_symlink():
                        dst.unlink()
                    elif dst.is_dir():
                        shutil.rmtree(dst)
                    tmp.rename(dst)
                except BaseException:
                    shutil.rmtree(tmp, ignore_errors=True)
                    raise
            done.append(str(dst))
    return done


def _managed_paths() -> list[str]:
    ordered = [
        *(dst for _, dst in FILES),
        *(dst for _, dst in CREATE_IF_MISSING),
        ".claude/settings.json",
        "AGENTS.md",
        "CLAUDE.md",
        ".github/CODEOWNERS",
        ".gitignore",
        ".agents/plugins.json",
    ]
    return list(dict.fromkeys(ordered))


def detect_default_branch(target: Path, git_bin: str = "git") -> str:
    """Return the repository's default branch from origin/HEAD, falling back to 'main'."""
    try:
        proc = subprocess.run(
            [git_bin, "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
            cwd=target,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "main"
    if proc.returncode == 0:
        ref = proc.stdout.strip().removeprefix("origin/")
        if ref:
            return ref
    return "main"


def _pr_body(stage_paths: Sequence[str], vendors: tuple[str, ...] | None = None) -> str:
    items: list[str] = []
    if any(p.startswith(".agents/") for p in stage_paths):
        items.append(".agents/")
    if any(p.startswith(".claude/") for p in stage_paths):
        items.append(".claude/")
    for name, label in (
        ("AGENTS.md", "AGENTS.md"),
        ("CLAUDE.md", "CLAUDE.md"),
        (".github/CODEOWNERS", "CODEOWNERS"),
    ):
        if name in stage_paths:
            items.append(label)
    if not items:
        items = list(stage_paths[:5])
    vendor_note = f" for {', '.join(vendors)}" if vendors else ""
    return f"Installs the groundhog-agency harness{vendor_note} ({', '.join(items)})."


def _filter_gitignored_paths(
    target: Path,
    paths: Sequence[str],
    git_bin: str,
    env: dict[str, str],
) -> tuple[list[str], list[str]]:
    """Split ``paths`` into ``(stageable, skipped_ignored)`` by dropping untracked gitignored files."""
    if not paths:
        return [], []
    proc = subprocess.run(
        [git_bin, "check-ignore", "--", *paths],
        cwd=target,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return list(paths), []
    ignored = {line.strip() for line in proc.stdout.splitlines() if line.strip()}
    tracked_proc = subprocess.run(
        [git_bin, "ls-files", "--", *sorted(ignored)],
        cwd=target,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    tracked = (
        {line.strip() for line in tracked_proc.stdout.splitlines() if line.strip()}
        if tracked_proc.returncode == 0
        else set()
    )
    skip = ignored - tracked
    if not skip:
        return list(paths), []
    return [p for p in paths if p not in skip], [p for p in paths if p in skip]


def ship_install_pr(
    target: Path,
    policy: str,
    *,
    dry: bool = False,
    paths: Sequence[str] | None = None,
    vendors: tuple[str, ...] | None = None,
    repo_slug: str | None = None,
) -> str:
    """Commit, push, open PR (and squash-merge on autonomous repos) via agent-git/agent-gh or git/gh."""
    branch = "agent/setup/groundhog-agency"
    git_bin = shutil.which("agent-git") or shutil.which("git")
    gh_bin = shutil.which("agent-gh") or shutil.which("gh")
    using_agent_broker = bool(shutil.which("agent-git") and shutil.which("agent-gh"))
    effective_policy = policy if using_agent_broker else "human-review"
    if paths is not None:
        stage_paths = list(dict.fromkeys(paths))
        if not stage_paths:
            return "nothing new to commit"
    else:
        existing = [p for p in _managed_paths() if (target / p).exists()]
        stage_paths = existing or _managed_paths()
    if dry:
        action = "open draft PR" if effective_policy == "human-review" else "open and squash-merge PR"
        return f"would commit on {branch} and {action}"
    if not git_bin or not gh_bin:
        raise RuntimeError("--ship requires git and gh (or agent-git and agent-gh) on PATH")
    env = os.environ | {"AGENT_NAME": "Groundhog Agency Installer"}

    def _step(cmd: list[str]) -> str:
        proc = subprocess.run(cmd, cwd=target, env=env, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            chunks = [s.strip() for s in (proc.stdout, proc.stderr) if s.strip()]
            lines = "\n".join(chunks).splitlines()
            detail = "\n".join(lines[-20:]) if lines else "failed"
            prefix = f"{' '.join(cmd[:3])}: "
            raise RuntimeError(f"{prefix}\n{detail}" if "\n" in detail else f"{prefix}{detail}")
        return proc.stdout.strip()

    stage_paths, skipped_ignored = _filter_gitignored_paths(target, stage_paths, git_bin, env)
    if skipped_ignored:
        print(
            f"NOTE: skipping {len(skipped_ignored)} gitignored path(s) during --ship: "
            f"{', '.join(skipped_ignored[:5])}{'…' if len(skipped_ignored) > 5 else ''}",
            file=sys.stderr,
        )
    if not stage_paths:
        return "nothing new to commit"

    _step([git_bin, "switch", "-C", branch])
    _step([git_bin, "add", "--", *stage_paths])
    status = _step([git_bin, "status", "--porcelain", "--", *stage_paths])
    if not status:
        return "nothing new to commit"
    _step([git_bin, "commit", "-m", "chore: install groundhog-agency harness", "--", *stage_paths])
    _step([git_bin, "push", "-u", "origin", branch])
    pr_cmd = [
        gh_bin,
        "pr",
        "create",
        "--label",
        "agent-authored",
        "--title",
        "chore: install groundhog-agency harness",
        "--body",
        _pr_body(stage_paths, vendors),
    ]
    if repo_slug:
        pr_cmd += ["--repo", repo_slug]
    if effective_policy == "human-review":
        pr_cmd += ["--draft"]
        if policy == "human-review":
            pr_cmd += ["--label", "needs-human-review"]
    pr_url = _step(pr_cmd)
    if effective_policy == "human-review":
        return f"opened draft PR for human review: {pr_url}"
    merge_cmd = [gh_bin, "pr", "merge", "--squash", "--delete-branch"]
    if repo_slug:
        merge_cmd += ["--repo", repo_slug]
        if pr_url:
            merge_cmd.append(pr_url)
    _step(merge_cmd)
    default_branch = detect_default_branch(target, git_bin)
    _step([git_bin, "switch", default_branch])
    _step([git_bin, "pull", "--ff-only", "--prune"])
    return f"merged harness PR: {pr_url}"


def _update_plugins_json(
    target: Path,
    plugins: Sequence[str],
    plugins_dir: str,
    *,
    force: bool,
    dry: bool,
    res: Result,
) -> None:
    rel = ".agents/plugins.json"
    dst = target / rel
    _check_dest(target, dst)
    cleaned_dir = plugins_dir.strip()
    if cleaned_dir != "/":
        cleaned_dir = cleaned_dir.rstrip("/")
    if not cleaned_dir:
        raise SystemExit("--agy-plugins-dir cannot be empty")

    data: dict[str, object] = {}
    if dst.exists():
        try:
            parsed = json.loads(dst.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            data = dict(parsed)
        elif not force:
            res.skipped.append(f"{rel} (exists and is not valid JSON object; --force to overwrite)")
            return

    raw_entries = data.get("entries")
    entries: list[dict[str, object]] = (
        [dict(item) for item in raw_entries if isinstance(item, dict)]
        if isinstance(raw_entries, list)
        else []
    )
    matched = False
    for entry in entries:
        if entry.get("path") == cleaned_dir:
            entry["include_only"] = list(plugins)
            matched = True
            break
    if not matched:
        entries.append({"path": cleaned_dir, "include_only": list(plugins)})
    data["entries"] = entries

    want = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if dst.is_file() and dst.read_bytes() == want:
        return
    if not dry:
        dst.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(dst, want)
    res.written.append(rel)
    res.paths.append(rel)


def _load_board() -> ModuleType | None:
    board_path = HARNESS / ".claude" / "hooks" / "board.py"
    if not board_path.is_file():
        return None
    name = "board_for_install"
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(name, board_path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def install(
    target: Path,
    force: bool = False,
    dry: bool = False,
    owner: str | None = None,
    vendors: tuple[str, ...] = ALL_VENDORS,
    merge_allow: bool = False,
    agy_plugins: Sequence[str] | None = None,
    agy_plugins_dir: str = DEFAULT_AGY_PLUGINS_DIR,
    repo_slug: str | None = None,
    repo_policy: str = "unknown",
) -> Result:
    if not (target / ".git").exists():
        raise SystemExit(f"{target} is not a git repository")
    if owner is not None and not OWNER_RE.fullmatch(owner):
        raise SystemExit(f"--owner must look like @user or @org/team, not {owner!r}")
    res = Result()
    want_claude = "claude" in vendors
    want_agents = "antigravity" in vendors or "codex" in vendors

    for src_rel, dst_rel in SHARED_FILES:
        _copy(HARNESS / src_rel, target / dst_rel, dst_rel, force, dry, res, target)
    if want_agents:
        for src_rel, dst_rel in AGENTS_FILES:
            _copy(HARNESS / src_rel, target / dst_rel, dst_rel, force, dry, res, target)
    if want_claude:
        for src_rel, dst_rel in CLAUDE_FILES:
            _copy(HARNESS / src_rel, target / dst_rel, dst_rel, force, dry, res, target)
        for rel in OBSOLETE_CLAUDE_FILES:
            dst = target / rel
            _check_dest(target, dst)
            if dst.is_file():
                if force:
                    if not dry:
                        dst.unlink()
                    res.written.append(f"{rel} (removed obsolete)")
                    res.paths.append(rel)
                else:
                    res.skipped.append(f"{rel} (obsolete; --force to remove)")
    for src_rel, dst_rel in CREATE_IF_MISSING:
        _copy(HARNESS / src_rel, target / dst_rel, dst_rel, False, dry, res, target)

    if want_claude:
        settings_dst = target / ".claude" / "settings.json"
        rel = ".claude/settings.json"
        want = settings_bytes(merge_allow)
        ours = {settings_bytes(False), settings_bytes(True)}
        current = settings_dst.read_bytes() if settings_dst.is_file() else None
        if current == want:
            pass  # already installed
        elif current in ours:  # an unmodified harness file: switch merge rules on or off
            _check_dest(target, settings_dst)
            if not dry:
                _write_atomic(settings_dst, want)
            res.written.append(f"{rel} ({'autonomous merge rules' if merge_allow else 'no merge rules'})")
            res.paths.append(rel)
        elif settings_dst.exists():
            side = ".claude/settings.groundhog-agency.json"
            side_dst = target / side
            _check_dest(target, side_dst)
            if not dry:
                side_dst.parent.mkdir(parents=True, exist_ok=True)
                _write_atomic(side_dst, want)
            res.written.append(side)
            res.paths.append(side)
            res.unmerged = True
            res.notes.append(
                "PROTECTIONS OFF: your existing .claude/settings.json was left unchanged, so the "
                "harness permission rules, sandbox, cost settings and hooks (including the subagent "
                "guard) are not active. Merge .claude/settings.groundhog-agency.json into it by hand "
                "(env, permissions, sandbox, hooks), then delete it and re-run the installer."
            )
        else:
            _check_dest(target, settings_dst)
            if not dry:
                settings_dst.parent.mkdir(parents=True, exist_ok=True)
                _write_atomic(settings_dst, want)
            res.written.append(rel)
            res.paths.append(rel)

    _append_block(
        target, "AGENTS.md", "agents-block.md", "vendor-agnostic agency workflow", dry, res, force=force
    )
    if want_claude:
        _append_block(
            target, "CLAUDE.md", "claude-block.md", "compact instructions block", dry, res, force=force
        )

    codeowners = target / ".github" / "CODEOWNERS"
    _check_dest(target, codeowners)
    if owner is None:
        res.notes.append("No --owner given: .github/CODEOWNERS not written. Re-run with --owner @you.")
    elif codeowners.exists():
        co_text = codeowners.read_text(encoding="utf-8")
        missing_co: list[str] = []
        if want_claude and "/.claude/" not in co_text:
            missing_co.append("/.claude/")
        if want_agents and "/.agents/" not in co_text:
            missing_co.append("/.agents/")
        if missing_co:
            res.notes.append(
                "Existing .github/CODEOWNERS left unchanged (missing "
                + ", ".join(missing_co)
                + "): add the lines from harness/templates/CODEOWNERS for "
                ".claude/, .agents/, .github/workflows/, AGENTS.md and CLAUDE.md."
            )
    else:
        text = (HARNESS / "templates" / "CODEOWNERS").read_text(encoding="utf-8").format(owner=owner)
        if not dry:
            codeowners.parent.mkdir(parents=True, exist_ok=True)
            _write_atomic(codeowners, text.encode("utf-8"))
        res.written.append(".github/CODEOWNERS")
        res.paths.append(".github/CODEOWNERS")

    ignore_entries = (".agency/", ".worktrees/")
    exclude_entries = (*ignore_entries, ".agents/__pycache__/", ".ws/")
    gitignore = target / ".gitignore"
    _check_dest(target, gitignore)
    added_ignores = _ensure_ignore_entries(gitignore, ignore_entries, dry=dry)
    if added_ignores:
        res.written.append(f".gitignore ({', '.join(added_ignores)})")
        res.paths.append(".gitignore")

    git_dir = target / ".git"
    if git_dir.is_dir():
        exclude = git_dir / "info" / "exclude"
        _check_dest(target, exclude)
        added_exclude = _ensure_ignore_entries(exclude, exclude_entries, dry=dry)
        if added_exclude:
            res.written.append(f".git/info/exclude ({', '.join(added_exclude)})")
    if agy_plugins is not None:
        _update_plugins_json(target, agy_plugins, agy_plugins_dir, force=force, dry=dry, res=res)
    if not dry:
        board = _load_board()
        if board is not None:
            try:
                board.register_repo(target, slug=repo_slug, policy=repo_policy)
            except Exception as exc:
                res.notes.append(f"Board registry skipped: {exc}")
    return res


def check_drift(target: Path, vendors: tuple[str, ...] = ALL_VENDORS) -> list[str]:
    """Read-only drift check against target for selected vendors; returns missing/differing items."""
    if not (target / ".git").exists():
        raise SystemExit(f"{target} is not a git repository")
    want_claude = "claude" in vendors
    want_agents = "antigravity" in vendors or "codex" in vendors

    pairs: list[tuple[str, str]] = [*SHARED_FILES]
    if want_agents:
        pairs.extend(AGENTS_FILES)
    if want_claude:
        pairs.extend(CLAUDE_FILES)

    drifts: list[str] = []
    for src_rel, dst_rel in pairs:
        src = HARNESS / src_rel
        dst = target / dst_rel
        _check_dest(target, dst)
        if not dst.exists():
            drifts.append(f"{dst_rel} (missing)")
        elif dst.read_bytes() != src.read_bytes():
            drifts.append(f"{dst_rel} (differs)")

    if want_claude:
        settings_dst = target / ".claude" / "settings.json"
        _check_dest(target, settings_dst)
        ours = {settings_bytes(False), settings_bytes(True)}
        if not settings_dst.exists():
            drifts.append(".claude/settings.json (missing)")
        elif settings_dst.read_bytes() not in ours:
            drifts.append(".claude/settings.json (differs)")
        for rel in OBSOLETE_CLAUDE_FILES:
            dst = target / rel
            _check_dest(target, dst)
            if dst.exists():
                drifts.append(f"{rel} (obsolete; --force to remove)")

    block_files: list[tuple[str, str]] = [("AGENTS.md", "agents-block.md")]
    if want_claude:
        block_files.append(("CLAUDE.md", "claude-block.md"))
    for rel, template in block_files:
        dst = target / rel
        _check_dest(target, dst)
        if not dst.exists():
            drifts.append(f"{rel} (missing)")
        else:
            text = dst.read_text(encoding="utf-8")
            if MARKER not in text and LEGACY_MARKER not in text:
                drifts.append(f"{rel} (missing harness block)")
            else:
                m = _MANAGED_BLOCK_RE.search(text)
                if m is None:
                    drifts.append(f"{rel} (unclosed harness block)")
                else:
                    outside = text[: m.start()] + text[m.end() :]
                    if m.group(0) != _expected_block(template, outside):
                        drifts.append(f"{rel} (harness block differs)")
    return drifts


def _git_cmd(
    target: Path,
    args: Sequence[str],
    *,
    git_bin: str = "git",
    timeout: int = 15,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [git_bin, *args],
        cwd=target,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=env,
    )


def _parse_worktree_porcelain(output: str) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            if current:
                entries.append(current)
                current = {}
            continue
        key, _, value = line.partition(" ")
        current[key] = value.strip()
    if current:
        entries.append(current)
    return entries


def _is_under_root(path: Path, root: Path) -> bool:
    resolved_root = root.resolve()
    resolved_path = path.resolve()
    return resolved_path != resolved_root and resolved_path.is_relative_to(resolved_root)


def _gitdir_belongs_to_repo(wt_dir: Path, git_worktrees_dir: Path) -> bool:
    git_file = wt_dir / ".git"
    if not git_file.is_file() or git_file.is_symlink():
        return False
    try:
        first_line = git_file.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError, UnicodeDecodeError):
        return False
    if not first_line.startswith("gitdir:"):
        return False
    raw_gitdir = first_line.split(":", 1)[1].strip()
    if not raw_gitdir:
        return False
    gitdir_path = Path(raw_gitdir)
    if not gitdir_path.is_absolute():
        gitdir_path = wt_dir / gitdir_path
    return _is_under_root(gitdir_path, git_worktrees_dir)


def _discover_legacy_worktrees(
    target: Path,
    agy_root: Path,
    *,
    git_bin: str = "git",
) -> tuple[list[tuple[Path, bool]], set[str]]:
    resolved_target = target.resolve()
    local_roots = (resolved_target / ".worktrees", resolved_target / ".agency" / "wt")
    legacy_roots = (*local_roots, agy_root.expanduser().resolve())
    git_worktrees_dir = (resolved_target / ".git" / "worktrees").resolve()

    stale: list[tuple[Path, bool]] = []
    seen: set[Path] = set()
    kept_branches: set[str] = set()

    wt_proc = _git_cmd(resolved_target, ["worktree", "list", "--porcelain"], git_bin=git_bin)
    if wt_proc.returncode == 0:
        entries = _parse_worktree_porcelain(wt_proc.stdout)
        for idx, entry in enumerate(entries):
            raw_wt = entry.get("worktree", "")
            if not raw_wt:
                continue
            wt_path = Path(raw_wt).resolve()
            if idx == 0 or wt_path == resolved_target:
                continue
            if any(_is_under_root(wt_path, root) for root in legacy_roots):
                if wt_path not in seen:
                    seen.add(wt_path)
                    stale.append((wt_path, True))
            else:
                branch_ref = entry.get("branch", "")
                if branch_ref.startswith("refs/heads/"):
                    kept_branches.add(branch_ref.removeprefix("refs/heads/"))

    # Also detect orphaned directories under repo-local legacy worktree roots.
    for root in local_roots:
        if not root.is_dir() or root.is_symlink():
            continue
        for child in sorted(root.iterdir()):
            if child.is_symlink() or not child.is_dir():
                continue
            resolved_child = child.resolve()
            if resolved_child not in seen:
                seen.add(resolved_child)
                stale.append((resolved_child, False))

    # Also detect orphaned Antigravity worktree directories whose .git points to this repo.
    resolved_agy = agy_root.expanduser()
    if resolved_agy.is_dir() and not resolved_agy.is_symlink():
        for level1 in sorted(resolved_agy.iterdir()):
            if level1.is_symlink() or not level1.is_dir():
                continue
            if _gitdir_belongs_to_repo(level1, git_worktrees_dir):
                resolved_l1 = level1.resolve()
                if resolved_l1 not in seen:
                    seen.add(resolved_l1)
                    stale.append((resolved_l1, False))
                continue
            for level2 in sorted(level1.iterdir()):
                if level2.is_symlink() or not level2.is_dir():
                    continue
                if _gitdir_belongs_to_repo(level2, git_worktrees_dir):
                    resolved_l2 = level2.resolve()
                    if resolved_l2 not in seen:
                        seen.add(resolved_l2)
                        stale.append((resolved_l2, False))

    return stale, kept_branches


def _detect_migration_default_branch(
    target: Path,
    local_branches: Sequence[str],
    *,
    git_bin: str = "git",
) -> str:
    proc = _git_cmd(target, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], git_bin=git_bin)
    if proc.returncode == 0:
        ref = proc.stdout.strip().removeprefix("origin/")
        if ref and ref in local_branches:
            return ref
    for candidate in ("main", "master"):
        if candidate in local_branches:
            return candidate
    return detect_default_branch(target, git_bin=git_bin)


def _list_local_branches(target: Path, *, git_bin: str = "git") -> dict[str, tuple[str, str]]:
    """Return ``{branch: (head_oid, upstream_track)}`` for all local branches."""
    git_env = os.environ.copy()
    git_env.pop("LC_ALL", None)
    git_env["LC_MESSAGES"] = "C"
    proc = _git_cmd(
        target,
        ["for-each-ref", "--format=%(refname:short)%09%(objectname)%09%(upstream:track)", "refs/heads"],
        git_bin=git_bin,
        env=git_env,
    )
    if proc.returncode != 0:
        return {}
    branches: dict[str, tuple[str, str]] = {}
    for raw_line in proc.stdout.splitlines():
        line = raw_line.rstrip("\r\n")
        if not line.strip():
            continue
        parts = line.split("\t", 2)
        branch = parts[0].strip()
        if not branch:
            continue
        oid = parts[1].strip() if len(parts) > 1 else ""
        track = parts[2].strip() if len(parts) > 2 else ""
        branches[branch] = (oid, track)
    return branches


def _is_track_gone(track: str) -> bool:
    return track == "[gone]" or track.endswith(": gone]")


def _merged_pr_heads(target: Path, repo_slug: str) -> dict[str, set[str]]:
    """Return ``{headRefName: {headRefOid, ...}}`` for merged PRs via agent-gh/gh."""
    gh_bin = shutil.which("agent-gh") or shutil.which("gh")
    if gh_bin is None:
        return {}
    try:
        proc = subprocess.run(
            [
                gh_bin,
                "pr",
                "list",
                "--repo",
                repo_slug,
                "--state",
                "merged",
                "--limit",
                "200",
                "--json",
                "headRefName,headRefOid",
            ],
            cwd=target,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if proc.returncode != 0:
        return {}
    try:
        parsed = json.loads(proc.stdout)
    except ValueError:
        return {}
    if not isinstance(parsed, list):
        return {}
    heads: dict[str, set[str]] = {}
    for item in parsed:
        if not isinstance(item, dict):
            continue
        name = str(item.get("headRefName") or "").strip()
        if not name:
            continue
        oid = str(item.get("headRefOid") or "").strip()
        heads.setdefault(name, set()).add(oid)
    return heads


def _is_merged_via_pr(branch: str, oid: str, merged_prs: dict[str, set[str]]) -> bool:
    pr_oids = merged_prs.get(branch)
    if not pr_oids:
        return False
    return "" in pr_oids or (bool(oid) and oid in pr_oids)


def _prune_agency_branches(
    target: Path,
    branch_info: dict[str, tuple[str, str]],
    default_branch: str,
    protected: set[str],
    *,
    dry: bool,
    offline: bool,
    repo_slug: str | None,
    git_bin: str,
    res: MigrationResult,
) -> None:
    has_default = default_branch in branch_info
    if not has_default:
        res.notes.append(
            f"Default branch {default_branch!r} not found locally; preserving all agency branches."
        )

    candidates: list[str] = []
    for branch in sorted(branch_info):
        if branch in protected or not branch.startswith(_AGENCY_BRANCH_PREFIXES):
            continue
        if not has_default:
            res.branches_preserved.append(branch)
            continue
        candidates.append(branch)

    merged_branches: set[str] = set()
    unresolved: list[tuple[str, str]] = []
    for branch in candidates:
        oid, track = branch_info[branch]
        if _is_track_gone(track):
            merged_branches.add(branch)
            continue
        merged_proc = _git_cmd(
            target,
            ["merge-base", "--is-ancestor", f"refs/heads/{branch}", f"refs/heads/{default_branch}"],
            git_bin=git_bin,
        )
        if merged_proc.returncode == 0:
            merged_branches.add(branch)
        else:
            unresolved.append((branch, oid))

    if unresolved and not offline and repo_slug:
        merged_prs = _merged_pr_heads(target, repo_slug)
        for branch, oid in unresolved:
            if _is_merged_via_pr(branch, oid, merged_prs):
                merged_branches.add(branch)

    for branch in candidates:
        if branch not in merged_branches:
            res.branches_preserved.append(branch)
            continue
        if not dry:
            del_proc = _git_cmd(target, ["branch", "-D", branch], git_bin=git_bin)
            if del_proc.returncode != 0:
                detail = (del_proc.stderr or del_proc.stdout).strip()
                res.notes.append(f"Failed to delete branch {branch}: {detail}")
                res.branches_preserved.append(branch)
                continue
        res.branches_deleted.append(branch)


def migrate_workspaces(
    target: Path,
    *,
    dry: bool = False,
    offline: bool = False,
    antigravity_worktrees_root: Path | None = None,
    agency_dir: Path | None = None,
    repo_slug: str | None = None,
    repo_policy: str = "unknown",
    git_bin: str = "git",
) -> MigrationResult:
    """Safely migrate a repository from legacy worktrees to `.ws/` CoW workspaces."""
    resolved_target = target.resolve()
    if not (resolved_target / ".git").exists():
        raise SystemExit(f"{resolved_target} is not a git repository")

    agy_root = (
        antigravity_worktrees_root
        if antigravity_worktrees_root is not None
        else DEFAULT_ANTIGRAVITY_WORKTREES_DIR
    )
    res = MigrationResult()

    stale_worktrees, kept_branches = _discover_legacy_worktrees(resolved_target, agy_root, git_bin=git_bin)
    for wt_path, is_registered in stale_worktrees:
        if not dry:
            if is_registered and wt_path.exists():
                rm_proc = _git_cmd(
                    resolved_target,
                    ["worktree", "remove", "--force", str(wt_path)],
                    git_bin=git_bin,
                )
                if rm_proc.returncode != 0 and wt_path.is_dir() and not wt_path.is_symlink():
                    shutil.rmtree(wt_path)
            elif not is_registered and wt_path.is_dir() and not wt_path.is_symlink():
                shutil.rmtree(wt_path)
        res.worktrees_removed.append(str(wt_path))

    if not dry:
        prune_proc = _git_cmd(resolved_target, ["worktree", "prune"], git_bin=git_bin)
        if prune_proc.returncode == 0:
            res.worktrees_pruned = True
        else:
            detail = (prune_proc.stderr or prune_proc.stdout).strip()
            res.notes.append(f"git worktree prune failed: {detail}")
    else:
        res.worktrees_pruned = bool(res.worktrees_removed)

    branch_info = _list_local_branches(resolved_target, git_bin=git_bin)
    local_branches = sorted(branch_info)
    default_branch = _detect_migration_default_branch(resolved_target, local_branches, git_bin=git_bin)
    res.default_branch = default_branch

    head_proc = _git_cmd(resolved_target, ["symbolic-ref", "--short", "HEAD"], git_bin=git_bin)
    current_branch = head_proc.stdout.strip() if head_proc.returncode == 0 else ""

    protected = {*_PROTECTED_BRANCHES, default_branch, *kept_branches}
    if current_branch:
        protected.add(current_branch)

    effective_slug = (
        repo_slug if repo_slug is not None else (None if offline else detect_github_repo(resolved_target))
    )
    _prune_agency_branches(
        resolved_target,
        branch_info,
        default_branch,
        protected,
        dry=dry,
        offline=offline,
        repo_slug=effective_slug,
        git_bin=git_bin,
        res=res,
    )

    git_dir = resolved_target / ".git"
    if git_dir.is_dir():
        exclude = git_dir / "info" / "exclude"
        _check_dest(resolved_target, exclude)
        res.exclude_added = _ensure_ignore_entries(exclude, (".ws/",), dry=dry)

    board = _load_board()
    if board is not None:
        try:
            existing_repos = board.load_repos(agency_dir=agency_dir)
            already_registered = any(
                str(item.get("path") or "") == str(resolved_target) for item in existing_repos
            )
            if not already_registered:
                if not dry:
                    board.register_repo(
                        resolved_target,
                        slug=repo_slug,
                        policy=repo_policy,
                        agency_dir=agency_dir,
                    )
                res.repo_registered = True
        except Exception as exc:
            res.notes.append(f"Board registry skipped: {exc}")

    return res


NEXT_STEPS = """\
Next steps (run these yourself; the installer makes no network calls):
  agent-gh label create agent-authored  --color 0E8A16 --description "Authored by an autonomous agent" --force
  agent-gh label create ready-for-agent --color 5BD4F5 --description "Implementer may pick this up" --force
  agent-gh label create in-progress     --color FACC15 --description "Claimed by an implementer" --force
  agent-gh label create needs-human     --color FB923C --description "Waiting on the maintainer" --force
  agent-gh label create spec            --color 8B5CF6 --description "Specification issue" --force
  # Check Groundhog agent-git policy for this repo (autonomous vs human-review):
  groundhog agent-git status
  # Protect the default branch (PR required, signed commits, no force-push, no deletion):
  gh api -X POST 'repos/{{owner}}/{{repo}}/rulesets' --input '{ruleset}'
  # Monitor (Claude Code or Codex):
  python3 .claude/hooks/dash.py up --vendor claude   # or --vendor codex
Then start Claude Code, Antigravity, or Codex in the repo and run: /spec <your idea>"""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").strip().splitlines()[0])
    p.add_argument("target", type=Path, nargs="?", help="Target git repository path")
    p.add_argument("--force", action="store_true", help="overwrite harness files that differ")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument(
        "--check",
        action="store_true",
        help="read-only drift check for selected --vendors (exits 1 if drift found, 0 if clean)",
    )
    p.add_argument(
        "--migrate-workspaces",
        action="store_true",
        help="migrate a repository from legacy worktrees to .ws/ CoW workspaces (supports --dry-run)",
    )
    p.add_argument("--owner", help="GitHub @user or @org/team (auto-detected from origin if omitted)")
    p.add_argument(
        "--vendors",
        default=None,
        help=(
            "all, or comma-separated subset of claude,antigravity,codex "
            "(default: all; antigravity,codex when targeting groundhog-agency itself)"
        ),
    )
    p.add_argument("--offline", action="store_true", help="skip all GitHub label, ruleset, and App checks")
    p.add_argument("--no-labels", action="store_true", help="skip creating GitHub labels")
    p.add_argument("--no-ruleset", action="store_true", help="skip reconciling the default-branch ruleset")
    p.add_argument("--human-review", action="store_true", help="force human-review policy (1 approval)")
    p.add_argument(
        "--required-check",
        action="append",
        default=[],
        metavar="NAME",
        help="CI check the ruleset requires before merge (repeatable). On autonomous agent-gh repos this "
        "also lets the orchestrator queue merges without prompting.",
    )
    p.add_argument(
        "--link-skills",
        action="store_true",
        help="install agency-* skill copies for Claude Code, Antigravity and Codex (standalone)",
    )
    p.add_argument(
        "--ship",
        action="store_true",
        help="commit, push, and open (or merge) the install PR via agent-git/agent-gh or git/gh",
    )
    p.add_argument(
        "--agy-plugins",
        default=None,
        metavar="NAMES",
        help="comma-separated Antigravity plugin names to scope into .agents/plugins.json",
    )
    p.add_argument(
        "--agy-plugins-dir",
        default=DEFAULT_AGY_PLUGINS_DIR,
        metavar="PATH",
        help=(
            "Antigravity plugin stash directory for .agents/plugins.json "
            f"(default: {DEFAULT_AGY_PLUGINS_DIR})"
        ),
    )
    a = p.parse_args(argv)
    if a.link_skills:
        try:
            links = link_user_skills(dry=a.dry_run)
        except UnsafePath as exc:
            print(f"refusing to link skills: {exc}", file=sys.stderr)
            return 1
        lbl = "would install skill" if a.dry_run else "installed skill"
        for link in links:
            print(f"{lbl}: {link}")
        if a.target is None:
            return 0
    if a.target is None:
        p.error("target repository path is required (unless using --link-skills alone)")
    target = a.target.resolve()
    if a.vendors is None:
        vendors = ("antigravity", "codex") if target == HERE else parse_vendors("all")
    else:
        vendors = parse_vendors(a.vendors)
    if a.check:
        try:
            drifts = check_drift(target, vendors)
        except UnsafePath as exc:
            print(f"refusing to check: {exc}", file=sys.stderr)
            return 1
        if drifts:
            for item in drifts:
                print(f"drift: {item}")
            return 1
        print(f"ok: no drift ({', '.join(vendors)})")
        return 0
    if a.migrate_workspaces:
        slug = None if a.offline else detect_github_repo(target)
        cfg = {} if a.offline else load_agent_git_config()
        policy = detect_repo_policy(slug, cfg, a.human_review)
        try:
            mres = migrate_workspaces(
                target,
                dry=a.dry_run,
                offline=a.offline,
                repo_slug=slug,
                repo_policy=policy,
            )
        except UnsafePath as exc:
            print(f"refusing to migrate: {exc}", file=sys.stderr)
            return 1
        wt_lbl = "would remove worktree" if a.dry_run else "removed worktree"
        for wt in mres.worktrees_removed:
            print(f"{wt_lbl}: {wt}")
        if mres.worktrees_pruned:
            print("would prune worktrees" if a.dry_run else "pruned worktrees")
        br_lbl = "would delete branch" if a.dry_run else "deleted branch"
        for br in mres.branches_deleted:
            print(f"{br_lbl}: {br}")
        for br in mres.branches_preserved:
            print(f"preserved unmerged branch: {br}")
        if mres.exclude_added:
            ex_lbl = "would update .git/info/exclude" if a.dry_run else "updated .git/info/exclude"
            print(f"{ex_lbl}: {', '.join(mres.exclude_added)}")
        if mres.repo_registered:
            reg_lbl = "would register repo" if a.dry_run else "registered repo"
            print(f"{reg_lbl}: {target}")
        for note in mres.notes:
            print(f"NOTE: {note}")
        if not (
            mres.worktrees_removed
            or mres.branches_deleted
            or mres.branches_preserved
            or mres.exclude_added
            or mres.repo_registered
            or mres.notes
        ):
            print("ok: workspace migration already clean")
        return 0
    agy_plugins = parse_agy_plugins(a.agy_plugins) if a.agy_plugins is not None else None
    slug = None if a.offline else detect_github_repo(target)
    owner = a.owner or (f"@{slug.split('/', 1)[0]}" if slug else None)
    cfg = {} if a.offline else load_agent_git_config()
    policy = detect_repo_policy(slug, cfg, a.human_review)
    checks = list(dict.fromkeys(c.strip() for c in a.required_check if c.strip()))
    bad = [c for c in checks if not CHECK_NAME_RE.fullmatch(c)]
    if bad:
        p.error(f"--required-check names look wrong: {bad}")
    broker = bool(shutil.which("agent-git") and shutil.which("agent-gh"))
    merge_allow = bool(slug) and policy == "autonomous" and broker and bool(checks) and not a.no_ruleset

    try:
        res = install(
            target,
            a.force,
            a.dry_run,
            owner,
            vendors,
            merge_allow=merge_allow,
            agy_plugins=agy_plugins,
            agy_plugins_dir=a.agy_plugins_dir,
            repo_slug=slug,
            repo_policy=policy,
        )
    except UnsafePath as exc:
        print(f"refusing to install: {exc}", file=sys.stderr)
        return 1
    prefix = "would write" if a.dry_run else "wrote"
    for f in res.written:
        print(f"{prefix}: {f}")
    for f in res.skipped:
        print(f"skipped: {f}")
    if slug and policy == "autonomous" and broker and not merge_allow:
        res.notes.append(
            "Autonomous merges will ask for approval each time. To let the orchestrator queue "
            "auto-merges, re-run with --required-check <CI check name> (and without --no-ruleset), "
            "so GitHub only merges after CI passes."
        )
    for n in res.notes:
        print(f"NOTE: {n}")

    print("Readiness pre-flight:")
    for level, msg in check_readiness(target):
        print(f"  [{level}] {msg}")

    labels_done = False
    ruleset_done = False
    if slug and not a.offline:
        print(f"repo: {slug} (policy: {policy})")
        if not a.dry_run:
            ok, msg = check_agent_app_access(target, slug, cfg)
            print(f"{'ok' if ok else 'NOTE'}: {msg}")
        if not a.no_labels:
            try:
                labels = create_labels(
                    target,
                    dry=a.dry_run,
                    human_review=(policy == "human-review"),
                    repo_slug=slug,
                )
            except RuntimeError as exc:
                print(f"NOTE: label setup skipped ({exc})", file=sys.stderr)
            else:
                lbl_prefix = "would create label" if a.dry_run else "created label"
                for name in labels:
                    print(f"{lbl_prefix}: {name}")
                labels_done = True
        if not a.no_ruleset:
            try:
                rs_msg = ensure_ruleset(slug, policy, dry=a.dry_run, required_checks=checks)
                if merge_allow:
                    rs_msg += "\n" + enable_auto_merge(slug, dry=a.dry_run)
            except RuntimeError as exc:
                print(f"NOTE: ruleset setup skipped ({exc})", file=sys.stderr)
            else:
                print(rs_msg)
                ruleset_done = True

    if a.ship:
        if res.unmerged:
            print(
                "NOTE: skipping --ship because .claude/settings.groundhog-agency.json is unmerged. "
                "Merge it into .claude/settings.json, delete .claude/settings.groundhog-agency.json, "
                "then re-run with --ship.",
                file=sys.stderr,
            )
            return 2
        try:
            print(
                ship_install_pr(
                    target,
                    policy,
                    dry=a.dry_run,
                    paths=res.paths,
                    vendors=vendors,
                    repo_slug=slug,
                )
            )
        except RuntimeError as exc:
            print(f"ship failed: {exc}", file=sys.stderr)
            return 1

    if not labels_done and not ruleset_done:
        print(NEXT_STEPS.format(ruleset=HARNESS / "templates" / "ruleset.json"))
    else:
        print("Ready! Start Claude Code, Antigravity, or Codex in the repo and run: /spec <your idea>")
        print("Monitor: agency-dash up --vendor claude   # or --vendor codex")
    return 2 if res.unmerged else 0


if __name__ == "__main__":
    sys.exit(main())
