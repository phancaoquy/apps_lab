import {
  iconAlert,
  iconChevronRight,
  iconCopy,
  iconMaximize,
  iconMinus,
  iconPlus,
  iconSwap,
} from './icons';
import type { EdgeType, GraphEdge, GraphNode, NodeType, SnapshotActive } from './types';
import { esc, extractPayloadSummary, safeSlug, shortTime, truncate } from './utils';

const LANE_ORDER: NodeType[] = ['Artifact', 'Entity', 'Claim', 'Source', 'Run'];
const EDGE_TYPES: EdgeType[] = [
  'contradicts',
  'supports',
  'derived_from',
  'mentions',
  'supersedes',
];

const SWARM_CHILD_RE = /^swarm:([^:]+):(post|shot):/;
const MIN_ZOOM = 0.08;
const MAX_ZOOM = 25;

export interface GraphViewport {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface GraphViewState {
  nodeTypeFilter: string;
  searchQuery: string;
  showSuperseded: boolean;
  groupSwarmPosts?: boolean;
  inspectorOpen?: boolean;
  selectedNodeId: string | null;
  zoom: number;
  viewport?: GraphViewport | null;
}

interface PillItem {
  renderId: string;
  selectId: string;
  nodeType: NodeType;
  label: string;
  subText: string;
  titleText: string;
  active: boolean;
  isSummary: boolean;
}

interface PositionedPill {
  x: number;
  y: number;
  cx: number;
  cy: number;
  colIdx: number;
  nodeType: NodeType;
}

interface ClusterBox {
  type: NodeType;
  items: PillItem[];
  cols: number;
  rows: number;
  naturalW: number;
  height: number;
  x: number;
  y: number;
  width: number;
  colIdx: number;
}

function matchesSearch(node: GraphNode, needle: string): boolean {
  if (!needle) return true;
  if (node.label.toLowerCase().includes(needle)) return true;
  if (node.canonical_key.toLowerCase().includes(needle)) return true;
  if (node.id.toLowerCase().includes(needle)) return true;
  if (node.author_role.toLowerCase().includes(needle)) return true;
  try {
    return JSON.stringify(node.payload ?? {}).toLowerCase().includes(needle);
  } catch {
    return false;
  }
}

function formatViewBox(vp: GraphViewport): string {
  return `${vp.x.toFixed(2)} ${vp.y.toFixed(2)} ${vp.w.toFixed(2)} ${vp.h.toFixed(2)}`;
}

function isValidViewport(vp: GraphViewport | null | undefined): vp is GraphViewport {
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

export function bindGraphHover(root: HTMLElement, edges: GraphEdge[]): void {
  const svg = root.querySelector<SVGSVGElement>('#kg-svg');
  if (!svg) return;

  const neighbors = new Map<string, Set<string>>();
  const incidentEdges = new Map<string, Set<string>>();

  const addNeighbor = (a: string, b: string, edgeId: string) => {
    if (!neighbors.has(a)) neighbors.set(a, new Set());
    neighbors.get(a)!.add(b);
    if (!incidentEdges.has(a)) incidentEdges.set(a, new Set());
    incidentEdges.get(a)!.add(edgeId);
  };

  for (const e of edges) {
    addNeighbor(e.from_node_id, e.to_node_id, e.id);
    addNeighbor(e.to_node_id, e.from_node_id, e.id);
  }

  const nodeEls = Array.from(svg.querySelectorAll<SVGGElement>('.kg-node[data-node-id]'));
  const edgeEls = Array.from(svg.querySelectorAll<SVGPathElement>('.kg-edge[data-edge-id]'));

  const clearHover = () => {
    for (const el of nodeEls) {
      el.classList.remove('is-dim', 'is-hl');
    }
    for (const el of edgeEls) {
      el.classList.remove('is-dim', 'is-hl');
    }
  };

  for (const el of nodeEls) {
    const id = el.dataset.nodeId;
    if (!id) continue;

    el.addEventListener('mouseenter', () => {
      const nb = neighbors.get(id) ?? new Set<string>();
      const inc = incidentEdges.get(id) ?? new Set<string>();

      for (const n of nodeEls) {
        const nid = n.dataset.nodeId ?? '';
        if (nid === id || nb.has(nid)) {
          n.classList.remove('is-dim');
          n.classList.add('is-hl');
        } else {
          n.classList.remove('is-hl');
          n.classList.add('is-dim');
        }
      }

      for (const e of edgeEls) {
        const eid = e.dataset.edgeId ?? '';
        if (inc.has(eid)) {
          e.classList.remove('is-dim');
          e.classList.add('is-hl');
        } else {
          e.classList.remove('is-hl');
          e.classList.add('is-dim');
        }
      }
    });

    el.addEventListener('mouseleave', clearHover);
  }
}

export function bindGraphViewport(
  root: HTMLElement,
  baseW: number,
  baseH: number,
  initial: GraphViewport | null,
  onChange: (vp: GraphViewport, zoom: number) => void
): void {
  const wrap = root.querySelector<HTMLElement>('.kg-canvas-wrap');
  const svg = root.querySelector<SVGSVGElement>('#kg-svg');
  if (!wrap || !svg || baseW <= 0 || baseH <= 0) return;

  const zoomLabel = root.querySelector<HTMLElement>('#kg-zoom-label');
  let vp: GraphViewport = isValidViewport(initial)
    ? { x: initial.x, y: initial.y, w: initial.w, h: initial.h }
    : { x: 0, y: 0, w: baseW, h: baseH };

  const emit = () => {
    const zoom = baseW / vp.w;
    svg.setAttribute('viewBox', formatViewBox(vp));
    if (zoomLabel) zoomLabel.textContent = `${Math.round(zoom * 100)}%`;
    onChange({ ...vp }, zoom);
  };

  const getScaleAndOffset = (rect: DOMRect, curVp: GraphViewport) => {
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
      const nextZoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, currentZoom * factor));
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
  let startVp: GraphViewport = vp;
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
    if (target && target.closest('.kg-node')) return;
    vp = { x: 0, y: 0, w: baseW, h: baseH };
    emit();
  });
}

export function renderGraph(
  active: SnapshotActive,
  state: GraphViewState,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean = (_k, d) => d
): {
  html: string;
  visibleEdges: GraphEdge[];
  visibleNodeIds: string[];
  activeNodeId: string | null;
  baseW: number;
  baseH: number;
} {
  const allNodes = active.graph.nodes;
  const allEdges = active.graph.edges;
  const nodeById = new Map<string, GraphNode>();
  for (const n of allNodes) nodeById.set(n.id, n);

  const supersededTotal = allNodes.filter((n) => !n.active).length;
  const needle = state.searchQuery.trim().toLowerCase();

  const filteredNodes = allNodes.filter((n) => {
    if (!state.showSuperseded && !n.active) return false;
    if (state.nodeTypeFilter !== 'ALL' && n.node_type !== state.nodeTypeFilter) {
      return false;
    }
    return matchesSearch(n, needle);
  });

  const shouldGroupSwarm = Boolean(state.groupSwarmPosts);
  const swarmRunByCid = new Map<string, GraphNode>();
  for (const n of allNodes) {
    if (n.node_type === 'Run' && n.canonical_key.startsWith('swarm:')) {
      const cid = n.canonical_key.slice('swarm:'.length);
      if (!cid.includes(':')) {
        const prev = swarmRunByCid.get(cid);
        if (!prev || (!prev.active && n.active) || (prev.active === n.active && n.version > prev.version)) {
          swarmRunByCid.set(cid, n);
        }
      }
    }
  }

  const collapsedMap = new Map<string, string>();
  const swarmGroups = new Map<
    string,
    {
      cid: string;
      posts: number;
      shots: number;
      selectId: string;
      nodeType: NodeType;
      hasActive: boolean;
    }
  >();

  const displayItems: PillItem[] = [];
  for (const n of filteredNodes) {
    if (shouldGroupSwarm) {
      const m = n.canonical_key.match(SWARM_CHILD_RE);
      if (m) {
        const cid = m[1];
        const kind = m[2];
        const parentRun = swarmRunByCid.get(cid);
        const selectId = parentRun?.id ?? n.source_node_id ?? n.id;
        let grp = swarmGroups.get(cid);
        if (!grp) {
          grp = {
            cid,
            posts: 0,
            shots: 0,
            selectId,
            nodeType: n.node_type,
            hasActive: n.active,
          };
          swarmGroups.set(cid, grp);
        }
        if (kind === 'post') grp.posts += 1;
        else grp.shots += 1;
        if (n.active) grp.hasActive = true;
        collapsedMap.set(n.id, grp.selectId);
        continue;
      }
    }

    const labelShort = truncate(n.label, 24);
    const subText = `${truncate(n.canonical_key, 20)} · v${n.version}${n.active ? '' : ' old'}`;
    displayItems.push({
      renderId: n.id,
      selectId: n.id,
      nodeType: n.node_type,
      label: labelShort,
      subText: truncate(subText, 29),
      titleText: `${n.node_type} v${n.version}${n.active ? '' : ' (superseded)'}: ${n.label} [${n.canonical_key}]`,
      active: n.active,
      isSummary: false,
    });
  }

  for (const grp of swarmGroups.values()) {
    const parts: string[] = [];
    if (grp.posts > 0) parts.push(`${grp.posts} post${grp.posts === 1 ? '' : 's'}`);
    if (grp.shots > 0) parts.push(`${grp.shots} shot${grp.shots === 1 ? '' : 's'}`);
    const summaryLabel = `Swarm ${truncate(grp.cid, 12)}`;
    const summarySub = parts.join(' · ');
    displayItems.push({
      renderId: `swarm-summary:${grp.cid}`,
      selectId: grp.selectId,
      nodeType: grp.nodeType,
      label: summaryLabel,
      subText: summarySub,
      titleText: `Grouped swarm ${grp.cid}: ${summarySub}. Click to select parent Run node.`,
      active: grp.hasActive,
      isSummary: true,
    });
  }

  const visibleNodeIds = shouldGroupSwarm
    ? Array.from(new Set(displayItems.map((i) => i.selectId)))
    : filteredNodes.map((n) => n.id);
  const renderedSelectSet = new Set(displayItems.map((i) => i.selectId));

  const visibleEdges: GraphEdge[] = [];
  if (shouldGroupSwarm && collapsedMap.size > 0) {
    const seen = new Set<string>();
    for (const e of allEdges) {
      const fromId = collapsedMap.get(e.from_node_id) ?? e.from_node_id;
      const toId = collapsedMap.get(e.to_node_id) ?? e.to_node_id;
      if (fromId === toId) continue;
      if (!renderedSelectSet.has(fromId) || !renderedSelectSet.has(toId)) continue;
      const key = `${fromId}|${toId}|${e.edge_type}`;
      if (seen.has(key)) continue;
      seen.add(key);
      visibleEdges.push({ ...e, from_node_id: fromId, to_node_id: toId });
    }
  } else {
    const filteredSet = new Set(filteredNodes.map((n) => n.id));
    for (const e of allEdges) {
      if (filteredSet.has(e.from_node_id) && filteredSet.has(e.to_node_id)) {
        visibleEdges.push(e);
      }
    }
  }

  const clusterBuckets = new Map<NodeType, PillItem[]>();
  for (const t of LANE_ORDER) clusterBuckets.set(t, []);
  for (const item of displayItems) {
    const list = clusterBuckets.get(item.nodeType);
    if (list) list.push(item);
  }
  for (const list of clusterBuckets.values()) {
    list.sort((a, b) => a.label.localeCompare(b.label));
  }

  const pillW = 192;
  const pillH = 44;
  const gapX = 16;
  const gapY = 12;
  const maxCols = 3;
  const headerH = 30;
  const padX = 14;
  const padBottom = 14;
  const clusterGap = 20;
  const outerPad = 20;

  const nonEmptyClusters: ClusterBox[] = [];
  for (const type of LANE_ORDER) {
    const items = clusterBuckets.get(type) ?? [];
    if (items.length === 0) continue;
    const cols = Math.min(maxCols, items.length);
    const rows = Math.ceil(items.length / cols);
    const naturalW = padX * 2 + cols * pillW + (cols - 1) * gapX;
    const height = headerH + padBottom + rows * pillH + (rows - 1) * gapY;
    nonEmptyClusters.push({
      type,
      items,
      cols,
      rows,
      naturalW,
      height,
      x: 0,
      y: 0,
      width: naturalW,
      colIdx: 0,
    });
  }

  const colCount = nonEmptyClusters.length <= 1 ? 1 : 2;
  const colY = Array.from({ length: colCount }, () => outerPad);
  const colW = Array.from({ length: colCount }, () => 0);

  const placementOrder = [...nonEmptyClusters].sort((a, b) => b.height - a.height);
  for (const cl of placementOrder) {
    let targetCol = 0;
    if (colCount === 2 && colY[1] < colY[0]) targetCol = 1;
    cl.colIdx = targetCol;
    cl.y = colY[targetCol];
    colY[targetCol] += cl.height + clusterGap;
    colW[targetCol] = Math.max(colW[targetCol], cl.naturalW);
  }

  const colX = [outerPad, outerPad + (colW[0] ?? 0) + clusterGap];
  for (const cl of nonEmptyClusters) {
    cl.x = colX[cl.colIdx];
    cl.width = colW[cl.colIdx];
  }

  const contentW =
    outerPad * 2 +
    (colW[0] ?? 0) +
    (colCount === 2 && colW[1] > 0 ? clusterGap + colW[1] : 0);
  const contentH =
    nonEmptyClusters.length > 0
      ? Math.max(...colY) - clusterGap + outerPad
      : 320;
  const baseW = Math.max(520, contentW);
  const baseH = Math.max(320, contentH);

  const initialVp = isValidViewport(state.viewport)
    ? state.viewport
    : { x: 0, y: 0, w: baseW, h: baseH };
  const currentZoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, baseW / initialVp.w));

  const posMap = new Map<string, PositionedPill>();
  const clusterSvg = nonEmptyClusters
    .map((cl) => {
      const slug = safeSlug(cl.type);
      cl.items.forEach((item, i) => {
        const r = Math.floor(i / cl.cols);
        const c = i % cl.cols;
        const px = cl.x + padX + c * (pillW + gapX);
        const py = cl.y + headerH + 4 + r * (pillH + gapY);
        const pos: PositionedPill = {
          x: px,
          y: py,
          cx: px + pillW / 2,
          cy: py + pillH / 2,
          colIdx: cl.colIdx,
          nodeType: cl.type,
        };
        if (!posMap.has(item.selectId)) {
          posMap.set(item.selectId, pos);
        }
        posMap.set(item.renderId, pos);
      });

      return `
        <g class="kg-cluster kg-cluster-${slug}">
          <rect x="${cl.x}" y="${cl.y}" width="${cl.width}" height="${cl.height}" rx="12" class="kg-cluster-bg" />
          <line x1="${cl.x + 12}" y1="${cl.y + headerH - 2}" x2="${cl.x + cl.width - 12}" y2="${cl.y + headerH - 2}" class="kg-cluster-header" />
          <text x="${cl.x + 14}" y="${cl.y + 19}" class="kg-cluster-title">${esc(cl.type)}</text>
          <text x="${cl.x + cl.width - 14}" y="${cl.y + 19}" text-anchor="end" class="kg-cluster-count">${cl.items.length}</text>
        </g>
      `;
    })
    .join('');

  const edgeSvg = visibleEdges
    .map((e) => {
      const a = posMap.get(e.from_node_id);
      const b = posMap.get(e.to_node_id);
      if (!a || !b) return '';

      let d: string;
      if (a.colIdx !== b.colIdx) {
        const leftToRight = b.cx > a.cx;
        const sx = leftToRight ? a.x + pillW : a.x;
        const tx = leftToRight ? b.x : b.x + pillW;
        const midX = (sx + tx) / 2;
        d = `M ${sx.toFixed(1)} ${a.cy.toFixed(1)} C ${midX.toFixed(1)} ${a.cy.toFixed(1)}, ${midX.toFixed(1)} ${b.cy.toFixed(1)}, ${tx.toFixed(1)} ${b.cy.toFixed(1)}`;
      } else if (Math.abs(a.y - b.y) <= 4) {
        const archDir = e.edge_type === 'supersedes' ? 1 : -1;
        const archOffset = Math.min(30, 14 + Math.abs(b.cx - a.cx) * 0.06);
        const midX = (a.cx + b.cx) / 2;
        const sy = archDir < 0 ? a.y : a.y + pillH;
        const ty = archDir < 0 ? b.y : b.y + pillH;
        d = `M ${a.cx.toFixed(1)} ${sy.toFixed(1)} Q ${midX.toFixed(1)} ${(sy + archDir * archOffset).toFixed(1)}, ${b.cx.toFixed(1)} ${ty.toFixed(1)}`;
      } else {
        const down = b.y > a.y;
        const sy = down ? a.y + pillH : a.y;
        const ty = down ? b.y : b.y + pillH;
        const midY = (sy + ty) / 2;
        d = `M ${a.cx.toFixed(1)} ${sy.toFixed(1)} C ${a.cx.toFixed(1)} ${midY.toFixed(1)}, ${b.cx.toFixed(1)} ${midY.toFixed(1)}, ${b.cx.toFixed(1)} ${ty.toFixed(1)}`;
      }

      const typeSlug = safeSlug(e.edge_type);
      const dash = e.edge_type === 'supersedes' ? 'stroke-dasharray="5 4"' : '';
      return `<path d="${d}" class="kg-edge kg-edge-${typeSlug}" data-edge-id="${esc(e.id)}" data-from="${esc(e.from_node_id)}" data-to="${esc(e.to_node_id)}" ${dash} marker-end="url(#kg-arrow-${typeSlug})"><title>${esc(e.edge_type)}: ${esc(nodeById.get(e.from_node_id)?.label ?? e.from_node_id)} -&gt; ${esc(nodeById.get(e.to_node_id)?.label ?? e.to_node_id)}</title></path>`;
    })
    .join('');

  const selected =
    filteredNodes.find((n) => n.id === state.selectedNodeId) ??
    nodeById.get(state.selectedNodeId ?? '') ??
    filteredNodes[0] ??
    null;
  const activeNodeId = selected ? selected.id : null;

  const nodesSvg = displayItems
    .map((item) => {
      const p = posMap.get(item.renderId);
      if (!p) return '';
      const slug = safeSlug(item.nodeType);
      const isSel = activeNodeId === item.selectId;
      const cls = `kg-node kg-node-${slug}${item.active ? '' : ' is-superseded'}${isSel ? ' is-selected' : ''}`;

      return `
        <g class="${cls}" data-node-id="${esc(item.selectId)}" tabindex="0" role="button" aria-label="${esc(item.nodeType)}: ${esc(item.label)}">
          <title>${esc(item.titleText)}</title>
          <rect x="${p.x.toFixed(1)}" y="${p.y.toFixed(1)}" width="${pillW}" height="${pillH}" rx="10" class="kg-pill-rect" />
          <circle cx="${(p.x + 12).toFixed(1)}" cy="${(p.y + 16).toFixed(1)}" r="4" class="kg-node-dot-${slug}" />
          <text x="${(p.x + 22).toFixed(1)}" y="${(p.y + 20).toFixed(1)}" class="kg-node-label">${esc(item.label)}</text>
          <text x="${(p.x + 12).toFixed(1)}" y="${(p.y + 34).toFixed(1)}" class="kg-node-sub">${esc(item.subText)}</text>
        </g>
      `;
    })
    .join('');

  let drawerHtml = '';
  if (selected) {
    const incoming = allEdges.filter((e) => e.to_node_id === selected.id);
    const outgoing = allEdges.filter((e) => e.from_node_id === selected.id);
    const versions = allNodes
      .filter((n) => n.canonical_key === selected.canonical_key && n.node_type === selected.node_type)
      .sort((a, b) => b.version - a.version);

    const renderNeighborChip = (edge: GraphEdge, otherId: string) => {
      const other = nodeById.get(otherId);
      if (!other) {
        return `<span class="chip chip-muted">${esc(edge.edge_type)} · ${esc(truncate(otherId, 14))} (hidden)</span>`;
      }
      const hiddenHint = !other.active && !state.showSuperseded ? ' [superseded]' : '';
      return `<button type="button" class="chip-btn" data-node-id="${esc(other.id)}">
        <span class="badge badge-${safeSlug(other.node_type)}">${esc(edge.edge_type)}</span>
        <span>${esc(truncate(other.label, 24))}${esc(hiddenHint)}</span>
      </button>`;
    };

    const highlights = extractPayloadSummary(selected.payload, 4);
    const totalConn = incoming.length + outgoing.length;
    const connKey = `kg:conn:${selected.id}`;
    const verKey = `kg:ver:${selected.canonical_key}`;
    const jsonKey = `kg:json:${selected.id}`;
    const connDefaultOpen = totalConn >= 1 && totalConn <= 6;
    const verDefaultOpen = versions.length > 1;

    drawerHtml = `
      <aside class="graph-drawer inspector-pane" aria-label="Provenance Drawer" tabindex="-1">
        <div class="row wrap between gap-xs">
          <div class="row wrap gap-xs">
            <span class="badge badge-${safeSlug(selected.node_type)}">${esc(selected.node_type)}</span>
            <span class="badge badge-outline">v${selected.version}</span>
            <span class="badge ${selected.active ? 'status-accepted' : 'status-paused'}">${selected.active ? 'Active' : 'Superseded'}</span>
          </div>
          <button type="button" class="btn btn-xs copy-btn" data-copy-text="${esc(selected.id)}" aria-label="Copy node ID ${esc(selected.id)}" title="Copy full node ID">
            ${iconCopy()}
            <span class="mono xs">${esc(truncate(selected.id, 14))}</span>
          </button>
        </div>

        <h2 class="insp-title">${esc(selected.label)}</h2>

        <div class="meta-row mono xs faint">
          <span>${esc(selected.canonical_key)}</span>
          <span>·</span>
          <span>conf ${Number(selected.confidence).toFixed(2)}</span>
          <span>·</span>
          <span>${esc(selected.author_role)}</span>
          <span>·</span>
          <span>${esc(shortTime(selected.created_at))}</span>
        </div>

        ${
          highlights.length > 0
            ? `<dl class="meta-dl">
                 ${highlights
                   .map(
                     ([k, v]) => `
                     <div>
                       <dt class="meta-dt">${esc(k)}</dt>
                       <dd class="meta-dd">${esc(v)}</dd>
                     </div>`
                   )
                   .join('')}
               </dl>`
            : ''
        }

        <div class="disclosure-group">
          <details class="disclosure" data-detail-key="${esc(connKey)}" ${isDetailOpen(connKey, connDefaultOpen) ? 'open' : ''}>
            <summary>${iconChevronRight()}<span>Connections</span><span class="disclosure-count">${totalConn}</span></summary>
            <div class="disclosure-body">
              <div class="grid-2">
                <div>
                  <div class="insp-label mb-xs">Incoming (${incoming.length})</div>
                  ${
                    incoming.length
                      ? `<div class="row wrap gap-2xs">${incoming.map((e) => renderNeighborChip(e, e.from_node_id)).join('')}</div>`
                      : '<span class="xs muted">None</span>'
                  }
                </div>
                <div>
                  <div class="insp-label mb-xs">Outgoing (${outgoing.length})</div>
                  ${
                    outgoing.length
                      ? `<div class="row wrap gap-2xs">${outgoing.map((e) => renderNeighborChip(e, e.to_node_id)).join('')}</div>`
                      : '<span class="xs muted">None</span>'
                  }
                </div>
              </div>
            </div>
          </details>

          <details class="disclosure" data-detail-key="${esc(verKey)}" ${isDetailOpen(verKey, verDefaultOpen) ? 'open' : ''}>
            <summary>${iconChevronRight()}<span>Version History</span><span class="disclosure-count">${versions.length}</span></summary>
            <div class="disclosure-body">
              <div class="version-list">
                ${versions
                  .map(
                    (v) => `
                    <button type="button" class="version-row ${v.id === selected.id ? 'is-current' : ''}" data-node-id="${esc(v.id)}">
                      <span class="row gap-xs">
                        <span class="mono xs"><strong>v${v.version}</strong></span>
                        <span class="small">${esc(truncate(v.label, 38))}</span>
                      </span>
                      <span class="row gap-xs">
                        <span class="badge ${v.active ? 'status-accepted' : 'status-paused'}">${v.active ? 'Active' : 'Superseded'}</span>
                        <span class="mono xs muted">${esc(shortTime(v.created_at))}</span>
                      </span>
                    </button>`
                  )
                  .join('')}
              </div>
            </div>
          </details>

          <details class="disclosure" data-detail-key="${esc(jsonKey)}" ${isDetailOpen(jsonKey, false) ? 'open' : ''}>
            <summary>${iconChevronRight()}<span>Raw JSON Payload</span></summary>
            <div class="disclosure-body">
              <pre class="insp-code">${esc(JSON.stringify(selected.payload ?? {}, null, 2))}</pre>
            </div>
          </details>
        </div>
      </aside>
    `;
  }

  const filterButtons = (['ALL', ...LANE_ORDER] as const)
    .map(
      (t) =>
        `<button type="button" class="kg-filter ${state.nodeTypeFilter === t ? 'is-active' : ''}" data-node-type="${t}">${t === 'ALL' ? 'All' : t}</button>`
    )
    .join('');

  const markersSvg = EDGE_TYPES.map((t) => {
    const slug = safeSlug(t);
    return `
      <marker id="kg-arrow-${slug}" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" viewBox="0 0 8 8" refX="6.9" refY="4" orient="auto">
        <circle cx="4" cy="4" r="3.3" class="kg-arrow-${slug}" />
      </marker>
    `;
  }).join('');

  const capNotice =
    allNodes.length >= 200
      ? `<div class="alert-warning small row gap-xs">${iconAlert()}<span><strong>200-node snapshot cap reached:</strong> use <code>slp_graph_query</code> to inspect older or filtered subgraphs.</span></div>`
      : '';

  const contradictionsBanner =
    active.graph.contradictions.length > 0
      ? `<div class="alert-danger small">
           <div class="row gap-xs"><strong>${iconAlert()} Active Contradictions (${active.graph.contradictions.length})</strong></div>
           ${active.graph.contradictions
             .map(
               (c) =>
                 `<div class="mt-2xs tinted-meta">${esc(c.from.label)} ${iconSwap()} ${esc(c.to.label)}</div>`
             )
             .join('')}
         </div>`
      : '';

  const emptyGraphHtml =
    allNodes.length > 0
      ? `<div class="empty grow">
           <p class="empty-title">No matching nodes</p>
           <p class="empty-copy">Current filters hide all ${allNodes.length} graph node(s).</p>
           <button type="button" class="btn btn-sm" data-action="clear-graph-filters">Clear filters</button>
         </div>`
      : `<div class="empty grow">
           <p class="empty-title">No graph nodes yet</p>
           <p class="empty-copy">Record entities, claims, and evidence using <code>slp_graph_upsert</code>.</p>
         </div>`;

  const nodeWord = filteredNodes.length === 1 ? 'node' : 'nodes';
  const edgeWord = visibleEdges.length === 1 ? 'edge' : 'edges';
  const summaryStats = `${filteredNodes.length} ${nodeWord} · ${visibleEdges.length} ${edgeWord} · ${supersededTotal} superseded`;
  const showInspector = Boolean(drawerHtml) && state.inspectorOpen !== false;

  const html = `
    <div class="graph-shell ${showInspector ? '' : 'inspector-closed'}" aria-label="Knowledge graph">
      <div class="graph-main">
        <div class="graph-toolbar">
          <div class="kg-pill-tabs" role="group" aria-label="Node type filter">
            ${filterButtons}
          </div>
          <div class="row wrap gap-xs">
            <input id="graph-search" type="search" class="search-input" placeholder="Search nodes..." value="${esc(state.searchQuery)}" aria-label="Search graph nodes" />
            <label class="xs muted row gap-2xs">
              <input type="checkbox" id="show-superseded" ${state.showSuperseded ? 'checked' : ''} />
              Superseded
            </label>
            <label class="xs muted row gap-2xs">
              <input type="checkbox" id="group-swarm-posts" ${shouldGroupSwarm ? 'checked' : ''} />
              Group swarm
            </label>
            <div class="row gap-2xs" role="group" aria-label="Zoom controls">
              <button type="button" class="ghost-btn is-bordered" data-zoom="out" aria-label="Zoom out" title="Zoom out">${iconMinus()}</button>
              <span id="kg-zoom-label" class="mono xs faint">${Math.round(currentZoom * 100)}%</span>
              <button type="button" class="ghost-btn is-bordered" data-zoom="in" aria-label="Zoom in" title="Zoom in">${iconPlus()}</button>
              <button type="button" class="ghost-btn is-bordered" data-zoom="100" title="Actual size 1:1">1:1</button>
              <button type="button" class="ghost-btn is-bordered" data-zoom="fit" title="Reset zoom">${iconMaximize()}<span>Fit</span></button>
            </div>
            ${
              drawerHtml
                ? `<button type="button" class="ghost-btn is-bordered ${showInspector ? 'is-active' : ''}" data-action="toggle-graph-inspector">${showInspector ? 'Hide Inspector' : 'Inspector'}</button>`
                : ''
            }
          </div>
        </div>

        ${
          capNotice || contradictionsBanner
            ? `<div class="stack gap-2xs">
                 ${capNotice}
                 ${contradictionsBanner}
               </div>`
            : ''
        }

        ${
          filteredNodes.length === 0
            ? emptyGraphHtml
            : `<div class="kg-canvas-wrap graph-canvas">
                 <svg id="kg-svg" viewBox="${formatViewBox(initialVp)}" class="kg-canvas-svg" role="img" aria-label="Knowledge graph clusters">
                   <defs>${markersSvg}</defs>
                   ${clusterSvg}
                   ${edgeSvg}
                   ${nodesSvg}
                 </svg>
               </div>`
        }

        <div class="graph-footer">
          <div class="row wrap gap-sm">
            ${EDGE_TYPES.map((t) => `<span><span class="legend-swatch legend-${safeSlug(t)}"></span>${esc(t)}</span>`).join('')}
          </div>
          <div class="row wrap gap-sm">
            <span class="mono xs">${summaryStats}</span>
            <span class="kg-hint">Scroll to zoom · Drag to pan · Double-click to fit</span>
          </div>
        </div>
      </div>

      ${showInspector ? drawerHtml : ''}
    </div>
  `;

  return { html, visibleEdges, visibleNodeIds, activeNodeId, baseW, baseH };
}
