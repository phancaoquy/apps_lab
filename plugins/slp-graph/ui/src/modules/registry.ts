import {
  iconBoard,
  iconDag,
  iconFinalReview,
  iconGraph,
  iconHome,
  iconReviews,
} from '../icons';
import type { Snapshot, SnapshotActive, TabId } from '../types';

export interface DeskNavItem {
  tab: TabId;
  label: string;
  shortcut?: string;
  icon: () => string;
  badge?: (active: SnapshotActive) => string | number | null;
}

export interface DeskModule {
  id: string;
  label: string;
  navItems: DeskNavItem[];
  isEnabled: (snapshot: Snapshot | null) => boolean;
}

const DEFAULT_ENABLED_MODULES = new Set(['live-board', 'slp', 'final-review']);

function hasModuleEnabled(moduleId: string, snapshot: Snapshot | null): boolean {
  const list = snapshot?.enabled_modules;
  if (!Array.isArray(list)) {
    return DEFAULT_ENABLED_MODULES.has(moduleId);
  }
  return list.includes(moduleId);
}

function isFinalReviewEnabledForActive(
  active: SnapshotActive | null | undefined
): boolean {
  if (!active) return false;
  if (typeof active.final_review_enabled === 'boolean') {
    return active.final_review_enabled;
  }
  return Boolean(
    active.assignment.require_final_review ||
      active.harness_context ||
      (active.media?.length ?? 0) > 0 ||
      (active.manual_checks?.length ?? 0) > 0
  );
}

function countBoardItems(active: SnapshotActive): number {
  const postCount = active.swarm_link?.recent_posts?.length ?? 0;
  return active.tasks.length + active.handbacks.length + postCount;
}

export const DESK_MODULES: DeskModule[] = [
  {
    id: 'live-board',
    label: 'Live Board',
    isEnabled: (snapshot) => hasModuleEnabled('live-board', snapshot),
    navItems: [
      {
        tab: 'board',
        label: 'Live Board',
        shortcut: '1',
        icon: iconBoard,
        badge: (active) => countBoardItems(active),
      },
    ],
  },
  {
    id: 'slp',
    label: 'SLP',
    isEnabled: (snapshot) => hasModuleEnabled('slp', snapshot),
    navItems: [
      {
        tab: 'overview',
        label: 'Overview',
        shortcut: '2',
        icon: iconHome,
      },
      {
        tab: 'dag',
        label: 'Task DAG',
        shortcut: '3',
        icon: iconDag,
        badge: (active) => active.tasks.length,
      },
      {
        tab: 'graph',
        label: 'Knowledge Graph',
        shortcut: '4',
        icon: iconGraph,
        badge: (active) => active.graph.nodes.filter((n) => n.active).length,
      },
      {
        tab: 'reviews',
        label: 'Reviews & Checks',
        shortcut: '5',
        icon: iconReviews,
        badge: (active) => active.reviews.length + active.observations.length,
      },
    ],
  },
  {
    id: 'final-review',
    label: 'Final Review',
    isEnabled: (snapshot) =>
      hasModuleEnabled('final-review', snapshot) &&
      isFinalReviewEnabledForActive(snapshot?.active),
    navItems: [
      {
        tab: 'final-review',
        label: 'Final Review',
        shortcut: '6',
        icon: iconFinalReview,
        badge: (active) => {
          const checks = active.manual_checks ?? [];
          if (checks.length === 0) {
            const mediaLen = active.media?.length ?? 0;
            return mediaLen > 0 ? mediaLen : null;
          }
          const passed = checks.filter((c) => c.verdict === 'PASS').length;
          return `${passed}/${checks.length}`;
        },
      },
    ],
  },
  /*
   * Future module slot: `task-manage`
   * Register here with id: 'task-manage', navItems for sprint/backlog triage,
   * and enable via `--modules live-board,slp,final-review,task-manage` / SLP_DESK_MODULES.
   */
];

export const VALID_TABS: ReadonlySet<TabId> = new Set<TabId>([
  'decks',
  'final-review',
  'overview',
  'board',
  'dag',
  'graph',
  'reviews',
]);

export function parseTabParam(raw: string | null | undefined): TabId | null {
  const s = String(raw ?? '').trim().toLowerCase();
  if (!s) return null;
  if (VALID_TABS.has(s as TabId)) return s as TabId;
  return null;
}

export function getEnabledModules(snapshot: Snapshot | null): DeskModule[] {
  return DESK_MODULES.filter((mod) => mod.isEnabled(snapshot));
}

export function getActiveNavItems(snapshot: Snapshot | null): DeskNavItem[] {
  const items: DeskNavItem[] = [];
  for (const mod of getEnabledModules(snapshot)) {
    for (const item of mod.navItems) {
      items.push(item);
    }
  }
  return items;
}

export function isTabEnabled(tab: TabId, snapshot: Snapshot | null): boolean {
  if (tab === 'decks') return true;
  return getActiveNavItems(snapshot).some((item) => item.tab === tab);
}

export function getFirstEnabledTab(snapshot: Snapshot | null): TabId {
  const items = getActiveNavItems(snapshot);
  return items[0]?.tab ?? 'decks';
}

export function getTabLabel(tab: TabId): string {
  if (tab === 'decks') return 'All Decks';
  for (const mod of DESK_MODULES) {
    for (const item of mod.navItems) {
      if (item.tab === tab) return item.label;
    }
  }
  return 'All Decks';
}
