import { getActiveWriterLocks } from './dag';
import {
  iconAlert,
  iconArrowRight,
  iconChevronRight,
  iconCopy,
  iconHub,
  iconRefresh,
} from './icons';
import type { HostCaps, SnapshotActive } from './types';
import { esc, safeSlug, shortHash, shortPath, shortTime, truncate } from './utils';

export function renderAttentionStrip(active: SnapshotActive): string {
  const items: string[] = [];
  let hasDanger = false;

  for (const c of active.graph.contradictions) {
    hasDanger = true;
    items.push(`
      <button type="button" class="attention-item" data-attention-tab="graph">
        <span class="row gap-xs grow">
          <span class="badge status-blocked">conflict</span>
          <span class="small">${esc(truncate(c.from.label, 38))} vs ${esc(truncate(c.to.label, 38))}</span>
        </span>
        <span class="mono xs muted">${iconArrowRight()}</span>
      </button>
    `);
  }

  for (const t of active.tasks) {
    if (t.status !== 'blocked' && t.status !== 'handed_back') continue;
    if (t.status === 'blocked') hasDanger = true;
    items.push(`
      <button type="button" class="attention-item" data-attention-tab="dag" data-attention-task="${esc(t.id)}">
        <span class="row gap-xs grow">
          <span class="badge status-${safeSlug(t.status)}">${esc(t.status)}</span>
          <span class="mono xs muted">${esc(shortHash(t.id))}</span>
          <span class="small">${esc(truncate(t.title, 68))}</span>
        </span>
        <span class="mono xs muted">${iconArrowRight()}</span>
      </button>
    `);
  }

  for (const r of active.reviews) {
    if (r.is_stale) continue;
    if (r.verdict !== 'FINDINGS' && r.verdict !== 'PENDING') continue;
    items.push(`
      <button type="button" class="attention-item" data-attention-tab="reviews" data-attention-review="${esc(r.id)}">
        <span class="row gap-xs grow">
          <span class="badge status-${safeSlug(r.verdict)}">${esc(r.verdict)}</span>
          <span class="mono xs muted">${esc(shortHash(r.id))}</span>
          <span class="small">${esc(truncate(r.mandate_question, 68))}</span>
        </span>
        <span class="mono xs muted">${iconArrowRight()}</span>
      </button>
    `);
  }

  if (items.length === 0) return '';

  return `
    <section class="attention-strip${hasDanger ? ' is-danger' : ''}" aria-label="Needs attention">
      <div class="section-label between">
        <span class="row gap-xs">${iconAlert()}<span>Needs Attention</span></span>
        <span class="badge badge-outline">${items.length}</span>
      </div>
      ${items.join('')}
    </section>
  `;
}

export function renderSwarmSection(
  active: SnapshotActive,
  caps: HostCaps,
  isBusy: boolean
): string {
  const link = active.swarm_link;
  if (!link) return '';

  const rosterHtml =
    link.members.length > 0
      ? `<div class="roster-inline">
           ${link.members
             .map((m) => {
               const dotClass = m.killed
                 ? 'dot dot-killed'
                 : m.wake_mode === 'working'
                   ? 'dot dot-active'
                   : 'dot dot-waiting';
               const stateLabel = m.killed
                 ? 'killed'
                 : m.wake_mode === 'working'
                   ? 'working'
                   : 'waiting';
               const roleText =
                 m.role && m.role.toLowerCase() !== 'worker'
                   ? ` <span class="faint xs">${esc(m.role)}</span>`
                   : '';
               return `<span class="roster-entry" title="${esc(`${m.name} (${stateLabel}${m.model ? ` · ${m.model}` : ''})`)}">
                         <span class="${dotClass}" aria-hidden="true"></span>
                         <span>${esc(m.name)}</span>${roleText}
                       </span>`;
             })
             .join('')}
         </div>`
      : '<p class="muted small">No swarm members recorded.</p>';

  return `
    <section class="ov-section" aria-label="Linked swarm">
      <div class="ov-section-head">
        <div class="row wrap gap-xs">
          ${iconHub()}
          <h2 class="ov-h2">${esc(link.title || 'Linked Swarm')}</h2>
          <button type="button" class="copy-btn" data-copy-text="${esc(link.conversation_id)}" aria-label="Copy swarm conversation ID" title="Copy swarm conversation ID">
            ${iconCopy()}
            <span class="mono">${esc(shortHash(link.conversation_id))}</span>
          </button>
          ${link.has_plan_json ? '<span class="badge badge-outline">plan.json</span>' : ''}
        </div>
        <div class="row wrap gap-xs">
          <span class="mono faint xs">#${link.board_head} · synced #${link.last_imported_seq} · ${link.done_count} done · ${link.screenshot_count} shots</span>
          ${
            caps.serverTools
              ? `<button type="button" class="ghost-btn is-bordered" data-action="sync-swarm" ${isBusy ? 'disabled' : ''}>${iconRefresh()}<span>${isBusy ? 'Syncing…' : 'Sync Board'}</span></button>`
              : ''
          }
        </div>
      </div>
      ${rosterHtml}
    </section>
  `;
}

export function renderMilestonesDisclosure(
  active: SnapshotActive,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean
): string {
  const milestones: Array<{
    kind: 'post' | 'shot';
    seq: number;
    agent: string;
    text: string;
    createdAt: string;
    canonicalKey: string;
    screenshotPath: string;
  }> = [];

  for (const n of active.graph.nodes) {
    if (!n.active || !n.canonical_key.startsWith('swarm:')) continue;
    const isPost = n.node_type === 'Artifact' && n.canonical_key.includes(':post:');
    const isShot = n.node_type === 'Source' && n.canonical_key.includes(':shot:');
    if (!isPost && !isShot) continue;

    const p = n.payload ?? {};
    const seq = typeof p.seq === 'number' && Number.isFinite(p.seq) ? p.seq : 0;
    const agent = typeof p.agent === 'string' ? p.agent : n.author_role;
    const text = isShot
      ? typeof p.caption === 'string' && p.caption.trim()
        ? p.caption.trim()
        : n.label
      : typeof p.summary === 'string' && p.summary.trim()
        ? p.summary.trim()
        : n.label;
    const screenshotPath =
      isShot && typeof p.screenshot_path === 'string' ? p.screenshot_path : '';

    milestones.push({
      kind: isShot ? 'shot' : 'post',
      seq,
      agent,
      text,
      createdAt: n.created_at ?? '',
      canonicalKey: n.canonical_key,
      screenshotPath,
    });
  }

  if (milestones.length === 0) return '';

  milestones.sort((a, b) => {
    if (a.seq !== b.seq) return a.seq - b.seq;
    if (a.createdAt !== b.createdAt) return a.createdAt.localeCompare(b.createdAt);
    return a.canonicalKey.localeCompare(b.canonicalKey);
  });

  return `
    <section class="ov-section">
      <details class="disclosure" data-detail-key="brief:milestones" ${isDetailOpen('brief:milestones', false) ? 'open' : ''}>
        <summary>${iconChevronRight()}<span>Milestones &amp; Evidence</span><span class="ov-count">${milestones.length}</span></summary>
        <div class="disclosure-body">
          ${milestones
            .map(
              (m) => `
                <div class="milestone-row">
                  <div class="row wrap gap-xs">
                    <span class="badge badge-outline mono">#${m.seq}</span>
                    <span class="mono xs muted">${esc(m.agent || 'swarm')}</span>
                    <span class="badge ${m.kind === 'shot' ? 'badge-neutral' : 'badge-outline'}">${m.kind === 'shot' ? 'Screenshot' : 'Done'}</span>
                  </div>
                  <div class="small"${m.screenshotPath ? ` title="${esc(m.screenshotPath)}"` : ''}>${esc(truncate(m.text, 180))}</div>
                </div>
              `
            )
            .join('')}
        </div>
      </details>
    </section>
  `;
}

export function renderOverview(
  active: SnapshotActive,
  caps: HostCaps,
  isBusy: boolean,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean
): string {
  const a = active.assignment;

  const tasks = active.tasks;
  const acceptedTasks = tasks.filter((t) => t.status === 'accepted').length;
  const lockCount = getActiveWriterLocks(tasks).length;
  const obs = active.observations;
  const passObs = obs.filter((o) => o.exit_code === 0).length;
  const reviews = active.reviews;
  const activeReviews = reviews.filter((r) => !r.is_stale);
  const approveRev = activeReviews.filter((r) => r.verdict === 'APPROVE').length;
  const activeNodes = active.graph.nodes.filter((n) => n.active).length;

  const renderChecklist = (items: string[], variant: 'ac' | 'con' | 'unk') =>
    items.length
      ? `<ul class="clean-list ${variant}">${items.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>`
      : '<p class="muted small">None recorded.</p>';

  const offer = a.handoff_offer;
  const handoffBanner = offer
    ? `<div class="handoff-banner">
         <div class="row wrap between gap-xs">
           <strong>Handoff Offered${offer.from_role ? ` by ${esc(offer.from_role)}` : ''}</strong>
           <div class="row gap-xs">
             ${offer.offered_at ? `<span class="mono xs tinted-meta">${esc(shortTime(offer.offered_at))}</span>` : ''}
             ${
               caps.message
                 ? '<button type="button" class="ghost-btn is-primary" data-action="resume-here">Resume</button>'
                 : ''
             }
           </div>
         </div>
         ${offer.reason ? `<div class="small mt-xs">${esc(offer.reason)}</div>` : ''}
         ${
           Array.isArray(offer.recommended_next_steps) && offer.recommended_next_steps.length > 0
             ? `<ul class="clean-list small mt-xs">${offer.recommended_next_steps.map((s) => `<li>${esc(s)}</li>`).join('')}</ul>`
             : ''
         }
       </div>`
    : '';

  const wsShort = shortPath(a.workspace_path);

  return `
    <div class="page-pad">
      ${handoffBanner}
      ${renderAttentionStrip(active)}

      <h1 class="page-h1">${esc(a.title)}</h1>
      <div class="ov-meta">
        <span class="mono">${esc(a.id)}</span>
        <button type="button" class="copy-btn" data-copy-text="${esc(a.id)}" aria-label="Copy assignment ID" title="Copy assignment ID">${iconCopy()}<span>Copy</span></button>
        <span class="row gap-xs"><span class="dot dot-${safeSlug(a.status)}" aria-hidden="true"></span><span>${esc(a.status)}</span></span>
        <span>${esc(a.pattern)}</span>
        <span>rev ${a.brief_revision}</span>
        <span>owner: ${esc(a.owner_role)}</span>
        ${wsShort ? `<span title="${esc(a.workspace_path)}">${esc(wsShort)}</span>` : ''}
      </div>

      <div class="ov-stats" aria-label="Deck summary stats">
        <button type="button" class="stat-link" data-jump-tab="dag"><strong>${acceptedTasks}/${tasks.length}</strong> tasks</button>
        <button type="button" class="stat-link" data-jump-tab="dag"><strong>${lockCount}</strong> lock${lockCount === 1 ? '' : 's'}</button>
        <button type="button" class="stat-link" data-jump-tab="reviews"><strong>${passObs}/${obs.length}</strong> checks</button>
        <button type="button" class="stat-link" data-jump-tab="reviews"><strong>${approveRev}/${activeReviews.length || reviews.length}</strong> approved</button>
        <button type="button" class="stat-link" data-jump-tab="graph"><strong>${activeNodes}</strong> graph nodes</button>
      </div>

      <p class="ov-objective">${esc(a.objective)}</p>

      ${renderSwarmSection(active, caps, isBusy)}

      <section class="ov-section">
        <div class="ov-section-head">
          <h2 class="ov-h2">Acceptance Criteria <span class="ov-count ov-count-ac">${a.acceptance_criteria.length}</span></h2>
        </div>
        ${renderChecklist(a.acceptance_criteria, 'ac')}
      </section>

      <section class="ov-section">
        <div class="ov-section-head">
          <h2 class="ov-h2">Constraints <span class="ov-count ov-count-c">${a.constraints.length}</span></h2>
        </div>
        ${renderChecklist(a.constraints, 'con')}
      </section>

      <section class="ov-section">
        <div class="ov-section-head">
          <h2 class="ov-h2">Unknowns <span class="ov-count ov-count-u">${a.unknowns.length}</span></h2>
        </div>
        ${renderChecklist(a.unknowns, 'unk')}
      </section>

      ${renderMilestonesDisclosure(active, isDetailOpen)}

      <section class="ov-section">
        <div class="ov-section-head">
          <h2 class="ov-h2">Continuity &amp; Controls</h2>
        </div>
        <div class="controls-group">
          ${
            caps.message
              ? `<div class="row wrap gap-xs">
                   <button type="button" class="btn btn-primary" data-action="resume-here">Resume in Current Chat</button>
                   <button type="button" class="btn" data-action="resume-new">New Lead Chat</button>
                 </div>`
              : '<span class="muted small">Open in a conversation pane to launch Resume directly.</span>'
          }
          ${caps.message && caps.serverTools ? '<div class="controls-divider" aria-hidden="true"></div>' : ''}
          ${
            caps.serverTools
              ? `<div class="row wrap gap-xs">
                   <button type="button" class="btn btn-success" data-status="ACCEPTED" ${a.status === 'ACCEPTED' ? 'disabled' : ''}>Accept</button>
                   <button type="button" class="btn" data-status="PAUSED" ${a.status === 'PAUSED' ? 'disabled' : ''}>Pause</button>
                   <button type="button" class="btn" data-status="ACTIVE" ${a.status === 'ACTIVE' ? 'disabled' : ''}>Reactivate</button>
                   <button type="button" class="btn" data-status="CANCELLED" ${a.status === 'CANCELLED' ? 'disabled' : ''}>Cancel</button>
                 </div>`
              : ''
          }
        </div>
        ${
          a.handoff_history.length > 0
            ? `<div class="mt-xs">
                 <details class="disclosure" data-detail-key="brief:history" ${isDetailOpen('brief:history', false) ? 'open' : ''}>
                   <summary>${iconChevronRight()}<span>Handoff History</span><span class="ov-count">${a.handoff_history.length}</span></summary>
                   <div class="disclosure-body">
                     <ul class="compact-list">
                       ${a.handoff_history
                         .slice(-6)
                         .reverse()
                         .map(
                           (h) =>
                             `<li class="small"><span class="mono xs muted">${esc(shortTime(h.resumed_at))}</span> · ${esc(h.previous_owner_role ?? 'lead')} ${iconArrowRight()} ${esc(h.new_owner_role ?? 'lead')} <span class="muted">(${esc(h.reason ?? 'resume')})</span></li>`
                         )
                         .join('')}
                     </ul>
                   </div>
                 </details>
               </div>`
            : ''
        }
      </section>
    </div>
  `;
}
