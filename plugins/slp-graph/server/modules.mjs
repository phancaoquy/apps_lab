export const DESK_MODULES = Object.freeze([
  Object.freeze({
    id: 'live-board',
    label: 'Live Board',
    default_tab: 'board',
  }),
  Object.freeze({
    id: 'slp',
    label: 'SLP',
    default_tab: 'overview',
  }),
  Object.freeze({
    id: 'final-review',
    label: 'Final Review',
    default_tab: 'final-review',
  }),
  // Future modular slot (not active until implemented):
  // { id: 'task-manage', label: 'Task Manage', default_tab: 'task-manage' }
]);

const DEFAULT_ENABLED_MODULES = Object.freeze(['live-board', 'slp', 'final-review']);
const KNOWN_MODULE_IDS = new Set(DESK_MODULES.map((m) => m.id));

export function parseEnabledModules(raw) {
  if (raw === undefined || raw === null) {
    return [...DEFAULT_ENABLED_MODULES];
  }
  if (typeof raw === 'string' && raw.trim() === '') {
    return [...DEFAULT_ENABLED_MODULES];
  }

  const tokens = Array.isArray(raw) ? raw : String(raw).split(',');
  const out = [];
  const seen = new Set();
  for (const token of tokens) {
    const id = String(token ?? '').trim().toLowerCase();
    if (!id || !KNOWN_MODULE_IDS.has(id) || seen.has(id)) continue;
    seen.add(id);
    out.push(id);
  }
  return out;
}

export function listDeskModules(enabledIds) {
  const enabledSet = new Set(parseEnabledModules(enabledIds));
  return DESK_MODULES.map((mod) => ({
    ...mod,
    enabled: enabledSet.has(mod.id),
  }));
}
