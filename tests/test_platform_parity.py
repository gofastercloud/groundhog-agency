"""Cross-platform role, skill-invocation, and hook parity checks."""

from __future__ import annotations

import importlib.util
import json
import shlex
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "harness"
CORE_ROLES = HARNESS / "core" / "roles"
CLAUDE_AGENTS = HARNESS / ".claude" / "agents"
CORE_SKILLS = HARNESS / "core" / "skills"
HOOKS_JSON = HARNESS / "core" / "hooks.json"
AGY_HOOKS_PY = HARNESS / ".claude" / "hooks" / "agy_hooks.py"

SHELL_CLI_MARKERS = (
    "agent-git",
    "agent-gh",
    "agency-kb",
    "agency-gtq",
    "agency-ops",
    "agency-install",
    "make verify",
)


def _split_frontmatter(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path}: frontmatter must start on line 1"
    _, fm_block, body = text.split("---\n", 2)
    data: dict[str, str] = {}
    for line in fm_block.splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            data[key.strip()] = val.strip().strip('"').strip("'")
    return data, body


def _load_agy_hooks() -> ModuleType:
    spec = importlib.util.spec_from_file_location("agy_hooks_parity", AGY_HOOKS_PY)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["agy_hooks_parity"] = mod
    spec.loader.exec_module(mod)
    return mod


def _iter_hook_commands(node: object) -> list[str]:
    commands: list[str] = []
    if isinstance(node, dict):
        cmd = node.get("command")
        if isinstance(cmd, str):
            commands.append(cmd)
        for val in node.values():
            commands.extend(_iter_hook_commands(val))
    elif isinstance(node, list):
        for item in node:
            commands.extend(_iter_hook_commands(item))
    return commands


def test_core_roles_and_claude_agents_match() -> None:
    core_roles = {path.stem for path in CORE_ROLES.glob("*.md")}
    claude_agents = {path.stem for path in CLAUDE_AGENTS.glob("*.md")}
    assert core_roles
    assert core_roles == claude_agents


def test_claude_agents_without_bash_do_not_instruct_shell_clis() -> None:
    non_bash_agents: set[str] = set()
    for path in sorted(CLAUDE_AGENTS.glob("*.md")):
        fm, body = _split_frontmatter(path)
        tools = {t.strip() for t in fm.get("tools", "").split(",") if t.strip()}
        if "Bash" in tools:
            continue
        non_bash_agents.add(path.stem)
        for marker in SHELL_CLI_MARKERS:
            assert marker not in body, (
                f"{path.relative_to(ROOT)} omits Bash from tools but instructs `{marker}`"
            )
    assert {"scout", "researcher"} <= non_bash_agents


def test_disable_model_invocation_parity_with_openai_yaml() -> None:
    skill_dirs = sorted(path for path in CORE_SKILLS.iterdir() if path.is_dir())
    assert skill_dirs
    user_only_skills: set[str] = set()

    for skill_dir in skill_dirs:
        skill_md = skill_dir / "SKILL.md"
        assert skill_md.is_file(), f"missing {skill_md.relative_to(ROOT)}"
        fm, _ = _split_frontmatter(skill_md)
        claude_user_only = fm.get("disable-model-invocation", "").lower() == "true"

        openai_yaml = skill_dir / "agents" / "openai.yaml"
        codex_user_only = False
        if openai_yaml.is_file():
            for line in openai_yaml.read_text(encoding="utf-8").splitlines():
                stripped = line.split("#", 1)[0].strip()
                if stripped.startswith("allow_implicit_invocation:"):
                    val = stripped.split(":", 1)[1].strip().lower()
                    codex_user_only = val == "false"
                    break

        assert claude_user_only == codex_user_only, (
            f"{skill_dir.name}: disable-model-invocation={claude_user_only} "
            f"!= allow_implicit_invocation:false ({codex_user_only})"
        )
        if claude_user_only:
            user_only_skills.add(skill_dir.name)

    assert user_only_skills


def test_hooks_json_references_only_valid_agy_hooks_subcommands() -> None:
    agy_hooks = _load_agy_hooks()
    valid_subcommands = set(agy_hooks._HANDLERS.keys())
    parser = agy_hooks._build_parser()

    hooks_data = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    commands = _iter_hook_commands(hooks_data)
    assert commands

    referenced_subcommands: list[str] = []
    for cmd in commands:
        tokens = shlex.split(cmd)
        agy_indices = [i for i, tok in enumerate(tokens) if Path(tok).name == "agy_hooks.py"]
        assert agy_indices, f"unexpected hook command without agy_hooks.py: {cmd!r}"
        idx = agy_indices[0]
        assert idx + 1 < len(tokens), f"missing agy_hooks.py subcommand in {cmd!r}"
        subcmd = tokens[idx + 1]
        assert subcmd in valid_subcommands, f"unknown agy_hooks.py subcommand {subcmd!r} in {cmd!r}"
        parsed = parser.parse_args([subcmd])
        assert parsed.cmd == subcmd
        referenced_subcommands.append(subcmd)

    assert referenced_subcommands


def test_implementer_and_reviewer_roles_are_vcs_blind_and_use_cow_workspace() -> None:
    role_paths = [
        CORE_ROLES / "implementer.md",
        CLAUDE_AGENTS / "implementer.md",
        CORE_ROLES / "reviewer.md",
        CLAUDE_AGENTS / "reviewer.md",
    ]
    forbidden_instructions = (
        "agent-git switch",
        "agent-git commit",
        "agent-git worktree add",
    )
    for path in role_paths:
        text = path.read_text(encoding="utf-8")
        assert ".ws/t-" in text, f"{path.relative_to(ROOT)} must reference .ws/t-<N> CoW workspace"
        for phrase in forbidden_instructions:
            assert phrase not in text, (
                f"{path.relative_to(ROOT)} must be VCS-blind and not instruct `{phrase}`"
            )

    fm, _ = _split_frontmatter(CLAUDE_AGENTS / "implementer.md")
    assert fm.get("isolation") != "worktree", (
        "harness/.claude/agents/implementer.md should not use git worktree isolation for .ws/t-<N>"
    )

    next_skill = (CORE_SKILLS / "next" / "SKILL.md").read_text(encoding="utf-8")
    assert ".ws/t-" in next_skill
    assert "ws create" in next_skill
    assert "--ws" in next_skill


def test_implementer_and_reviewer_roles_include_read_chunking_and_skip_rules() -> None:
    for path in (
        CORE_ROLES / "implementer.md",
        CLAUDE_AGENTS / "implementer.md",
        CORE_ROLES / "reviewer.md",
        CLAUDE_AGENTS / "reviewer.md",
    ):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT)
        assert "StartLine" in text and "EndLine" in text, (
            f"{rel} missing StartLine/EndLine read-chunking rule"
        )
        assert "250" in text, f"{rel} missing <=250 line threshold"
        assert "read_limit_block" in text, f"{rel} missing read_limit_block reference"

    for path in (CORE_ROLES / "implementer.md", CLAUDE_AGENTS / "implementer.md"):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT)
        assert "@pytest.mark.skipif" in text, f"{rel} missing @pytest.mark.skipif prohibition"
        assert "xfail" in text, f"{rel} missing xfail prohibition"
        assert "runtime capability guard" in text.lower(), f"{rel} missing runtime capability guard guidance"
