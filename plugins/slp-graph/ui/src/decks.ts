import { iconInbox, iconPlus } from './icons';
import type { AssignmentStatus, AssignmentSummary, HostCaps } from './types';
import { esc, safeSlug, shortPath } from './utils';

export interface WorkspaceDeckGroup {
  key: string;
  label: string;
  fullPath: string;
  decks: AssignmentSummary[];
}

export interface DecksViewState {
  statusFilter: 'ALL' | AssignmentStatus;
  searchQuery: string;
  selectedDeckRowId: string | null;
  isBusy: boolean;
}

export function getDeckTaskCounts(d: AssignmentSummary): {
  accepted: number;
  total: number;
} {
  const counts = d.task_counts ?? {};
  const accepted = Number(counts.accepted ?? counts.ACCEPTED ?? 0) || 0;
  let total = Number(d.total_tasks ?? 0) || 0;
  if (!total) {
    for (const v of Object.values(counts)) {
      total += Number(v) || 0;
    }
  }
  return { accepted, total };
}

export function formatStatusLabel(status: string): string {
  const s = String(status ?? '').trim();
  if (!s) return 'Unknown';
  return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
}

export function normalizeWsKey(raw: string | undefined): string {
  const cleaned = String(raw ?? '')
    .trim()
    .replaceAll('\\', '/')
    .replace(/\/+$/, '')
    .toLowerCase();
  return cleaned || '__unassigned__';
}

export function groupDecksByWorkspace(
  assignments: AssignmentSummary[]
): WorkspaceDeckGroup[] {
  const byKey = new Map<string, WorkspaceDeckGroup>();
  for (const d of assignments) {
    const fullPath = String(d.workspace_path ?? '').trim();
    const key = normalizeWsKey(fullPath);
    let grp = byKey.get(key);
    if (!grp) {
      grp = {
        key,
        label: shortPath(fullPath) || 'Unassigned',
        fullPath,
        decks: [],
      };
      byKey.set(key, grp);
    }
    grp.decks.push(d);
  }
  return Array.from(byKey.values());
}

export function renderAllDecks(
  assignments: AssignmentSummary[],
  state: DecksViewState,
  caps: HostCaps
): { html: string; visibleDeckIds: string[] } {
  const q = state.searchQuery.trim().toLowerCase();
  const countByStatus = (st: AssignmentStatus) =>
    assignments.filter((d) => d.status === st).length;

  const filtered = assignments.filter((d) => {
    if (state.statusFilter !== 'ALL' && d.status !== state.statusFilter) return false;
    if (!q) return true;
    return (
      d.title.toLowerCase().includes(q) ||
      d.id.toLowerCase().includes(q) ||
      (d.workspace_path ?? '').toLowerCase().includes(q) ||
      (d.pattern ?? '').toLowerCase().includes(q)
    );
  });

  const visibleDeckIds = filtered.map((d) => d.id);

  const filterTabs: Array<{ id: 'ALL' | AssignmentStatus; label: string; count: number }> = [
    { id: 'ALL', label: 'All', count: assignments.length },
    { id: 'ACTIVE', label: 'Active', count: countByStatus('ACTIVE') },
    { id: 'ACCEPTED', label: 'Accepted', count: countByStatus('ACCEPTED') },
    { id: 'PAUSED', label: 'Paused', count: countByStatus('PAUSED') },
    { id: 'CANCELLED', label: 'Cancelled', count: countByStatus('CANCELLED') },
  ];

  const rowsHtml = filtered
    .map((d) => {
      const { accepted, total } = getDeckTaskCounts(d);
      const checksPass = d.checks_pass ?? 0;
      const checksTotal = d.checks_total ?? 0;
      const reviewsApproved = d.reviews_approved ?? 0;
      const reviewsTotal = d.reviews_total ?? 0;
      const swarmHead = d.swarm_head;
      const swarmMembers = d.swarm_members ?? 0;
      const wsShort = shortPath(d.workspace_path);
      const statusSlug = safeSlug(d.status);
      const isSelected = state.selectedDeckRowId === d.id;

      let actionsHtml = '';
      if (caps.serverTools) {
        const actionBtn = (label: string, nextStatus: AssignmentStatus) =>
          `<button type="button" class="ghost-btn is-bordered" data-deck-status="${nextStatus}" data-deck-id="${esc(d.id)}" ${state.isBusy ? 'disabled' : ''}>${label}</button>`;
        if (d.status === 'ACTIVE') {
          actionsHtml = `${actionBtn('Accept', 'ACCEPTED')}${actionBtn('Pause', 'PAUSED')}`;
        } else if (d.status === 'PAUSED' || d.status === 'ACCEPTED') {
          actionsHtml = `${actionBtn('Reactivate', 'ACTIVE')}${actionBtn('Archive', 'CANCELLED')}`;
        } else if (d.status === 'CANCELLED') {
          actionsHtml = actionBtn('Reactivate', 'ACTIVE');
        }
      }

      return `
        <div class="deck-row${isSelected ? ' is-selected' : ''}" role="row" data-deck-row="${esc(d.id)}">
          <button type="button" class="deck-row-hit" data-open-deck="${esc(d.id)}" aria-label="Open deck ${esc(d.title)}">
            <span class="deck-status"><span class="dot dot-${statusSlug}" aria-hidden="true"></span><span>${esc(formatStatusLabel(d.status))}</span></span>
            <span class="deck-title-cell">
              <span class="deck-title">${esc(d.title)}</span>
              <span class="deck-meta mono">${esc(d.id)} · rev ${d.brief_revision}${wsShort ? ` · ${esc(wsShort)}` : ''}</span>
            </span>
            <span class="deck-hide-sm mono">${accepted}/${total}</span>
            <span class="deck-hide-sm mono">${checksPass}/${checksTotal}</span>
            <span class="deck-hide-sm mono">${reviewsApproved}/${reviewsTotal}</span>
            <span class="deck-hide-sm muted">${
              swarmHead !== null && swarmHead !== undefined
                ? `<span class="dot dot-active" aria-hidden="true"></span> #${swarmHead} · ${swarmMembers}`
                : '—'
            }</span>
          </button>
          <div class="deck-actions">${actionsHtml}</div>
        </div>
      `;
    })
    .join('');

  const html = `
    <div class="page-pad-wide">
      <div class="page-head-row">
        <div>
          <h1 class="page-h1">Decks</h1>
          <p class="page-sub">Manage SLP assignments across workspaces and jump into Live Board, DAG, Graph, or Reviews.</p>
        </div>
        ${
          caps.serverTools
            ? `<button type="button" class="ghost-btn is-primary" data-action="open-new-modal">${iconPlus()}<span>New Deck</span></button>`
            : ''
        }
      </div>

      <div class="flat-toolbar">
        <div class="seg-tabs" role="tablist" aria-label="Filter decks by status">
          ${filterTabs
            .map(
              (f) =>
                `<button type="button" role="tab" aria-selected="${state.statusFilter === f.id ? 'true' : 'false'}" class="seg-tab${state.statusFilter === f.id ? ' is-active' : ''}" data-deck-filter="${f.id}">${esc(f.label)} (${f.count})</button>`
            )
            .join('')}
        </div>
        <input type="search" class="search-input" id="deck-search" placeholder="Filter decks…" aria-label="Filter decks" value="${esc(state.searchQuery)}" />
      </div>

      ${
        filtered.length > 0
          ? `<div role="table" aria-label="Assignments">
               <div class="deck-table-head" role="row">
                 <span>Status</span>
                 <span>Deck</span>
                 <span>Tasks</span>
                 <span>Checks</span>
                 <span>Reviews</span>
                 <span>Swarm</span>
                 <span>Actions</span>
               </div>
               ${rowsHtml}
             </div>`
          : `<div class="empty">
               ${iconInbox()}
               <p class="empty-title">${assignments.length ? 'No matching decks' : 'No SLP decks yet'}</p>
               <p class="empty-copy">${
                 assignments.length
                   ? 'Try clearing the status filter or search query.'
                   : caps.serverTools
                     ? 'Create a deck to track scoped tasks, observations, and provenance.'
                     : 'Use <code>/slp</code> or call <code>slp_assignment_create</code> to start one.'
               }</p>
               ${
                 assignments.length
                   ? '<button type="button" class="ghost-btn is-bordered" data-action="clear-deck-filters">Clear filters</button>'
                   : caps.serverTools
                     ? `<button type="button" class="ghost-btn is-primary" data-action="open-new-modal">${iconPlus()}<span>New Deck</span></button>`
                     : ''
               }
             </div>`
      }
    </div>
  `;

  return { html, visibleDeckIds };
}
