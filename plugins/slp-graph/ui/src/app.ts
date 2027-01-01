import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';
import {
  renderBoard,
  type BoardFilter,
} from './board';
import {
  bindDagViewport,
  renderDag,
  type DagViewport,
} from './dag';
import {
  getDeckTaskCounts,
  groupDecksByWorkspace,
  normalizeWsKey,
  renderAllDecks,
} from './decks';
import {
  bindGraphHover,
  bindGraphViewport,
  renderGraph,
  type GraphViewport,
} from './graph';
import {
  iconAlert,
  iconBrandMark,
  iconChevronRight,
  iconClose,
  iconExternalLink,
  iconGrid,
  iconInbox,
  iconKeyboard,
  iconMoon,
  iconPlus,
  iconPulse,
  iconRefresh,
  iconSidebar,
  iconSun,
} from './icons';
import {
  EMPTY_DRAFT,
  renderNewAssignmentModal,
  renderShortcutsModal,
  type NewAssignmentDraft,
} from './modals';
import {
  getProjectedManualChecks,
  renderFinalReview,
  renderMediaLightbox,
  type LightboxViewMode,
  type ReviewFilter,
} from './modules/final-review';
import {
  getEnabledModules,
  getFirstEnabledTab,
  getTabLabel,
  isTabEnabled,
  parseTabParam,
} from './modules/registry';
import { renderOverview } from './overview';
import { renderReviews } from './reviews';
import type {
  AssignmentPattern,
  AssignmentStatus,
  AssignmentSummary,
  FinalDecision,
  HostCaps,
  ManualVerdict,
  ObsFilter,
  Snapshot,
  SnapshotActive,
  TabId,
  UiPreferences,
} from './types';
import {
  extractToolError,
  esc,
  parseLines,
  safeSlug,
  truncate,
} from './utils';

const isStandaloneWeb = (() => {
  try {
    return (
      window.self === window.top &&
      (window.location.protocol === 'http:' || window.location.protocol === 'https:')
    );
  } catch {
    return false;
  }
})();

const initialUrlParams = isStandaloneWeb
  ? new URLSearchParams(window.location.search)
  : null;
const initialUrlAssignmentId = initialUrlParams?.get('assignment_id') ?? null;
const initialUrlTab = parseTabParam(initialUrlParams?.get('tab'));

const mobileViewportMq =
  typeof window.matchMedia === 'function'
    ? window.matchMedia('(max-width: 860px)')
    : null;

function isMobileViewport(): boolean {
  return mobileViewportMq ? mobileViewportMq.matches : window.innerWidth <= 860;
}

let standaloneTheme: 'light' | 'dark' =
  window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
let snapshot: Snapshot | null = null;
let activeTab: TabId =
  initialUrlTab ??
  (isStandaloneWeb && !initialUrlAssignmentId ? 'decks' : 'board');
let frFilter: ReviewFilter = 'all';
let frSelectedAcKey: string | null = null;
const frNoteDrafts = new Map<string, string>();
const MIN_LIGHTBOX_ZOOM = 0.05;
const MAX_LIGHTBOX_ZOOM = 32;
const MAX_LIGHTBOX_DIM = 32768;

let lightboxMediaId: string | null = null;
let lightboxViewMode: LightboxViewMode = 'scroll';
let lightboxZoom: number | null = null;
let lastRenderedLightboxMediaId: string | null = null;
let savedLightboxScroll = { top: 0, left: 0 };
let lastVisibleFrAcKeys: string[] = [];
let lastActiveFrAcKey: string | null = null;
let lastLightboxImageIds: string[] = [];
let sidebarCollapsed = false;
let uiPrefsInFlight = 0;
let uiPrefsSeq = 0;
let uiPrefsChain: Promise<void> = Promise.resolve();
let mobileSidebarOpen = false;
let graphInspectorOpen = true;
let deckStatusFilter: 'ALL' | AssignmentStatus = 'ALL';
let deckSearchQuery = '';
let boardFilter: BoardFilter = 'all';
let boardSearchQuery = '';
let selectedDeckRowId: string | null = null;
let lastVisibleDeckIds: string[] = [];
let selectedAssignmentId: string | null = initialUrlAssignmentId;
let selectedBoardItemId: string | null = null;
let lastVisibleBoardIds: string[] = [];
let lastActiveBoardItemId: string | null = null;
let selectedTaskId: string | null = null;
let selectedNodeId: string | null = null;
let selectedReviewId: string | null = null;
let selectedObsId: string | null = null;
let lastVisibleTaskIds: string[] = [];
let lastActiveTaskId: string | null = null;
let lastVisibleNodeIds: string[] = [];
let lastActiveNodeId: string | null = null;
let lastVisibleReviewIds: string[] = [];
let lastVisibleObsIds: string[] = [];
let nodeTypeFilter = 'ALL';
let graphSearchQuery = '';
let showSuperseded = false;
let groupSwarmPosts = false;
let dagZoom = 1;
let dagViewport: DagViewport | null = null;
let dagBaseW = 640;
let dagBaseH = 220;
let dagExpanded = false;
let graphZoom = 1;
let graphViewport: GraphViewport | null = null;
let graphBaseW = 900;
let graphBaseH = 520;
let obsFilter: ObsFilter = 'all';
let obsSearchQuery = '';
let statusMessage = '';
let statusIsError = false;
let copyStatusTimer: ReturnType<typeof setTimeout> | null = null;
let isBusy = false;
let snapshotReqSeq = 0;
let liveRefresh = false;
let liveRefreshManualOverride: boolean | null = null;
let liveTimer: ReturnType<typeof setInterval> | null = null;
let showNewModal = false;
let showShortcutsModal = false;
let modalError = '';
let isSubmittingModal = false;
let newDraft: NewAssignmentDraft = EMPTY_DRAFT();
const openDetailKeys = new Set<string>();
const seenDetailKeys = new Set<string>();

const SIDEBAR_WS_PREVIEW = 5;
const WINDOW_NAME_PREFS_PREFIX = 'slp_ui_prefs_v1:';
const sidebarWsOpenOverride = new Map<string, boolean>();
const sidebarWsExpandedAll = new Set<string>();
let localPrefsDirty = false;
let hydratedFromWindowName = false;

function getCurrentUiPreferences(): UiPreferences {
  return {
    sidebar_ws_open: Object.fromEntries(sidebarWsOpenOverride.entries()),
    sidebar_ws_expanded_all: Array.from(sidebarWsExpandedAll),
    sidebar_collapsed: sidebarCollapsed,
  };
}

function isEmptyUiPreferences(prefs: UiPreferences): boolean {
  return (
    Object.keys(prefs.sidebar_ws_open).length === 0 &&
    prefs.sidebar_ws_expanded_all.length === 0 &&
    !prefs.sidebar_collapsed
  );
}

function normalizeClientUiPreferences(raw: unknown): UiPreferences {
  const src = raw && typeof raw === 'object' && !Array.isArray(raw)
    ? (raw as Partial<UiPreferences>)
    : {};
  const sidebar_ws_open: Record<string, boolean> = {};
  if (src.sidebar_ws_open && typeof src.sidebar_ws_open === 'object' && !Array.isArray(src.sidebar_ws_open)) {
    for (const [k, v] of Object.entries(src.sidebar_ws_open)) {
      if (typeof k === 'string' && k.trim() && typeof v === 'boolean') {
        sidebar_ws_open[k] = v;
      }
    }
  }
  const expanded = new Set<string>();
  if (Array.isArray(src.sidebar_ws_expanded_all)) {
    for (const item of src.sidebar_ws_expanded_all) {
      if (typeof item === 'string' && item.trim()) {
        expanded.add(item);
      }
    }
  }
  return {
    sidebar_ws_open,
    sidebar_ws_expanded_all: Array.from(expanded),
    sidebar_collapsed: Boolean(src.sidebar_collapsed),
  };
}

function readWindowNamePreferences(): UiPreferences | null {
  try {
    const raw = window.name;
    if (typeof raw !== 'string' || !raw.startsWith(WINDOW_NAME_PREFS_PREFIX)) {
      return null;
    }
    const parsed = JSON.parse(raw.slice(WINDOW_NAME_PREFS_PREFIX.length));
    return normalizeClientUiPreferences(parsed);
  } catch {
    return null;
  }
}

function writeWindowNamePreferences(prefs: UiPreferences): void {
  try {
    window.name = WINDOW_NAME_PREFS_PREFIX + JSON.stringify(prefs);
  } catch {
    // Ignore restricted window.name environments.
  }
}

const cachedWindowPrefs = readWindowNamePreferences();
if (cachedWindowPrefs) {
  for (const [k, v] of Object.entries(cachedWindowPrefs.sidebar_ws_open)) {
    sidebarWsOpenOverride.set(k, v);
  }
  for (const k of cachedWindowPrefs.sidebar_ws_expanded_all) {
    sidebarWsExpandedAll.add(k);
  }
  sidebarCollapsed = cachedWindowPrefs.sidebar_collapsed;
  hydratedFromWindowName = !isEmptyUiPreferences(cachedWindowPrefs);
}

function shouldAutoEnableLive(active: SnapshotActive | null): boolean {
  if (!active) return false;
  if (active.tasks.some((t) => t.status === 'in_progress')) return true;
  return shouldAutoSyncSwarm(active);
}

function shouldAutoSyncSwarm(active: SnapshotActive | null): boolean {
  return Boolean(
    active?.swarm_link &&
      active.swarm_link.board_head > active.swarm_link.last_imported_seq
  );
}

function resetAssignmentSelection(): void {
  selectedBoardItemId = null;
  lastVisibleBoardIds = [];
  lastActiveBoardItemId = null;
  selectedTaskId = null;
  selectedNodeId = null;
  selectedReviewId = null;
  selectedObsId = null;
  lastVisibleTaskIds = [];
  lastActiveTaskId = null;
  lastVisibleNodeIds = [];
  lastActiveNodeId = null;
  lastVisibleReviewIds = [];
  lastVisibleObsIds = [];
  frSelectedAcKey = null;
  frNoteDrafts.clear();
  lightboxMediaId = null;
  lightboxViewMode = 'scroll';
  lightboxZoom = null;
  savedLightboxScroll = { top: 0, left: 0 };
  lastVisibleFrAcKeys = [];
  lastActiveFrAcKey = null;
  lastLightboxImageIds = [];
  dagViewport = null;
  dagZoom = 1;
  graphViewport = null;
  graphZoom = 1;
  openDetailKeys.clear();
  seenDetailKeys.clear();
}

function captureDetailStates(root: HTMLElement): void {
  root.querySelectorAll<HTMLDetailsElement>('details[data-detail-key]').forEach((el) => {
    const key = el.dataset.detailKey;
    if (!key) return;
    seenDetailKeys.add(key);
    if (el.open) openDetailKeys.add(key);
    else openDetailKeys.delete(key);
  });
}

function isDetailOpen(key: string, defaultOpen: boolean): boolean {
  if (seenDetailKeys.has(key)) return openDetailKeys.has(key);
  return defaultOpen;
}

const app = new App({ name: 'Agentic Dashboard', version: '3.0.0' }, {});

function getCaps(): HostCaps {
  if (isStandaloneWeb) {
    return {
      message: false,
      serverTools: true,
      openLinks: false,
    };
  }
  const caps = app.getHostCapabilities() as Record<string, unknown> | undefined;
  return {
    message: Boolean(caps?.message),
    serverTools: Boolean(caps?.serverTools),
    openLinks: Boolean(caps?.openLinks),
  };
}

async function callDeskTool(
  name: string,
  args: Record<string, unknown>
): Promise<unknown> {
  if (!isStandaloneWeb) {
    return app.callServerTool({ name, arguments: args });
  }

  let url = '';
  let method: 'GET' | 'POST' = 'POST';
  if (name === 'slp_ui_snapshot') {
    method = 'GET';
    const qs = new URLSearchParams();
    if (typeof args.assignment_id === 'string' && args.assignment_id) {
      qs.set('assignment_id', args.assignment_id);
    }
    const query = qs.toString();
    url = query ? `/api/snapshot?${query}` : '/api/snapshot';
  } else if (name === 'slp_ui_set_status') {
    url = '/api/status';
  } else if (name === 'slp_ui_create_assignment') {
    url = '/api/create';
  } else if (name === 'slp_ui_sync_swarm') {
    url = '/api/sync-swarm';
  } else if (name === 'slp_ui_manual_check') {
    url = '/api/manual-check';
  } else if (name === 'slp_ui_final_verdict') {
    url = '/api/final-verdict';
  } else if (name === 'slp_ui_save_preferences') {
    url = '/api/ui-preferences';
  } else {
    return {
      isError: true,
      content: [{ type: 'text', text: `Unsupported standalone tool: ${name}` }],
    };
  }

  const headers: Record<string, string> = { 'X-SLP-Request': '1' };
  const init: RequestInit = { method, headers };
  if (name === 'slp_ui_save_preferences') {
    init.keepalive = true;
  }
  if (method === 'POST') {
    headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(args);
  }

  const resp = await fetch(url, init);
  let data: unknown = null;
  try {
    data = await resp.json();
  } catch {
    data = null;
  }

  if (!resp.ok) {
    const rec = (data && typeof data === 'object' ? data : null) as
      | { error?: unknown; message?: unknown }
      | null;
    const msg =
      (typeof rec?.error === 'string' && rec.error) ||
      (typeof rec?.message === 'string' && rec.message) ||
      `HTTP ${resp.status}`;
    return {
      isError: true,
      content: [{ type: 'text', text: msg }],
    };
  }

  if (data && typeof data === 'object' && 'structuredContent' in data) {
    return data;
  }
  return { structuredContent: data };
}

async function openInBrowser(): Promise<void> {
  const base = snapshot?.web_url;
  if (!base) return;
  const sep = base.includes('?') ? '&' : '?';
  const url =
    activeTab !== 'decks' && selectedAssignmentId
      ? `${base}${sep}assignment_id=${encodeURIComponent(selectedAssignmentId)}&tab=${encodeURIComponent(activeTab)}`
      : base;
  if (getCaps().openLinks) {
    try {
      const res = await app.openLink({ url });
      if (!extractToolError(res)) {
        setTransientStatus('Opened fullscreen Desk in browser.', false);
        render();
        return;
      }
    } catch {
      // Fall through to copy URL.
    }
  }
  await copyText(url);
}

function clearCopyStatusTimer(): void {
  if (copyStatusTimer !== null) {
    clearTimeout(copyStatusTimer);
    copyStatusTimer = null;
  }
}

function setStatus(message: string, isError = false): void {
  clearCopyStatusTimer();
  statusMessage = message;
  statusIsError = isError;
}

function setTransientStatus(message: string, isError = false, ttlMs = 2400): void {
  setStatus(message, isError);
  copyStatusTimer = setTimeout(() => {
    copyStatusTimer = null;
    if (statusMessage === message && statusIsError === isError) {
      statusMessage = '';
      statusIsError = false;
      render();
    }
  }, ttlMs);
}

async function copyText(raw: string): Promise<void> {
  const text = String(raw ?? '');
  if (!text) return;
  let copied = false;
  if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
    } catch {
      copied = false;
    }
  }
  if (!copied) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.setAttribute('aria-hidden', 'true');
      ta.tabIndex = -1;
      document.body.appendChild(ta);
      ta.select();
      copied =
        typeof document.execCommand === 'function' &&
        document.execCommand('copy');
      document.body.removeChild(ta);
    } catch {
      copied = false;
    }
  }
  if (copied) {
    setTransientStatus(`Copied ${truncate(text, 24)}.`, false);
  } else {
    setTransientStatus('Copy unavailable.', true, 3000);
  }
  render();
}

function openNewModal(): void {
  if (!getCaps().serverTools) return;
  showShortcutsModal = false;
  mobileSidebarOpen = false;
  modalError = '';
  showNewModal = true;
  render();
  const firstInput = document.querySelector<HTMLInputElement>(
    '#new-assignment-form input[name="title"]'
  );
  firstInput?.focus();
}

function isWorkspaceOpen(
  wsKey: string,
  totalGroups: number,
  containsSelected: boolean
): boolean {
  if (sidebarWsOpenOverride.has(wsKey)) {
    return sidebarWsOpenOverride.get(wsKey)!;
  }
  return containsSelected || totalGroups <= 3;
}

function hydrateUiPreferences(prefs: UiPreferences | undefined): void {
  if (!prefs || uiPrefsInFlight > 0 || localPrefsDirty) return;
  const incoming = normalizeClientUiPreferences(prefs);
  if (
    isEmptyUiPreferences(incoming) &&
    hydratedFromWindowName &&
    !isEmptyUiPreferences(getCurrentUiPreferences())
  ) {
    // Server has empty defaults (e.g. just restarted after schema migration);
    // preserve local window.name state and migrate it into SQLite.
    persistUiPreferences(getCurrentUiPreferences());
    return;
  }
  sidebarWsOpenOverride.clear();
  for (const [k, v] of Object.entries(incoming.sidebar_ws_open)) {
    sidebarWsOpenOverride.set(k, v);
  }
  sidebarWsExpandedAll.clear();
  for (const k of incoming.sidebar_ws_expanded_all) {
    sidebarWsExpandedAll.add(k);
  }
  sidebarCollapsed = incoming.sidebar_collapsed;
  hydratedFromWindowName = false;
  writeWindowNamePreferences(getCurrentUiPreferences());
}

function persistUiPreferences(patch: Partial<UiPreferences>): void {
  writeWindowNamePreferences(getCurrentUiPreferences());
  if (!getCaps().serverTools) return;
  localPrefsDirty = true;
  uiPrefsInFlight += 1;
  const seq = ++uiPrefsSeq;
  uiPrefsChain = uiPrefsChain
    .then(async () => {
      try {
        const res = await callDeskTool(
          'slp_ui_save_preferences',
          patch as Record<string, unknown>
        );
        if (extractToolError(res)) {
          // Backend may be older (404 /api/ui-preferences); keep local state dirty
          // while window.name preserves it across reloads.
          return;
        }
        const saved = (
          res as { structuredContent?: { ui_preferences?: UiPreferences } } | undefined
        )?.structuredContent?.ui_preferences;
        if (seq === uiPrefsSeq) {
          localPrefsDirty = false;
          hydratedFromWindowName = false;
          if (saved) {
            const normalized = normalizeClientUiPreferences(saved);
            if (snapshot) snapshot.ui_preferences = normalized;
            writeWindowNamePreferences(normalized);
          }
        }
      } catch {
        // Keep optimistic local UI state and window.name mirror when persistence fails.
      }
    })
    .finally(() => {
      uiPrefsInFlight = Math.max(0, uiPrefsInFlight - 1);
    });
}

function openDeck(id: string): void {
  const deck = snapshot?.assignments.find((d) => d.id === id);
  if (deck) {
    const wsKey = normalizeWsKey(deck.workspace_path);
    if (sidebarWsOpenOverride.get(wsKey) !== true) {
      sidebarWsOpenOverride.set(wsKey, true);
      persistUiPreferences({ sidebar_ws_open: { [wsKey]: true } });
    }
  }
  selectedDeckRowId = id;
  mobileSidebarOpen = false;
  if (activeTab === 'decks') activeTab = getFirstEnabledTab(snapshot);
  if (snapshot?.active?.assignment.id === id) {
    selectedAssignmentId = id;
    render();
    return;
  }
  selectedAssignmentId = id;
  liveRefreshManualOverride = null;
  resetAssignmentSelection();
  void reloadSnapshot(id);
}

function scrollMatchingByData(
  attr: 'taskId' | 'nodeId' | 'reviewId' | 'obsId' | 'deckRow' | 'boardItem' | 'frAc',
  selectors: string[],
  targetId: string
): void {
  for (const selector of selectors) {
    const els = document.querySelectorAll<HTMLElement | SVGElement>(selector);
    for (const el of els) {
      if (el.dataset[attr] === targetId) {
        el.scrollIntoView({ block: 'nearest' });
        return;
      }
    }
  }
}

function focusInspectorPane(): boolean {
  const pane = document.querySelector<HTMLElement>('.inspector-pane, .drawer');
  if (!pane) return false;
  if (!pane.hasAttribute('tabindex')) pane.setAttribute('tabindex', '-1');
  pane.focus({ preventScroll: true });
  pane.scrollIntoView({ block: 'nearest' });
  return true;
}

function stepActiveList(delta: 1 | -1): void {
  if (activeTab === 'decks') {
    if (lastVisibleDeckIds.length === 0) return;
    const current = selectedDeckRowId ?? selectedAssignmentId;
    const idx = current ? lastVisibleDeckIds.indexOf(current) : -1;
    const nextIdx =
      idx === -1
        ? delta > 0
          ? 0
          : lastVisibleDeckIds.length - 1
        : Math.max(0, Math.min(lastVisibleDeckIds.length - 1, idx + delta));
    const nextId = lastVisibleDeckIds[nextIdx];
    selectedDeckRowId = nextId;
    render();
    scrollMatchingByData('deckRow', ['[data-deck-row]'], nextId);
    return;
  }

  if (!snapshot?.active) return;

  if (activeTab === 'final-review') {
    if (lastVisibleFrAcKeys.length === 0) return;
    const current = frSelectedAcKey ?? lastActiveFrAcKey;
    const idx = current ? lastVisibleFrAcKeys.indexOf(current) : -1;
    const nextIdx =
      idx === -1
        ? delta > 0
          ? 0
          : lastVisibleFrAcKeys.length - 1
        : Math.max(0, Math.min(lastVisibleFrAcKeys.length - 1, idx + delta));
    const nextKey = lastVisibleFrAcKeys[nextIdx];
    frSelectedAcKey = nextKey;
    render();
    scrollMatchingByData('frAc', ['.fr-row[data-fr-ac]', '[data-fr-ac]'], nextKey);
    return;
  }

  if (activeTab === 'board') {
    if (lastVisibleBoardIds.length === 0) return;
    const current = selectedBoardItemId ?? lastActiveBoardItemId;
    const idx = current ? lastVisibleBoardIds.indexOf(current) : -1;
    const nextIdx =
      idx === -1
        ? delta > 0
          ? 0
          : lastVisibleBoardIds.length - 1
        : Math.max(0, Math.min(lastVisibleBoardIds.length - 1, idx + delta));
    const nextId = lastVisibleBoardIds[nextIdx];
    selectedBoardItemId = nextId;
    render();
    scrollMatchingByData('boardItem', ['.flat-row[data-board-item]', '[data-board-item]'], nextId);
    return;
  }

  if (activeTab === 'dag') {
    if (lastVisibleTaskIds.length === 0) return;
    const current = selectedTaskId ?? lastActiveTaskId;
    const idx = current ? lastVisibleTaskIds.indexOf(current) : -1;
    const nextIdx =
      idx === -1
        ? delta > 0
          ? 0
          : lastVisibleTaskIds.length - 1
        : Math.max(0, Math.min(lastVisibleTaskIds.length - 1, idx + delta));
    const nextId = lastVisibleTaskIds[nextIdx];
    selectedTaskId = nextId;
    const key = `task:${nextId}`;
    seenDetailKeys.add(key);
    openDetailKeys.add(key);
    render();
    scrollMatchingByData('taskId', ['.flat-row[data-task-id]', '[data-task-id]'], nextId);
    return;
  }

  if (activeTab === 'graph') {
    if (lastVisibleNodeIds.length === 0) return;
    const current = selectedNodeId ?? lastActiveNodeId;
    const idx = current ? lastVisibleNodeIds.indexOf(current) : -1;
    const nextIdx =
      idx === -1
        ? delta > 0
          ? 0
          : lastVisibleNodeIds.length - 1
        : Math.max(0, Math.min(lastVisibleNodeIds.length - 1, idx + delta));
    const nextId = lastVisibleNodeIds[nextIdx];
    selectedNodeId = nextId;
    render();
    scrollMatchingByData('nodeId', ['[data-node-id]'], nextId);
    return;
  }

  if (activeTab === 'reviews') {
    const items: Array<{ kind: 'review' | 'obs'; id: string }> = [
      ...lastVisibleReviewIds.map((id) => ({ kind: 'review' as const, id })),
      ...lastVisibleObsIds.map((id) => ({ kind: 'obs' as const, id })),
    ];
    if (items.length === 0) return;
    const idx = selectedObsId
      ? items.findIndex((it) => it.kind === 'obs' && it.id === selectedObsId)
      : selectedReviewId
        ? items.findIndex((it) => it.kind === 'review' && it.id === selectedReviewId)
        : -1;
    const nextIdx =
      idx === -1
        ? delta > 0
          ? 0
          : items.length - 1
        : Math.max(0, Math.min(items.length - 1, idx + delta));
    const next = items[nextIdx];
    if (next.kind === 'review') {
      selectedReviewId = next.id;
      selectedObsId = null;
      render();
      scrollMatchingByData('reviewId', ['.flat-row[data-review-id]', '[data-review-id]'], next.id);
    } else {
      selectedObsId = next.id;
      selectedReviewId = null;
      render();
      scrollMatchingByData('obsId', ['.flat-row[data-obs-id]', '[data-obs-id]'], next.id);
    }
  }
}

function clearLiveTimer(): void {
  if (liveTimer !== null) {
    clearInterval(liveTimer);
    liveTimer = null;
  }
}

function syncLiveTimer(): void {
  clearLiveTimer();
  const caps = getCaps();
  if (!liveRefresh || !caps.serverTools) {
    liveRefresh = false;
    return;
  }
  liveTimer = setInterval(() => {
    if (isBusy || showNewModal || showShortcutsModal || !getCaps().serverTools) return;
    void runLivePollTick();
  }, 5000);
}

function preserveFocus(update: () => void): void {
  const activeEl = document.activeElement as
    | HTMLInputElement
    | HTMLTextAreaElement
    | HTMLElement
    | null;
  const activeId = activeEl?.id ?? '';
  const selStart =
    activeEl && 'selectionStart' in activeEl
      ? (activeEl.selectionStart as number | null)
      : null;
  const selEnd =
    activeEl && 'selectionEnd' in activeEl
      ? (activeEl.selectionEnd as number | null)
      : null;

  update();

  if (!activeId) return;
  const restored = document.getElementById(activeId) as
    | HTMLInputElement
    | HTMLTextAreaElement
    | HTMLElement
    | null;
  if (!restored) return;
  restored.focus({ preventScroll: true });
  if (
    selStart !== null &&
    selEnd !== null &&
    'setSelectionRange' in restored &&
    typeof restored.setSelectionRange === 'function'
  ) {
    try {
      restored.setSelectionRange(selStart, selEnd);
    } catch {
      // Input types like "search" in some engines may reject selection range; ignore safely.
    }
  }
}

function applySnapshot(sc: Snapshot | undefined): void {
  if (!sc || !Array.isArray(sc.assignments)) return;
  const prevId = selectedAssignmentId;
  snapshot = sc;
  hydrateUiPreferences(sc.ui_preferences);
  const nextId = sc.active?.assignment.id ?? null;
  if (nextId !== prevId) {
    resetAssignmentSelection();
    liveRefreshManualOverride = null;
  }
  selectedAssignmentId = nextId;
  if (!selectedDeckRowId && nextId) {
    selectedDeckRowId = nextId;
  }
  if (activeTab !== 'decks' && !isTabEnabled(activeTab, sc)) {
    activeTab = getFirstEnabledTab(sc);
  }
  if (
    liveRefreshManualOverride === null &&
    getCaps().serverTools &&
    shouldAutoEnableLive(sc.active ?? null) &&
    !liveRefresh
  ) {
    liveRefresh = true;
    syncLiveTimer();
  }
}

async function runLivePollTick(): Promise<void> {
  if (isBusy || showNewModal || showShortcutsModal || !getCaps().serverTools) return;
  const reqId = ++snapshotReqSeq;
  isBusy = true;
  try {
    const active = snapshot?.active ?? null;
    if (active && shouldAutoSyncSwarm(active)) {
      const args: Record<string, string> = { assignment_id: active.assignment.id };
      if (active.swarm_link?.conversation_id) {
        args.conversation_id = active.swarm_link.conversation_id;
      }
      const res = await callDeskTool('slp_ui_sync_swarm', args);
      if (reqId !== snapshotReqSeq) return;
      const toolErr = extractToolError(res);
      if (toolErr) {
        setStatus(`Swarm sync failed: ${toolErr}`, true);
        return;
      }
      const sc = (res as { structuredContent?: Snapshot }).structuredContent;
      if (sc) applySnapshot(sc);
      return;
    }

    const res = await callDeskTool(
      'slp_ui_snapshot',
      selectedAssignmentId ? { assignment_id: selectedAssignmentId } : {}
    );
    if (reqId !== snapshotReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      setStatus(`Reload failed: ${toolErr}`, true);
      return;
    }
    const sc = (res as { structuredContent?: Snapshot }).structuredContent;
    if (sc) {
      applySnapshot(sc);
      if (shouldAutoSyncSwarm(sc.active ?? null)) {
        const nextActive = sc.active!;
        const args: Record<string, string> = {
          assignment_id: nextActive.assignment.id,
        };
        if (nextActive.swarm_link?.conversation_id) {
          args.conversation_id = nextActive.swarm_link.conversation_id;
        }
        const syncRes = await callDeskTool('slp_ui_sync_swarm', args);
        if (reqId !== snapshotReqSeq) return;
        const syncErr = extractToolError(syncRes);
        if (syncErr) {
          setStatus(`Swarm sync failed: ${syncErr}`, true);
          return;
        }
        const syncedSc = (syncRes as { structuredContent?: Snapshot })
          .structuredContent;
        if (syncedSc) applySnapshot(syncedSc);
      }
    }
  } catch (err) {
    if (reqId !== snapshotReqSeq) return;
    setStatus(
      `Live poll failed: ${err instanceof Error ? err.message : String(err)}`,
      true
    );
  } finally {
    if (reqId === snapshotReqSeq) {
      isBusy = false;
      preserveFocus(() => render());
    }
  }
}

async function reloadSnapshot(
  assignmentId?: string | null,
  silent = false
): Promise<void> {
  if (!getCaps().serverTools) return;
  if (silent && isBusy) return;
  const reqId = ++snapshotReqSeq;
  isBusy = true;
  if (!silent) render();
  try {
    const res = await callDeskTool(
      'slp_ui_snapshot',
      assignmentId ? { assignment_id: assignmentId } : {}
    );
    if (reqId !== snapshotReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      setStatus(`Reload failed: ${toolErr}`, true);
      return;
    }
    const sc = (res as { structuredContent?: Snapshot }).structuredContent;
    if (sc) applySnapshot(sc);
    if (!silent) setStatus('', false);
  } catch (err) {
    if (reqId !== snapshotReqSeq) return;
    setStatus(
      `Reload failed: ${err instanceof Error ? err.message : String(err)}`,
      true
    );
  } finally {
    if (reqId === snapshotReqSeq) {
      isBusy = false;
      if (silent) {
        preserveFocus(() => render());
      } else {
        render();
      }
    }
  }
}

async function updateStatus(
  status: AssignmentStatus,
  targetAssignmentId?: string
): Promise<void> {
  if (!getCaps().serverTools) return;
  const id = targetAssignmentId ?? snapshot?.active?.assignment.id;
  if (!id) return;
  const prevTab = activeTab;
  const reqId = ++snapshotReqSeq;
  isBusy = true;
  render();
  try {
    const res = await callDeskTool('slp_ui_set_status', {
      assignment_id: id,
      status,
    });
    if (reqId !== snapshotReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      setStatus(`Status update failed: ${toolErr}`, true);
      return;
    }
    const sc = (res as { structuredContent?: Snapshot }).structuredContent;
    if (sc) applySnapshot(sc);
    if (targetAssignmentId && prevTab === 'decks') {
      activeTab = 'decks';
    }
    setTransientStatus(`Deck ${truncate(id, 18)} set to ${status}.`, false, 2800);
  } catch (err) {
    if (reqId !== snapshotReqSeq) return;
    setStatus(
      `Status update failed: ${err instanceof Error ? err.message : String(err)}`,
      true
    );
  } finally {
    if (reqId === snapshotReqSeq) {
      isBusy = false;
      render();
    }
  }
}

async function syncSwarmBoard(): Promise<void> {
  if (!snapshot?.active || !getCaps().serverTools) return;
  const assignmentId = snapshot.active.assignment.id;
  const conversationId = snapshot.active.swarm_link?.conversation_id;
  const reqId = ++snapshotReqSeq;
  isBusy = true;
  render();
  try {
    const args: Record<string, string> = { assignment_id: assignmentId };
    if (conversationId) args.conversation_id = conversationId;
    const res = await callDeskTool('slp_ui_sync_swarm', args);
    if (reqId !== snapshotReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      setStatus(`Swarm sync failed: ${toolErr}`, true);
      return;
    }
    const sc = (res as { structuredContent?: Snapshot }).structuredContent;
    if (sc) applySnapshot(sc);
    const link = sc?.active?.swarm_link;
    if (link) {
      setTransientStatus(
        `Synced swarm board through #${link.last_imported_seq} (${link.done_count} done, ${link.screenshot_count} shots).`,
        false,
        3000
      );
    } else {
      setTransientStatus('Swarm board synced.', false);
    }
  } catch (err) {
    if (reqId !== snapshotReqSeq) return;
    setStatus(
      `Swarm sync failed: ${err instanceof Error ? err.message : String(err)}`,
      true
    );
  } finally {
    if (reqId === snapshotReqSeq) {
      isBusy = false;
      render();
    }
  }
}

async function submitManualCheck(
  acKey: string,
  verdictOverride?: ManualVerdict,
  notesOverride?: string
): Promise<void> {
  if (!snapshot?.active || !getCaps().serverTools) return;
  const active = snapshot.active;
  const checks = getProjectedManualChecks(active);
  const existing = checks.find((c) => c.ac_key === acKey);
  const verdict: ManualVerdict = verdictOverride ?? existing?.verdict ?? 'PENDING';
  const notes =
    notesOverride !== undefined
      ? notesOverride
      : frNoteDrafts.has(acKey)
        ? frNoteDrafts.get(acKey)!
        : existing?.notes ?? '';
  const reqId = ++snapshotReqSeq;
  isBusy = true;
  render();
  try {
    const res = await callDeskTool('slp_ui_manual_check', {
      assignment_id: active.assignment.id,
      ac_key: acKey,
      label: existing?.label ?? acKey,
      verdict,
      notes,
    });
    if (reqId !== snapshotReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      setStatus(`Manual check update failed: ${toolErr}`, true);
      return;
    }
    const sc = (res as { structuredContent?: Snapshot }).structuredContent;
    frNoteDrafts.delete(acKey);
    if (sc) applySnapshot(sc);
    frSelectedAcKey = acKey;
    setTransientStatus(`Saved ${acKey}: ${verdict}.`, false, 2400);
  } catch (err) {
    if (reqId !== snapshotReqSeq) return;
    setStatus(
      `Manual check update failed: ${err instanceof Error ? err.message : String(err)}`,
      true
    );
  } finally {
    if (reqId === snapshotReqSeq) {
      isBusy = false;
      render();
    }
  }
}

async function submitFinalVerdict(decision: FinalDecision): Promise<void> {
  if (!snapshot?.active || !getCaps().serverTools) return;
  const active = snapshot.active;
  const reqId = ++snapshotReqSeq;
  isBusy = true;
  render();
  try {
    const res = await callDeskTool('slp_ui_final_verdict', {
      assignment_id: active.assignment.id,
      decision,
    });
    if (reqId !== snapshotReqSeq) return;
    const toolErr = extractToolError(res);
    if (toolErr) {
      setStatus(`Final verdict failed: ${toolErr}`, true);
      return;
    }
    const sc = (res as { structuredContent?: Snapshot }).structuredContent;
    if (sc) applySnapshot(sc);
    setTransientStatus(`Final verdict recorded: ${decision}.`, false, 3000);
  } catch (err) {
    if (reqId !== snapshotReqSeq) return;
    setStatus(
      `Final verdict failed: ${err instanceof Error ? err.message : String(err)}`,
      true
    );
  } finally {
    if (reqId === snapshotReqSeq) {
      isBusy = false;
      render();
    }
  }
}

function stepLightbox(delta: 1 | -1): void {
  if (!lightboxMediaId || lastLightboxImageIds.length <= 1) return;
  const idx = lastLightboxImageIds.indexOf(lightboxMediaId);
  if (idx === -1) return;
  const nextIdx = (idx + delta + lastLightboxImageIds.length) % lastLightboxImageIds.length;
  lightboxMediaId = lastLightboxImageIds[nextIdx];
  lightboxViewMode = 'scroll';
  lightboxZoom = null;
  savedLightboxScroll = { top: 0, left: 0 };
  render();
}

async function sendResumeMessage(targetNew: boolean): Promise<void> {
  if (!snapshot?.active || !getCaps().message) return;
  const id = snapshot.active.assignment.id;
  const text = `/slp-resume assignment_id=${id}`;
  try {
    const res = await app.sendMessage({
      role: 'user',
      content: [{ type: 'text', text }],
      ...(targetNew
        ? { _meta: { 'com.google.antigravity/message': { target: 'new' } } }
        : {}),
    });
    if ((res as { isError?: boolean } | undefined)?.isError) {
      const msgErr = extractToolError(res) ?? 'host rejected message';
      setStatus(`Send failed: ${msgErr}`, true);
    } else {
      setStatus(
        targetNew
          ? `Started a new Lead chat to resume ${id}.`
          : `Sent resume command for ${id} to this chat.`,
        false
      );
    }
  } catch (err) {
    setStatus(
      `Send failed: ${err instanceof Error ? err.message : String(err)}`,
      true
    );
  }
  render();
}

function captureDraftFromForm(form: HTMLFormElement): void {
  const val = (name: string) =>
    (
      form.elements.namedItem(name) as
        | HTMLInputElement
        | HTMLTextAreaElement
        | HTMLSelectElement
        | null
    )?.value ?? '';
  const reqFrEl = form.elements.namedItem(
    'require_final_review'
  ) as HTMLInputElement | null;
  newDraft = {
    title: val('title'),
    objective: val('objective'),
    workspace_path: val('workspace_path'),
    pattern: (val('pattern') || 'network') as AssignmentPattern,
    constraints: val('constraints'),
    acceptance_criteria: val('acceptance_criteria'),
    unknowns: val('unknowns'),
    require_final_review: Boolean(reqFrEl?.checked),
  };
}

async function submitNewAssignment(form: HTMLFormElement): Promise<void> {
  if (!getCaps().serverTools) {
    modalError = 'Server tools capability is unavailable.';
    render();
    return;
  }
  captureDraftFromForm(form);
  const title = newDraft.title.trim();
  const objective = newDraft.objective.trim();
  if (!title || !objective) {
    modalError = 'Title and Objective are required.';
    render();
    return;
  }

  isSubmittingModal = true;
  modalError = '';
  render();
  try {
    const res = await callDeskTool('slp_ui_create_assignment', {
      title,
      objective,
      workspace_path: newDraft.workspace_path.trim(),
      pattern: newDraft.pattern,
      constraints: parseLines(newDraft.constraints),
      acceptance_criteria: parseLines(newDraft.acceptance_criteria),
      unknowns: parseLines(newDraft.unknowns),
      require_final_review: newDraft.require_final_review,
    });
    const toolErr = extractToolError(res);
    if (toolErr) {
      modalError = toolErr;
      return;
    }

    const sc = (res as { structuredContent?: Snapshot }).structuredContent;
    if (sc && Array.isArray(sc.assignments)) {
      snapshotReqSeq++;
      isBusy = false;
      applySnapshot(sc);
      setTransientStatus(`Created deck ${sc.active?.assignment.id ?? ''}.`, false, 3000);
    } else {
      await reloadSnapshot();
      setTransientStatus(`Created deck "${title}".`, false, 3000);
    }

    showNewModal = false;
    modalError = '';
    newDraft = EMPTY_DRAFT();
    activeTab = getFirstEnabledTab(snapshot);
  } catch (err) {
    modalError = err instanceof Error ? err.message : String(err);
  } finally {
    isSubmittingModal = false;
    render();
  }
}

function renderLoadingSkeleton(): string {
  return `
    <div class="page-pad" aria-busy="true" aria-label="Loading assignment">
      <div class="stack gap-md">
        <div class="skeleton skeleton-bar"></div>
        <div class="stack gap-sm">
          <div class="skeleton skeleton-h"></div>
          <div class="skeleton skeleton-line"></div>
          <div class="skeleton skeleton-line-short"></div>
        </div>
      </div>
    </div>
  `;
}

function renderSidebar(
  assignments: AssignmentSummary[],
  active: SnapshotActive | null,
  caps: HostCaps
): string {
  const enabledModules = getEnabledModules(snapshot);

  return `
    <aside class="sidebar" aria-label="Navigation">
      <div class="sb-top">
        <span class="brand">
          <span class="brand-mark" aria-hidden="true">${iconBrandMark()}</span>
          <span>Agentic Dashboard</span>
        </span>
        <div class="sb-top-actions">
          ${
            caps.serverTools
              ? `<button type="button" class="ghost-btn" data-action="open-new-modal" aria-label="New deck" title="New deck (n)">${iconPlus()}<span>New</span></button>`
              : ''
          }
          <button type="button" class="icon-btn sb-mobile-close" data-action="close-mobile-sidebar" aria-label="Close sidebar" title="Close sidebar (Esc)">${iconClose()}</button>
        </div>
      </div>

      <div class="sb-scroll">
        <div class="sb-group">
          <button type="button" class="sb-item${activeTab === 'decks' ? ' is-active' : ''}" data-tab="decks">
            ${iconGrid()}
            <span class="sb-item-label">All Decks</span>
            <span class="sb-count">${assignments.length}</span>
          </button>
        </div>

        ${
          active
            ? enabledModules
                .filter((mod) => mod.navItems.length > 0)
                .map(
                  (mod) => `<div class="sb-group">
                    <div class="sb-group-label">${esc(mod.label)}</div>
                    ${mod.navItems
                      .map((item) => {
                        const badge = item.badge ? item.badge(active) : null;
                        return `<button type="button" class="sb-item${activeTab === item.tab ? ' is-active' : ''}" data-tab="${item.tab}">
                          ${item.icon()}
                          <span class="sb-item-label">${esc(item.label)}</span>
                          ${badge !== null && badge !== undefined ? `<span class="sb-count">${esc(String(badge))}</span>` : ''}
                        </button>`;
                      })
                      .join('')}
                  </div>`
                )
                .join('')
            : ''
        }

        ${
          assignments.length > 0
            ? (() => {
                const groups = groupDecksByWorkspace(assignments);
                return `<div class="sb-group">
                  <div class="sb-group-label">Projects</div>
                  ${groups
                    .map((g) => {
                      const containsSelected = g.decks.some(
                        (d) => d.id === selectedAssignmentId
                      );
                      const isOpen = isWorkspaceOpen(g.key, groups.length, containsSelected);
                      const showAll =
                        sidebarWsExpandedAll.has(g.key) ||
                        g.decks.length <= SIDEBAR_WS_PREVIEW;
                      let visibleDecks = showAll
                        ? g.decks
                        : g.decks.slice(0, SIDEBAR_WS_PREVIEW);
                      if (!showAll && selectedAssignmentId) {
                        const selIdx = g.decks.findIndex(
                          (d) => d.id === selectedAssignmentId
                        );
                        if (selIdx >= SIDEBAR_WS_PREVIEW) {
                          visibleDecks = [...visibleDecks, g.decks[selIdx]];
                        }
                      }
                      const hiddenCount = g.decks.length - visibleDecks.length;
                      return `<div class="sb-ws">
                        <button type="button" class="sb-ws-toggle${isOpen ? ' is-open' : ''}" data-toggle-ws="${esc(g.key)}" aria-expanded="${isOpen ? 'true' : 'false'}" title="${esc(g.fullPath || 'Unassigned workspace')}">
                          ${iconChevronRight()}
                          <span class="sb-ws-label">${esc(g.label)}</span>
                          <span class="sb-count">${g.decks.length}</span>
                        </button>
                        ${
                          isOpen
                            ? `<div class="sb-ws-list">
                                 ${visibleDecks
                                   .map((d) => {
                                     const { accepted, total } = getDeckTaskCounts(d);
                                     const isCurrent =
                                       d.id === selectedAssignmentId && activeTab !== 'decks';
                                     return `<button type="button" class="sb-item sb-ws-deck${isCurrent ? ' is-active' : ''}" data-select-deck="${esc(d.id)}" title="${esc(d.title)}">
                                               <span class="dot dot-${safeSlug(d.status)}" aria-hidden="true"></span>
                                               <span class="sb-item-label">${esc(truncate(d.title, 26))}</span>
                                               <span class="sb-count">${accepted}/${total}</span>
                                             </button>`;
                                   })
                                   .join('')}
                                 ${
                                   g.decks.length > SIDEBAR_WS_PREVIEW
                                     ? `<button type="button" class="sb-ws-more" data-toggle-ws-more="${esc(g.key)}">${showAll ? 'Show less' : `Show ${hiddenCount} more`}</button>`
                                     : ''
                                 }
                               </div>`
                            : ''
                        }
                      </div>`;
                    })
                    .join('')}
                </div>`;
              })()
            : ''
        }
      </div>

      <div class="sb-footer">
        ${
          caps.serverTools
            ? `<button type="button" class="ghost-btn${liveRefresh ? ' is-active' : ''}" data-action="toggle-live" aria-pressed="${liveRefresh ? 'true' : 'false'}">
                 ${iconPulse()}
                 <span>${liveRefresh ? 'Live 5s' : 'Live'}</span>
               </button>`
            : '<span></span>'
        }
        <div class="row gap-xs">
          ${
            isStandaloneWeb
              ? `<button type="button" class="icon-btn" data-action="toggle-theme" aria-label="Switch to ${standaloneTheme === 'dark' ? 'light' : 'dark'} theme" title="Toggle theme">${standaloneTheme === 'dark' ? iconSun() : iconMoon()}</button>`
              : ''
          }
          <button type="button" class="icon-btn" data-action="toggle-shortcuts" aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)" aria-pressed="${showShortcutsModal ? 'true' : 'false'}">${iconKeyboard()}</button>
        </div>
      </div>
    </aside>
  `;
}

function renderTopbar(active: SnapshotActive | null, caps: HostCaps): string {
  const viewLabel = getTabLabel(activeTab);
  const homeTab = isTabEnabled('overview', snapshot) ? 'overview' : getFirstEnabledTab(snapshot);

  let crumbHtml = '';
  if (activeTab === 'decks') {
    crumbHtml = '<strong>All Decks</strong>';
  } else if (active) {
    crumbHtml = `<span class="crumb-prefix"><button type="button" class="crumb-link" data-tab="decks">Decks</button> / <button type="button" class="crumb-link" data-tab="${homeTab}">${esc(truncate(active.assignment.title, 28))}</button> / </span><strong>${esc(viewLabel)}</strong>`;
  } else {
    crumbHtml = `<strong>${esc(viewLabel)}</strong>`;
  }

  const sidebarOpen = isMobileViewport() ? mobileSidebarOpen : !sidebarCollapsed;

  return `
    <header class="topbar">
      <div class="topbar-left">
        <button type="button" class="icon-btn" data-action="toggle-sidebar" aria-label="Toggle sidebar" aria-expanded="${sidebarOpen ? 'true' : 'false'}" title="Toggle sidebar ([)">${iconSidebar()}</button>
        <div class="crumb">${crumbHtml}</div>
      </div>
      <div class="topbar-right">
        ${
          activeTab !== 'decks' && active?.swarm_link && caps.serverTools
            ? `<button type="button" class="ghost-btn is-bordered" data-action="sync-swarm" ${isBusy ? 'disabled' : ''}>${iconRefresh()}<span>Sync #${active.swarm_link.board_head}</span></button>`
            : ''
        }
        ${
          caps.serverTools
            ? `<button type="button" class="ghost-btn" data-action="reload" ${isBusy ? 'disabled' : ''}>${iconRefresh()}<span>${isBusy ? 'Loading…' : 'Reload'}</span></button>`
            : ''
        }
        ${
          !isStandaloneWeb && snapshot?.web_url
            ? `<button type="button" class="ghost-btn" data-action="open-browser" title="Open fullscreen in browser">${iconExternalLink()}<span>Browser</span></button>`
            : ''
        }
        ${
          activeTab !== 'decks' && caps.message && active
            ? `<button type="button" class="ghost-btn is-primary" data-action="resume-here">Resume</button>`
            : ''
        }
      </div>
    </header>
  `;
}

function render(): void {
  const root = document.getElementById('app');
  if (!root) return;

  captureDetailStates(root);
  const prevSbScrollTop = root.querySelector<HTMLElement>('.sb-scroll')?.scrollTop ?? 0;
  if (lightboxMediaId && lightboxMediaId === lastRenderedLightboxMediaId) {
    const prevFrame = root.querySelector<HTMLElement>('#fr-lightbox-frame');
    if (prevFrame) {
      savedLightboxScroll = { top: prevFrame.scrollTop, left: prevFrame.scrollLeft };
    }
  } else {
    savedLightboxScroll = { top: 0, left: 0 };
  }

  const caps = getCaps();
  const assignments = snapshot?.assignments ?? [];
  const active = snapshot?.active ?? null;

  let graphEdgesForHover: ReturnType<typeof renderGraph>['visibleEdges'] = [];
  let viewContent = '';

  if (!snapshot) {
    lastVisibleDeckIds = [];
    lastVisibleBoardIds = [];
    lastActiveBoardItemId = null;
    lastVisibleTaskIds = [];
    lastActiveTaskId = null;
    lastVisibleNodeIds = [];
    lastActiveNodeId = null;
    lastVisibleReviewIds = [];
    lastVisibleObsIds = [];
    viewContent = statusIsError
      ? `<div class="page-pad">
           <div class="empty">
             ${iconAlert()}
             <p class="empty-title">Unable to load snapshot</p>
             <p class="empty-copy">${esc(statusMessage || 'Check the server connection and try again.')}</p>
             ${caps.serverTools ? '<button type="button" class="ghost-btn is-primary" data-action="reload">Retry</button>' : ''}
           </div>
         </div>`
      : renderLoadingSkeleton();
  } else if (activeTab === 'decks') {
    const decksResult = renderAllDecks(
      assignments,
      {
        statusFilter: deckStatusFilter,
        searchQuery: deckSearchQuery,
        selectedDeckRowId,
        isBusy,
      },
      caps
    );
    viewContent = decksResult.html;
    lastVisibleDeckIds = decksResult.visibleDeckIds;
  } else if (!active) {
    lastVisibleBoardIds = [];
    lastActiveBoardItemId = null;
    lastVisibleTaskIds = [];
    lastActiveTaskId = null;
    lastVisibleNodeIds = [];
    lastActiveNodeId = null;
    lastVisibleReviewIds = [];
    lastVisibleObsIds = [];
    viewContent = `<div class="page-pad">
      <div class="empty">
        ${iconInbox()}
        <p class="empty-title">No SLP decks yet</p>
        <p class="empty-copy">${
          caps.serverTools
            ? 'Create a deck to track scoped tasks, evidence, and graph provenance.'
            : 'Use <code>/slp</code> or call <code>slp_assignment_create</code> to start one.'
        }</p>
        ${caps.serverTools ? `<button type="button" class="ghost-btn is-primary" data-action="open-new-modal">${iconPlus()}<span>New Deck</span></button>` : ''}
      </div>
    </div>`;
  } else if (activeTab === 'final-review') {
    const frResult = renderFinalReview(
      active,
      {
        filter: frFilter,
        selectedAcKey: frSelectedAcKey,
        noteDrafts: frNoteDrafts,
        lightboxMediaId,
        isBusy,
        isStandaloneWeb,
        slpEnabled: isTabEnabled('reviews', snapshot),
      },
      caps,
      isDetailOpen
    );
    viewContent = frResult.html;
    lastVisibleFrAcKeys = frResult.visibleAcKeys;
    lastActiveFrAcKey = frResult.activeAcKey;
    lastLightboxImageIds = frResult.lightboxImageIds;
  } else if (activeTab === 'overview') {
    viewContent = renderOverview(active, caps, isBusy, isDetailOpen);
  } else if (activeTab === 'board') {
    const boardResult = renderBoard(
      active,
      {
        filter: boardFilter,
        searchQuery: boardSearchQuery,
        selectedItemId: selectedBoardItemId,
        isBusy,
        liveRefresh,
      },
      caps,
      isDetailOpen
    );
    viewContent = boardResult.html;
    lastVisibleBoardIds = boardResult.visibleItemIds;
    lastActiveBoardItemId = boardResult.activeItemId;
  } else if (activeTab === 'dag') {
    const dagResult = renderDag(active, selectedTaskId, isDetailOpen, {
      zoom: dagZoom,
      viewport: dagViewport,
      expanded: dagExpanded,
    });
    viewContent = dagResult.html;
    lastVisibleTaskIds = dagResult.visibleTaskIds;
    lastActiveTaskId = dagResult.activeTaskId;
    dagBaseW = dagResult.baseW;
    dagBaseH = dagResult.baseH;
  } else if (activeTab === 'graph') {
    const graphResult = renderGraph(
      active,
      {
        nodeTypeFilter,
        searchQuery: graphSearchQuery,
        showSuperseded,
        groupSwarmPosts,
        inspectorOpen: graphInspectorOpen,
        selectedNodeId,
        zoom: graphZoom,
        viewport: graphViewport,
      },
      isDetailOpen
    );
    viewContent = graphResult.html;
    graphEdgesForHover = graphResult.visibleEdges;
    lastVisibleNodeIds = graphResult.visibleNodeIds;
    lastActiveNodeId = graphResult.activeNodeId;
    graphBaseW = graphResult.baseW;
    graphBaseH = graphResult.baseH;
  } else {
    const reviewsResult = renderReviews(
      active,
      obsFilter,
      obsSearchQuery,
      isDetailOpen,
      selectedReviewId,
      selectedObsId
    );
    viewContent = reviewsResult.html;
    lastVisibleReviewIds = reviewsResult.visibleReviewIds;
    lastVisibleObsIds = reviewsResult.visibleObsIds;
  }

  const mobile = isMobileViewport();
  const shellClasses = [
    'app-shell',
    !mobile && sidebarCollapsed ? 'sidebar-collapsed' : '',
    mobile && mobileSidebarOpen ? 'mobile-open' : '',
  ]
    .filter(Boolean)
    .join(' ');

  const statusBanner =
    statusMessage && snapshot
      ? `<div class="${statusIsError ? 'alert-danger row between gap-xs' : 'status-bar'} small" role="${statusIsError ? 'alert' : 'status'}">
           <span class="row gap-xs">${statusIsError ? iconAlert() : ''}<span>${esc(statusMessage)}</span></span>
           <button type="button" class="icon-btn" data-action="dismiss-status" aria-label="Dismiss">${iconClose()}</button>
         </div>`
      : '';

  root.innerHTML = `
    <div class="${shellClasses}">
      <div class="mobile-backdrop" data-action="close-mobile-sidebar" aria-hidden="true"></div>
      ${renderSidebar(assignments, active, caps)}
      <div class="main-col">
        ${renderTopbar(active, caps)}
        ${statusBanner}
        <main class="workspace-body">${viewContent}</main>
      </div>
      ${renderMediaLightbox(active, lightboxMediaId, lightboxViewMode, lightboxZoom)}
      ${renderNewAssignmentModal({
        show: showNewModal,
        draft: newDraft,
        error: modalError,
        isSubmitting: isSubmittingModal,
      })}
      ${renderShortcutsModal(showShortcutsModal)}
    </div>
  `;

  bindEvents(root, graphEdgesForHover);

  const nextSbScroll = root.querySelector<HTMLElement>('.sb-scroll');
  if (nextSbScroll && prevSbScrollTop > 0) {
    nextSbScroll.scrollTop = prevSbScrollTop;
  }
  lastRenderedLightboxMediaId = lightboxMediaId;
  if (lightboxMediaId) {
    const nextFrame = root.querySelector<HTMLElement>('#fr-lightbox-frame');
    if (nextFrame) {
      nextFrame.scrollTop = savedLightboxScroll.top;
      nextFrame.scrollLeft = savedLightboxScroll.left;
    }
  }
}

function bindEvents(
  root: HTMLElement,
  graphEdgesForHover: ReturnType<typeof renderGraph>['visibleEdges']
): void {
  root.querySelectorAll<HTMLButtonElement>('[data-tab]').forEach((btn) => {
    btn.onclick = () => {
      const target = btn.dataset.tab as TabId | undefined;
      if (!target) return;
      activeTab = target;
      mobileSidebarOpen = false;
      render();
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-select-deck]').forEach((btn) => {
    btn.onclick = () => {
      const id = btn.dataset.selectDeck;
      if (!id) return;
      openDeck(id);
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-toggle-ws]').forEach((btn) => {
    btn.onclick = () => {
      const wsKey = btn.dataset.toggleWs;
      if (!wsKey) return;
      const groups = groupDecksByWorkspace(snapshot?.assignments ?? []);
      const grp = groups.find((g) => g.key === wsKey);
      const containsSelected = Boolean(
        grp?.decks.some((d) => d.id === selectedAssignmentId)
      );
      const cur = isWorkspaceOpen(wsKey, groups.length, containsSelected);
      const nextOpen = !cur;
      sidebarWsOpenOverride.set(wsKey, nextOpen);
      render();
      persistUiPreferences({ sidebar_ws_open: { [wsKey]: nextOpen } });
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-toggle-ws-more]').forEach((btn) => {
    btn.onclick = () => {
      const wsKey = btn.dataset.toggleWsMore;
      if (!wsKey) return;
      if (sidebarWsExpandedAll.has(wsKey)) sidebarWsExpandedAll.delete(wsKey);
      else sidebarWsExpandedAll.add(wsKey);
      render();
      persistUiPreferences({
        sidebar_ws_expanded_all: Array.from(sidebarWsExpandedAll),
      });
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-open-deck]').forEach((btn) => {
    btn.onclick = () => {
      const id = btn.dataset.openDeck;
      if (!id) return;
      openDeck(id);
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-deck-filter]').forEach((btn) => {
    btn.onclick = () => {
      deckStatusFilter = (btn.dataset.deckFilter ?? 'ALL') as 'ALL' | AssignmentStatus;
      render();
    };
  });

  const deckSearch = document.getElementById('deck-search') as HTMLInputElement | null;
  if (deckSearch) {
    deckSearch.addEventListener('input', () => {
      deckSearchQuery = deckSearch.value;
      preserveFocus(() => render());
    });
  }

  root.querySelector<HTMLButtonElement>('[data-action="clear-deck-filters"]')?.addEventListener(
    'click',
    () => {
      deckStatusFilter = 'ALL';
      deckSearchQuery = '';
      render();
    }
  );

  root.querySelectorAll<HTMLButtonElement>('[data-deck-status]').forEach((btn) => {
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const deckId = btn.dataset.deckId;
      const nextStatus = btn.dataset.deckStatus as AssignmentStatus | undefined;
      if (!deckId || !nextStatus) return;
      void updateStatus(nextStatus, deckId);
    });
  });

  // Live Board controls
  root.querySelectorAll<HTMLButtonElement>('[data-board-filter]').forEach((btn) => {
    btn.onclick = () => {
      boardFilter = (btn.dataset.boardFilter ?? 'all') as BoardFilter;
      render();
    };
  });

  const boardSearch = document.getElementById('board-search') as HTMLInputElement | null;
  if (boardSearch) {
    boardSearch.addEventListener('input', () => {
      boardSearchQuery = boardSearch.value;
      preserveFocus(() => render());
    });
  }

  root.querySelectorAll<Element>('[data-board-item]').forEach((el) => {
    const itemId = (el as HTMLElement).dataset.boardItem;
    if (!itemId) return;
    const activate = () => {
      selectedBoardItemId = itemId;
      render();
      scrollMatchingByData('boardItem', ['.flat-row[data-board-item]', '[data-board-item]'], itemId);
    };
    el.addEventListener('click', activate);
    if (el.tagName !== 'BUTTON') {
      el.addEventListener('keydown', (ev) => {
        const key = (ev as KeyboardEvent).key;
        if (key === 'Enter' || key === ' ') {
          ev.preventDefault();
          activate();
        }
      });
    }
  });

  root.querySelectorAll<HTMLButtonElement>('[data-jump-task]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const taskId = btn.dataset.jumpTask;
      if (!taskId) return;
      selectedTaskId = taskId;
      const key = `task:${taskId}`;
      seenDetailKeys.add(key);
      openDetailKeys.add(key);
      activeTab = 'dag';
      render();
      scrollMatchingByData('taskId', ['.flat-row[data-task-id]', '[data-task-id]'], taskId);
    });
  });

  root.querySelectorAll<HTMLButtonElement>('[data-jump-tab]').forEach((btn) => {
    btn.onclick = () => {
      const target = btn.dataset.jumpTab as TabId | undefined;
      if (!target) return;
      activeTab = target;
      render();
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-attention-tab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const targetTab = btn.dataset.attentionTab as TabId | undefined;
      if (!targetTab) return;
      const taskId = btn.dataset.attentionTask;
      const reviewId = btn.dataset.attentionReview;
      if (targetTab === 'dag' && taskId) {
        selectedTaskId = taskId;
        const key = `task:${taskId}`;
        seenDetailKeys.add(key);
        openDetailKeys.add(key);
      } else if (targetTab === 'reviews' && reviewId) {
        selectedReviewId = reviewId;
        selectedObsId = null;
      }
      activeTab = targetTab;
      render();
    });
  });

  root.querySelector<HTMLButtonElement>('[data-action="toggle-sidebar"]')?.addEventListener(
    'click',
    () => {
      if (isMobileViewport()) {
        mobileSidebarOpen = !mobileSidebarOpen;
      } else {
        sidebarCollapsed = !sidebarCollapsed;
        persistUiPreferences({ sidebar_collapsed: sidebarCollapsed });
      }
      render();
    }
  );

  root.querySelectorAll<HTMLElement>('[data-action="close-mobile-sidebar"]').forEach((el) => {
    el.addEventListener('click', () => {
      mobileSidebarOpen = false;
      render();
    });
  });

  root.querySelector<HTMLButtonElement>('[data-action="toggle-graph-inspector"]')?.addEventListener(
    'click',
    () => {
      graphInspectorOpen = !graphInspectorOpen;
      render();
    }
  );

  root.querySelectorAll<HTMLButtonElement>('[data-action="sync-swarm"]').forEach((btn) => {
    btn.addEventListener('click', () => void syncSwarmBoard());
  });

  root.querySelectorAll<HTMLButtonElement>('[data-copy-text]').forEach((btn) => {
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const text = btn.dataset.copyText ?? '';
      void copyText(text);
    });
  });

  root.querySelectorAll<HTMLButtonElement>('[data-action="reload"]').forEach((btn) => {
    btn.addEventListener('click', () => void reloadSnapshot(selectedAssignmentId));
  });

  root.querySelector<HTMLButtonElement>('[data-action="toggle-live"]')?.addEventListener(
    'click',
    () => {
      liveRefresh = !liveRefresh;
      liveRefreshManualOverride = liveRefresh;
      syncLiveTimer();
      render();
    }
  );

  root.querySelector<HTMLButtonElement>('[data-action="open-browser"]')?.addEventListener(
    'click',
    () => void openInBrowser()
  );

  root.querySelector<HTMLButtonElement>('[data-action="toggle-theme"]')?.addEventListener(
    'click',
    () => {
      standaloneTheme = standaloneTheme === 'dark' ? 'light' : 'dark';
      applyDocumentTheme(standaloneTheme);
      render();
    }
  );

  root.querySelector<HTMLButtonElement>('[data-action="toggle-shortcuts"]')?.addEventListener(
    'click',
    () => {
      showShortcutsModal = !showShortcutsModal;
      render();
    }
  );

  root.querySelectorAll<HTMLButtonElement>('[data-action="close-shortcuts"]').forEach((btn) => {
    btn.onclick = () => {
      showShortcutsModal = false;
      render();
    };
  });

  const shortcutsBackdrop = document.getElementById('shortcuts-backdrop');
  if (shortcutsBackdrop) {
    shortcutsBackdrop.addEventListener('click', (ev) => {
      if (ev.target === shortcutsBackdrop) {
        showShortcutsModal = false;
        render();
      }
    });
  }

  root.querySelectorAll<HTMLButtonElement>('[data-action="open-new-modal"]').forEach((btn) => {
    btn.addEventListener('click', () => openNewModal());
  });

  root.querySelectorAll<HTMLButtonElement>('[data-action="close-new-modal"]').forEach((btn) => {
    btn.onclick = () => {
      if (isSubmittingModal) return;
      showNewModal = false;
      modalError = '';
      render();
    };
  });

  const backdrop = document.getElementById('new-asgn-backdrop');
  if (backdrop) {
    backdrop.addEventListener('click', (ev) => {
      if (ev.target === backdrop && !isSubmittingModal) {
        showNewModal = false;
        modalError = '';
        render();
      }
    });
  }

  const form = document.getElementById('new-assignment-form') as HTMLFormElement | null;
  if (form) {
    form.addEventListener('input', () => captureDraftFromForm(form));
    form.addEventListener('change', () => captureDraftFromForm(form));
    form.addEventListener('submit', (ev) => {
      ev.preventDefault();
      if (isSubmittingModal) return;
      void submitNewAssignment(form);
    });
  }

  root.querySelector<HTMLButtonElement>('[data-action="dismiss-status"]')?.addEventListener(
    'click',
    () => {
      setStatus('', false);
      render();
    }
  );

  root.querySelectorAll<HTMLButtonElement>('[data-action="resume-here"]').forEach((btn) => {
    btn.addEventListener('click', () => void sendResumeMessage(false));
  });

  root.querySelectorAll<HTMLButtonElement>('[data-action="resume-new"]').forEach((btn) => {
    btn.addEventListener('click', () => void sendResumeMessage(true));
  });

  root.querySelectorAll<HTMLButtonElement>('[data-status]').forEach((btn) => {
    btn.onclick = () => void updateStatus(btn.dataset.status as AssignmentStatus);
  });

  root.querySelector<HTMLButtonElement>('[data-action="clear-graph-filters"]')?.addEventListener(
    'click',
    () => {
      nodeTypeFilter = 'ALL';
      graphSearchQuery = '';
      showSuperseded = true;
      graphViewport = null;
      graphZoom = 1;
      render();
    }
  );

  root.querySelector<HTMLButtonElement>('[data-action="clear-obs-filters"]')?.addEventListener(
    'click',
    () => {
      obsFilter = 'all';
      obsSearchQuery = '';
      render();
    }
  );

  // DAG node, row & lock item click selection
  root.querySelectorAll<Element>('[data-task-id]').forEach((el) => {
    const taskId = (el as HTMLElement).dataset.taskId;
    if (!taskId) return;
    const activate = () => {
      selectedTaskId = taskId;
      const key = `task:${taskId}`;
      seenDetailKeys.add(key);
      openDetailKeys.add(key);
      render();
      scrollMatchingByData('taskId', ['.flat-row[data-task-id]', '[data-task-id]'], taskId);
    };
    el.addEventListener('click', activate);
    if (el.tagName !== 'BUTTON') {
      el.addEventListener('keydown', (ev) => {
        const key = (ev as KeyboardEvent).key;
        if (key === 'Enter' || key === ' ') {
          ev.preventDefault();
          activate();
        }
      });
    }
  });

  // DAG zoom & expand controls
  root.querySelector<HTMLButtonElement>('[data-action="toggle-dag-expand"]')?.addEventListener(
    'click',
    () => {
      dagExpanded = !dagExpanded;
      render();
    }
  );

  root.querySelectorAll<HTMLButtonElement>('[data-dag-zoom]').forEach((btn) => {
    btn.onclick = () => {
      const mode = btn.dataset.dagZoom;
      if (mode === 'fit') {
        dagViewport = null;
        dagZoom = 1;
      } else if (mode === '100') {
        const wrap = root.querySelector<HTMLElement>('.dag-canvas-wrap');
        const rect = wrap?.getBoundingClientRect();
        const fitScale =
          rect && rect.width > 0 && rect.height > 0
            ? Math.min(rect.width / dagBaseW, rect.height / dagBaseH)
            : 1;
        const targetZoom = Math.min(25, Math.max(1, fitScale > 0 ? 1 / fitScale : 1));
        const cur = dagViewport ?? { x: 0, y: 0, w: dagBaseW, h: dagBaseH };
        const cx = cur.x + cur.w / 2;
        const cy = cur.y + cur.h / 2;
        const nextW = dagBaseW / targetZoom;
        const nextH = dagBaseH / targetZoom;
        dagViewport = {
          x: cx - nextW / 2,
          y: cy - nextH / 2,
          w: nextW,
          h: nextH,
        };
        dagZoom = targetZoom;
      } else if (mode === 'in' || mode === 'out') {
        const cur = dagViewport ?? { x: 0, y: 0, w: dagBaseW, h: dagBaseH };
        const factor = mode === 'in' ? 1.3 : 1 / 1.3;
        const curZoom = dagBaseW / cur.w;
        const nextZoom = Math.min(25, Math.max(0.08, curZoom * factor));
        const nextW = dagBaseW / nextZoom;
        const nextH = dagBaseH / nextZoom;
        const cx = cur.x + cur.w / 2;
        const cy = cur.y + cur.h / 2;
        dagViewport = {
          x: cx - nextW / 2,
          y: cy - nextH / 2,
          w: nextW,
          h: nextH,
        };
        dagZoom = nextZoom;
      } else {
        dagViewport = null;
        dagZoom = 1;
      }
      render();
    };
  });

  if (activeTab === 'dag') {
    bindDagViewport(root, dagBaseW, dagBaseH, dagViewport, (vp, zoom) => {
      dagViewport = vp;
      dagZoom = zoom;
    });
  }

  // Graph controls
  root.querySelectorAll<HTMLButtonElement>('[data-node-type]').forEach((btn) => {
    btn.onclick = () => {
      nodeTypeFilter = btn.dataset.nodeType ?? 'ALL';
      graphViewport = null;
      graphZoom = 1;
      render();
    };
  });

  const graphSearch = document.getElementById('graph-search') as HTMLInputElement | null;
  if (graphSearch) {
    graphSearch.addEventListener('input', () => {
      graphSearchQuery = graphSearch.value;
      preserveFocus(() => render());
    });
  }

  const supChk = document.getElementById('show-superseded') as HTMLInputElement | null;
  if (supChk) {
    supChk.addEventListener('change', () => {
      showSuperseded = supChk.checked;
      graphViewport = null;
      graphZoom = 1;
      render();
    });
  }

  const groupChk = document.getElementById('group-swarm-posts') as HTMLInputElement | null;
  if (groupChk) {
    groupChk.addEventListener('change', () => {
      groupSwarmPosts = groupChk.checked;
      graphViewport = null;
      graphZoom = 1;
      render();
    });
  }

  root.querySelectorAll<HTMLButtonElement>('[data-zoom]').forEach((btn) => {
    btn.onclick = () => {
      const mode = btn.dataset.zoom;
      if (mode === 'fit') {
        graphViewport = null;
        graphZoom = 1;
      } else if (mode === '100') {
        const cur = graphViewport ?? { x: 0, y: 0, w: graphBaseW, h: graphBaseH };
        const cx = cur.x + cur.w / 2;
        const cy = cur.y + cur.h / 2;
        graphViewport = {
          x: cx - graphBaseW / 2,
          y: cy - graphBaseH / 2,
          w: graphBaseW,
          h: graphBaseH,
        };
        graphZoom = 1;
      } else if (mode === 'in' || mode === 'out') {
        const cur = graphViewport ?? { x: 0, y: 0, w: graphBaseW, h: graphBaseH };
        const factor = mode === 'in' ? 1.3 : 1 / 1.3;
        const nextZoom = Math.min(25, Math.max(0.08, graphZoom * factor));
        const ratio = graphZoom > 0 ? nextZoom / graphZoom : factor;
        const nextW = cur.w / ratio;
        const nextH = cur.h / ratio;
        const cx = cur.x + cur.w / 2;
        const cy = cur.y + cur.h / 2;
        graphViewport = {
          x: cx - nextW / 2,
          y: cy - nextH / 2,
          w: nextW,
          h: nextH,
        };
        graphZoom = nextZoom;
      } else {
        graphViewport = null;
        graphZoom = 1;
      }
      render();
    };
  });

  root.querySelectorAll<Element>('[data-node-id]').forEach((el) => {
    const nodeId = (el as HTMLElement).dataset.nodeId;
    if (!nodeId) return;
    const activate = () => {
      selectedNodeId = nodeId;
      render();
    };
    el.addEventListener('click', activate);
    if (el.tagName !== 'BUTTON') {
      el.addEventListener('keydown', (ev) => {
        const key = (ev as KeyboardEvent).key;
        if (key === 'Enter' || key === ' ') {
          ev.preventDefault();
          activate();
        }
      });
    }
  });

  if (activeTab === 'graph') {
    bindGraphHover(root, graphEdgesForHover);
    bindGraphViewport(root, graphBaseW, graphBaseH, graphViewport, (vp, zoom) => {
      graphViewport = vp;
      graphZoom = zoom;
    });
  }

  // Final Review controls
  root.querySelectorAll<HTMLButtonElement>('[data-fr-filter]').forEach((btn) => {
    btn.onclick = () => {
      frFilter = (btn.dataset.frFilter ?? 'all') as ReviewFilter;
      render();
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-fr-ac]').forEach((btn) => {
    btn.onclick = () => {
      const key = btn.dataset.frAc;
      if (!key) return;
      frSelectedAcKey = key;
      render();
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-fr-verdict]').forEach((btn) => {
    btn.onclick = () => {
      const acKey = btn.dataset.frTarget;
      const verdict = btn.dataset.frVerdict as ManualVerdict | undefined;
      if (!acKey || !verdict) return;
      void submitManualCheck(acKey, verdict);
    };
  });

  const frNote = root.querySelector<HTMLTextAreaElement>('[data-fr-note]');
  if (frNote) {
    const acKey = frNote.dataset.frNote;
    if (acKey) {
      frNote.addEventListener('input', () => {
        frNoteDrafts.set(acKey, frNote.value);
      });
    }
  }

  root.querySelectorAll<HTMLButtonElement>('[data-fr-save-note]').forEach((btn) => {
    btn.onclick = () => {
      const acKey = btn.dataset.frSaveNote;
      if (!acKey) return;
      const ta = root.querySelector<HTMLTextAreaElement>(`[data-fr-note]`);
      const text = ta?.value ?? frNoteDrafts.get(acKey) ?? '';
      void submitManualCheck(acKey, undefined, text);
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-fr-final]').forEach((btn) => {
    btn.onclick = () => {
      const decision = btn.dataset.frFinal as FinalDecision | undefined;
      if (!decision) return;
      void submitFinalVerdict(decision);
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-lightbox-media]').forEach((btn) => {
    btn.onclick = () => {
      const mediaId = btn.dataset.lightboxMedia;
      if (!mediaId) return;
      lightboxMediaId = mediaId;
      lightboxViewMode = 'scroll';
      lightboxZoom = null;
      savedLightboxScroll = { top: 0, left: 0 };
      render();
      document.getElementById('fr-lightbox-frame')?.focus({ preventScroll: true });
    };
  });

  const lightboxFrame = document.getElementById('fr-lightbox-frame');
  if (lightboxFrame) {
    const lbImg = lightboxFrame.querySelector<HTMLImageElement>('img.fr-lightbox-img');
    const zoomLabelEl = document.getElementById('fr-lightbox-zoom-label');

    const syncZoomReadout = () => {
      if (!zoomLabelEl || !lbImg || lbImg.naturalWidth <= 0) return;
      const renderedW = lbImg.getBoundingClientRect().width;
      if (renderedW <= 0) return;
      zoomLabelEl.textContent = `${Math.round((renderedW / lbImg.naturalWidth) * 100)}%`;
    };

    const syncModeButtons = () => {
      root.querySelectorAll<HTMLButtonElement>('[data-lightbox-mode]').forEach((b) => {
        const active = b.dataset.lightboxMode === lightboxViewMode;
        b.classList.toggle('is-active', active);
        b.setAttribute('aria-pressed', active ? 'true' : 'false');
      });
    };

    const syncPannable = () => {
      const pannable =
        lightboxFrame.scrollHeight > lightboxFrame.clientHeight + 1 ||
        lightboxFrame.scrollWidth > lightboxFrame.clientWidth + 1;
      lightboxFrame.classList.toggle('is-pannable', pannable);
    };

    const applyZoomAttrs = (zoom: number): boolean => {
      if (!lbImg || lbImg.naturalWidth <= 0 || lbImg.naturalHeight <= 0) return false;
      const natW = lbImg.naturalWidth;
      const natH = lbImg.naturalHeight;
      const minZoomForDim = Math.max(MIN_LIGHTBOX_ZOOM, 16 / Math.min(natW, natH));
      const maxZoomForDim = Math.min(MAX_LIGHTBOX_ZOOM, MAX_LIGHTBOX_DIM / Math.max(natW, natH));
      const clampedZoom = Math.min(maxZoomForDim, Math.max(minZoomForDim, zoom));
      const nextW = Math.max(16, Math.round(natW * clampedZoom));
      const nextH = Math.max(16, Math.round(natH * clampedZoom));
      lightboxZoom = clampedZoom;
      lbImg.classList.remove('is-fit');
      lbImg.classList.add('is-zoomed');
      lbImg.setAttribute('width', String(nextW));
      lbImg.setAttribute('height', String(nextH));
      return true;
    };

    const applyZoomAt = (
      targetZoom: number,
      anchorClientX?: number,
      anchorClientY?: number,
      nextMode: LightboxViewMode = 'custom'
    ) => {
      if (!lbImg || lbImg.naturalWidth <= 0 || lbImg.naturalHeight <= 0) return;
      const frameRect = lightboxFrame.getBoundingClientRect();
      const imgRect = lbImg.getBoundingClientRect();
      const curW = imgRect.width || lbImg.naturalWidth;
      const curH = imgRect.height || lbImg.naturalHeight;
      const ax =
        anchorClientX !== undefined
          ? anchorClientX
          : frameRect.left + lightboxFrame.clientWidth / 2;
      const ay =
        anchorClientY !== undefined
          ? anchorClientY
          : frameRect.top + lightboxFrame.clientHeight / 2;
      const relX = (ax - imgRect.left) / curW;
      const relY = (ay - imgRect.top) / curH;
      const cursorInFrameX = ax - frameRect.left;
      const cursorInFrameY = ay - frameRect.top;

      if (!applyZoomAttrs(targetZoom)) return;
      lightboxViewMode = nextMode;

      const nextW = Number(lbImg.getAttribute('width')) || curW;
      const nextH = Number(lbImg.getAttribute('height')) || curH;
      lightboxFrame.scrollLeft = Math.max(0, relX * nextW - cursorInFrameX);
      lightboxFrame.scrollTop = Math.max(0, relY * nextH - cursorInFrameY);
      savedLightboxScroll = {
        top: lightboxFrame.scrollTop,
        left: lightboxFrame.scrollLeft,
      };
      syncZoomReadout();
      syncModeButtons();
      syncPannable();
    };

    const applyPresetMode = (mode: 'scroll' | 'actual' | 'fit') => {
      if (mode === 'actual') {
        if (!lbImg || lbImg.naturalWidth <= 0) {
          lightboxViewMode = 'actual';
          lightboxZoom = 1;
          syncModeButtons();
          return;
        }
        applyZoomAt(1, undefined, undefined, 'actual');
        return;
      }
      lightboxViewMode = mode;
      lightboxZoom = null;
      if (lbImg) {
        lbImg.removeAttribute('width');
        lbImg.removeAttribute('height');
        lbImg.classList.remove('is-zoomed');
        lbImg.classList.toggle('is-fit', mode === 'fit');
      }
      lightboxFrame.scrollTop = 0;
      lightboxFrame.scrollLeft = 0;
      savedLightboxScroll = { top: 0, left: 0 };
      syncZoomReadout();
      syncModeButtons();
      syncPannable();
    };

    const syncAfterLoad = () => {
      if (lightboxZoom !== null && lbImg && lbImg.naturalWidth > 0) {
        applyZoomAttrs(lightboxZoom);
        lightboxFrame.scrollTop = savedLightboxScroll.top;
        lightboxFrame.scrollLeft = savedLightboxScroll.left;
      }
      syncZoomReadout();
      syncModeButtons();
      syncPannable();
    };

    if (lbImg && lbImg.complete && lbImg.naturalWidth > 0) {
      syncAfterLoad();
    } else if (lbImg) {
      lbImg.addEventListener('load', syncAfterLoad, { once: true });
    } else {
      syncPannable();
    }

    root.querySelectorAll<HTMLButtonElement>('[data-lightbox-mode]').forEach((btn) => {
      btn.onclick = () => {
        const mode = btn.dataset.lightboxMode;
        if (mode !== 'scroll' && mode !== 'actual' && mode !== 'fit') return;
        applyPresetMode(mode);
        lightboxFrame.focus({ preventScroll: true });
      };
    });

    root.querySelectorAll<HTMLButtonElement>('[data-lightbox-zoom]').forEach((btn) => {
      btn.onclick = () => {
        if (!lbImg || lbImg.naturalWidth <= 0) return;
        const dir = btn.dataset.lightboxZoom;
        const curW = lbImg.getBoundingClientRect().width || lbImg.naturalWidth;
        const curZoom = curW / lbImg.naturalWidth;
        const factor = dir === 'in' ? 1.3 : 1 / 1.3;
        applyZoomAt(curZoom * factor);
        lightboxFrame.focus({ preventScroll: true });
      };
    });

    lightboxFrame.addEventListener(
      'wheel',
      (ev) => {
        if (!lbImg || lbImg.naturalWidth <= 0) return;
        ev.preventDefault();
        const curW = lbImg.getBoundingClientRect().width || lbImg.naturalWidth;
        const curZoom = curW / lbImg.naturalWidth;
        const rawFactor = Math.exp(-ev.deltaY * 0.0015);
        const factor = Math.max(0.5, Math.min(2, rawFactor));
        applyZoomAt(curZoom * factor, ev.clientX, ev.clientY, 'custom');
      },
      { passive: false }
    );

    lightboxFrame.addEventListener('dblclick', (ev) => {
      const rect = lightboxFrame.getBoundingClientRect();
      if (
        ev.clientX - rect.left >= lightboxFrame.clientWidth ||
        ev.clientY - rect.top >= lightboxFrame.clientHeight
      ) {
        return;
      }
      if (lightboxViewMode === 'fit') {
        applyZoomAt(1, ev.clientX, ev.clientY, 'actual');
      } else {
        applyPresetMode('fit');
      }
    });

    lightboxFrame.addEventListener('scroll', () => {
      savedLightboxScroll = {
        top: lightboxFrame.scrollTop,
        left: lightboxFrame.scrollLeft,
      };
    });

    let dragging = false;
    let activePointerId: number | null = null;
    let startX = 0;
    let startY = 0;
    let startLeft = 0;
    let startTop = 0;
    lightboxFrame.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0 || !lightboxFrame.classList.contains('is-pannable')) return;
      const rect = lightboxFrame.getBoundingClientRect();
      if (
        ev.clientX - rect.left >= lightboxFrame.clientWidth ||
        ev.clientY - rect.top >= lightboxFrame.clientHeight
      ) {
        return;
      }
      dragging = true;
      activePointerId = ev.pointerId;
      startX = ev.clientX;
      startY = ev.clientY;
      startLeft = lightboxFrame.scrollLeft;
      startTop = lightboxFrame.scrollTop;
      lightboxFrame.classList.add('is-dragging');
      try {
        lightboxFrame.setPointerCapture(ev.pointerId);
      } catch {
        // Ignore if capture fails on synthetic pointer events.
      }
    });
    lightboxFrame.addEventListener('pointermove', (ev) => {
      if (!dragging || ev.pointerId !== activePointerId) return;
      lightboxFrame.scrollLeft = startLeft - (ev.clientX - startX);
      lightboxFrame.scrollTop = startTop - (ev.clientY - startY);
      savedLightboxScroll = {
        top: lightboxFrame.scrollTop,
        left: lightboxFrame.scrollLeft,
      };
    });
    const endDrag = (ev: PointerEvent) => {
      if (!dragging || (activePointerId !== null && ev.pointerId !== activePointerId)) return;
      dragging = false;
      lightboxFrame.classList.remove('is-dragging');
      if (activePointerId !== null) {
        try {
          lightboxFrame.releasePointerCapture(activePointerId);
        } catch {
          // Ignore if already released.
        }
        activePointerId = null;
      }
    };
    lightboxFrame.addEventListener('pointerup', endDrag);
    lightboxFrame.addEventListener('pointercancel', endDrag);
  }

  root.querySelectorAll<HTMLButtonElement>('[data-lightbox-step]').forEach((btn) => {
    btn.onclick = () => {
      const delta = btn.dataset.lightboxStep === '-1' ? -1 : 1;
      stepLightbox(delta);
    };
  });

  root.querySelectorAll<HTMLButtonElement>('[data-action="close-lightbox"]').forEach((btn) => {
    btn.onclick = () => {
      lightboxMediaId = null;
      lightboxViewMode = 'scroll';
      lightboxZoom = null;
      savedLightboxScroll = { top: 0, left: 0 };
      render();
    };
  });

  const lightboxBackdrop = document.getElementById('media-lightbox-backdrop');
  if (lightboxBackdrop) {
    lightboxBackdrop.addEventListener('click', (ev) => {
      if (ev.target === lightboxBackdrop) {
        lightboxMediaId = null;
        lightboxViewMode = 'scroll';
        lightboxZoom = null;
        savedLightboxScroll = { top: 0, left: 0 };
        render();
      }
    });
  }

  // Reviews / Observations controls
  root.querySelectorAll<Element>('[data-review-id]').forEach((el) => {
    const reviewId = (el as HTMLElement).dataset.reviewId;
    if (!reviewId) return;
    const activate = () => {
      selectedReviewId = reviewId;
      selectedObsId = null;
      render();
    };
    el.addEventListener('click', activate);
    if (el.tagName !== 'BUTTON') {
      el.addEventListener('keydown', (ev) => {
        const key = (ev as KeyboardEvent).key;
        if (key === 'Enter' || key === ' ') {
          ev.preventDefault();
          activate();
        }
      });
    }
  });

  root.querySelectorAll<Element>('[data-obs-id]').forEach((el) => {
    const obsId = (el as HTMLElement).dataset.obsId;
    if (!obsId) return;
    const activate = () => {
      selectedObsId = obsId;
      selectedReviewId = null;
      render();
    };
    el.addEventListener('click', activate);
    if (el.tagName !== 'BUTTON') {
      el.addEventListener('keydown', (ev) => {
        const key = (ev as KeyboardEvent).key;
        if (key === 'Enter' || key === ' ') {
          ev.preventDefault();
          activate();
        }
      });
    }
  });

  root.querySelectorAll<HTMLButtonElement>('[data-obs-filter]').forEach((btn) => {
    btn.onclick = () => {
      obsFilter = (btn.dataset.obsFilter ?? 'all') as ObsFilter;
      render();
    };
  });

  const obsSearch = document.getElementById('obs-search') as HTMLInputElement | null;
  if (obsSearch) {
    obsSearch.addEventListener('input', () => {
      obsSearchQuery = obsSearch.value;
      preserveFocus(() => render());
    });
  }
}

document.addEventListener('keydown', (ev) => {
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;

  const target = ev.target as HTMLElement | null;
  const tag = target?.tagName ?? '';
  const isEditable =
    tag === 'INPUT' ||
    tag === 'TEXTAREA' ||
    tag === 'SELECT' ||
    Boolean(target?.isContentEditable);

  if (ev.key === 'Escape') {
    if (lightboxMediaId) {
      ev.preventDefault();
      lightboxMediaId = null;
      lightboxViewMode = 'scroll';
      lightboxZoom = null;
      savedLightboxScroll = { top: 0, left: 0 };
      render();
      return;
    }
    if (showShortcutsModal) {
      ev.preventDefault();
      showShortcutsModal = false;
      render();
      return;
    }
    if (showNewModal && !isSubmittingModal) {
      ev.preventDefault();
      showNewModal = false;
      modalError = '';
      render();
      return;
    }
    if (mobileSidebarOpen) {
      ev.preventDefault();
      mobileSidebarOpen = false;
      render();
      return;
    }
    if (isEditable && target) {
      target.blur();
    }
    return;
  }

  if (lightboxMediaId) {
    if (ev.key === 'ArrowLeft') {
      ev.preventDefault();
      stepLightbox(-1);
    } else if (ev.key === 'ArrowRight') {
      ev.preventDefault();
      stepLightbox(1);
    } else if (ev.key === '+' || ev.key === '=') {
      ev.preventDefault();
      document.querySelector<HTMLButtonElement>('[data-lightbox-zoom="in"]')?.click();
    } else if (ev.key === '-' || ev.key === '_') {
      ev.preventDefault();
      document.querySelector<HTMLButtonElement>('[data-lightbox-zoom="out"]')?.click();
    } else if (ev.key === '0') {
      ev.preventDefault();
      document.querySelector<HTMLButtonElement>('[data-lightbox-mode="fit"]')?.click();
    } else if (ev.key === '1') {
      ev.preventDefault();
      document.querySelector<HTMLButtonElement>('[data-lightbox-mode="actual"]')?.click();
    }
    return;
  }

  if (isEditable || showNewModal) return;

  if (ev.key === '?') {
    ev.preventDefault();
    showShortcutsModal = !showShortcutsModal;
    render();
    return;
  }

  if (showShortcutsModal) return;

  if (ev.key === '0') {
    activeTab = 'decks';
    mobileSidebarOpen = false;
    render();
    return;
  }
  const digitTabMap: Record<string, TabId> = {
    '1': 'board',
    '2': 'overview',
    '3': 'dag',
    '4': 'graph',
    '5': 'reviews',
    '6': 'final-review',
  };
  if (ev.key in digitTabMap) {
    const targetTab = digitTabMap[ev.key];
    if (isTabEnabled(targetTab, snapshot)) {
      activeTab = targetTab;
      mobileSidebarOpen = false;
      render();
    }
    return;
  }

  if (activeTab === 'final-review' && snapshot?.active && getCaps().serverTools && !isBusy) {
    const targetAc = frSelectedAcKey ?? lastActiveFrAcKey;
    if (targetAc && (ev.key === 'p' || ev.key === 'f' || ev.key === 'u')) {
      ev.preventDefault();
      const verdict: ManualVerdict =
        ev.key === 'p' ? 'PASS' : ev.key === 'f' ? 'FAIL' : 'PENDING';
      void submitManualCheck(targetAc, verdict);
      return;
    }
  }

  if (ev.key === '[') {
    ev.preventDefault();
    if (isMobileViewport()) {
      mobileSidebarOpen = !mobileSidebarOpen;
    } else {
      sidebarCollapsed = !sidebarCollapsed;
      persistUiPreferences({ sidebar_collapsed: sidebarCollapsed });
    }
    render();
    return;
  }

  if (ev.key === 'j') {
    ev.preventDefault();
    stepActiveList(1);
    return;
  }
  if (ev.key === 'k') {
    ev.preventDefault();
    stepActiveList(-1);
    return;
  }

  if (ev.key === 'Enter') {
    if (activeTab === 'decks') {
      if (tag === 'BUTTON' || tag === 'A' || tag === 'SUMMARY') return;
      const targetId = selectedDeckRowId ?? lastVisibleDeckIds[0];
      if (targetId) {
        ev.preventDefault();
        openDeck(targetId);
      }
      return;
    }
    if (activeTab === 'overview') return;
    if (tag === 'A' || tag === 'SUMMARY') return;
    const isRowTarget = Boolean(
      target?.matches('[data-board-item], [data-task-id], [data-node-id], [data-review-id], [data-obs-id], [data-fr-ac]')
    );
    if (tag === 'BUTTON' && !isRowTarget) return;
    if (isRowTarget) {
      queueMicrotask(() => {
        focusInspectorPane();
      });
    } else if (focusInspectorPane()) {
      ev.preventDefault();
    }
    return;
  }

  if (ev.key === '/') {
    ev.preventDefault();
    if (activeTab === 'overview' || activeTab === 'dag') {
      activeTab = 'graph';
      render();
    }
    const searchId =
      activeTab === 'decks'
        ? 'deck-search'
        : activeTab === 'board'
          ? 'board-search'
          : activeTab === 'reviews'
            ? 'obs-search'
            : 'graph-search';
    const input = document.getElementById(searchId) as HTMLInputElement | null;
    if (input) {
      input.focus();
      input.select();
    }
    return;
  }

  if (ev.key === 'r') {
    if (getCaps().serverTools && !isBusy) {
      ev.preventDefault();
      void reloadSnapshot(selectedAssignmentId);
    }
    return;
  }

  if (ev.key === 'n') {
    if (getCaps().serverTools) {
      ev.preventDefault();
      openNewModal();
    }
  }
});

window.addEventListener('pagehide', () => {
  clearLiveTimer();
  clearCopyStatusTimer();
});
window.addEventListener('beforeunload', () => {
  clearLiveTimer();
  clearCopyStatusTimer();
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    clearLiveTimer();
  } else if (liveRefresh) {
    syncLiveTimer();
  }
});

// Register handlers BEFORE connect() so no initial host notification is missed.
app.onteardown = async () => {
  liveRefresh = false;
  clearLiveTimer();
  clearCopyStatusTimer();
  return {};
};
app.ontoolinput = () => {
  render();
};
app.ontoolresult = (result) => {
  const toolErr = extractToolError(result);
  if (toolErr) {
    setStatus(`Tool error: ${toolErr}`, true);
    render();
    return;
  }
  const sc = (result as { structuredContent?: Snapshot }).structuredContent;
  applySnapshot(sc);
  render();
};
app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

if (mobileViewportMq) {
  const onViewportChange = () => {
    if (!mobileViewportMq.matches && mobileSidebarOpen) {
      mobileSidebarOpen = false;
      render();
    } else if (snapshot) {
      render();
    }
  };
  if (typeof mobileViewportMq.addEventListener === 'function') {
    mobileViewportMq.addEventListener('change', onViewportChange);
  } else if (typeof mobileViewportMq.addListener === 'function') {
    mobileViewportMq.addListener(onViewportChange);
  }
}

render();

(async () => {
  if (isStandaloneWeb) {
    applyDocumentTheme(standaloneTheme);
    await reloadSnapshot(initialUrlAssignmentId);
    return;
  }

  try {
    await app.connect();
    const ctx = app.getHostContext();
    if (ctx?.theme) applyDocumentTheme(ctx.theme);
    if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
    if (!snapshot) {
      await reloadSnapshot();
    } else {
      if (
        snapshot.active &&
        liveRefreshManualOverride === null &&
        getCaps().serverTools &&
        shouldAutoEnableLive(snapshot.active) &&
        !liveRefresh
      ) {
        liveRefresh = true;
        syncLiveTimer();
      }
      render();
    }
  } catch (err) {
    setStatus(
      `Connection error: ${err instanceof Error ? err.message : String(err)}`,
      true
    );
    render();
  }
})();
