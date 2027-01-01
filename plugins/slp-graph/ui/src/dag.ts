import {
  iconChevronRight,
  iconCopy,
  iconLock,
  iconMaximize,
  iconMinus,
  iconPlus,
  iconStatus,
} from './icons';
import type { SnapshotActive, TaskItem } from './types';
import { esc, safeSlug, shortHash, truncate } from './utils';

const MIN_DAG_ZOOM = 0.08;
const MAX_DAG_ZOOM = 25;

export interface DagViewport {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface DagViewState {
  zoom: number;
  viewport?: DagViewport | null;
  expanded?: boolean;
}

function formatViewBox(vp: DagViewport): string {
  return `${vp.x.toFixed(2)} ${vp.y.toFixed(2)} ${vp.w.toFixed(2)} ${vp.h.toFixed(2)}`;
}

function isValidViewport(vp: DagViewport | null | undefined): vp is DagViewport {
  return Boolean(
    vp &&
      Number.isFinite(vp.x) &&
      Number.isFinite(vp.y) &&
      Number.isFinite(vp.w) &&
      Number.isFinite(vp.h) &&
      vp.w > 0 &&
      vp.h > 0
  );
}

export function bindDagViewport(
  root: HTMLElement,
  baseW: number,
  baseH: number,
  initial: DagViewport | null,
  onChange: (vp: DagViewport, zoom: number) => void
): void {
  const wrap = root.querySelector<HTMLElement>('.dag-canvas-wrap');
  const svg = root.querySelector<SVGSVGElement>('#dag-svg');
  if (!wrap || !svg || baseW <= 0 || baseH <= 0) return;

  const zoomLabel = root.querySelector<HTMLElement>('#dag-zoom-label');
  let vp: DagViewport = isValidViewport(initial)
    ? { x: initial.x, y: initial.y, w: initial.w, h: initial.h }
    : { x: 0, y: 0, w: baseW, h: baseH };

  const emit = () => {
    const zoom = baseW / vp.w;
    svg.setAttribute('viewBox', formatViewBox(vp));
    if (zoomLabel) zoomLabel.textContent = `${Math.round(zoom * 100)}%`;
    onChange({ ...vp }, zoom);
  };

  const getScaleAndOffset = (rect: DOMRect, curVp: DagViewport) => {
    const scaleX = rect.width / curVp.w;
    const scaleY = rect.height / curVp.h;
    const scale = Math.min(scaleX, scaleY);
    const offsetX = (rect.width - curVp.w * scale) / 2;
    const offsetY = (rect.height - curVp.h * scale) / 2;
    return { scale, offsetX, offsetY };
  };

  wrap.addEventListener(
    'wheel',
    (ev) => {
      const rect = svg.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      ev.preventDefault();

      const { scale, offsetX, offsetY } = getScaleAndOffset(rect, vp);
      if (scale <= 0) return;

      const svgX = vp.x + (ev.clientX - rect.left - offsetX) / scale;
      const svgY = vp.y + (ev.clientY - rect.top - offsetY) / scale;
      const rawFactor = Math.exp(-ev.deltaY * 0.0015);
      const factor = Math.max(0.5, Math.min(2, rawFactor));
      const currentZoom = baseW / vp.w;
      const nextZoom = Math.max(MIN_DAG_ZOOM, Math.min(MAX_DAG_ZOOM, currentZoom * factor));
      const newW = baseW / nextZoom;
      const newH = baseH / nextZoom;
      const relX = (svgX - vp.x) / vp.w;
      const relY = (svgY - vp.y) / vp.h;

      vp = {
        x: svgX - relX * newW,
        y: svgY - relY * newH,
        w: newW,
        h: newH,
      };
      emit();
    },
    { passive: false }
  );

  let pointerId: number | null = null;
  let startX = 0;
  let startY = 0;
  let startVp: DagViewport = vp;
  let isDragging = false;
  let suppressNextClick = false;

  wrap.addEventListener('pointerdown', (ev) => {
    if (ev.pointerType === 'mouse' && ev.button !== 0) return;
    pointerId = ev.pointerId;
    startX = ev.clientX;
    startY = ev.clientY;
    startVp = { ...vp };
    isDragging = false;
  });

  wrap.addEventListener('pointermove', (ev) => {
    if (pointerId === null || ev.pointerId !== pointerId) return;
    const dx = ev.clientX - startX;
    const dy = ev.clientY - startY;

    if (!isDragging && Math.hypot(dx, dy) <= 4) return;

    if (!isDragging) {
      isDragging = true;
      wrap.classList.add('is-panning');
      try {
        wrap.setPointerCapture(ev.pointerId);
      } catch {
        // Ignore capture failures on synthetic events.
      }
    }

    const rect = svg.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const { scale } = getScaleAndOffset(rect, startVp);
    if (scale <= 0) return;

    vp = {
      x: startVp.x - dx / scale,
      y: startVp.y - dy / scale,
      w: startVp.w,
      h: startVp.h,
    };
    emit();
  });

  const endDrag = (ev: PointerEvent) => {
    if (pointerId === null || ev.pointerId !== pointerId) return;
    if (isDragging) {
      suppressNextClick = true;
      wrap.classList.remove('is-panning');
      try {
        wrap.releasePointerCapture(ev.pointerId);
      } catch {
        // Ignore release failures when capture was not held.
      }
    }
    pointerId = null;
    isDragging = false;
  };

  wrap.addEventListener('pointerup', endDrag);
  wrap.addEventListener('pointercancel', endDrag);

  wrap.addEventListener(
    'click',
    (ev) => {
      if (!suppressNextClick) return;
      suppressNextClick = false;
      ev.preventDefault();
      ev.stopPropagation();
    },
    true
  );

  wrap.addEventListener('dblclick', (ev) => {
    const target = ev.target as Element | null;
    if (target && target.closest('.dag-node')) return;
    vp = { x: 0, y: 0, w: baseW, h: baseH };
    emit();
  });
}

const ACTIVE_LOCK_STATUSES = new Set([
  'pending',
  'ready',
  'in_progress',
  'handed_back',
  'changes_requested',
]);

const PRIORITY_STATUSES = new Set(['blocked', 'in_progress', 'changes_requested']);

export function getActiveWriterLocks(tasks: TaskItem[]): TaskItem[] {
  return tasks.filter(
    (t) => ACTIVE_LOCK_STATUSES.has(t.status) && t.write_scope.length > 0
  );
}

interface DagLayout {
  columns: TaskItem[][];
  colOf: Map<string, number>;
  cyclicIds: string[];
  hasCycle: boolean;
}

function computeDagLayout(tasks: TaskItem[]): DagLayout {
  const byId = new Map<string, TaskItem>();
  for (const t of tasks) byId.set(t.id, t);

  const inDegree = new Map<string, number>();
  const dependents = new Map<string, string[]>();
  const colOf = new Map<string, number>();

  for (const t of tasks) {
    inDegree.set(t.id, 0);
    dependents.set(t.id, []);
    colOf.set(t.id, 0);
  }

  for (const t of tasks) {
    const uniqueDeps = new Set(t.depends_on.filter((d) => byId.has(d) && d !== t.id));
    for (const depId of uniqueDeps) {
      dependents.get(depId)!.push(t.id);
      inDegree.set(t.id, (inDegree.get(t.id) ?? 0) + 1);
    }
    if (t.depends_on.includes(t.id)) {
      inDegree.set(t.id, (inDegree.get(t.id) ?? 0) + 1);
    }
  }

  const queue: string[] = [];
  for (const t of tasks) {
    if ((inDegree.get(t.id) ?? 0) === 0) queue.push(t.id);
  }

  const processed = new Set<string>();
  while (queue.length > 0) {
    const id = queue.shift()!;
    processed.add(id);
    const curCol = colOf.get(id) ?? 0;
    for (const nextId of dependents.get(id) ?? []) {
      const nextCol = Math.max(colOf.get(nextId) ?? 0, curCol + 1);
      colOf.set(nextId, nextCol);
      const deg = (inDegree.get(nextId) ?? 1) - 1;
      inDegree.set(nextId, deg);
      if (deg === 0) queue.push(nextId);
    }
  }

  const cyclicIds: string[] = [];
  for (const t of tasks) {
    if (!processed.has(t.id)) cyclicIds.push(t.id);
  }

  let maxCol = -1;
  for (const id of processed) {
    maxCol = Math.max(maxCol, colOf.get(id) ?? 0);
  }

  const hasCycle = cyclicIds.length > 0;
  if (hasCycle) {
    const fallbackCol = maxCol + 1;
    for (const id of cyclicIds) {
      colOf.set(id, fallbackCol);
    }
    maxCol = fallbackCol;
  }

  const numCols = Math.max(maxCol + 1, 1);
  const columns: TaskItem[][] = Array.from({ length: numCols }, () => []);
  for (const t of tasks) {
    const c = colOf.get(t.id) ?? 0;
    columns[c].push(t);
  }

  return { columns, colOf, cyclicIds, hasCycle };
}

function renderDagSvg(
  tasks: TaskItem[],
  layout: DagLayout,
  activeTaskId: string | null,
  state: DagViewState
): { html: string; baseW: number; baseH: number } {
  const nodeW = 192;
  const nodeH = 66;
  const colGap = 52;
  const rowGap = 16;
  const padX = 16;
  const headerH = 26;
  const padY = 12;

  const numCols = layout.columns.length;
  const maxRows = Math.max(...layout.columns.map((c) => c.length), 1);

  const svgW = padX * 2 + numCols * nodeW + Math.max(numCols - 1, 0) * colGap;
  const svgH = headerH + padY * 2 + maxRows * nodeH + Math.max(maxRows - 1, 0) * rowGap;
  const baseW = Math.max(480, svgW);
  const baseH = Math.max(180, svgH);
  const initialVp = isValidViewport(state.viewport)
    ? state.viewport
    : { x: 0, y: 0, w: baseW, h: baseH };
  const currentZoom = Math.max(MIN_DAG_ZOOM, Math.min(MAX_DAG_ZOOM, baseW / initialVp.w));
  const isExpanded = Boolean(state.expanded);

  const pos = new Map<string, { x: number; y: number }>();
  layout.columns.forEach((col, cIdx) => {
    const x = padX + cIdx * (nodeW + colGap);
    col.forEach((task, rIdx) => {
      const y = headerH + padY + rIdx * (nodeH + rowGap);
      pos.set(task.id, { x, y });
    });
  });

  const colBands = layout.columns
    .map((_, cIdx) => {
      const x = padX + cIdx * (nodeW + colGap) - 6;
      const w = nodeW + 12;
      const isCycleCol = layout.hasCycle && cIdx === numCols - 1;
      const label = isCycleCol ? 'CYCLE FALLBACK' : `STAGE ${cIdx}`;
      return `
        <rect x="${x}" y="4" width="${w}" height="${svgH - 8}" rx="8" class="${isCycleCol ? 'dag-col-band-cycle' : 'dag-col-band'}" />
        <text x="${x + 8}" y="18" class="dag-col-label ${isCycleCol ? 'dag-col-label-cycle' : ''}">${esc(label)}</text>
      `;
    })
    .join('');

  const edgePaths: string[] = [];
  for (const t of tasks) {
    const target = pos.get(t.id);
    if (!target) continue;
    for (const depId of t.depends_on) {
      const source = pos.get(depId);
      if (!source) continue;
      const isHl = activeTaskId === t.id || activeTaskId === depId;
      const x1 = source.x + nodeW;
      const y1 = source.y + nodeH / 2;
      const x2 = target.x;
      const y2 = target.y + nodeH / 2;

      let d: string;
      if (x2 >= x1) {
        const dx = Math.max(22, (x2 - x1) * 0.52);
        d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
      } else {
        const drop = Math.max(source.y, target.y) + nodeH + 12;
        const loopY = Math.min(svgH - 6, drop);
        d = `M ${x1} ${y1} C ${x1 + 26} ${y1}, ${x1 + 26} ${loopY}, ${(x1 + x2) / 2} ${loopY} S ${x2 - 26} ${y2}, ${x2} ${y2}`;
      }

      edgePaths.push(
        `<path d="${d}" class="dag-edge ${isHl ? 'is-hl' : ''}" marker-end="url(#${isHl ? 'dag-arrow-hl' : 'dag-arrow'})"><title>${esc(depId)} -&gt; ${esc(t.id)}</title></path>`
      );
    }
  }

  const nodesSvg = tasks
    .map((t) => {
      const p = pos.get(t.id);
      if (!p) return '';
      const isSel = activeTaskId === t.id;
      const hasLock = ACTIVE_LOCK_STATUSES.has(t.status) && t.write_scope.length > 0;
      const shortId = truncate(t.id, 13);
      const shortTitle = truncate(t.title, 24);
      const meta = `${t.disposition} · ${t.attempts}/${t.max_attempts}`;
      const statusSlug = safeSlug(t.status);

      return `
        <g class="dag-node ${isSel ? 'is-selected' : ''}" data-task-id="${esc(t.id)}" tabindex="0" role="button" aria-label="${esc(t.title)} (${esc(t.status)})">
          <title>${esc(t.id)}: ${esc(t.title)} [${esc(t.status)}]</title>
          <rect x="${p.x}" y="${p.y}" width="${nodeW}" height="${nodeH}" rx="7" class="dag-node-rect" />
          <circle cx="${p.x + 13}" cy="${p.y + 18}" r="3.8" class="dag-node-dot-${statusSlug}" />
          <text x="${p.x + 23}" y="${p.y + 21.5}" class="dag-node-id">${esc(shortId)}</text>
          ${
            hasLock
              ? `<rect x="${p.x + nodeW - 40}" y="${p.y + 10}" width="32" height="14" rx="4" class="dag-node-lock-bg" />
                 <text x="${p.x + nodeW - 24}" y="${p.y + 20}" text-anchor="middle" class="dag-node-lock">LOCK</text>`
              : ''
          }
          <text x="${p.x + 12}" y="${p.y + 39}" class="dag-node-title">${esc(shortTitle)}</text>
          <text x="${p.x + 12}" y="${p.y + 54}" class="dag-node-meta">${esc(truncate(meta, 26))}</text>
        </g>
      `;
    })
    .join('');

  const html = `
    <div class="dag-stage-wrap">
      <div class="dag-toolbar">
        <div class="row wrap gap-sm">
          <span class="insp-label">Dependency Graph</span>
          <span class="mono xs faint">${tasks.length} task${tasks.length === 1 ? '' : 's'} · ${numCols} stage${numCols === 1 ? '' : 's'}</span>
          <span class="dag-hint">Scroll to zoom · Drag to pan · Double-click to fit</span>
        </div>
        <div class="row wrap gap-2xs" role="group" aria-label="DAG zoom controls">
          <button type="button" class="ghost-btn is-bordered" data-dag-zoom="out" aria-label="Zoom out DAG" title="Zoom out">${iconMinus()}</button>
          <span id="dag-zoom-label" class="mono xs faint">${Math.round(currentZoom * 100)}%</span>
          <button type="button" class="ghost-btn is-bordered" data-dag-zoom="in" aria-label="Zoom in DAG" title="Zoom in">${iconPlus()}</button>
          <button type="button" class="ghost-btn is-bordered" data-dag-zoom="100" title="Native 1:1 readable scale">1:1</button>
          <button type="button" class="ghost-btn is-bordered" data-dag-zoom="fit" title="Reset DAG zoom">${iconMaximize()}<span>Fit</span></button>
          <button type="button" class="ghost-btn is-bordered${isExpanded ? ' is-active' : ''}" data-action="toggle-dag-expand" aria-pressed="${isExpanded ? 'true' : 'false'}" title="${isExpanded ? 'Compact canvas height' : 'Expand canvas height'}">${isExpanded ? 'Compact' : 'Expand'}</button>
        </div>
      </div>
      <div class="dag-canvas-wrap${isExpanded ? ' is-expanded' : ''}">
        <svg id="dag-svg" viewBox="${formatViewBox(initialVp)}" class="dag-canvas-svg" role="img" aria-label="Task dependency DAG">
          <defs>
            <marker id="dag-arrow" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" viewBox="0 0 8 8" refX="6.9" refY="4" orient="auto">
              <circle cx="4" cy="4" r="3.3" class="dag-arrow-fill" />
            </marker>
            <marker id="dag-arrow-hl" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" viewBox="0 0 8 8" refX="6.9" refY="4" orient="auto">
              <circle cx="4" cy="4" r="3.3" class="dag-arrow-hl-fill" />
            </marker>
          </defs>
          ${colBands}
          ${edgePaths.join('')}
          ${nodesSvg}
        </svg>
      </div>
    </div>
  `;

  return { html, baseW, baseH };
}

function renderTaskInspector(
  active: SnapshotActive,
  task: TaskItem,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean
): string {
  const hb = active.handbacks.find((h) => h.task_id === task.id);
  const obsList = active.observations.filter((o) => o.task_id === task.id);
  const latestObs = obsList[0];
  const settlement = task.settlement;

  return `
    <aside class="split-right inspector-pane" aria-label="Task inspector" tabindex="-1">
      <div class="row wrap between gap-xs">
        <div class="row wrap gap-xs">
          ${iconStatus(task.status)}
          <span class="badge status-${safeSlug(task.status)}">${esc(task.status)}</span>
          <span class="small muted">${esc(task.disposition)}</span>
          <span class="mono xs faint">${task.attempts}/${task.max_attempts}</span>
        </div>
        <button type="button" class="btn btn-xs copy-btn" data-copy-text="${esc(task.id)}" aria-label="Copy task ID ${esc(task.id)}" title="Copy full task ID">
          ${iconCopy()}
          <span class="mono xs">${esc(truncate(task.id, 18))}</span>
        </button>
      </div>

      <h2 class="insp-title">${esc(task.title)}</h2>
      <p class="small prose muted mt-xs">${esc(task.outcome)}</p>

      <div class="insp-block">
        <div class="insp-label">Scope &amp; Dependencies</div>
        <div class="row wrap gap-xs small mt-xs">
          ${
            task.write_scope.length
              ? task.write_scope
                  .map(
                    (s) =>
                      `<span class="chip ${ACTIVE_LOCK_STATUSES.has(task.status) ? 'chip-lock' : ''}">scope: ${esc(s)}</span>`
                  )
                  .join('')
              : '<span class="chip chip-muted">read-only</span>'
          }
          ${task.depends_on
            .map((d) => `<span class="chip chip-dep">deps: ${esc(d)}</span>`)
            .join('')}
          <span class="chip chip-muted">${esc(task.workspace_mode)} · ${esc(task.model_tier)}</span>
        </div>
      </div>

      <div class="insp-block">
        <div class="insp-label">Peer Claim (Handback)</div>
        ${
          hb
            ? `<div class="small prose"><strong>${esc(hb.status)}</strong>: ${esc(hb.summary)}</div>
               ${hb.candidate_ref ? `<div class="mono xs muted mt-xs">candidate: ${esc(shortHash(hb.candidate_ref))}</div>` : ''}
               ${hb.claimed_files.length ? `<div class="xs muted mt-xs">files: ${hb.claimed_files.map((f) => `<code>${esc(f)}</code>`).join(' ')}</div>` : ''}
               ${hb.risks.length ? `<div class="xs muted mt-xs">risks: ${esc(hb.risks.join('; '))}</div>` : ''}`
            : '<div class="muted small">No handback submitted yet.</div>'
        }
      </div>

      <div class="insp-block">
        <div class="insp-label">Measured Observation${obsList.length > 1 ? ` (${obsList.length})` : ''}</div>
        ${
          latestObs
            ? `<div class="row wrap gap-xs small">
                 <span class="check-tag ${latestObs.exit_code === 0 ? '' : 'check-tag-fail'}">exit=${latestObs.exit_code}</span>
                 ${latestObs.git_head ? `<span class="badge badge-head">HEAD ${esc(shortHash(latestObs.git_head))}</span>` : ''}
               </div>
               <div class="mt-xs"><code>${esc(latestObs.command)}</code></div>
               ${
                 latestObs.output_excerpt
                   ? `<details class="sub-disclosure mt-xs" data-detail-key="task-obs:${esc(latestObs.id)}" ${isDetailOpen(`task-obs:${latestObs.id}`, latestObs.exit_code !== 0) ? 'open' : ''}>
                        <summary>${iconChevronRight()}<span>View output excerpt</span></summary>
                        <div class="sub-disclosure-body">
                          <pre class="insp-code">${esc(truncate(latestObs.output_excerpt, 360))}</pre>
                        </div>
                      </details>`
                   : ''
               }`
            : '<div class="muted small">No measured check recorded.</div>'
        }
      </div>

      ${
        settlement
          ? `<div class="insp-block">
               <div class="insp-label">Settlement</div>
               <div class="settlement-box ${settlement.decision === 'ACCEPT' ? '' : 'is-nonaccept'}">
                 <div class="row wrap between gap-xs">
                   <strong>${esc(settlement.decision ?? 'SETTLED')}</strong>
                   ${settlement.candidate_ref ? `<span class="badge badge-head">${esc(shortHash(settlement.candidate_ref))}</span>` : ''}
                 </div>
                 ${settlement.reason ? `<div class="small mt-xs prose">${esc(settlement.reason)}</div>` : ''}
                 ${
                   Array.isArray(settlement.warnings) && settlement.warnings.length > 0
                     ? `<div class="xs tinted-meta mt-xs">Warnings: ${esc(settlement.warnings.join(' | '))}</div>`
                     : ''
                 }
                 ${
                   Array.isArray(settlement.remaining_risks) && settlement.remaining_risks.length > 0
                     ? `<div class="xs tinted-meta mt-xs">Remaining risks: ${esc(settlement.remaining_risks.join(' | '))}</div>`
                     : ''
                 }
               </div>
             </div>`
          : ''
      }
    </aside>
  `;
}

export function renderDag(
  active: SnapshotActive,
  selectedTaskId: string | null,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean = (_k, d) => d,
  state: DagViewState = { zoom: 1 }
): { html: string; visibleTaskIds: string[]; activeTaskId: string | null; baseW: number; baseH: number } {
  const tasks = active.tasks;
  if (tasks.length === 0) {
    return {
      html: `
        <div class="page-pad">
          <div class="empty">
            <p class="empty-title">No tasks in the DAG yet</p>
            <p class="empty-copy">Use <code>slp_task_create</code> to define scoped work items and dependency stages.</p>
          </div>
        </div>`,
      visibleTaskIds: [],
      activeTaskId: null,
      baseW: 480,
      baseH: 180,
    };
  }

  const visibleTaskIds = tasks.map((t) => t.id);
  const activeTask =
    (selectedTaskId ? tasks.find((t) => t.id === selectedTaskId) : undefined) ??
    tasks.find((t) => PRIORITY_STATUSES.has(t.status)) ??
    tasks[0];
  const activeTaskId = activeTask.id;

  const locks = getActiveWriterLocks(tasks);
  const layout = computeDagLayout(tasks);
  const dagSvg = renderDagSvg(tasks, layout, activeTaskId, state);

  const lockStrip =
    locks.length > 0
      ? `<div class="lock-strip mb-xs">
           <div class="insp-label row gap-xs">${iconLock()}<span>Active write_scope Locks (${locks.length})</span></div>
           <div class="row wrap gap-xs mt-xs">
             ${locks
               .map(
                 (t) =>
                   `<button type="button" class="lock-item" data-task-id="${esc(t.id)}">
                      <span class="mono xs muted">${esc(truncate(t.id, 12))}</span>
                      <span class="badge status-${safeSlug(t.status)}">${esc(t.status)}</span>
                      <span class="mono xs">${esc(t.write_scope.join(', '))}</span>
                    </button>`
               )
               .join('')}
           </div>
         </div>`
      : '';

  const cycleWarning = layout.hasCycle
    ? `<div class="alert-danger small mb-xs">
         <strong>Cycle detected in task dependencies:</strong>
         ${layout.cyclicIds.map((id) => `<code>${esc(id)}</code>`).join(', ')} placed in the fallback column.
       </div>`
    : '';

  const rowsHtml = tasks
    .map((t) => {
      const latestObs = active.observations.find((o) => o.task_id === t.id);
      const isSel = activeTaskId === t.id;
      const checkTag = latestObs
        ? `<span class="check-tag ${latestObs.exit_code === 0 ? '' : 'check-tag-fail'}">${latestObs.exit_code === 0 ? 'PASS' : 'FAIL'}</span>`
        : '<span class="check-tag none">—</span>';

      return `
        <button
          type="button"
          class="flat-row ${isSel ? 'is-selected' : ''}"
          id="task-card-${esc(t.id)}"
          data-task-id="${esc(t.id)}"
          ${isSel ? 'aria-current="true"' : ''}
        >
          ${iconStatus(t.status)}
          <span class="flat-row-id">${esc(truncate(t.id, 13))}</span>
          <span class="flat-row-title">${esc(t.title)}</span>
          <span class="flat-row-meta">
            <span>${esc(t.disposition)}</span>
            <span class="mono faint">${t.attempts}/${t.max_attempts}</span>
            ${checkTag}
          </span>
        </button>
      `;
    })
    .join('');

  const html = `
    <div class="split-full">
      <div class="split-left">
        ${lockStrip}
        ${cycleWarning}
        ${dagSvg.html}
        <div class="ov-section-head mt-sm">
          <h3 class="insp-label">Tasks (${tasks.length}) · ${layout.columns.length} stage${layout.columns.length === 1 ? '' : 's'}</h3>
          <span class="xs faint">${locks.length === 0 ? '0 active locks · ' : ''}j/k to navigate</span>
        </div>
        <div>
          ${rowsHtml}
        </div>
      </div>

      ${renderTaskInspector(active, activeTask, isDetailOpen)}
    </div>
  `;

  return { html, visibleTaskIds, activeTaskId, baseW: dagSvg.baseW, baseH: dagSvg.baseH };
}
