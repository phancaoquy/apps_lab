import {
  iconChevronRight,
  iconCopy,
  iconInbox,
  iconLock,
  iconRefresh,
  iconStatus,
} from './icons';
import type { HostCaps, SnapshotActive } from './types';
import {
  esc,
  safeSlug,
  shortHash,
  shortPath,
  shortTime,
  truncate,
} from './utils';

export type BoardFilter =
  | 'all'
  | 'verified'
  | 'claims'
  | 'swarm'
  | 'dispatches';

export interface BoardState {
  filter: BoardFilter;
  searchQuery: string;
  selectedItemId: string | null;
  isBusy: boolean;
  liveRefresh: boolean;
}

export interface BoardRenderResult {
  html: string;
  visibleItemIds: string[];
  activeItemId: string | null;
}

type FeedKind = 'dispatch' | 'handback' | 'swarm' | 'observation';

interface BoardEvidenceItem {
  seq: number;
  agent: string;
  caption: string;
  screenshotPath: string;
}

interface BoardFeedItem {
  id: string;
  kind: FeedKind;
  copyId: string;
  statusGlyph: string;
  rowIdLabel: string;
  rowTitle: string;
  rowBadgeHtml: string;
  timestamp: string;
  tsMs: number;
  seq: number;
  searchText: string;
  inspectorHtml: string;
}

const LOCAL_TS_RE = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}/;
const HAS_TZ_RE = /(?:Z|[+-]\d{2}:?\d{2})$/i;

const ROSTER_STATUS_ORDER: Record<string, number> = {
  in_progress: 0,
  handed_back: 1,
  blocked: 2,
  ready: 3,
  active: 4,
  accepted: 5,
};

function parseTsMs(raw: string | null | undefined): number {
  const s = String(raw ?? '').trim();
  if (!s) return 0;
  // Native board.jsonl writes local wall-clock timestamps ("2026-12-30 11:50:13")
  // without a timezone suffix; convert space to T without appending Z so Date.parse
  // reads it in local time instead of falsely treating it as UTC.
  if (LOCAL_TS_RE.test(s) && !HAS_TZ_RE.test(s)) {
    const parsedLocal = Date.parse(s.replace(' ', 'T'));
    if (!Number.isNaN(parsedLocal)) return parsedLocal;
  }
  const parsed = Date.parse(s);
  return Number.isNaN(parsed) ? 0 : parsed;
}

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function shortBoardTime(raw: string | null | undefined): string {
  const s = String(raw ?? '').trim();
  if (!s) return '';
  const ms = parseTsMs(s);
  if (!ms) return shortTime(s);
  const d = new Date(ms);
  const now = new Date();
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate();
  const hhmmss = `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
  if (sameDay) return hhmmss;
  return `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function asStringArray(val: unknown): string[] {
  if (Array.isArray(val)) {
    return val
      .map((item) => (typeof item === 'string' ? item.trim() : String(item ?? '').trim()))
      .filter(Boolean);
  }
  if (typeof val === 'string' && val.trim()) return [val.trim()];
  return [];
}

function firstLine(raw: string | null | undefined, fallback = ''): string {
  const lines = String(raw ?? '')
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  return lines[0] || fallback;
}

function renderTaskJumpChip(taskId: string): string {
  if (!taskId) return '';
  return `<button type="button" class="chip chip-dep" data-jump-task="${esc(taskId)}">${esc(shortHash(taskId))}</button>`;
}

function renderCopyIdButton(value: string, label: string): string {
  if (!value) return '';
  return `<button type="button" class="btn btn-xs copy-btn" data-copy-text="${esc(value)}" aria-label="${esc(label)}" title="${esc(label)}">
    ${iconCopy()}
    <span class="mono xs">${esc(truncate(value, 18))}</span>
  </button>`;
}

function buildFeedItems(active: SnapshotActive): BoardFeedItem[] {
  const items: BoardFeedItem[] = [];

  // 1. Dispatches: non-swarm Run nodes
  for (const n of active.graph.nodes) {
    if (n.node_type !== 'Run' || n.canonical_key.startsWith('swarm:')) continue;
    const p = n.payload ?? {};
    const taskId = typeof p.task_id === 'string' ? p.task_id : '';
    const attempt =
      typeof p.attempt === 'number'
        ? p.attempt
        : typeof p.attempts === 'number'
          ? p.attempts
          : null;
    const disposition = typeof p.disposition === 'string' ? p.disposition : '';
    const modelTier = typeof p.model_tier === 'string' ? p.model_tier : '';
    const scopes = asStringArray(p.write_scope);
    const ts = n.created_at ?? '';
    const title = n.label || n.canonical_key;

    const metaBits = [
      attempt !== null ? `attempt ${attempt}` : '',
      disposition,
      modelTier,
      shortTime(ts),
    ].filter(Boolean);

    const inspectorHtml = `
      <aside class="split-right inspector-pane" aria-label="Dispatch inspector" tabindex="-1">
        <div class="row wrap between gap-xs">
          <div class="row wrap gap-xs">
            ${iconStatus('in_progress')}
            <span class="badge badge-dispatch">DISPATCH</span>
            ${attempt !== null ? `<span class="xs muted mono">attempt ${attempt}</span>` : ''}
          </div>
          ${renderCopyIdButton(n.id, `Copy run ID ${n.id}`)}
        </div>

        <h2 class="insp-title prose">${esc(title)}</h2>

        <div class="meta-row mono xs faint">
          <span>${esc(n.canonical_key)}</span>
          ${metaBits.map((b) => `<span>·</span><span>${esc(b)}</span>`).join('')}
        </div>

        ${
          taskId
            ? `<div class="insp-block">
                 <div class="insp-label">Linked Task</div>
                 <div class="row wrap gap-xs">${renderTaskJumpChip(taskId)}</div>
               </div>`
            : ''
        }

        ${
          scopes.length > 0
            ? `<div class="insp-block">
                 <div class="insp-label">Write Scope (${scopes.length})</div>
                 <div class="row wrap gap-xs">
                   ${scopes
                     .map(
                       (s) =>
                         `<span class="chip chip-lock" title="${esc(s)}">${iconLock()}<span>${esc(shortPath(s) || s)}</span></span>`
                     )
                     .join('')}
                 </div>
               </div>`
            : ''
        }
      </aside>
    `;

    items.push({
      id: `dispatch:${n.id}`,
      kind: 'dispatch',
      copyId: n.id,
      statusGlyph: 'in_progress',
      rowIdLabel: shortHash(taskId || n.id),
      rowTitle: truncate(title, 72),
      rowBadgeHtml: '<span class="mono xs faint">DISPATCH</span>',
      timestamp: ts,
      tsMs: parseTsMs(ts),
      seq: 0,
      searchText: [n.id, n.label, n.canonical_key, taskId, disposition, modelTier, ...scopes]
        .join(' ')
        .toLowerCase(),
      inspectorHtml,
    });
  }

  // 2. Handbacks (CLAIM ONLY)
  for (const h of active.handbacks) {
    const ts = h.created_at ?? '';
    const files = asStringArray(h.claimed_files);
    const checks = asStringArray(h.claimed_checks);
    const candidateShort = shortHash(h.candidate_ref);
    const summaryLine = firstLine(h.summary, 'No summary recorded.');

    const inspectorHtml = `
      <aside class="split-right inspector-pane" aria-label="Handback inspector" tabindex="-1">
        <div class="row wrap between gap-xs">
          <div class="row wrap gap-xs">
            ${iconStatus('handed_back')}
            <span class="badge badge-claim">CLAIM ONLY</span>
            <span class="badge status-${safeSlug(h.status)}">${esc(h.status)}</span>
            ${candidateShort ? `<span class="badge badge-head" title="${esc(h.candidate_ref ?? '')}">${esc(candidateShort)}</span>` : ''}
          </div>
          ${renderCopyIdButton(h.id, `Copy handback ID ${h.id}`)}
        </div>

        <h2 class="insp-title prose">${esc(truncate(summaryLine, 120))}</h2>

        <div class="meta-row mono xs faint">
          <span>${esc(h.disposition || 'peer')}</span>
          <span>·</span>
          <span>${esc(shortTime(ts))}</span>
          ${h.task_id ? `<span>·</span>${renderTaskJumpChip(h.task_id)}` : ''}
        </div>

        <div class="insp-block">
          <div class="insp-label">Summary</div>
          <div class="board-prose">${esc(h.summary || 'No summary recorded.')}</div>
        </div>

        ${
          files.length > 0
            ? `<div class="insp-block">
                 <div class="insp-label">Claimed Files (${files.length})</div>
                 <ul class="clean-list">
                   ${files.map((f) => `<li class="mono xs">${esc(f)}</li>`).join('')}
                 </ul>
               </div>`
            : ''
        }

        ${
          checks.length > 0
            ? `<div class="insp-block">
                 <div class="insp-label">Claimed Checks (${checks.length})</div>
                 <ul class="clean-list">
                   ${checks.map((c) => `<li class="mono xs">${esc(c)}</li>`).join('')}
                 </ul>
               </div>`
            : ''
        }
      </aside>
    `;

    items.push({
      id: `handback:${h.id}`,
      kind: 'handback',
      copyId: h.id,
      statusGlyph: 'handed_back',
      rowIdLabel: h.disposition ? `${h.disposition}` : truncate(h.id, 13),
      rowTitle: truncate(summaryLine, 72),
      rowBadgeHtml: '<span class="board-tag-claim">CLAIM ONLY</span>',
      timestamp: ts,
      tsMs: parseTsMs(ts),
      seq: 0,
      searchText: [h.id, h.task_id, h.status, h.disposition, h.summary, h.candidate_ref ?? '']
        .join(' ')
        .toLowerCase(),
      inspectorHtml,
    });
  }

  // 3. Swarm Posts (prefer recent_posts; fallback to imported swarm:*:post:* Artifact nodes)
  const recentPosts = active.swarm_link?.recent_posts;
  if (Array.isArray(recentPosts) && recentPosts.length > 0) {
    for (const post of recentPosts) {
      const ts = post.time ?? '';
      const agent = post.agent || 'swarm';
      const summaryLine = firstLine(post.text, `Swarm post #${post.seq}`);
      const shots = Array.isArray(post.screenshots) ? post.screenshots : [];

      const inspectorHtml = `
        <aside class="split-right inspector-pane" aria-label="Swarm post inspector" tabindex="-1">
          <div class="row wrap between gap-xs">
            <div class="row wrap gap-xs">
              ${iconStatus(post.isDone ? 'handed_back' : 'active')}
              <span class="badge badge-claim">CLAIM ONLY</span>
              ${post.isDone ? '<span class="badge badge-outline mono">[done]</span>' : ''}
            </div>
            <span class="mono xs faint">#${post.seq}</span>
          </div>

          <h2 class="insp-title prose">${esc(truncate(summaryLine, 120))}</h2>

          <div class="meta-row mono xs faint">
            <span>${esc(agent)}</span>
            ${ts ? `<span>·</span><span>${esc(shortBoardTime(ts))}</span>` : ''}
          </div>

          <div class="insp-block">
            <div class="insp-label">Message</div>
            <div class="board-prose">${esc(post.text || '')}</div>
          </div>

          ${
            shots.length > 0
              ? `<div class="insp-block">
                   <div class="insp-label">Attachments (${shots.length})</div>
                   ${shots
                     .map(
                       (s) => `
                         <div class="milestone-row">
                           <div class="row between gap-xs">
                             <span class="small">${esc(s.caption || 'Screenshot')}</span>
                             ${renderCopyIdButton(shortPath(s.screenshot_path) || s.screenshot_path, `Copy path ${s.screenshot_path}`)}
                           </div>
                           <div class="mono xs faint" title="${esc(s.screenshot_path)}">${esc(shortPath(s.screenshot_path) || s.screenshot_path)}</div>
                         </div>
                       `
                     )
                     .join('')}
                 </div>`
              : ''
          }
        </aside>
      `;

      items.push({
        id: `swarm:${post.seq}:${agent}`,
        kind: 'swarm',
        copyId: `#${post.seq}`,
        statusGlyph: post.isDone ? 'handed_back' : 'active',
        rowIdLabel: `#${post.seq} ${truncate(agent, 10)}`,
        rowTitle: truncate(summaryLine, 72),
        rowBadgeHtml: `${post.isDone ? '<span class="mono xs faint">[done]</span>' : ''}<span class="board-tag-claim">CLAIM ONLY</span>`,
        timestamp: ts,
        tsMs: parseTsMs(ts),
        seq: Number.isFinite(post.seq) ? post.seq : 0,
        searchText: [`#${post.seq}`, agent, post.isDone ? 'done' : '', post.text]
          .join(' ')
          .toLowerCase(),
        inspectorHtml,
      });
    }
  } else {
    for (const n of active.graph.nodes) {
      if (
        !n.active ||
        n.node_type !== 'Artifact' ||
        !n.canonical_key.startsWith('swarm:') ||
        !n.canonical_key.includes(':post:')
      ) {
        continue;
      }
      const p = n.payload ?? {};
      const seq = typeof p.seq === 'number' && Number.isFinite(p.seq) ? p.seq : 0;
      const agent = typeof p.agent === 'string' ? p.agent : n.author_role || 'swarm';
      const isDone = Boolean(p.is_done || p.isDone || n.canonical_key.includes(':done:'));
      const text =
        typeof p.text === 'string' && p.text.trim()
          ? p.text.trim()
          : typeof p.summary === 'string' && p.summary.trim()
            ? p.summary.trim()
            : n.label;
      const ts = n.created_at ?? '';
      const summaryLine = firstLine(text, n.label);

      const inspectorHtml = `
        <aside class="split-right inspector-pane" aria-label="Swarm post inspector" tabindex="-1">
          <div class="row wrap between gap-xs">
            <div class="row wrap gap-xs">
              ${iconStatus(isDone ? 'handed_back' : 'active')}
              <span class="badge badge-claim">CLAIM ONLY</span>
              ${isDone ? '<span class="badge badge-outline mono">[done]</span>' : ''}
            </div>
            ${renderCopyIdButton(n.canonical_key, `Copy key ${n.canonical_key}`)}
          </div>

          <h2 class="insp-title prose">${esc(truncate(summaryLine, 120))}</h2>

          <div class="meta-row mono xs faint">
            <span>#${seq}</span>
            <span>·</span>
            <span>${esc(agent)}</span>
            ${ts ? `<span>·</span><span>${esc(shortTime(ts))}</span>` : ''}
          </div>

          <div class="insp-block">
            <div class="insp-label">Message</div>
            <div class="board-prose">${esc(text)}</div>
          </div>
        </aside>
      `;

      items.push({
        id: `swarm-node:${n.id}`,
        kind: 'swarm',
        copyId: n.canonical_key,
        statusGlyph: isDone ? 'handed_back' : 'active',
        rowIdLabel: `#${seq} ${truncate(agent, 10)}`,
        rowTitle: truncate(summaryLine, 72),
        rowBadgeHtml: `${isDone ? '<span class="mono xs faint">[done]</span>' : ''}<span class="board-tag-claim">CLAIM ONLY</span>`,
        timestamp: ts,
        tsMs: parseTsMs(ts),
        seq,
        searchText: [`#${seq}`, agent, isDone ? 'done' : '', text, n.canonical_key]
          .join(' ')
          .toLowerCase(),
        inspectorHtml,
      });
    }
  }

  // 4. Observations (VERIFIED PASS / VERIFIED FAIL)
  for (const o of active.observations) {
    const pass = o.exit_code === 0;
    const ts = o.created_at ?? '';
    const excerpt = String(o.output_excerpt ?? '').trim();
    const headShort = shortHash(o.git_head);

    const inspectorHtml = `
      <aside class="split-right inspector-pane" aria-label="Observation inspector" tabindex="-1">
        <div class="row wrap between gap-xs">
          <div class="row wrap gap-xs">
            ${iconStatus(pass ? 'pass' : 'fail')}
            <span class="badge ${pass ? 'badge-verified-pass' : 'badge-verified-fail'}">${pass ? 'VERIFIED PASS' : 'VERIFIED FAIL'}</span>
            <span class="mono xs muted">exit=${o.exit_code}</span>
            ${headShort ? `<span class="badge badge-head" title="${esc(o.git_head ?? '')}">${esc(headShort)}</span>` : ''}
          </div>
          ${renderCopyIdButton(o.id, `Copy observation ID ${o.id}`)}
        </div>

        <div class="insp-block">
          <div class="insp-label">Command</div>
          <div><code>${esc(o.command)}</code></div>
          <div class="meta-row mono xs faint mt-xs">
            <span>${esc(shortTime(ts))}</span>
            ${o.task_id ? `<span>·</span>${renderTaskJumpChip(o.task_id)}` : ''}
          </div>
        </div>

        <div class="insp-block">
          <div class="insp-label">Output Excerpt</div>
          ${
            excerpt
              ? `<pre class="insp-code">${esc(excerpt)}</pre>`
              : '<div class="small muted mt-xs">No output excerpt recorded.</div>'
          }
        </div>
      </aside>
    `;

    items.push({
      id: `obs:${o.id}`,
      kind: 'observation',
      copyId: o.id,
      statusGlyph: pass ? 'pass' : 'fail',
      rowIdLabel: truncate(o.id, 13),
      rowTitle: truncate(o.command, 72),
      rowBadgeHtml: `<span class="check-tag ${pass ? '' : 'check-tag-fail'}">${pass ? 'VERIFIED PASS' : 'VERIFIED FAIL'}</span>`,
      timestamp: ts,
      tsMs: parseTsMs(ts),
      seq: 0,
      searchText: [o.id, o.task_id ?? '', o.command, o.git_head ?? '', excerpt, `exit ${o.exit_code}`]
        .join(' ')
        .toLowerCase(),
      inspectorHtml,
    });
  }

  items.sort((a, b) => {
    if (a.tsMs !== b.tsMs) return b.tsMs - a.tsMs;
    if (a.seq !== b.seq) return b.seq - a.seq;
    if (a.timestamp !== b.timestamp) return b.timestamp.localeCompare(a.timestamp);
    return b.id.localeCompare(a.id);
  });

  return items;
}

function matchesFilter(item: BoardFeedItem, filter: BoardFilter): boolean {
  switch (filter) {
    case 'all':
      return true;
    case 'verified':
      return item.kind === 'observation';
    case 'claims':
      return item.kind === 'handback' || item.kind === 'swarm';
    case 'swarm':
      return item.kind === 'swarm';
    case 'dispatches':
      return item.kind === 'dispatch';
  }
}

function collectEvidence(active: SnapshotActive): BoardEvidenceItem[] {
  const seen = new Set<string>();
  const evidence: BoardEvidenceItem[] = [];

  const push = (seq: number, agent: string, caption: string, rawPath: string) => {
    const screenshotPath = String(rawPath ?? '').trim();
    if (!screenshotPath) return;
    const key = `${seq}::${screenshotPath}`;
    if (seen.has(key)) return;
    seen.add(key);
    evidence.push({
      seq,
      agent: agent || 'swarm',
      caption: caption.trim() || 'Screenshot',
      screenshotPath,
    });
  };

  const recentPosts = active.swarm_link?.recent_posts;
  if (Array.isArray(recentPosts)) {
    for (const post of recentPosts) {
      if (!Array.isArray(post.screenshots)) continue;
      for (const shot of post.screenshots) {
        push(post.seq, post.agent, shot.caption ?? '', shot.screenshot_path ?? '');
      }
    }
  }

  for (const n of active.graph.nodes) {
    if (
      !n.active ||
      n.node_type !== 'Source' ||
      !n.canonical_key.startsWith('swarm:') ||
      !n.canonical_key.includes(':shot:')
    ) {
      continue;
    }
    const p = n.payload ?? {};
    const seq = typeof p.seq === 'number' && Number.isFinite(p.seq) ? p.seq : 0;
    const agent = typeof p.agent === 'string' ? p.agent : n.author_role;
    const caption =
      typeof p.caption === 'string' && p.caption.trim() ? p.caption.trim() : n.label;
    const screenshotPath =
      typeof p.screenshot_path === 'string' ? p.screenshot_path : '';
    push(seq, agent, caption, screenshotPath);
  }

  evidence.sort((a, b) => {
    if (a.seq !== b.seq) return b.seq - a.seq;
    return a.screenshotPath.localeCompare(b.screenshotPath);
  });

  return evidence;
}

export function countBoardFeedItems(active: SnapshotActive): number {
  const dispatchCount = active.graph.nodes.filter(
    (n) => n.node_type === 'Run' && !n.canonical_key.startsWith('swarm:')
  ).length;
  const recentPosts = active.swarm_link?.recent_posts;
  const swarmCount =
    Array.isArray(recentPosts) && recentPosts.length > 0
      ? recentPosts.length
      : active.graph.nodes.filter(
          (n) =>
            n.active &&
            n.node_type === 'Artifact' &&
            n.canonical_key.startsWith('swarm:') &&
            n.canonical_key.includes(':post:')
        ).length;
  return dispatchCount + active.handbacks.length + swarmCount + active.observations.length;
}

function renderRosterStrip(active: SnapshotActive): string {
  const link = active.swarm_link;
  const members = link?.members ?? [];

  const tasks = active.tasks
    .slice()
    .sort((a, b) => {
      const oa = ROSTER_STATUS_ORDER[a.status] ?? 99;
      const ob = ROSTER_STATUS_ORDER[b.status] ?? 99;
      if (oa !== ob) return oa - ob;
      return a.id.localeCompare(b.id);
    });

  if (members.length === 0 && tasks.length === 0) return '';

  const membersHtml =
    members.length > 0
      ? `<div class="roster-inline">
           ${members
             .map((m) => {
               const dotClass = m.killed
                 ? 'dot dot-killed'
                 : m.wake_mode === 'working'
                   ? 'dot dot-active'
                   : 'dot dot-waiting';
               const stateWord = m.killed
                 ? 'killed'
                 : m.wake_mode === 'working'
                   ? 'working'
                   : 'waiting';
               const roleText =
                 m.role && m.role.toLowerCase() !== 'worker'
                   ? ` <span class="faint xs">${esc(m.role)}</span>`
                   : '';
               const titleParts = [`${m.name} (${stateWord})`];
               if (m.model) titleParts.push(m.model);
               if (typeof m.last_read_seq === 'number') titleParts.push(`#${m.last_read_seq}`);
               return `<span class="roster-entry" title="${esc(titleParts.join(' · '))}">
                         <span class="${dotClass}" aria-hidden="true"></span>
                         <span>${esc(m.name)}</span>${roleText}
                       </span>`;
             })
             .join('')}
         </div>`
      : '';

  const tasksHtml =
    tasks.length > 0
      ? `<div class="roster-inline">
           ${tasks
             .map((t) => {
               const scopes = Array.isArray(t.write_scope) ? t.write_scope : [];
               const lockLabel =
                 t.status === 'in_progress' && scopes.length > 0
                   ? ` <span class="mono xs faint">${iconLock()}${esc(shortPath(scopes[0]) || scopes[0])}${scopes.length > 1 ? ` +${scopes.length - 1}` : ''}</span>`
                   : '';
               return `<button type="button" class="board-task-link" data-jump-task="${esc(t.id)}" title="${esc(`${t.title} (${t.status})`)}">
                         <span class="dot dot-${safeSlug(t.status)}" aria-hidden="true"></span>
                         <span>${esc(truncate(t.title, 28))}</span>${lockLabel}
                       </button>`;
             })
             .join('')}
         </div>`
      : '';

  return `<div class="board-roster-strip" aria-label="Active roster">${membersHtml}${tasksHtml}</div>`;
}

function renderEvidenceDisclosure(
  evidence: BoardEvidenceItem[],
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean
): string {
  if (evidence.length === 0) return '';
  return `
    <details class="disclosure mt-sm" data-detail-key="board:evidence" ${isDetailOpen('board:evidence', false) ? 'open' : ''}>
      <summary>${iconChevronRight()}<span>Screenshots &amp; Evidence</span><span class="ov-count">${evidence.length}</span></summary>
      <div class="disclosure-body">
        ${evidence
          .map(
            (ev) => `
              <div class="milestone-row">
                <div class="row wrap gap-xs grow">
                  <span class="mono xs faint">#${ev.seq}</span>
                  <span class="mono xs muted">${esc(ev.agent)}</span>
                  <span class="small">${esc(truncate(ev.caption, 80))}</span>
                </div>
                <button type="button" class="copy-btn" data-copy-text="${esc(ev.screenshotPath)}" title="${esc(ev.screenshotPath)}">
                  ${iconCopy()}<span class="mono">${esc(shortPath(ev.screenshotPath) || ev.screenshotPath)}</span>
                </button>
              </div>
            `
          )
          .join('')}
      </div>
    </details>
  `;
}

export function renderBoard(
  active: SnapshotActive,
  state: BoardState,
  caps: HostCaps,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean
): BoardRenderResult {
  const allItems = buildFeedItems(active);
  const q = state.searchQuery.trim().toLowerCase();

  const countFor = (f: BoardFilter) =>
    allItems.filter((item) => matchesFilter(item, f)).length;

  const visibleItems = allItems.filter((item) => {
    if (!matchesFilter(item, state.filter)) return false;
    if (q && !item.searchText.includes(q)) return false;
    return true;
  });

  const visibleItemIds = visibleItems.map((it) => it.id);
  const activeItem =
    (state.selectedItemId
      ? visibleItems.find((it) => it.id === state.selectedItemId)
      : undefined) ??
    visibleItems[0] ??
    null;

  const link = active.swarm_link;
  const unsyncedDelta = link ? Math.max(0, link.board_head - link.last_imported_seq) : 0;

  const filterTabs: Array<{ id: BoardFilter; label: string; count: number }> = [
    { id: 'all', label: 'All', count: countFor('all') },
    { id: 'verified', label: 'Verified', count: countFor('verified') },
    { id: 'claims', label: 'Claims', count: countFor('claims') },
    { id: 'swarm', label: 'Swarm', count: countFor('swarm') },
    { id: 'dispatches', label: 'Dispatches', count: countFor('dispatches') },
  ];

  const rowsHtml =
    visibleItems.length > 0
      ? visibleItems
          .map((it) => {
            const isSel = activeItem?.id === it.id;
            const timeLabel = shortBoardTime(it.timestamp);
            return `
              <button
                type="button"
                class="flat-row${isSel ? ' is-selected' : ''}"
                data-board-item="${esc(it.id)}"
                ${isSel ? 'aria-current="true"' : ''}
              >
                ${iconStatus(it.statusGlyph)}
                <span class="flat-row-id">${esc(it.rowIdLabel)}</span>
                <span class="flat-row-title">${esc(it.rowTitle)}</span>
                <span class="flat-row-meta">
                  ${it.rowBadgeHtml}
                  ${timeLabel ? `<span class="mono xs faint">${esc(timeLabel)}</span>` : ''}
                </span>
              </button>
            `;
          })
          .join('')
      : `<div class="empty">
           ${iconInbox()}
           <p class="empty-title">${allItems.length ? 'No matching activity' : 'No activity yet'}</p>
           <p class="empty-copy">${
             allItems.length
               ? 'Try switching the filter or clearing the search query.'
               : 'Dispatches, handbacks, swarm posts, and verified observations appear here.'
           }</p>
         </div>`;

  const inspectorHtml = activeItem
    ? activeItem.inspectorHtml
    : `<aside class="split-right inspector-pane" aria-label="Activity inspector" tabindex="-1">
         <div class="empty">
           <p class="empty-title">Nothing selected</p>
           <p class="empty-copy">Select a row from the activity feed to inspect details and proof status.</p>
         </div>
       </aside>`;

  const evidence = collectEvidence(active);

  const html = `
    <div class="split-full split-full-reviews">
      <div class="split-left">
        <div class="ov-section-head">
          <div class="row wrap gap-xs">
            <h1 class="board-title">Live Board</h1>
            <span class="board-live-ind">
              <span class="dot ${state.liveRefresh ? 'dot-active' : 'dot-killed'}" aria-hidden="true"></span>
              <span>${state.liveRefresh ? 'Live 5s' : 'Paused'}</span>
            </span>
          </div>
          <div class="row wrap gap-xs">
            ${
              link
                ? `<span class="mono xs faint">#${link.board_head} · synced #${link.last_imported_seq}</span>
                   ${unsyncedDelta > 0 ? `<span class="board-tag-claim">+${unsyncedDelta}</span>` : ''}
                   ${
                     caps.serverTools
                       ? `<button type="button" class="ghost-btn is-bordered" data-action="sync-swarm" ${state.isBusy ? 'disabled' : ''}>${iconRefresh()}<span>${state.isBusy ? 'Syncing…' : 'Sync'}</span></button>`
                       : ''
                   }`
                : '<span class="xs faint">No linked swarm</span>'
            }
          </div>
        </div>

        ${renderRosterStrip(active)}

        <div class="flat-toolbar board-toolbar">
          <div class="seg-tabs" role="tablist" aria-label="Filter live board feed">
            ${filterTabs
              .map(
                (f) =>
                  `<button type="button" role="tab" aria-selected="${state.filter === f.id ? 'true' : 'false'}" class="seg-tab${state.filter === f.id ? ' is-active' : ''}" data-board-filter="${f.id}">${esc(f.label)} (${f.count})</button>`
              )
              .join('')}
          </div>
          <input type="search" class="search-input" id="board-search" placeholder="Filter activity…" aria-label="Filter activity" value="${esc(state.searchQuery)}" />
        </div>

        <div>${rowsHtml}</div>

        ${renderEvidenceDisclosure(evidence, isDetailOpen)}
      </div>

      ${inspectorHtml}
    </div>
  `;

  return {
    html,
    visibleItemIds,
    activeItemId: activeItem?.id ?? null,
  };
}
