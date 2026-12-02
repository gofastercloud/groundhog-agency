// Groundhog Agency Interactive Animated SVG Infographic — hydrates #agency-infographic-root.
// Displays the 6-stage streaming DAG delivery pipeline, Happy Path vs Retry #2 Escalation flow,
// animated SVG data-packet pulses, Guided Tour, and harness/tools/ vs harness/runtime/ Layer Switcher.

const STAGES = [
  {
    id: 'spec-kb',
    step: '01',
    shortTitle: 'Spec & KB',
    title: '01 · Spec & KB',
    metaTag: 'BM25 Memory',
    cliSummary: '/research · /architect · /spec',
    summary:
      '/research, /architect, and /spec query ~/.agency-kb BM25 memory, clarify architecture trade-offs, and author a spec issue plus S/M ready-for-agent vertical-slice tickets.',
    tools: '/research · /architect · /spec · agency-kb search',
    modelTier: 'Interactive Antigravity orchestrator + parallel read-only scouts',
    securityRail:
      'Read-only research pass; every ready-for-agent ticket declares Expected files, dependencies, and an executable verify contract.',
    layers: {
      tools: {
        note: 'harness/tools/kb.py runs offline Okapi BM25 search over ~/.agency-kb/ notes with zero external dependencies.',
        snippet:
          '$ agency-kb search "streaming dag"\n$ agency-ops sync --repo owner/repo\n-> spec #152 + ready-for-agent S/M tickets filed',
      },
      runtime: {
        note: 'harness/runtime/workflows/research_batch.py and architect_audit.py fan out parallel read-only subagents in Antigravity.',
        snippet:
          'invoke_subagent(type="research", model="flash")\n# harness/core/skills/spec/SKILL.md\n$ agent-gh issue create --label ready-for-agent',
      },
    },
  },
  {
    id: 'sync-pick-pack',
    step: '02',
    shortTitle: 'Streaming DAG Pool',
    title: '02 · Streaming DAG Pool',
    metaTag: '4-6 Workers',
    cliSummary: 'next_batch.py · agency-ops · repomap',
    summary:
      'next_batch.py schedules a streaming DAG worker pool (concurrency 4 to 6, up to 6 concurrent tickets) over file-disjoint ready issues, dynamically unblocking downstream tickets as blockers merge while repomap.py packs compact context.',
    tools: 'next_batch.py · agency-ops sync|pick|claim · repomap.py pack · trim.py',
    modelTier: '0 LLM tokens (asyncio streaming DAG scheduler + AST repomap)',
    securityRail:
      'Trusted CODEOWNERS --author filter blocks untrusted-issue prompt injection and enforces disjoint Expected files across active workers.',
    layers: {
      tools: {
        note: 'harness/tools/ops.py, repomap.py, and trim.py synchronise backlog state, filter by trusted CODEOWNERS, and pack compact AST outlines.',
        snippet:
          '$ agency-ops sync --repo owner/repo\n$ agency-ops pick --owner <codeowner> --max 6\n$ python3 .agents/repomap.py pack docs/',
      },
      runtime: {
        note: 'harness/runtime/workflows/next_batch.py runs an asyncio worker pool (concurrency 4 to 6) with dynamic unblocking and no lockstep batch barriers.',
        snippet:
          'run_workflow("next_batch.py", args={"run_all": True, "concurrency": 6})\n-> 4-6 disjoint tickets in flight; blockers unblock dynamically',
      },
    },
  },
  {
    id: 'parallel-implementers',
    step: '03',
    shortTitle: 'VCS-Blind Implementers',
    title: '03 · VCS-Blind Implementers',
    metaTag: 'S/M Tiered',
    cliSummary: '.ws/t-<N> · agent-box · UI skill',
    retrySummary: 'Retry #2 · pro escalation',
    summary:
      'VCS-blind implementers work inside git-free .ws/t-<N> CoW workspaces with size-tiered models (S → flash, M → inherit), auto-apply /frontend-design on UI tickets, and run offline TDD inside hardened agent-box (--network=none --read-only).',
    tools: 'agency-ops ws create · agent-box -- <verify> · /frontend-design',
    modelTier: 'S → flash · M → inherit (medium) · Retry #2 → pro',
    securityRail:
      '.ws/t-<N> strips .git/.ws/.agency; agent-box runs --network=none --read-only --cap-drop=ALL with zero host credentials mounted.',
    layers: {
      tools: {
        note: 'harness/tools/workspace.py provisions instant APFS cp -c -R / Linux --reflink=auto CoW workspaces with all Git metadata stripped.',
        snippet:
          '$ agency-ops ws create 159\n$ agent-box --dir .ws/t-159 -- make verify\n--network=none --read-only --cap-drop=ALL',
      },
      runtime: {
        note: 'harness/runtime/hooks.py enforces fail-closed VCS-blind git-mutation blocks, 250-line read limits, and turn circuit breakers (25 warn / 40 stop).',
        snippet:
          'invoke_subagent(role="Implementer #159", model="inherit")\n# UI ticket -> /frontend-design + desktop/mobile screenshot check\n-> .ws/t-159 green; ready for zero-token precheck',
      },
    },
  },
  {
    id: 'zero-token-precheck',
    step: '04',
    shortTitle: 'Zero-Token Precheck',
    title: '04 · Zero-Token Precheck',
    metaTag: '0 Tokens',
    cliSummary: 'precheck.py --ws · guards · hooks',
    summary:
      'precheck.py --ws runs offline verification, validates Expected files scope, and AST-blocks skipped or deleted tests before spending a reviewer token, backed by fail-closed guards.py and hooks.py.',
    tools: 'precheck.py --ws · guards.py · hooks.py · agency-gtq',
    modelTier: '0 LLM tokens (deterministic AST, diff-scope & verify gate)',
    securityRail:
      'Fail-closed enforcement rejects weakened tests, skipped assertions, protected-path edits, out-of-scope files, or missing verify receipts.',
    layers: {
      tools: {
        note: 'harness/tools/precheck.py and guards.py inspect .ws/t-<N> diffs, verify Expected files, AST-scan tests, and emit a signed verify receipt.',
        snippet:
          '$ python3 .agents/precheck.py --ws .ws/t-159 --ticket 159\n[ok] expected-files scope (6/6)\n[ok] AST test-skip blocker: 0 skips\n[ok] offline verify receipt ready',
      },
      runtime: {
        note: 'harness/runtime/hooks.py (python3 -I) runs PreToolUse/PostToolUse checks via .agents/hooks.json and trims noisy command output via trim.py.',
        snippet:
          '# .agents/hooks.json -> python3 -I .agents/hooks.py\n-> pretool-command: guards.py fail-closed\n-> pretool-read/write: protected paths & duplicate reads blocked',
      },
    },
  },
  {
    id: 'fresh-reviewer',
    step: '05',
    shortTitle: 'Fresh-Context Reviewer',
    title: '05 · Fresh-Context Reviewer',
    metaTag: '1-2 Turns',
    cliSummary: 'agency-gtq · receipt + filtered diff',
    retrySummary: 'FAIL → Retry #2 Escalation (max 2)',
    summary:
      'Independent 1 to 2 turn read-only spec and security audit on the precheck.py receipt and filtered diff inside .ws/t-<N>. On FAIL, routes along the amber Retry #2 Escalation arc (pro, max 2 attempts else needs-human).',
    tools: 'agency-gtq verdict · precheck.py receipt · filtered diff',
    modelTier: 'Fresh read-only context (1 to 2 turns) · Retry #2 escalates to pro',
    securityRail:
      'No self-approval; VCS-blind read-only review; hard cap of 2 attempts before escalating to needs-human.',
    layers: {
      tools: {
        note: 'harness/tools/gtq.py records structured PASS/FAIL verdicts and retry metrics into .agency/verdicts.csv and ~/.agency/board.db.',
        snippet:
          '$ agency-gtq verdict --ticket 159 --result PASS\n# On FAIL (attempt 1/2):\n-> route to Retry #2 (pro); max 2 -> needs-human',
      },
      runtime: {
        note: 'next_batch.py spawns a fresh read-only Antigravity reviewer subagent with zero implementer history to inspect the receipt and diff.',
        snippet:
          'invoke_subagent(role="Reviewer #159", model="inherit")\n-> acceptance criteria, security & visual checks verified\n-> cleared for serialised ship queue',
      },
    },
  },
  {
    id: 'ship-retro-handoff',
    step: '06',
    shortTitle: 'Serialised Ship & Retro',
    title: '06 · Serialised Ship, Board & Retro',
    metaTag: '1h App Token',
    cliSummary: 'ops.py ship · agency-board · /retro',
    summary:
      'A serialised ship lock runs agency-ops ship --ws via GitHub GraphQL createCommitOnBranch (1-hour single-repo App tokens), updates agency-board (~/.agency/board.db), unblocks dependent DAG tickets, feeds /retro into ~/.agency-kb, and hands off via STATUS.md.',
    tools: 'agency-ops ship --ws · agent-gh · agency-board · /retro · handoff',
    modelTier: 'Serialised ship queue + 1h broker + BM25 KB + STATUS.md handoff',
    securityRail:
      'Human Secretive master keys stay untouched; server-signed commits satisfy required_signatures; human-review repos pause as draft PRs (cap 3).',
    layers: {
      tools: {
        note: 'harness/tools/ops.py and board.py serialise server-signed createCommitOnBranch commits (or HTTPS fallback) and update ~/.agency/board.db.',
        snippet:
          '$ agency-ops ship 159 --ws .ws/t-159\n-> GraphQL createCommitOnBranch (server-signed)\n$ agency-board up --port 8765',
      },
      runtime: {
        note: 'harness/runtime/env.py + agency-ops handoff trigger clean Antigravity session handoff at 120k/180k context while /retro updates ~/.agency-kb.',
        snippet:
          '$ agency-kb add --kind pattern --title "Streaming DAG pool" --tags "dag,pool" --body "..."\n$ agency-ops handoff -> STATUS.md updated\n-> dependent DAG tickets dynamically unblocked',
      },
    },
  },
];

const LAYERS = [
  { id: 'tools', label: 'harness/tools/' },
  { id: 'runtime', label: 'harness/runtime/' },
];

// Tour sequences: Happy Path steps 0..5; Retry Loop demonstrates FAIL -> Escalate #2 -> PASS -> Ship.
const HAPPY_TOUR = [0, 1, 2, 3, 4, 5];
const RETRY_TOUR = [
  { stage: 0, edge: '0-1', label: '01 · Spec & KB' },
  { stage: 1, edge: '1-2', label: '02 · Streaming DAG Pool' },
  { stage: 2, edge: '2-3', label: '03 · Implement (Attempt #1)' },
  { stage: 3, edge: '3-4', label: '04 · Zero-Token Precheck' },
  { stage: 4, edge: 'retry', label: '05 · Reviewer FAIL → Retry #2' },
  { stage: 2, edge: '2-3', label: '03 · Retry #2 Escalation (pro)' },
  { stage: 3, edge: '3-4', label: '04 · Precheck Re-verify' },
  { stage: 4, edge: '4-5', label: '05 · Reviewer PASS' },
  { stage: 5, edge: 'retro', label: '06 · Serialised Ship & /retro → KB' },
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
        <rect class="ag-arc-pill-bg ag-arc-pill-retry" x="394" y="206" width="252" height="24" rx="4" />
        <text class="ag-arc-label ag-arc-label-retry" x="520" y="222" text-anchor="middle">FAIL → Retry #2 Escalation (pro)</text>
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
      <text class="ag-arc-label ag-arc-label-retry" x="304" y="436" text-anchor="middle" transform="rotate(-90 304 436)">Retry #2 (pro)</text>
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
    layer: 'tools', // 'tools' | 'runtime'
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
          Single-runtime Antigravity · runtime-neutral <code>harness/tools/</code> and thin <code>harness/runtime/</code> · streaming DAG pool (4 to 6) · <code>agency-board</code>
        </p>
        <div class="ag-footer-actions">
          <a href="#demos" class="btn btn-secondary" data-action="watch-agency">Watch Demos ↑</a>
          <a href="https://github.com/gofastercloud/groundhog-agency/blob/main/USAGE.md" class="btn btn-ghost" target="_blank" rel="noopener">Read USAGE.md ↗</a>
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
    const layerData = stage.layers[state.layer];
    const isEscalateStage = state.scenario === 'retry' && (state.stageIndex === 2 || state.stageIndex === 4);

    const layerTabsHtml = LAYERS.map(
      (layer) => `
        <button
          class="ag-layer-tab"
          type="button"
          role="tab"
          aria-selected="${layer.id === state.layer ? 'true' : 'false'}"
          data-layer="${layer.id}"
        >${layer.label}</button>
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
          <span class="ag-runtime-label">Architecture Layer</span>
          <div class="ag-layer-tabs" role="tablist" aria-label="Select harness architecture layer">
            ${layerTabsHtml}
          </div>
        </div>
        <p class="ag-layer-note">${escapeHtml(layerData.note)}</p>
        <pre class="ag-layer-code">${escapeHtml(layerData.snippet)}</pre>
      </div>
    `;

    inspectorEl.querySelectorAll('.ag-layer-tab').forEach((tab) => {
      tab.addEventListener('click', () => {
        state.layer = tab.dataset.layer;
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
