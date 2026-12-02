// Groundhog Agency Interactive Animated SVG Infographic — hydrates #agency-infographic-root.
// Displays the 6-stage autonomous delivery pipeline, Happy Path vs Retry #2 Escalation flow,
// animated SVG data-packet pulses, Guided Tour, and live 3-Vendor Runtime Switcher.

const STAGES = [
  {
    id: 'spec-kb',
    step: '01',
    shortTitle: 'Spec & KB',
    title: '01 · Spec & KB',
    metaTag: 'BM25 Memory',
    cliSummary: '/research · /architect · /spec',
    summary:
      '/research, /architect, and /spec query ~/.agency-kb BM25 memory, clarify architecture trade-offs, and author a spec issue plus S/M ready-for-agent tickets.',
    tools: '/research · /architect · /spec · agency-kb search',
    modelTier: 'Interactive orchestrator + parallel read-only research scouts',
    securityRail:
      'Read-only research pass; every ready-for-agent ticket declares expected files and an executable verify contract.',
    vendors: {
      claude: {
        note: 'Runs canonical ~/.claude/skills/{research,architect,spec}, queries ~/.agency-kb via Bash, and files scoped issues through bare agent-gh.',
        snippet:
          '$ agency-kb search "pqc ssh"\n$ /spec "interactive agency infographic"\n-> spec #53 + ready-for-agent S/M tickets filed',
      },
      antigravity: {
        note: 'Loads ~/.gemini/config/skills/agency-research, fans out parallel research subagents, and creates spec + tickets via agent-gh.',
        snippet:
          'invoke_subagent(type="research", model="flash")\n$ agency-kb search "github pages"\n$ agent-gh issue create --label ready-for-agent',
      },
      codex: {
        note: 'Uses ~/.agents/skills/ with read-only repo inspection, retrieves BM25 notes from ~/.agency-kb, and files tickets via agent-gh.',
        snippet:
          '$ agency-kb search "worktree isolation"\n$ agent-gh issue create --body-file spec.md\n-> S/M tickets labelled ready-for-agent',
      },
    },
  },
  {
    id: 'sync-pick-pack',
    step: '02',
    shortTitle: 'Sync, Pick & Pack',
    title: '02 · Sync, Pick & Pack',
    metaTag: '≤ 3 Disjoint',
    cliSummary: 'agency-ops · repomap.py · trim.py',
    summary:
      'agency-ops (sync, pick, claim) filters issues by trusted CODEOWNERS --author, selects up to 3 file-disjoint tickets, and packs token-lean context via repomap.py pack and trim.py.',
    tools: 'agency-ops sync|pick|claim · repomap.py pack · trim.py',
    modelTier: '0 LLM tokens (deterministic Python ops + AST repomap)',
    securityRail:
      'Trusted CODEOWNERS --author filter blocks prompt injection from untrusted external issues; enforces disjoint file ownership.',
    vendors: {
      claude: {
        note: 'Orchestrator invokes bare agency-ops (or .agents/ops.py fallback) to claim up to 3 disjoint tickets and build trimmed context packs.',
        snippet:
          '$ agency-ops sync --repo owner/repo\n$ agency-ops pick --author <codeowner> --limit 3\n$ python3 repomap.py pack | python3 trim.py',
      },
      antigravity: {
        note: 'Coordinator runs agency-ops sync/pick/claim and passes the compact repomap.py pack slice directly into each implementer prompt.',
        snippet:
          '$ agency-ops claim --ticket 57\n$ repomap.py pack docs/ --budget 4000\n-> disjoint batch ready: [#55, #56, #57]',
      },
      codex: {
        note: 'Executes .agents/ops.py inside workspace-write sandbox to synchronise backlog state, verify trusted authors, and pack minimal context.',
        snippet:
          '$ python3 .agents/ops.py pick --author <owner>\n$ python3 .agents/repomap.py pack\n-> 3 file-disjoint tickets claimed',
      },
    },
  },
  {
    id: 'parallel-implementers',
    step: '03',
    shortTitle: 'Parallel Implementers',
    title: '03 · Parallel Implementers',
    metaTag: 'S/M Tiered',
    cliSummary: 'gwt · agent-box · /frontend-design',
    retrySummary: 'Retry #2 · high/pro escalation',
    summary:
      'Isolated worktrees run size-tiered models (S → flash/haiku, M → medium/sonnet), automatically apply /frontend-design on UI tickets, and execute offline TDD inside hardened agent-box (--network=none --read-only).',
    tools: 'gwt · agent-box -- <verify> · /frontend-design · agent-git',
    modelTier: 'S → flash / haiku · M → medium / sonnet · Retry #2 → high / pro',
    securityRail:
      'agent-box runs --network=none --read-only --cap-drop=ALL with .git:ro; ~/.ssh, ~/.aws, and broker keys are never mounted.',
    vendors: {
      claude: {
        note: 'Spawns .claude/agents/implementer.md in isolated .worktrees/t-<N> under macOS Seatbelt denyRead + offline agent-box TDD.',
        snippet:
          '$ gwt add agent/implementer/t-57-infographic\n$ agent-box -- make verify\n--network=none --read-only --cap-drop=ALL',
      },
      antigravity: {
        note: 'Delegates via invoke_subagent (Workspace: "share") with S/M model tiering, auto /frontend-design visual checks, and offline agent-box.',
        snippet:
          'invoke_subagent(workspace="share", model="inherit")\n# UI ticket -> auto /frontend-design + Playwright\n$ agent-box -- bash tests/test_setup.sh',
      },
      codex: {
        note: 'Runs isolated .worktrees/t-<N> in workspace-write sandbox (network disabled), headless Playwright visual checks, and agent-box verification.',
        snippet:
          '$ agent-git switch -c agent/implementer/t-57-slug\n$ agent-box -- make verify\n-> isolated worktree green; ready for precheck',
      },
    },
  },
  {
    id: 'zero-token-precheck',
    step: '04',
    shortTitle: 'Zero-Token Precheck',
    title: '04 · Zero-Token Precheck',
    metaTag: '0 Tokens',
    cliSummary: 'precheck.py · gtq.py · agy_hooks.py',
    summary:
      'precheck.py runs offline verification, validates expected-files scope, and AST-blocks skipped or deleted tests before spending a single reviewer token, backed by fail-closed gtq.py / agy_hooks.py hooks.',
    tools: 'precheck.py · gtq.py · agy_hooks.py · agency-gtq',
    modelTier: '0 LLM tokens (deterministic AST, diff-scope & verify gate)',
    securityRail:
      'Fail-closed hook enforcement rejects weakened tests, skipped assertions, out-of-scope file edits, or missing verify receipts.',
    vendors: {
      claude: {
        note: '.claude/hooks/gtq.py enforces fail-closed precheck.py verification and AST test-skip checks before handing off to the reviewer.',
        snippet:
          '$ python3 precheck.py --ticket 57\n[ok] expected-files scope (2/2)\n[ok] AST test-skip blocker: 0 skips\n[ok] offline verify receipt signed',
      },
      antigravity: {
        note: 'agy_hooks.py pairs with precheck.py to validate scope, AST integrity, and clean verify output before spawning any reviewer subagent.',
        snippet:
          '$ agy_hooks.py check --worktree .worktrees/t-57\n-> scope verified · 0 skipped tests\n-> receipt ready for fresh reviewer',
      },
      codex: {
        note: 'Executes precheck.py deterministically inside the worktree to emit a signed receipt and filtered diff for independent review.',
        snippet:
          '$ python3 .agents/precheck.py --ticket 57\n-> diff filtered to expected files\n-> 0 reviewer tokens spent on broken builds',
      },
    },
  },
  {
    id: 'fresh-reviewer',
    step: '05',
    shortTitle: 'Fresh-Context Reviewer',
    title: '05 · Fresh-Context Reviewer',
    metaTag: '1–2 Turns',
    cliSummary: 'agency-gtq · receipt + filtered diff',
    retrySummary: 'FAIL -> Retry #2 Escalation (max 2)',
    summary:
      'Independent 1–2 turn read-only spec and security audit on the precheck.py receipt and filtered diff. On FAIL, routes along the amber Retry #2 Escalation arc (high/pro, max 2 attempts else needs-human).',
    tools: 'agency-gtq verdict · precheck.py receipt · filtered diff',
    modelTier: 'Fresh read-only context (1–2 turns) · Retry #2 escalates to high / pro',
    securityRail:
      'Zero self-approval; read-only worktree; hard cap of 2 attempts before escalating safely to needs-human.',
    vendors: {
      claude: {
        note: 'Spawns fresh .claude/agents/reviewer.md in read-only .worktrees/review-t-<N>; logs PASS/FAIL to agency-gtq and escalates FAIL to Retry #2.',
        snippet:
          '$ agency-gtq verdict --ticket 57 --result PASS\n# On FAIL (attempt 1/2):\n-> route to Retry #2 (high/pro); max 2 -> needs-human',
      },
      antigravity: {
        note: 'Invokes a separate read-only reviewer subagent with zero implementer history to inspect the receipt, diff, and rendered screenshots.',
        snippet:
          'invoke_subagent(role="Reviewer", workspace="read-only")\n$ agency-gtq verdict --ticket 57 --pass\n# FAIL -> escalate implementer to pro (attempt 2/2)',
      },
      codex: {
        note: 'Runs an isolated read-only review pass against the filtered diff and receipt, emitting a structured PASS/FAIL verdict via agency-gtq.',
        snippet:
          '$ agency-gtq verdict --ticket 57 --status pass\n-> acceptance criteria & security audit verified\n-> cleared for brokered ship',
      },
    },
  },
  {
    id: 'ship-retro-handoff',
    step: '06',
    shortTitle: 'Ship, Retro & Handoff',
    title: '06 · Scoped Ship, Retro & Handoff',
    metaTag: '1h App Token',
    cliSummary: 'agent-git · agent-gh · /retro · handoff',
    summary:
      'agent-git and agent-gh mint 1-hour single-repo GitHub App tokens (autonomous squash-merge or human-review draft PR cap 3), /retro feeds learnings back into ~/.agency-kb, and agency-ops handoff continues cleanly across 150k/180k context limits.',
    tools: 'agent-git · agent-gh · /retro · agency-kb add · agency-ops handoff',
    modelTier: '1h single-repo broker + closed-loop BM25 KB + STATUS.md handoff',
    securityRail:
      'Human Secretive master keys stay untouched; 1-hour repo-scoped tokens; human-review repos pause as draft PRs (cap 3).',
    vendors: {
      claude: {
        note: 'Pushes and opens PR via bare agent-git/agent-gh, persists /retro insights into ~/.agency-kb, and hands off via STATUS.md at 150k/180k.',
        snippet:
          '$ agent-gh pr create --label agent-authored\n-> policy: autonomous (squash-merge) | human-review (draft <=3)\n$ /retro && agency-ops handoff',
      },
      antigravity: {
        note: 'Ships with repo-scoped 1-hour GitHub App tokens, writes reusable patterns to custom/agency-kb/ via /retro, and refreshes context via handoff.',
        snippet:
          '$ agent-git push -u origin agent/implementer/t-57-slug\n$ agency-kb add --tag frontend "SVG mobile gutter"\n$ agency-ops handoff -> STATUS.md updated',
      },
      codex: {
        note: 'Completes PR lifecycle via bare agent-git/agent-gh respecting repo_policies, logs /retro entries, and writes compact STATUS.md handoff.',
        snippet:
          '$ agent-gh pr merge --squash --auto\n$ agency-kb add --tag agency "precheck before review"\n-> closed loop ready for next /spec',
      },
    },
  },
];

const VENDORS = [
  { id: 'claude', label: 'Claude Code' },
  { id: 'antigravity', label: 'Antigravity' },
  { id: 'codex', label: 'Codex' },
];

// Tour sequences: Happy Path steps 0..5; Retry Loop demonstrates FAIL -> Escalate #2 -> PASS -> Ship.
const HAPPY_TOUR = [0, 1, 2, 3, 4, 5];
const RETRY_TOUR = [
  { stage: 0, edge: '0-1', label: '01 · Spec & KB' },
  { stage: 1, edge: '1-2', label: '02 · Sync, Pick & Pack' },
  { stage: 2, edge: '2-3', label: '03 · Implement (Attempt #1)' },
  { stage: 3, edge: '3-4', label: '04 · Zero-Token Precheck' },
  { stage: 4, edge: 'retry', label: '05 · Reviewer FAIL → Retry #2' },
  { stage: 2, edge: '2-3', label: '03 · Retry #2 Escalation (high/pro)' },
  { stage: 3, edge: '3-4', label: '04 · Precheck Re-verify' },
  { stage: 4, edge: '4-5', label: '05 · Reviewer PASS' },
  { stage: 5, edge: 'retro', label: '06 · Scoped Ship & /retro → KB' },
];

// Desktop 2x3 S-curve geometry (viewBox 0 0 1060 432) — mathematically zero edge crossings.
const DESKTOP_NODES = [
  { x: 24, y: 58, w: 292, h: 108 },  // 01 top-left
  { x: 384, y: 58, w: 292, h: 108 }, // 02 top-centre
  { x: 744, y: 58, w: 292, h: 108 }, // 03 top-right
  { x: 744, y: 274, w: 292, h: 108 }, // 04 bottom-right
  { x: 384, y: 274, w: 292, h: 108 }, // 05 bottom-centre
  { x: 24, y: 274, w: 292, h: 108 },  // 06 bottom-left
];

// Mobile vertical stack geometry (viewBox 0 0 360 748) — crisp 1:1 legibility with right-side return arcs.
const MOBILE_NODES = [
  { x: 8, y: 18, w: 256, h: 92 },
  { x: 8, y: 142, w: 256, h: 92 },
  { x: 8, y: 266, w: 256, h: 92 },
  { x: 8, y: 390, w: 256, h: 92 },
  { x: 8, y: 514, w: 256, h: 92 },
  { x: 8, y: 638, w: 256, h: 92 },
];

function escapeHtml(str) {
  return String(str)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function buildPulseMarkup(pathId, color, dur, begin, extraClass, reducedMotion) {
  if (reducedMotion) return '';
  return `
    <g class="ag-pulse ${extraClass}">
      <circle r="7" fill="${color}" opacity="0.22">
        <animateMotion dur="${dur}" begin="${begin}" repeatCount="indefinite" rotate="auto">
          <mpath href="#${pathId}" />
        </animateMotion>
      </circle>
      <circle r="3.6" fill="${color}" filter="url(#ag-glow)">
        <animateMotion dur="${dur}" begin="${begin}" repeatCount="indefinite" rotate="auto">
          <mpath href="#${pathId}" />
        </animateMotion>
      </circle>
    </g>
  `;
}

function buildNodeMarkup(stage, index, box, prefix) {
  const isRetrySwap = index === 2 || index === 4;
  const retryText = stage.retrySummary ? escapeHtml(stage.retrySummary) : '';
  return `
    <g
      class="ag-node"
      data-stage="${index}"
      data-view="${prefix}"
      role="button"
      tabindex="0"
      aria-pressed="${index === 0 ? 'true' : 'false'}"
      aria-label="${escapeHtml(stage.title)}: ${escapeHtml(stage.cliSummary)}"
    >
      <rect class="ag-node-bg" x="${box.x}" y="${box.y}" width="${box.w}" height="${box.h}" rx="6" />
      <rect class="ag-node-rail" x="${box.x}" y="${box.y + 8}" width="3.5" height="${box.h - 16}" rx="1.75" />
      <text class="ag-node-step" x="${box.x + 16}" y="${box.y + 26}">${stage.step}</text>
      <text class="ag-node-meta" x="${box.x + box.w - 14}" y="${box.y + 26}" text-anchor="end">${escapeHtml(stage.metaTag)}</text>
      <text class="ag-node-title" x="${box.x + 16}" y="${box.y + 58}">${escapeHtml(stage.shortTitle)}</text>
      <text class="ag-node-sub ag-node-sub-default" data-retry-swap="${isRetrySwap}" x="${box.x + 16}" y="${box.y + 84}">${escapeHtml(stage.cliSummary)}</text>
      ${
        isRetrySwap
          ? `<text class="ag-node-sub ag-node-sub-retry" x="${box.x + 16}" y="${box.y + 84}">${retryText}</text>`
          : ''
      }
    </g>
  `;
}

function buildDesktopSvg(reducedMotion) {
  // Smooth Bézier paths connecting the 6 stages cleanly with zero crossings
  const paths = {
    '0-1': 'M 316 112 C 344 112, 356 112, 384 112',
    '1-2': 'M 676 112 C 704 112, 716 112, 744 112',
    '2-3': 'M 906 166 C 906 208, 906 232, 906 274',
    '3-4': 'M 744 328 C 716 328, 704 328, 676 328',
    '4-5': 'M 384 328 C 356 328, 344 328, 316 328',
    retry: 'M 632 274 C 632 224, 804 224, 804 166',
    retro: 'M 170 274 C 150 236, 150 204, 170 166',
  };

  const nodesHtml = STAGES.map((stage, i) => buildNodeMarkup(stage, i, DESKTOP_NODES[i], 'desktop')).join('');

  return `
    <svg
      class="ag-svg ag-svg-desktop"
      viewBox="0 0 1060 412"
      role="img"
      aria-label="Groundhog Agency 6-stage interactive architecture pipeline"
    >
      <defs>
        <filter id="ag-glow" x="-60%" y="-60%" width="220%" height="220%">
          <feGaussianBlur stdDeviation="2.4" result="blur" />
          <feMerge>
            <feMergeNode in="blur" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
        <marker id="ag-arrow-teal" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#94e2d5" />
        </marker>
        <marker id="ag-arrow-peach" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#fab387" />
        </marker>
        <marker id="ag-arrow-sky" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#89dceb" />
        </marker>
      </defs>

      <!-- Architectural Zone Headers -->
      <text class="ag-zone-label" x="24" y="26">01 · Plan &amp; Memory</text>
      <line class="ag-zone-rule" x1="24" y1="36" x2="316" y2="36" />
      <text class="ag-zone-label" x="384" y="26">02 · Dispatch &amp; Audit</text>
      <line class="ag-zone-rule" x1="384" y1="36" x2="676" y2="36" />
      <text class="ag-zone-label" x="744" y="26">03 · Isolated Execution</text>
      <line class="ag-zone-rule" x1="744" y1="36" x2="1036" y2="36" />

      <!-- Base Hairline Rails -->
      <path id="ag-d-0-1" class="ag-edge-base" d="${paths['0-1']}" />
      <path id="ag-d-1-2" class="ag-edge-base" d="${paths['1-2']}" />
      <path id="ag-d-2-3" class="ag-edge-base" d="${paths['2-3']}" />
      <path id="ag-d-3-4" class="ag-edge-base" d="${paths['3-4']}" />
      <path id="ag-d-4-5" class="ag-edge-base" d="${paths['4-5']}" />
      <path id="ag-d-retry" class="ag-edge-base" d="${paths.retry}" />
      <path id="ag-d-retro" class="ag-edge-base" d="${paths.retro}" />

      <!-- Animated Active Flow Overlays -->
      <path class="ag-edge-flow ag-edge-forward" data-edge="0-1" d="${paths['0-1']}" marker-end="url(#ag-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-forward" data-edge="1-2" d="${paths['1-2']}" marker-end="url(#ag-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-forward" data-edge="2-3" d="${paths['2-3']}" marker-end="url(#ag-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-forward" data-edge="3-4" d="${paths['3-4']}" marker-end="url(#ag-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-forward ag-edge-ship" data-edge="4-5" d="${paths['4-5']}" marker-end="url(#ag-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-retry" data-edge="retry" d="${paths.retry}" marker-end="url(#ag-arrow-peach)" />
      <path class="ag-edge-flow ag-edge-retro" data-edge="retro" d="${paths.retro}" marker-end="url(#ag-arrow-sky)" />

      <!-- Arc Callout Labels -->
      <g class="ag-arc-callout">
        <rect class="ag-arc-pill-bg" x="184" y="206" width="166" height="24" rx="4" />
        <text class="ag-arc-label ag-arc-label-retro" x="267" y="222" text-anchor="middle">/retro → ~/.agency-kb</text>
      </g>

      <g class="ag-arc-callout">
        <rect class="ag-arc-pill-bg ag-arc-pill-retry" x="384" y="206" width="272" height="24" rx="4" />
        <text class="ag-arc-label ag-arc-label-retry" x="520" y="222" text-anchor="middle">FAIL → Retry #2 Escalation (high/pro)</text>
      </g>

      <!-- Glowing SVG Data-Packet Pulses (negative begin ensures every pulse is in-flight at t=0) -->
      ${buildPulseMarkup('ag-d-0-1', '#94e2d5', '2.1s', '-0.1s', 'ag-pulse-forward', reducedMotion)}
      ${buildPulseMarkup('ag-d-1-2', '#94e2d5', '2.1s', '-0.55s', 'ag-pulse-forward', reducedMotion)}
      ${buildPulseMarkup('ag-d-2-3', '#a6e3a1', '2.0s', '-0.95s', 'ag-pulse-forward', reducedMotion)}
      ${buildPulseMarkup('ag-d-3-4', '#a6e3a1', '2.1s', '-1.35s', 'ag-pulse-forward', reducedMotion)}
      ${buildPulseMarkup('ag-d-4-5', '#a6e3a1', '2.1s', '-1.75s', 'ag-pulse-forward ag-pulse-ship', reducedMotion)}
      ${buildPulseMarkup('ag-d-retro', '#89dceb', '3.0s', '-1.1s', 'ag-pulse-retro', reducedMotion)}
      ${buildPulseMarkup('ag-d-retry', '#fab387', '2.2s', '-0.3s', 'ag-pulse-retry', reducedMotion)}
      ${buildPulseMarkup('ag-d-retry', '#fab387', '2.2s', '-1.4s', 'ag-pulse-retry', reducedMotion)}

      <!-- Interactive Stage Nodes -->
      ${nodesHtml}
    </svg>
  `;
}

function buildMobileSvg(reducedMotion) {
  const paths = {
    '0-1': 'M 136 110 L 136 142',
    '1-2': 'M 136 234 L 136 266',
    '2-3': 'M 136 358 L 136 390',
    '3-4': 'M 136 482 L 136 514',
    '4-5': 'M 136 606 L 136 638',
    retry: 'M 264 560 C 296 560, 296 312, 264 312',
    retro: 'M 264 684 C 344 684, 344 64, 264 64',
  };

  const nodesHtml = STAGES.map((stage, i) => buildNodeMarkup(stage, i, MOBILE_NODES[i], 'mobile')).join('');

  return `
    <svg
      class="ag-svg ag-svg-mobile"
      viewBox="0 0 360 748"
      role="img"
      aria-label="Groundhog Agency 6-stage interactive architecture pipeline (vertical layout)"
    >
      <defs>
        <marker id="ag-m-arrow-teal" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#94e2d5" />
        </marker>
        <marker id="ag-m-arrow-peach" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#fab387" />
        </marker>
        <marker id="ag-m-arrow-sky" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#89dceb" />
        </marker>
      </defs>

      <!-- Base Spine & Return Rails -->
      <path id="ag-m-0-1" class="ag-edge-base" d="${paths['0-1']}" />
      <path id="ag-m-1-2" class="ag-edge-base" d="${paths['1-2']}" />
      <path id="ag-m-2-3" class="ag-edge-base" d="${paths['2-3']}" />
      <path id="ag-m-3-4" class="ag-edge-base" d="${paths['3-4']}" />
      <path id="ag-m-4-5" class="ag-edge-base" d="${paths['4-5']}" />
      <path id="ag-m-retry" class="ag-edge-base" d="${paths.retry}" />
      <path id="ag-m-retro" class="ag-edge-base" d="${paths.retro}" />

      <!-- Animated Flow Overlays -->
      <path class="ag-edge-flow ag-edge-forward" data-edge="0-1" d="${paths['0-1']}" marker-end="url(#ag-m-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-forward" data-edge="1-2" d="${paths['1-2']}" marker-end="url(#ag-m-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-forward" data-edge="2-3" d="${paths['2-3']}" marker-end="url(#ag-m-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-forward" data-edge="3-4" d="${paths['3-4']}" marker-end="url(#ag-m-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-forward ag-edge-ship" data-edge="4-5" d="${paths['4-5']}" marker-end="url(#ag-m-arrow-teal)" />
      <path class="ag-edge-flow ag-edge-retry" data-edge="retry" d="${paths.retry}" marker-end="url(#ag-m-arrow-peach)" />
      <path class="ag-edge-flow ag-edge-retro" data-edge="retro" d="${paths.retro}" marker-end="url(#ag-m-arrow-sky)" />

      <!-- Rotated Gutter Labels (offset cleanly outside curves) -->
      <text class="ag-arc-label ag-arc-label-retry" x="304" y="436" text-anchor="middle" transform="rotate(-90 304 436)">Retry #2 (high/pro)</text>
      <text class="ag-arc-label ag-arc-label-retro" x="348" y="374" text-anchor="middle" transform="rotate(-90 348 374)">/retro → ~/.agency-kb</text>

      <!-- Mobile Data-Packet Pulses -->
      ${buildPulseMarkup('ag-m-0-1', '#94e2d5', '1.6s', '-0.1s', 'ag-pulse-forward', reducedMotion)}
      ${buildPulseMarkup('ag-m-1-2', '#94e2d5', '1.6s', '-0.45s', 'ag-pulse-forward', reducedMotion)}
      ${buildPulseMarkup('ag-m-2-3', '#a6e3a1', '1.6s', '-0.8s', 'ag-pulse-forward', reducedMotion)}
      ${buildPulseMarkup('ag-m-3-4', '#a6e3a1', '1.6s', '-1.15s', 'ag-pulse-forward', reducedMotion)}
      ${buildPulseMarkup('ag-m-4-5', '#a6e3a1', '1.6s', '-1.45s', 'ag-pulse-forward ag-pulse-ship', reducedMotion)}
      ${buildPulseMarkup('ag-m-retro', '#89dceb', '3.6s', '-1.2s', 'ag-pulse-retro', reducedMotion)}
      ${buildPulseMarkup('ag-m-retry', '#fab387', '2.2s', '-0.6s', 'ag-pulse-retry', reducedMotion)}

      ${nodesHtml}
    </svg>
  `;
}

export function mountInfographic(root, { prefersReducedMotion = false } = {}) {
  if (!root) return;

  const state = {
    stageIndex: 0,
    scenario: 'happy', // 'happy' | 'retry'
    vendor: 'claude', // 'claude' | 'antigravity' | 'codex'
    tourActive: false,
    tourCursor: 0,
    activeEdge: '0-1',
    tourTimer: null,
  };

  root.innerHTML = `
    <div class="ag-infographic" data-scenario="happy">
      <div class="ag-toolbar">
        <div class="ag-scenario-group" role="group" aria-label="Pipeline scenario">
          <button
            class="ag-scenario-btn"
            type="button"
            data-scenario="happy"
            aria-pressed="true"
          >
            <span class="ag-dot ag-dot-teal" aria-hidden="true"></span>
            Happy Path (PASS → Ship)
          </button>
          <button
            class="ag-scenario-btn"
            type="button"
            data-scenario="retry"
            aria-pressed="false"
          >
            <span class="ag-dot ag-dot-peach" aria-hidden="true"></span>
            Retry Loop (FAIL → Escalate #2 → PASS)
          </button>
        </div>

        <div class="ag-tour-controls">
          <button class="ag-ctrl-btn" type="button" data-action="prev" aria-label="Previous stage">← Prev</button>
          <button class="ag-ctrl-btn" type="button" data-action="tour" aria-pressed="false">▶ Play Tour</button>
          <button class="ag-ctrl-btn" type="button" data-action="next" aria-label="Next stage">Next →</button>
          <span class="ag-step-readout" data-role="readout">Stage 01 / 06</span>
        </div>
      </div>

      <div class="ag-canvas-wrap">
        ${buildDesktopSvg(prefersReducedMotion)}
        ${buildMobileSvg(prefersReducedMotion)}

        <div class="ag-legend">
          <div class="ag-legend-items">
            <span class="ag-legend-item"><span class="ag-dot ag-dot-teal" aria-hidden="true"></span>Forward happy path</span>
            <span class="ag-legend-item"><span class="ag-dot ag-dot-peach" aria-hidden="true"></span>Retry #2 escalation (max 2 → needs-human)</span>
            <span class="ag-legend-item"><span class="ag-dot ag-dot-sky" aria-hidden="true"></span>/retro → ~/.agency-kb feedback loop</span>
          </div>
          <span class="ag-legend-hint">Click or press Enter on any stage to inspect</span>
        </div>
      </div>

      <div class="ag-inspector" data-role="inspector" aria-live="polite"></div>

      <div class="ag-footer">
        <p class="ag-footer-note">
          3 canonical skill paths · 5 Groundhog wrappers + <code>.agents/ops.py</code> fallback · identical across Claude Code, Antigravity &amp; Codex
        </p>
        <div class="ag-footer-actions">
          <a href="#demo" class="btn btn-secondary" data-action="watch-agency">Watch in Terminal ↑</a>
          <a href="https://github.com/gofastercloud/groundhog/blob/main/skills/groundhog/SKILL.md" class="btn btn-ghost" target="_blank" rel="noopener">Read SKILL.md ↗</a>
        </div>
      </div>
    </div>
  `;

  const shellEl = root.querySelector('.ag-infographic');
  const inspectorEl = root.querySelector('[data-role="inspector"]');
  const readoutEl = root.querySelector('[data-role="readout"]');
  const scenarioBtns = Array.from(root.querySelectorAll('.ag-scenario-btn'));
  const nodeEls = Array.from(root.querySelectorAll('.ag-node'));
  const edgeEls = Array.from(root.querySelectorAll('.ag-edge-flow'));
  const prevBtn = root.querySelector('[data-action="prev"]');
  const nextBtn = root.querySelector('[data-action="next"]');
  const tourBtn = root.querySelector('[data-action="tour"]');
  const watchBtn = root.querySelector('[data-action="watch-agency"]');

  function edgeForStage(index) {
    if (state.scenario === 'retry' && index === 4) return 'retry';
    if (index === 5) return 'retro';
    return `${index}-${index + 1}`;
  }

  function renderInspector() {
    if (!inspectorEl) return;
    const stage = STAGES[state.stageIndex];
    const vendorData = stage.vendors[state.vendor];
    const isEscalateStage = state.scenario === 'retry' && (state.stageIndex === 2 || state.stageIndex === 4);

    const vendorTabsHtml = VENDORS.map(
      (v) => `
        <button
          class="ag-vendor-tab"
          type="button"
          role="tab"
          aria-selected="${v.id === state.vendor ? 'true' : 'false'}"
          data-vendor="${v.id}"
        >${v.label}</button>
      `,
    ).join('');

    inspectorEl.innerHTML = `
      <div class="ag-inspector-main">
        <div class="ag-inspector-head">
          <h3 class="ag-inspector-title">${escapeHtml(stage.title)}</h3>
          <span class="ag-inspector-step">${
            state.scenario === 'retry' && state.stageIndex === 4
              ? 'FAIL → Escalate #2'
              : escapeHtml(stage.metaTag)
          }</span>
        </div>
        <p class="ag-inspector-summary">${escapeHtml(stage.summary)}</p>
        <dl class="ag-meta-ledger">
          <div class="ag-meta-row">
            <dt>CLI &amp; Tools</dt>
            <dd><code>${escapeHtml(stage.tools)}</code></dd>
          </div>
          <div class="ag-meta-row">
            <dt>Model Tier</dt>
            <dd>${escapeHtml(stage.modelTier)}</dd>
          </div>
          <div class="ag-meta-row">
            <dt>Security Rail</dt>
            <dd class="ag-meta-rail${isEscalateStage ? ' ag-meta-rail-escalate' : ''}">${escapeHtml(stage.securityRail)}</dd>
          </div>
        </dl>
      </div>

      <div class="ag-inspector-runtime">
        <div class="ag-runtime-header">
          <span class="ag-runtime-label">3-Vendor Runtime</span>
          <div class="ag-vendor-tabs" role="tablist" aria-label="Select agent vendor runtime">
            ${vendorTabsHtml}
          </div>
        </div>
        <p class="ag-vendor-note">${escapeHtml(vendorData.note)}</p>
        <pre class="ag-vendor-code">${escapeHtml(vendorData.snippet)}</pre>
      </div>
    `;

    inspectorEl.querySelectorAll('.ag-vendor-tab').forEach((tab) => {
      tab.addEventListener('click', () => {
        state.vendor = tab.dataset.vendor;
        renderInspector();
      });
    });
  }

  function syncVisuals(customReadout = null) {
    shellEl.setAttribute('data-scenario', state.scenario);

    scenarioBtns.forEach((btn) => {
      btn.setAttribute('aria-pressed', String(btn.dataset.scenario === state.scenario));
    });

    nodeEls.forEach((node) => {
      const idx = Number(node.dataset.stage);
      node.setAttribute('aria-pressed', String(idx === state.stageIndex));
    });

    edgeEls.forEach((edge) => {
      edge.classList.toggle('is-active', edge.dataset.edge === state.activeEdge);
    });

    if (readoutEl) {
      readoutEl.textContent = customReadout || `Stage ${STAGES[state.stageIndex].step} / 06`;
    }

    renderInspector();
  }

  function stopTour() {
    if (state.tourTimer) {
      clearInterval(state.tourTimer);
      state.tourTimer = null;
    }
    state.tourActive = false;
    if (tourBtn) {
      tourBtn.setAttribute('aria-pressed', 'false');
      tourBtn.textContent = '▶ Play Tour';
    }
  }

  function selectStage(index, customEdge = null, customReadout = null) {
    state.stageIndex = (index + STAGES.length) % STAGES.length;
    state.activeEdge = customEdge || edgeForStage(state.stageIndex);
    syncVisuals(customReadout);
  }

  function advanceTour() {
    if (state.scenario === 'retry') {
      const step = RETRY_TOUR[state.tourCursor % RETRY_TOUR.length];
      state.tourCursor = (state.tourCursor + 1) % RETRY_TOUR.length;
      selectStage(step.stage, step.edge, step.label);
      return;
    }

    const nextStage = HAPPY_TOUR[state.tourCursor % HAPPY_TOUR.length];
    state.tourCursor = (state.tourCursor + 1) % HAPPY_TOUR.length;
    selectStage(nextStage);
  }

  function startTour() {
    stopTour();
    state.tourActive = true;
    state.tourCursor = state.scenario === 'retry' ? 0 : (state.stageIndex + 1) % STAGES.length;
    if (tourBtn) {
      tourBtn.setAttribute('aria-pressed', 'true');
      tourBtn.textContent = '❚❚ Pause Tour';
    }
    advanceTour();
    state.tourTimer = setInterval(advanceTour, 2600);
  }

  // Scenario switching
  scenarioBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const nextScenario = btn.dataset.scenario;
      if (!nextScenario || nextScenario === state.scenario) return;
      stopTour();
      state.scenario = nextScenario;
      if (nextScenario === 'retry') {
        selectStage(4, 'retry', 'Retry #2 · Stage 05 → 03');
      } else {
        selectStage(state.stageIndex);
      }
    });
  });

  // Interactive SVG stage nodes (click + keyboard Enter/Space)
  nodeEls.forEach((node) => {
    const activate = () => {
      stopTour();
      selectStage(Number(node.dataset.stage));
    };
    node.addEventListener('click', activate);
    node.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        activate();
      }
    });
  });

  prevBtn?.addEventListener('click', () => {
    stopTour();
    selectStage(state.stageIndex - 1);
  });

  nextBtn?.addEventListener('click', () => {
    stopTour();
    selectStage(state.stageIndex + 1);
  });

  tourBtn?.addEventListener('click', () => {
    if (state.tourActive) {
      stopTour();
    } else {
      startTour();
    }
  });

  watchBtn?.addEventListener('click', () => {
    window.dispatchEvent(new CustomEvent('groundhog:select-scene', { detail: { scene: 'agency' } }));
  });

  syncVisuals();
}
