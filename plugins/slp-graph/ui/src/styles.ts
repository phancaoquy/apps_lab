export const DESK_CSS = `
:root {
  color-scheme: light dark;
  /* Flat Swarm + Linear neutral tokens with Antigravity host variable bindings */
  --bg: var(--color-background-primary, #fafafa);
  --sidebar-bg: var(--color-background-tertiary, #f4f4f5);
  --surface: var(--color-background-secondary, #ffffff);
  --surface-solid: #fafafa;
  --subtle: rgba(24, 24, 27, 0.045);
  --hover: rgba(24, 24, 27, 0.055);
  --active: rgba(24, 24, 27, 0.08);
  --line: var(--color-border-secondary, rgba(24, 24, 27, 0.085));
  --line-strong: var(--color-border-primary, rgba(24, 24, 27, 0.14));

  --fg: var(--color-text-primary, #18181b);
  --fg-2: #3f3f46;
  --fg-muted: var(--color-text-secondary, #52525b);
  --fg-faint: var(--color-text-tertiary, #5f5f68);
  --fg-inv: var(--color-text-inverse, #fafafa);
  --bg-inv: var(--color-background-inverse, #18181b);

  /* Restrained semantic hues (dots, bullets, active pills) */
  --green: var(--color-text-success, #15803d);
  --green-dot: #16a34a;
  --green-soft: var(--color-background-success, rgba(22, 163, 74, 0.1));
  --green-bd: var(--color-border-success, rgba(22, 163, 74, 0.25));

  --blue: var(--color-text-info, #1d4ed8);
  --blue-dot: #2563eb;
  --blue-soft: var(--color-background-info, rgba(37, 99, 235, 0.09));
  --blue-bd: rgba(37, 99, 235, 0.24);

  --amber: var(--color-text-warning, #92400e);
  --amber-dot: #d97706;
  --amber-soft: var(--color-background-warning, rgba(217, 119, 6, 0.11));
  --amber-soft-hover: rgba(217, 119, 6, 0.16);
  --amber-bd: var(--color-border-warning, rgba(217, 119, 6, 0.28));

  --red: var(--color-text-danger, #b91c1c);
  --red-dot: #dc2626;
  --red-soft: var(--color-background-danger, rgba(220, 38, 38, 0.09));
  --red-soft-hover: rgba(220, 38, 38, 0.14);
  --red-bd: var(--color-border-danger, rgba(220, 38, 38, 0.25));

  --violet: #6d28d9;
  --violet-dot: #7c3aed;
  --violet-soft: rgba(124, 58, 237, 0.1);
  --violet-bd: rgba(124, 58, 237, 0.25);

  --teal: #0f766e;
  --teal-dot: #0d9488;
  --teal-soft: rgba(13, 148, 136, 0.1);
  --teal-bd: rgba(13, 148, 136, 0.25);

  --slate: #64748b;
  --ring: var(--color-ring-primary, #2563eb);

  --edge-contradicts: #dc2626;
  --edge-supports: #16a34a;
  --edge-derived: #2563eb;
  --edge-mentions: #71717a;
  --edge-supersedes: #71717a;

  --skeleton-base: rgba(24, 24, 27, 0.06);
  --skeleton-hi: rgba(24, 24, 27, 0.11);
  --modal-backdrop: rgba(12, 13, 16, 0.42);
  --shadow-lg: 0 20px 44px -10px rgba(12, 13, 16, 0.24);
  --ease-out: cubic-bezier(0.22, 1, 0.36, 1);

  --font: var(--font-sans, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

:root[data-theme="dark"] {
  --bg: var(--color-background-primary, #0c0d10);
  --sidebar-bg: var(--color-background-tertiary, #111318);
  --surface: var(--color-background-secondary, #151820);
  --surface-solid: #0c0d10;
  --subtle: rgba(244, 244, 245, 0.05);
  --hover: rgba(244, 244, 245, 0.065);
  --active: rgba(244, 244, 245, 0.1);
  --line: var(--color-border-secondary, rgba(244, 244, 245, 0.09));
  --line-strong: var(--color-border-primary, rgba(244, 244, 245, 0.15));

  --fg: var(--color-text-primary, #f4f4f5);
  --fg-2: #d4d4d8;
  --fg-muted: var(--color-text-secondary, #a1a1aa);
  --fg-faint: var(--color-text-tertiary, #8b8b96);
  --fg-inv: var(--color-text-inverse, #0c0d10);
  --bg-inv: var(--color-background-inverse, #f4f4f5);

  --green: var(--color-text-success, #4ade80);
  --green-dot: #4ade80;
  --green-soft: var(--color-background-success, rgba(74, 222, 128, 0.12));
  --green-bd: var(--color-border-success, rgba(74, 222, 128, 0.28));

  --blue: var(--color-text-info, #60a5fa);
  --blue-dot: #60a5fa;
  --blue-soft: var(--color-background-info, rgba(96, 165, 250, 0.12));
  --blue-bd: rgba(96, 165, 250, 0.28);

  --amber: var(--color-text-warning, #fbbf24);
  --amber-dot: #fbbf24;
  --amber-soft: var(--color-background-warning, rgba(251, 191, 36, 0.12));
  --amber-soft-hover: rgba(251, 191, 36, 0.18);
  --amber-bd: var(--color-border-warning, rgba(251, 191, 36, 0.28));

  --red: var(--color-text-danger, #f87171);
  --red-dot: #f87171;
  --red-soft: var(--color-background-danger, rgba(248, 113, 113, 0.12));
  --red-soft-hover: rgba(248, 113, 113, 0.18);
  --red-bd: var(--color-border-danger, rgba(248, 113, 113, 0.28));

  --violet: #a78bfa;
  --violet-dot: #a78bfa;
  --violet-soft: rgba(167, 139, 250, 0.13);
  --violet-bd: rgba(167, 139, 250, 0.28);

  --teal: #2dd4bf;
  --teal-dot: #2dd4bf;
  --teal-soft: rgba(45, 212, 191, 0.12);
  --teal-bd: rgba(45, 212, 191, 0.28);

  --slate: #94a3b8;
  --ring: var(--color-ring-primary, #60a5fa);

  --edge-contradicts: #f87171;
  --edge-supports: #4ade80;
  --edge-derived: #60a5fa;
  --edge-mentions: #94a3b8;
  --edge-supersedes: #94a3b8;

  --skeleton-base: rgba(244, 244, 245, 0.06);
  --skeleton-hi: rgba(244, 244, 245, 0.12);
  --modal-backdrop: rgba(2, 6, 23, 0.68);
  --shadow-lg: 0 24px 48px -12px rgba(0, 0, 0, 0.68);
}

@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: var(--color-background-primary, #0c0d10);
    --sidebar-bg: var(--color-background-tertiary, #111318);
    --surface: var(--color-background-secondary, #151820);
    --surface-solid: #0c0d10;
    --subtle: rgba(244, 244, 245, 0.05);
    --hover: rgba(244, 244, 245, 0.065);
    --active: rgba(244, 244, 245, 0.1);
    --line: var(--color-border-secondary, rgba(244, 244, 245, 0.09));
    --line-strong: var(--color-border-primary, rgba(244, 244, 245, 0.15));

    --fg: var(--color-text-primary, #f4f4f5);
    --fg-2: #d4d4d8;
    --fg-muted: var(--color-text-secondary, #a1a1aa);
    --fg-faint: var(--color-text-tertiary, #8b8b96);
    --fg-inv: var(--color-text-inverse, #0c0d10);
    --bg-inv: var(--color-background-inverse, #f4f4f5);

    --green: var(--color-text-success, #4ade80);
    --green-dot: #4ade80;
    --green-soft: var(--color-background-success, rgba(74, 222, 128, 0.12));
    --green-bd: var(--color-border-success, rgba(74, 222, 128, 0.28));

    --blue: var(--color-text-info, #60a5fa);
    --blue-dot: #60a5fa;
    --blue-soft: var(--color-background-info, rgba(96, 165, 250, 0.12));
    --blue-bd: rgba(96, 165, 250, 0.28);

    --amber: var(--color-text-warning, #fbbf24);
    --amber-dot: #fbbf24;
    --amber-soft: var(--color-background-warning, rgba(251, 191, 36, 0.12));
    --amber-soft-hover: rgba(251, 191, 36, 0.18);
    --amber-bd: var(--color-border-warning, rgba(251, 191, 36, 0.28));

    --red: var(--color-text-danger, #f87171);
    --red-dot: #f87171;
    --red-soft: var(--color-background-danger, rgba(248, 113, 113, 0.12));
    --red-soft-hover: rgba(248, 113, 113, 0.18);
    --red-bd: var(--color-border-danger, rgba(248, 113, 113, 0.28));

    --violet: #a78bfa;
    --violet-dot: #a78bfa;
    --violet-soft: rgba(167, 139, 250, 0.13);
    --violet-bd: rgba(167, 139, 250, 0.28);

    --teal: #2dd4bf;
    --teal-dot: #2dd4bf;
    --teal-soft: rgba(45, 212, 191, 0.12);
    --teal-bd: rgba(45, 212, 191, 0.28);

    --slate: #94a3b8;
    --ring: var(--color-ring-primary, #60a5fa);

    --edge-contradicts: #f87171;
    --edge-supports: #4ade80;
    --edge-derived: #60a5fa;
    --edge-mentions: #94a3b8;
    --edge-supersedes: #94a3b8;

    --skeleton-base: rgba(244, 244, 245, 0.06);
    --skeleton-hi: rgba(244, 244, 245, 0.12);
    --modal-backdrop: rgba(2, 6, 23, 0.68);
    --shadow-lg: 0 24px 48px -12px rgba(0, 0, 0, 0.68);
  }
}

* { box-sizing: border-box; }
* { scrollbar-width: thin; scrollbar-color: var(--line-strong) transparent; }

html, body {
  margin: 0;
  padding: 0;
  height: 100%;
  background: var(--bg);
  color: var(--fg);
  font-family: var(--font);
  font-size: 14px;
  line-height: 1.55;
  caret-color: var(--ring);
  text-underline-offset: 0.18em;
  -webkit-font-smoothing: antialiased;
}

::selection {
  background: var(--blue-soft);
  color: var(--blue);
}

button, input, select, textarea {
  font-family: inherit;
  font-size: 13px;
  color: inherit;
}

button:focus-visible,
input:focus-visible,
select:focus-visible,
textarea:focus-visible,
summary:focus-visible,
[tabindex]:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}

code {
  font-family: var(--mono);
  font-size: 11.5px;
  background: var(--subtle);
  padding: 1px 5px;
  border-radius: 4px;
  word-break: break-word;
}

/* Icons & Status Glyphs */
.icon {
  width: 15px;
  height: 15px;
  flex: none;
  display: inline-block;
  vertical-align: -2px;
}
.icon-inline {
  width: 13px;
  height: 13px;
  margin: 0 2px;
}
.icon-lg {
  width: 28px;
  height: 28px;
  color: var(--fg-faint);
}
.icon-status {
  width: 15px;
  height: 15px;
  vertical-align: -2.5px;
  color: var(--fg-faint);
}
.status-glyph-accepted,
.status-glyph-approve,
.status-glyph-pass {
  color: var(--green);
}
.status-glyph-in_progress,
.status-glyph-ready,
.status-glyph-active {
  color: var(--blue);
}
.status-glyph-pending,
.status-glyph-handed_back,
.status-glyph-paused,
.status-glyph-waived {
  color: var(--amber);
}
.status-glyph-blocked,
.status-glyph-cancelled,
.status-glyph-findings,
.status-glyph-changes_requested,
.status-glyph-fail {
  color: var(--red);
}
.icon-chevron {
  width: 14px;
  height: 14px;
  color: var(--fg-faint);
  transition: transform 150ms var(--ease-out), color 150ms var(--ease-out);
}
details[open] > summary .icon-chevron {
  transform: rotate(90deg);
  color: var(--fg-muted);
}

/* Utility Helpers */
.stack { display: flex; flex-direction: column; }
.row { display: flex; align-items: center; }
.wrap { flex-wrap: wrap; }
.between { justify-content: space-between; }
.gap-2xs { gap: 4px; }
.gap-xs { gap: 6px; }
.gap-sm { gap: 10px; }
.gap-md { gap: 14px; }
.grow { flex: 1 1 auto; min-width: 0; }
.muted { color: var(--fg-muted); }
.faint { color: var(--fg-faint); }
.subtle { color: var(--fg-faint); }
.small { font-size: 12.5px; }
.xs { font-size: 11.5px; }
.mono { font-family: var(--mono); font-variant-numeric: tabular-nums; }
.mt-2xs { margin-top: 3px; }
.mt-xs { margin-top: 6px; }
.mt-sm { margin-top: 12px; }
.mb-xs { margin-bottom: 6px; }
.prose { max-width: 72ch; line-height: 1.6; overflow-wrap: anywhere; }
.compact-list {
  margin: 6px 0 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  flex: none;
  display: inline-block;
  background: var(--fg-faint);
}
.dot-accepted, .dot-approve, .dot-pass, .dot-active { background: var(--green-dot); }
.dot-in_progress, .dot-ready { background: var(--blue-dot); }
.dot-pending, .dot-paused, .dot-waiting, .dot-handed_back { background: var(--amber-dot); }
.dot-blocked, .dot-findings, .dot-cancelled, .dot-fail { background: var(--red-dot); }
.dot-killed { background: var(--fg-faint); }

/* App Shell: Left Sidebar + Fullscreen Main */
.app-shell {
  display: grid;
  grid-template-columns: 248px minmax(0, 1fr);
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  background: var(--bg);
}
.app-shell.sidebar-collapsed {
  grid-template-columns: 0px minmax(0, 1fr);
}
.app-shell.sidebar-collapsed .sidebar {
  border-right: 0;
  visibility: hidden;
}

/* Sidebar */
.sidebar {
  background: var(--sidebar-bg);
  border-right: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
  min-width: 0;
}
.sb-top {
  height: 48px;
  padding: 0 12px 0 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  border-bottom: 1px solid var(--line);
  flex: none;
}
.sb-top-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.sb-mobile-close,
.icon-btn.sb-mobile-close {
  display: none;
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: -0.015em;
  white-space: nowrap;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--fg);
}
.brand-mark {
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  color: var(--fg);
  flex: none;
}
.brand-mark .icon-brand {
  width: 22px;
  height: 22px;
  vertical-align: middle;
}
.sb-scroll {
  flex: 1 1 auto;
  overflow-y: auto;
  padding: 12px 8px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.sb-group {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.sb-group-label {
  font-size: 11px;
  font-weight: 500;
  color: var(--fg-faint);
  padding: 0 8px 4px;
  letter-spacing: 0.02em;
}
.sb-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 32px;
  padding: 0 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  font-size: 13px;
  color: var(--fg-2);
  text-align: left;
  cursor: pointer;
  transition: background 120ms var(--ease-out), color 120ms var(--ease-out);
}
.sb-item:hover {
  background: var(--hover);
  color: var(--fg);
}
.sb-item.is-active {
  background: var(--active);
  color: var(--fg);
  font-weight: 500;
}
.sb-item-label {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sb-count {
  font-size: 11.5px;
  color: var(--fg-faint);
  font-variant-numeric: tabular-nums;
  flex: none;
}
.sb-ws {
  display: flex;
  flex-direction: column;
}
.sb-ws-toggle {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--fg-2);
  text-align: left;
  cursor: pointer;
  transition: background 120ms var(--ease-out), color 120ms var(--ease-out);
}
.sb-ws-toggle:hover {
  background: var(--hover);
  color: var(--fg);
}
.sb-ws-toggle:focus-visible,
.sb-ws-more:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}
.sb-ws-toggle.is-open .icon-chevron {
  transform: rotate(90deg);
  color: var(--fg-muted);
}
.sb-ws-label {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.sb-ws-list {
  display: flex;
  flex-direction: column;
  gap: 1px;
  margin: 2px 0 6px 14px;
  padding-left: 8px;
  border-left: 1px solid var(--line);
}
.sb-ws-deck {
  height: 30px;
  padding: 0 7px;
  font-size: 12.5px;
}
.sb-ws-more {
  appearance: none;
  border: 0;
  background: transparent;
  height: 26px;
  padding: 0 7px;
  border-radius: 5px;
  font-size: 11.5px;
  color: var(--fg-faint);
  text-align: left;
  cursor: pointer;
  transition: background 120ms var(--ease-out), color 120ms var(--ease-out);
}
.sb-ws-more:hover {
  background: var(--hover);
  color: var(--fg-muted);
}
.sb-footer {
  padding: 8px 10px;
  border-top: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px;
  flex: none;
  font-size: 12px;
  color: var(--fg-muted);
}

/* Main Column & Minimal Topbar */
.main-col {
  display: flex;
  flex-direction: column;
  height: 100vh;
  min-width: 0;
  overflow: hidden;
  background: var(--bg);
}
.topbar {
  height: 48px;
  padding: 0 16px;
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex: none;
  background: var(--bg);
}
.topbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1 1 auto;
}
.crumb {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--fg-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
.crumb strong {
  color: var(--fg);
  font-weight: 600;
}
.crumb-prefix {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.crumb-link {
  appearance: none;
  border: 0;
  background: transparent;
  padding: 2px 4px;
  margin: -2px -4px;
  border-radius: 4px;
  color: var(--fg-muted);
  font-size: 13px;
  cursor: pointer;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 240px;
}
.crumb-link:hover {
  background: var(--hover);
  color: var(--fg);
}
.topbar-right {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: none;
}

.ghost-btn {
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 28px;
  padding: 0 9px;
  border-radius: 6px;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--fg-muted);
  white-space: nowrap;
  cursor: pointer;
  transition: background 120ms var(--ease-out), color 120ms var(--ease-out), border-color 120ms var(--ease-out);
}
.ghost-btn:hover:not(:disabled) {
  background: var(--hover);
  color: var(--fg);
}
.ghost-btn.is-active {
  background: var(--active);
  color: var(--fg);
}
.ghost-btn.live-btn.is-active {
  background: var(--green-soft);
  color: var(--green);
}
.ghost-btn.is-primary {
  background: var(--fg);
  color: var(--bg);
}
.ghost-btn.is-primary:hover:not(:disabled) {
  opacity: 0.9;
}
.ghost-btn.is-bordered {
  border-color: var(--line-strong);
  color: var(--fg-2);
}
.ghost-btn.is-bordered:hover:not(:disabled) {
  background: var(--hover);
  color: var(--fg);
}
.ghost-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.icon-btn {
  appearance: none;
  border: 0;
  background: transparent;
  width: 28px;
  height: 28px;
  padding: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 6px;
  color: var(--fg-muted);
  cursor: pointer;
  flex: none;
  transition: background 120ms var(--ease-out), color 120ms var(--ease-out);
}
.icon-btn:hover:not(:disabled) {
  background: var(--hover);
  color: var(--fg);
}
.icon-btn.is-active {
  background: var(--active);
  color: var(--fg);
}
.icon-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.workspace-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
}

/* View 1: All Decks (Full-Width Flat Linear List) */
.page-pad {
  padding: 28px 36px 56px;
  max-width: 1120px;
}
.page-pad-wide {
  padding: 24px 32px 48px;
  max-width: 1280px;
}
.page-head-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px 16px;
}
.page-h1 {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.025em;
  line-height: 1.25;
  color: var(--fg);
}
.page-sub {
  margin: 4px 0 0;
  font-size: 13.5px;
  color: var(--fg-muted);
}

.flat-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 20px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.seg-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
}
.seg-tab {
  position: relative;
  appearance: none;
  border: 0;
  background: transparent;
  padding: 4px 0;
  font-size: 13px;
  font-weight: 500;
  color: var(--fg-muted);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.seg-tab:hover {
  color: var(--fg);
}
.seg-tab.is-active {
  color: var(--fg);
}
.seg-tab.is-active::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: -13px;
  height: 2px;
  background: var(--fg);
}
.search-input {
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--line-strong);
  border-radius: 6px;
  background: var(--bg);
  color: var(--fg);
  font-size: 12.5px;
  min-width: 220px;
}
.search-input::placeholder {
  color: var(--fg-faint);
}

.deck-table-head,
.deck-row {
  display: grid;
  grid-template-columns: 96px minmax(220px, 1.8fr) 76px 76px 76px 136px 156px;
  align-items: center;
  gap: 12px;
  padding: 0 8px;
}
.deck-table-head {
  height: 34px;
  font-size: 11.5px;
  font-weight: 500;
  color: var(--fg-faint);
  border-bottom: 1px solid var(--line);
}
.deck-row {
  min-height: 52px;
  border-bottom: 1px solid var(--line);
  width: 100%;
  transition: background 110ms var(--ease-out);
}
.deck-row:hover {
  background: var(--hover);
}
.deck-row.is-selected {
  background: var(--active);
}
.deck-row-hit {
  grid-column: 1 / 7;
  display: grid;
  grid-template-columns: subgrid;
  align-items: center;
  gap: 12px;
  appearance: none;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  min-height: 52px;
  padding: 8px 0;
  cursor: pointer;
  min-width: 0;
}
.deck-row-hit:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
  border-radius: 4px;
}
.deck-actions {
  grid-column: 7 / 8;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  white-space: nowrap;
}
.deck-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--fg-2);
  white-space: nowrap;
}
.deck-title-cell {
  min-width: 0;
}
.deck-title {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--fg);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.deck-meta {
  font-size: 12px;
  color: var(--fg-faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* View 2: Flat Airy Overview */
.ov-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 14px;
  margin-top: 8px;
  font-size: 12.5px;
  color: var(--fg-muted);
}
.ov-stats {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 22px;
  margin-top: 18px;
  padding: 12px 0;
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
  font-size: 13px;
}
.stat-link {
  appearance: none;
  border: 0;
  background: transparent;
  padding: 2px 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--fg-muted);
  cursor: pointer;
  border-radius: 4px;
}
.stat-link:hover {
  color: var(--fg);
}
.stat-link strong {
  color: var(--fg);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.ov-objective {
  margin: 20px 0 0;
  padding: 15px 18px;
  width: 100%;
  max-width: none;
  background: var(--subtle);
  border: 1px solid var(--line);
  border-radius: 8px;
  font-size: 14px;
  line-height: 1.62;
  color: var(--fg);
  overflow-wrap: anywhere;
}

.ov-section {
  margin-top: 26px;
}
.ov-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--line);
}
.ov-h2 {
  margin: 0;
  font-size: 11.5px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--fg-faint);
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.ov-count {
  font-size: 11px;
  font-weight: 600;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--subtle);
  color: var(--fg-muted);
  font-variant-numeric: tabular-nums;
}
.ov-count-ac {
  background: var(--green-soft);
  color: var(--green);
}
.ov-count-c {
  background: var(--amber-soft);
  color: var(--amber);
}
.ov-count-u {
  background: var(--violet-soft);
  color: var(--violet);
}

.clean-list {
  list-style: none;
  margin: 4px 0 0;
  padding: 0;
}
.clean-list li {
  position: relative;
  padding: 7px 0 7px 18px;
  font-size: 13.5px;
  color: var(--fg-2);
  border-bottom: 1px solid var(--line);
  overflow-wrap: anywhere;
}
.clean-list li:last-child {
  border-bottom: 0;
}
.clean-list li::before {
  content: "";
  position: absolute;
  left: 2px;
  top: 15px;
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: var(--fg-faint);
}
.clean-list.ac li::before { background: var(--green-dot); }
.clean-list.con li::before { background: var(--amber-dot); }
.clean-list.unk li::before { background: var(--violet-dot); }

.roster-inline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
  padding: 11px 0 4px;
  font-size: 13px;
  color: var(--fg-2);
}
.roster-entry {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.milestone-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 8px 0;
  font-size: 12.5px;
  color: var(--fg-2);
  overflow-wrap: anywhere;
}
.milestone-row + .milestone-row {
  border-top: 1px solid var(--line);
}

.controls-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding-top: 12px;
}
.controls-divider {
  width: 1px;
  height: 20px;
  background: var(--line-strong);
}

/* Attention Strip & Handoff Banner (full 1px border, zero side-tabs) */
.attention-strip {
  margin-top: 16px;
  border: 1px solid var(--amber-bd);
  background: var(--amber-soft);
  color: var(--amber);
  border-radius: 8px;
  overflow: hidden;
}
.attention-strip.is-danger {
  border-color: var(--red-bd);
  background: var(--red-soft);
  color: var(--red);
}
.attention-strip .section-label {
  color: inherit;
  padding: 8px 12px;
  border-bottom: 1px solid var(--amber-bd);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.attention-strip.is-danger .section-label {
  border-bottom-color: var(--red-bd);
}
.attention-item {
  appearance: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: nowrap;
  gap: 10px;
  width: 100%;
  padding: 8px 12px;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 120ms var(--ease-out);
}
.attention-item + .attention-item {
  border-top: 1px solid var(--amber-bd);
}
.attention-strip.is-danger .attention-item + .attention-item {
  border-top-color: var(--red-bd);
}
.attention-item:hover {
  background: var(--amber-soft-hover);
}
.attention-strip.is-danger .attention-item:hover {
  background: var(--red-soft-hover);
}
.attention-item:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}
.attention-item > .row {
  min-width: 0;
  flex-wrap: wrap;
  row-gap: 2px;
}
.attention-item > .row > .badge {
  flex-shrink: 0;
  min-width: 72px;
  justify-content: center;
}
.attention-item > .row > .mono {
  flex-shrink: 0;
  white-space: nowrap;
}
.attention-item > .row > .small {
  min-width: 0;
  overflow-wrap: anywhere;
}
.attention-item > .mono {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
}
.attention-item .muted,
.attention-item .subtle {
  color: inherit;
  opacity: 0.88;
}

.handoff-banner {
  margin-top: 16px;
  padding: 12px 14px;
  border-radius: 8px;
  background: var(--amber-soft);
  color: var(--amber);
  border: 1px solid var(--amber-bd);
}
.handoff-banner .clean-list li {
  color: inherit;
  border-bottom-color: var(--amber-bd);
}
.handoff-banner .clean-list li::before {
  background: currentColor;
}
.tinted-meta {
  color: inherit;
  opacity: 0.88;
}

/* Disclosures */
.disclosure-group {
  margin-top: 12px;
  border-top: 1px solid var(--line);
}
.disclosure-group > .disclosure + .disclosure {
  border-top: 1px solid var(--line);
}
.disclosure > summary,
.sub-disclosure > summary,
.finding-row > summary {
  list-style: none;
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 7px;
  user-select: none;
}
.disclosure > summary::-webkit-details-marker,
.sub-disclosure > summary::-webkit-details-marker,
.finding-row > summary::-webkit-details-marker {
  display: none;
}
.disclosure > summary {
  padding: 10px 0;
  font-size: 11.5px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.045em;
  color: var(--fg-muted);
}
.disclosure > summary:hover {
  color: var(--fg);
}
.disclosure-body {
  padding: 0 0 12px 21px;
}
.disclosure-count {
  font-size: 11px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--subtle);
  color: var(--fg-muted);
  font-variant-numeric: tabular-nums;
}
.sub-disclosure {
  margin-top: 6px;
}
.sub-disclosure > summary {
  display: inline-flex;
  padding: 4px 0;
  font-size: 12px;
  font-weight: 500;
  color: var(--fg-muted);
}
.sub-disclosure > summary:hover {
  color: var(--fg);
}
.sub-disclosure-body {
  padding-top: 4px;
}

/* Views 3 & 5: Full-Height Split Panes (Task DAG / Reviews & Checks) */
.split-full {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 420px;
  height: 100%;
  min-height: 0;
}
.split-full-reviews {
  grid-template-columns: minmax(0, 1fr) 440px;
}
.split-left {
  overflow-y: auto;
  padding: 20px 24px 36px;
  min-width: 0;
}
.split-right {
  border-left: 1px solid var(--line);
  background: var(--bg);
  overflow-y: auto;
  padding: 22px 24px 36px;
  min-width: 0;
}
.inspector-pane {
  min-width: 0;
}
.inspector-pane:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}

.dag-stage-wrap {
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.dag-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 0 0 8px;
}
.dag-toolbar .insp-label {
  margin-bottom: 0;
}
.dag-hint {
  font-size: 11.5px;
  color: var(--fg-faint);
}
.dag-canvas-wrap {
  width: 100%;
  height: clamp(260px, 38vh, 420px);
  overflow: hidden;
  cursor: grab;
  touch-action: none;
  user-select: none;
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 8px;
}
.dag-canvas-wrap.is-expanded {
  height: calc(100vh - 190px);
  min-height: 360px;
}
.dag-canvas-wrap.is-panning {
  cursor: grabbing;
}
.dag-canvas-svg {
  width: 100%;
  height: 100%;
  display: block;
}
.dag-col-band {
  fill: var(--subtle);
  opacity: 0.7;
}
.dag-col-band-cycle {
  fill: var(--red-soft);
}
.dag-col-label {
  font-size: 10px;
  font-weight: 600;
  fill: var(--fg-faint);
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.dag-col-label-cycle {
  fill: var(--red);
}
.dag-edge {
  fill: none;
  stroke: var(--line-strong);
  stroke-width: 1.3;
  transition: stroke 140ms var(--ease-out), stroke-width 140ms var(--ease-out);
}
.dag-edge.is-hl {
  stroke: var(--fg);
  stroke-width: 1.9;
}
.dag-arrow-fill { fill: var(--fg-faint); }
.dag-arrow-hl-fill { fill: var(--fg); }
.dag-node { cursor: pointer; }
.dag-node-rect {
  fill: var(--surface);
  stroke: var(--line-strong);
  stroke-width: 1.25;
  transition: stroke 140ms var(--ease-out), fill 140ms var(--ease-out);
}
.dag-node:hover .dag-node-rect {
  stroke: var(--fg-muted);
  stroke-width: 1.6;
}
.dag-node.is-selected .dag-node-rect {
  stroke: var(--fg);
  stroke-width: 1.9;
  fill: var(--active);
}
.dag-node-dot-accepted { fill: var(--green-dot); }
.dag-node-dot-in_progress,
.dag-node-dot-ready { fill: var(--blue-dot); }
.dag-node-dot-pending,
.dag-node-dot-handed_back { fill: var(--amber-dot); }
.dag-node-dot-blocked,
.dag-node-dot-changes_requested { fill: var(--red-dot); }
.dag-node-id {
  font-family: var(--mono);
  font-size: 10px;
  fill: var(--fg-faint);
}
.dag-node-title {
  font-size: 11.5px;
  font-weight: 500;
  fill: var(--fg);
}
.dag-node-meta {
  font-size: 10px;
  fill: var(--fg-muted);
}
.dag-node-lock {
  font-size: 8.5px;
  font-weight: 600;
  fill: var(--amber);
}
.dag-node-lock-bg {
  fill: var(--amber-soft);
  stroke: var(--amber-bd);
  stroke-width: 1;
}

.lock-strip {
  border: 1px solid var(--amber-bd);
  background: var(--amber-soft);
  color: var(--amber);
  border-radius: 8px;
  padding: 9px 12px;
  margin-bottom: 12px;
}
.lock-strip .section-label {
  color: inherit;
  margin-bottom: 6px;
}
.lock-item {
  appearance: none;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border-radius: 5px;
  border: 1px solid var(--amber-bd);
  background: var(--surface);
  color: var(--fg);
  font-size: 11.5px;
}
.lock-item:hover {
  border-color: var(--fg-muted);
}

.section-label {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--fg-faint);
  margin: 0;
}
.section-label-spaced {
  margin-top: 18px;
  margin-bottom: 6px;
}

.flat-row {
  appearance: none;
  border: 0;
  border-bottom: 1px solid var(--line);
  background: transparent;
  width: 100%;
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-height: 44px;
  padding: 8px 10px;
  text-align: left;
  font-size: 13.5px;
  border-radius: 0;
  cursor: pointer;
  transition: background 100ms var(--ease-out);
}
.flat-row > .icon-status {
  align-self: center;
}
.flat-row:hover {
  background: var(--hover);
}
.flat-row.is-selected {
  background: var(--active);
}
.flat-row:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}
.flat-row-id {
  font-family: var(--mono);
  font-variant-numeric: tabular-nums;
  font-size: 12px;
  color: var(--fg-faint);
  flex: none;
  width: 104px;
}
.flat-row-title {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
  color: var(--fg);
}
.flat-row-meta {
  font-size: 12px;
  color: var(--fg-muted);
  flex: none;
  align-self: center;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.check-tag {
  font-size: 11px;
  font-weight: 600;
  font-family: var(--mono);
  color: var(--green);
}
.check-tag-fail {
  color: var(--red);
}
.check-tag.none {
  color: var(--fg-faint);
  font-weight: 400;
}

.insp-title {
  margin: 10px 0 8px;
  font-size: 17px;
  font-weight: 600;
  line-height: 1.3;
  letter-spacing: -0.015em;
  color: var(--fg);
}
.insp-block {
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
}
.insp-label {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--fg-faint);
  margin-bottom: 6px;
}
.insp-code {
  margin: 6px 0 0;
  padding: 10px 12px;
  background: var(--subtle);
  border-radius: 6px;
  font-family: var(--mono);
  font-size: 12px;
  line-height: 1.5;
  overflow-x: auto;
  max-height: 240px;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--fg);
}

.finding-list {
  margin-top: 8px;
  border-top: 1px solid var(--line);
}
.finding-row + .finding-row {
  border-top: 1px solid var(--line);
}
.finding-row > summary {
  padding: 10px 0;
  align-items: flex-start;
}
.finding-row > summary .icon-chevron {
  margin-top: 4px;
}
.finding-row > summary:hover {
  color: var(--fg);
}
.finding-body {
  padding: 0 0 12px 21px;
}
.finding-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 10px 14px;
  margin-top: 6px;
  font-size: 12px;
}
.finding-field-label {
  font-size: 10.5px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--fg-faint);
  margin-bottom: 2px;
}

.settlement-box {
  margin-top: 6px;
  padding: 9px 12px;
  border-radius: 6px;
  background: var(--green-soft);
  border: 1px solid var(--green-bd);
  color: var(--green);
  font-size: 12.5px;
}
.settlement-box.is-nonaccept {
  background: var(--amber-soft);
  border-color: var(--amber-bd);
  color: var(--amber);
}

/* View 4: 100% Fullscreen Knowledge Graph */
.graph-shell {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  height: 100%;
  min-height: 0;
}
.graph-shell.inspector-closed {
  grid-template-columns: minmax(0, 1fr);
}
.graph-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  height: 100%;
  overflow: hidden;
}
.graph-toolbar {
  min-height: 46px;
  padding: 6px 14px;
  border-bottom: 1px solid var(--line);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 10px;
  flex: none;
  background: var(--bg);
}
.kg-pill-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 3px;
  align-items: center;
}
.kg-filter {
  appearance: none;
  border: 0;
  background: transparent;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
  color: var(--fg-muted);
  cursor: pointer;
  white-space: nowrap;
  transition: background 120ms var(--ease-out), color 120ms var(--ease-out);
}
.kg-filter:hover {
  background: var(--hover);
  color: var(--fg);
}
.kg-filter.is-active {
  background: var(--active);
  color: var(--fg);
}

.kg-canvas-wrap,
.graph-canvas {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  overflow: hidden;
  cursor: grab;
  touch-action: none;
  user-select: none;
  background: var(--bg);
}
.kg-canvas-wrap.is-panning,
.graph-canvas.is-panning {
  cursor: grabbing;
}
.kg-canvas-svg,
.graph-canvas svg {
  width: 100%;
  height: 100%;
  display: block;
}
.graph-footer {
  min-height: 34px;
  padding: 6px 14px;
  border-top: 1px solid var(--line);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 14px;
  font-size: 11.5px;
  color: var(--fg-faint);
  flex: none;
  background: var(--bg);
}
.kg-hint {
  font-size: 11.5px;
  color: var(--fg-faint);
  margin-left: auto;
}
.graph-drawer {
  border-left: 1px solid var(--line);
  background: var(--bg);
  overflow-y: auto;
  padding: 20px;
  height: 100%;
  min-width: 0;
}
.graph-shell.inspector-closed .graph-drawer {
  display: none;
}

/* Swarm-style neutral grouped clusters & pill nodes */
.kg-cluster-bg {
  fill: var(--subtle);
  stroke: var(--line);
  stroke-width: 1;
}
.kg-cluster-header {
  fill: var(--surface);
  stroke: var(--line);
  stroke-width: 1;
}
.kg-cluster-title {
  font-size: 11px;
  font-weight: 600;
  fill: var(--fg-2);
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.kg-cluster-count {
  font-size: 10.5px;
  font-weight: 500;
  fill: var(--fg-faint);
  font-variant-numeric: tabular-nums;
}
.kg-edge {
  fill: none;
  opacity: 0.72;
  transition: opacity 140ms var(--ease-out), stroke-width 140ms var(--ease-out);
}
.kg-edge-contradicts { stroke: var(--edge-contradicts); stroke-width: 2.2; }
.kg-edge-supports { stroke: var(--edge-supports); stroke-width: 1.6; }
.kg-edge-derived_from { stroke: var(--edge-derived); stroke-width: 1.5; }
.kg-edge-mentions { stroke: var(--edge-mentions); stroke-width: 1.25; }
.kg-edge-supersedes { stroke: var(--edge-supersedes); stroke-width: 1.3; stroke-dasharray: 5 4; }
.kg-arrow-contradicts { fill: var(--edge-contradicts); }
.kg-arrow-supports { fill: var(--edge-supports); }
.kg-arrow-derived_from { fill: var(--edge-derived); }
.kg-arrow-mentions { fill: var(--edge-mentions); }
.kg-arrow-supersedes { fill: var(--edge-supersedes); }

.kg-node {
  cursor: pointer;
  transition: opacity 140ms var(--ease-out);
}
.kg-pill-rect {
  fill: var(--surface);
  stroke: var(--line-strong);
  stroke-width: 1.2;
  transition: stroke 140ms var(--ease-out), fill 140ms var(--ease-out);
}
.kg-node:hover .kg-pill-rect {
  stroke: var(--fg-muted);
  stroke-width: 1.6;
}
.kg-node-dot-entity { fill: var(--blue-dot); }
.kg-node-dot-claim { fill: var(--amber-dot); }
.kg-node-dot-source { fill: var(--teal-dot); }
.kg-node-dot-artifact { fill: var(--violet-dot); }
.kg-node-dot-run { fill: var(--slate); }
.kg-node-label {
  font-size: 11.5px;
  font-weight: 500;
  fill: var(--fg);
}
.kg-node-sub {
  font-size: 9.5px;
  fill: var(--fg-faint);
  font-family: var(--mono);
}
.kg-node.is-superseded { opacity: 0.52; }
.kg-node.is-superseded .kg-pill-rect { stroke-dasharray: 4 3; }
.kg-node.is-selected .kg-pill-rect {
  stroke: var(--fg);
  stroke-width: 2;
  fill: var(--active);
}
.kg-node.is-dim { opacity: 0.2; }
.kg-edge.is-dim { opacity: 0.1; }
.kg-node.is-hl { opacity: 1; }
.kg-node.is-hl .kg-pill-rect {
  stroke: var(--fg-2);
  stroke-width: 1.7;
}
.kg-edge.is-hl { opacity: 1; stroke-width: 2.3; }

.legend-swatch {
  display: inline-block;
  width: 14px;
  height: 0;
  vertical-align: middle;
  margin-right: 5px;
  border-top: 2px solid var(--edge-mentions);
}
.legend-contradicts { border-top-color: var(--edge-contradicts); border-top-width: 2.4px; }
.legend-supports { border-top-color: var(--edge-supports); }
.legend-derived_from { border-top-color: var(--edge-derived); }
.legend-mentions { border-top-color: var(--edge-mentions); }
.legend-supersedes { border-top-color: var(--edge-supersedes); border-top-style: dashed; }

/* Badges, Chips, Severity */
.badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 500;
  border: 1px solid transparent;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.badge-neutral { background: var(--subtle); color: var(--fg-2); }
.badge-outline { border-color: var(--line-strong); background: transparent; color: var(--fg-muted); }
.badge-head { background: var(--violet-soft); color: var(--violet); border-color: var(--violet-bd); font-family: var(--mono); }
.badge-entity { background: var(--blue-soft); color: var(--blue); border-color: var(--blue-bd); }
.badge-claim { background: var(--amber-soft); color: var(--amber); border-color: var(--amber-bd); }
.badge-source { background: var(--teal-soft); color: var(--teal); border-color: var(--teal-bd); }
.badge-artifact { background: var(--violet-soft); color: var(--violet); border-color: var(--violet-bd); }
.badge-run { background: var(--subtle); color: var(--fg-2); border-color: var(--line-strong); }
.badge-verified-pass { background: var(--green-soft); color: var(--green); border-color: var(--green-bd); font-weight: 600; }
.badge-verified-fail { background: var(--red-soft); color: var(--red); border-color: var(--red-bd); font-weight: 600; }
.badge-dispatch { background: var(--blue-soft); color: var(--blue); border-color: var(--blue-bd); font-weight: 600; }
.badge-unsynced { background: var(--amber-soft); color: var(--amber); border-color: var(--amber-bd); font-family: var(--mono); font-weight: 600; }

.status-active, .status-in_progress, .status-ready {
  background: var(--blue-soft);
  color: var(--blue);
  border-color: var(--blue-bd);
}
.status-accepted, .status-approve, .status-pass {
  background: var(--green-soft);
  color: var(--green);
  border-color: var(--green-bd);
}
.status-paused, .status-pending, .status-handed_back, .status-waived, .status-skipped {
  background: var(--amber-soft);
  color: var(--amber);
  border-color: var(--amber-bd);
}
.status-blocked, .status-cancelled, .status-findings, .status-changes_requested, .status-fail {
  background: var(--red-soft);
  color: var(--red);
  border-color: var(--red-bd);
}

.sev-critical { background: #7f1d1d; color: #fef2f2; border-color: #991b1b; }
.sev-high { background: var(--red-soft); color: var(--red); border-color: var(--red-bd); }
.sev-medium { background: var(--amber-soft); color: var(--amber); border-color: var(--amber-bd); }
.sev-low { background: var(--blue-soft); color: var(--blue); border-color: var(--blue-bd); }
.sev-info { background: var(--subtle); color: var(--fg-2); border-color: var(--line-strong); }

.chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 7px;
  border-radius: 5px;
  border: 1px solid var(--line-strong);
  background: var(--subtle);
  color: var(--fg-2);
  font-family: var(--mono);
  font-size: 11px;
}
.chip-muted { border-color: var(--line); background: var(--subtle); color: var(--fg-muted); }
.chip-dep { border-color: var(--violet-bd); background: var(--violet-soft); color: var(--violet); }
.chip-lock { border-color: var(--amber-bd); background: var(--amber-soft); color: var(--amber); }

.copy-btn {
  appearance: none;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 7px;
  border-radius: 5px;
  border: 1px solid var(--line-strong);
  background: transparent;
  color: var(--fg-muted);
  font-family: var(--mono);
  font-size: 11px;
  font-weight: 500;
  line-height: 1.3;
  cursor: pointer;
  transition: background 120ms var(--ease-out), border-color 120ms var(--ease-out), color 120ms var(--ease-out);
}
.copy-btn .icon { width: 12px; height: 12px; }
.copy-btn:hover:not(:disabled) {
  background: var(--hover);
  border-color: var(--fg-muted);
  color: var(--fg);
}
.copy-btn:disabled { opacity: 0.45; cursor: not-allowed; }

/* Form Controls & Buttons */
.btn, .select, .input, .textarea {
  border: 1px solid var(--line-strong);
  background: var(--bg);
  color: var(--fg);
  border-radius: 6px;
  padding: 5px 10px;
  font-size: 12.5px;
  transition: background 120ms var(--ease-out), border-color 120ms var(--ease-out), color 120ms var(--ease-out);
}
.btn {
  cursor: pointer;
  font-weight: 500;
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
}
.btn:hover:not(:disabled) { background: var(--hover); }
.btn-sm { padding: 4px 10px; font-size: 12px; }
.btn-xs { padding: 3px 7px; font-size: 11.5px; }
.btn-icon { padding: 4px 6px; }
.btn-primary {
  background: var(--fg);
  border-color: var(--fg);
  color: var(--bg);
}
.btn-primary:hover:not(:disabled) {
  background: var(--fg);
  opacity: 0.9;
}
.btn-success {
  background: var(--green-soft);
  border-color: var(--green-bd);
  color: var(--green);
}
.btn-success:hover:not(:disabled) { opacity: 0.9; }
.btn-ghost {
  border-color: transparent;
  background: transparent;
  color: var(--fg-muted);
}
.btn-ghost:hover:not(:disabled) {
  background: var(--hover);
  color: var(--fg);
}
.btn:disabled { opacity: 0.45; cursor: not-allowed; }
.input { min-width: 140px; height: 28px; padding: 0 9px; }
.input-search { min-width: 160px; }
.input-full, .textarea-full, .select-full { width: 100%; }
.textarea { min-height: 68px; resize: vertical; line-height: 1.45; padding: 7px 9px; }

.pill-group {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.pill-btn {
  appearance: none;
  border: 1px solid var(--line-strong);
  background: transparent;
  color: var(--fg-muted);
  border-radius: 999px;
  padding: 3px 9px;
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
}
.pill-btn:hover { background: var(--hover); color: var(--fg); }
.pill-btn.is-active {
  background: var(--bg-inv);
  color: var(--fg-inv);
  border-color: var(--bg-inv);
}

/* Metadata Lists, Versions, Payloads */
.grid-2 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}
.meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.meta-dl {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 10px 14px;
  margin: 12px 0 0;
  padding: 10px 0 2px;
  border-top: 1px solid var(--line);
}
.meta-dt {
  font-size: 10.5px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--fg-faint);
}
.meta-dd {
  margin: 2px 0 0;
  font-size: 12.5px;
  color: var(--fg);
  word-break: break-word;
  font-variant-numeric: tabular-nums;
}
.version-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 6px;
}
.version-row {
  appearance: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 9px;
  border-radius: 6px;
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--fg);
  cursor: pointer;
  text-align: left;
  width: 100%;
  transition: border-color 120ms var(--ease-out), background 120ms var(--ease-out);
}
.version-row:hover { border-color: var(--fg-muted); }
.version-row.is-current {
  border-color: var(--fg);
  background: var(--active);
}
.payload {
  margin: 6px 0 0;
  padding: 10px 12px;
  border-radius: 6px;
  background: var(--subtle);
  color: var(--fg);
  font-family: var(--mono);
  font-size: 11.5px;
  line-height: 1.45;
  overflow: auto;
  max-height: 220px;
  white-space: pre-wrap;
  word-break: break-word;
}

/* Status Banners & Alerts */
.status-bar {
  margin: 8px 16px 0;
  padding: 7px 12px;
  border-radius: 6px;
  background: var(--blue-soft);
  color: var(--blue);
  border: 1px solid var(--blue-bd);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12.5px;
}
.alert-danger {
  padding: 9px 12px;
  border-radius: 6px;
  background: var(--red-soft);
  color: var(--red);
  border: 1px solid var(--red-bd);
  font-size: 12.5px;
}
.alert-warning {
  padding: 9px 12px;
  border-radius: 6px;
  background: var(--amber-soft);
  color: var(--amber);
  border: 1px solid var(--amber-bd);
  font-size: 12.5px;
}

/* Empty & Skeleton States */
.empty {
  text-align: center;
  padding: 40px 20px;
  color: var(--fg-muted);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}
.empty-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--fg);
}
.empty-copy {
  margin: 0;
  max-width: 46ch;
  font-size: 13px;
  color: var(--fg-muted);
}

@keyframes skeleton-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}
.skeleton {
  border-radius: 6px;
  background: linear-gradient(90deg, var(--skeleton-base) 25%, var(--skeleton-hi) 50%, var(--skeleton-base) 75%);
  background-size: 200% 100%;
  animation: skeleton-shimmer 1.6s ease-in-out infinite;
}
.skeleton-bar { height: 42px; }
.skeleton-h { height: 22px; width: 42%; }
.skeleton-line { height: 14px; width: 100%; }
.skeleton-line-short { height: 14px; width: 68%; }

/* Keyboard Shortcuts & Modal (sole elevated surface) */
.kbd {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 5px;
  border-radius: 4px;
  border: 1px solid var(--line-strong);
  border-bottom-width: 2px;
  background: var(--subtle);
  color: var(--fg);
  font-family: var(--mono);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1;
  vertical-align: middle;
}
.kbd-list {
  display: flex;
  flex-direction: column;
  margin-top: 12px;
  border-top: 1px solid var(--line);
}
.kbd-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0;
  border-bottom: 1px solid var(--line);
  font-size: 12.5px;
  color: var(--fg-muted);
}
.modal-backdrop {
  position: fixed;
  inset: 0;
  background: var(--modal-backdrop);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  z-index: 50;
}
.modal-dialog {
  width: min(560px, 100%);
  max-height: calc(100vh - 32px);
  overflow-y: auto;
  background: var(--surface);
  color: var(--fg);
  border: 1px solid var(--line-strong);
  border-radius: 12px;
  padding: 18px 20px;
  box-shadow: var(--shadow-lg);
}
.modal-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: -0.015em;
}
.form-field { display: flex; flex-direction: column; gap: 4px; }
.form-label { font-size: 11.5px; font-weight: 500; color: var(--fg-muted); }
.form-hint { font-size: 11px; color: var(--fg-faint); }

/* View: Live Board (Flat Linear Split-Pane) */
.board-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: -0.015em;
  color: var(--fg);
}
.board-live-ind {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--fg-muted);
}
.board-roster-strip {
  padding: 8px 0 10px;
  border-bottom: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.board-roster-strip .roster-inline {
  padding: 0;
  gap: 6px 14px;
  font-size: 12.5px;
}
.board-task-link {
  appearance: none;
  border: 0;
  background: transparent;
  padding: 2px 5px;
  margin: -2px -5px;
  border-radius: 4px;
  color: var(--fg-2);
  font-size: 12.5px;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  cursor: pointer;
  transition: background 120ms var(--ease-out), color 120ms var(--ease-out);
}
.board-task-link:hover {
  background: var(--hover);
  color: var(--fg);
}
.board-task-link .icon {
  width: 11px;
  height: 11px;
  vertical-align: -1px;
  margin-right: 2px;
}
.board-toolbar {
  margin-top: 10px;
  padding-bottom: 10px;
}
.board-tag-claim {
  font-size: 11px;
  font-weight: 600;
  font-family: var(--mono);
  color: var(--amber);
  white-space: nowrap;
}
.board-prose {
  white-space: pre-wrap;
  word-break: break-word;
  max-width: 72ch;
  font-size: 13px;
  line-height: 1.55;
  color: var(--fg-2);
}

/* View: Final Review (Flat Linear 2-Pane Triage) */
.fr-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--bg);
}
.fr-topbar {
  padding: 10px 20px;
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
  flex: none;
  background: var(--bg);
}
.fr-topbar-main {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 220px;
}
.fr-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--fg-muted);
}
.fr-ratio strong {
  color: var(--fg);
  font-weight: 600;
}
.fr-stat.is-fail {
  color: var(--red);
  font-weight: 500;
}
.fr-progress {
  appearance: none;
  -webkit-appearance: none;
  width: 220px;
  max-width: 100%;
  height: 2px;
  border: 0;
  border-radius: 999px;
  overflow: hidden;
  background: var(--line-strong);
  display: block;
}
.fr-progress::-webkit-progress-bar {
  background: var(--line-strong);
  border-radius: 999px;
}
.fr-progress::-webkit-progress-value {
  background: var(--green-dot);
  border-radius: 999px;
  transition: width 180ms var(--ease-out);
}
.fr-progress::-moz-progress-bar {
  background: var(--green-dot);
  border-radius: 999px;
}
.fr-topbar-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 14px;
}
.fr-btn-changes {
  border-color: var(--line-strong);
  color: var(--fg-2);
}
.fr-btn-changes:hover:not(:disabled) {
  border-color: var(--red-bd);
  background: var(--red-soft);
  color: var(--red);
}
.fr-panes {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(300px, 42%) minmax(0, 58%);
}
.fr-list-pane {
  border-right: 1px solid var(--line);
  overflow-y: auto;
  min-width: 0;
  background: var(--bg);
}
.fr-row {
  appearance: none;
  width: 100%;
  min-height: 38px;
  padding: 6px 14px;
  border: 0;
  border-bottom: 1px solid var(--line);
  background: transparent;
  display: flex;
  align-items: center;
  gap: 8px;
  text-align: left;
  cursor: pointer;
  color: var(--fg-2);
  transition: background 100ms var(--ease-out);
}
.fr-row:hover {
  background: var(--hover);
  color: var(--fg);
}
.fr-row.is-selected {
  background: var(--active);
  color: var(--fg);
}
.fr-row:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}
.fr-row-key {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--fg-faint);
  flex: none;
  min-width: 48px;
}
.fr-row.is-selected .fr-row-key {
  color: var(--fg-2);
}
.fr-row-label {
  flex: 1 1 auto;
  min-width: 0;
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fr-row-meta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
}
.fr-media-count {
  font-size: 10.5px;
  color: var(--fg-faint);
  white-space: nowrap;
}
.fr-proof {
  display: inline-flex;
  align-items: center;
  font-family: var(--mono);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.02em;
  padding: 1px 6px;
  border-radius: 999px;
  border: 1px solid transparent;
  white-space: nowrap;
}
.fr-proof-verified {
  background: var(--green-soft);
  color: var(--green);
  border-color: var(--green-bd);
}
.fr-proof-fail {
  background: var(--red-soft);
  color: var(--red);
  border-color: var(--red-bd);
}
.fr-proof-claim {
  background: var(--amber-soft);
  color: var(--amber);
  border-color: var(--amber-bd);
}
.fr-stage-pane {
  overflow-y: auto;
  min-width: 0;
  background: var(--bg);
}
.fr-stage-inner {
  padding: 20px 24px 40px;
  max-width: 820px;
}
.fr-stage-head {
  padding-bottom: 14px;
  border-bottom: 1px solid var(--line);
}
.fr-stage-key {
  font-size: 12px;
  font-weight: 600;
  color: var(--fg-muted);
}
.fr-stage-title {
  margin: 8px 0 12px;
  font-size: 17px;
  font-weight: 600;
  letter-spacing: -0.015em;
  line-height: 1.35;
  color: var(--fg);
  overflow-wrap: anywhere;
}
.fr-verdict-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.fr-vbtn.is-pass {
  background: var(--green-soft);
  border-color: var(--green-bd);
  color: var(--green);
}
.fr-vbtn.is-fail {
  background: var(--red-soft);
  border-color: var(--red-bd);
  color: var(--red);
}
.fr-vbtn.is-reset {
  background: var(--active);
  color: var(--fg);
}
.fr-section {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}
.fr-stage-head + .fr-section {
  border-top: 0;
  padding-top: 4px;
}
.fr-video-wrap {
  margin: 0;
  border: 1px solid var(--line);
  border-radius: 8px;
  overflow: hidden;
  background: var(--surface);
}
.fr-video {
  display: block;
  width: 100%;
  max-height: 360px;
  background: #0c0d10;
}
.fr-media-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 12px;
  padding: 7px 10px;
  border-top: 1px solid var(--line);
  font-size: 12px;
}
.fr-media-caption {
  color: var(--fg-2);
  font-weight: 500;
}
.fr-media-sub {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--fg-faint);
}
.fr-video-fallback {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px 14px;
  background: var(--subtle);
}
.fr-filmstrip {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.fr-thumb {
  appearance: none;
  border: 1px solid var(--line);
  border-radius: 7px;
  background: var(--surface);
  padding: 0;
  overflow: hidden;
  width: 188px;
  text-align: left;
  cursor: pointer;
  transition: border-color 120ms var(--ease-out);
}
.fr-thumb:hover {
  border-color: var(--fg-muted);
}
.fr-thumb-img {
  display: block;
  width: 100%;
  height: 112px;
  object-fit: cover;
  background: var(--subtle);
}
.fr-thumb-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 5px 8px;
  border-top: 1px solid var(--line);
}
.fr-thumb-cap {
  font-size: 11px;
  color: var(--fg-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}
.fr-thumb-sha {
  font-size: 10px;
  color: var(--fg-faint);
  flex: none;
}
.fr-empty-media {
  padding: 12px 14px;
  border: 1px dashed var(--line-strong);
  border-radius: 6px;
}
.fr-obs-row {
  padding: 8px 10px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.fr-obs-cmd {
  display: block;
  font-size: 11.5px;
}
.fr-obs-out {
  max-height: 120px;
  margin-top: 2px;
}
.fr-harness-strip {
  padding: 12px 14px;
  border: 1px solid var(--line-strong);
  border-radius: 8px;
  background: var(--subtle);
}
.fr-cmd-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.fr-cmd-row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.fr-cmd-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--fg-muted);
  width: 52px;
  flex: none;
}
.fr-cmd-code {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  background: var(--surface);
  border: 1px solid var(--line);
  padding: 4px 8px;
}
.fr-lightbox-backdrop {
  z-index: 60;
}
.fr-lightbox-dialog {
  width: min(1280px, 100%);
  height: calc(100vh - 32px);
  max-height: calc(100vh - 32px);
  display: flex;
  flex-direction: column;
  background: var(--surface);
  color: var(--fg);
  border: 1px solid var(--line-strong);
  border-radius: 10px;
  padding: 14px 16px;
  box-shadow: var(--shadow-lg);
}
.fr-lightbox-dialog .btn.is-active {
  background: var(--active);
  border-color: var(--line-strong);
  color: var(--fg);
}
.fr-lightbox-zoom-label {
  min-width: 40px;
  text-align: center;
}
.fr-lightbox-frame {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 6px;
  overflow: auto;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
}
.fr-lightbox-frame.is-pannable {
  cursor: grab;
}
.fr-lightbox-frame.is-dragging {
  cursor: grabbing;
  user-select: none;
}
.fr-lightbox-img {
  display: block;
  flex: none;
  margin: auto;
  max-width: 100%;
  max-height: none;
}
.fr-lightbox-img.is-zoomed {
  max-width: none;
  max-height: none;
}
.fr-lightbox-img.is-fit {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
}

/* Mobile Drawer Backdrop */
.mobile-backdrop { display: none; }

/* Responsive: Drawer & Stacked Panes (<= 860px) */
@media (max-width: 860px) {
  .app-shell,
  .app-shell.sidebar-collapsed {
    grid-template-columns: minmax(0, 1fr);
  }
  .app-shell .sidebar,
  .app-shell.sidebar-collapsed .sidebar {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 0;
    height: auto;
    z-index: 40;
    width: min(260px, calc(100vw - 44px));
    max-width: 260px;
    background: linear-gradient(var(--sidebar-bg), var(--sidebar-bg)), linear-gradient(var(--bg), var(--bg)), var(--surface-solid);
    border-right: 1px solid var(--line);
    box-shadow: var(--shadow-lg);
    visibility: hidden;
    pointer-events: none;
    transform: translateX(-100%);
    transition: transform 180ms var(--ease-out), visibility 0s linear 180ms;
  }
  .app-shell.mobile-open .sidebar,
  .app-shell.sidebar-collapsed.mobile-open .sidebar {
    visibility: visible;
    pointer-events: auto;
    transform: translateX(0);
    transition: transform 180ms var(--ease-out), visibility 0s linear 0s;
  }
  .app-shell.mobile-open .mobile-backdrop {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 30;
    background: var(--modal-backdrop);
  }
  .sb-mobile-close,
  .icon-btn.sb-mobile-close {
    display: inline-flex;
  }
  .split-full,
  .split-full-reviews,
  .graph-shell {
    grid-template-columns: minmax(0, 1fr);
    height: auto;
  }
  .split-left,
  .split-right {
    padding: 16px;
    overflow: visible;
  }
  .split-right,
  .graph-drawer {
    border-left: 0;
    border-top: 1px solid var(--line);
    height: auto;
  }
  .graph-main {
    height: auto;
  }
  .kg-canvas-wrap,
  .graph-canvas {
    height: 420px;
    flex: 0 0 420px;
  }
  .dag-canvas-wrap {
    height: 260px;
  }
  .dag-canvas-wrap.is-expanded {
    height: 420px;
    min-height: 320px;
  }
  .dag-hint {
    display: none;
  }
  .kg-hint {
    margin-left: 0;
    width: 100%;
  }
  .page-pad,
  .page-pad-wide {
    padding: 18px 16px 40px;
  }
  .seg-tabs {
    row-gap: 6px;
  }
  .seg-tab.is-active::after {
    bottom: -1px;
  }
  .controls-divider {
    display: none;
  }
  .deck-table-head,
  .deck-hide-sm {
    display: none;
  }
  .deck-row {
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
    padding: 11px 4px;
    min-height: 0;
  }
  .deck-row-hit {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 3px;
    width: 100%;
    min-width: 0;
    min-height: 0;
    padding: 0;
  }
  .deck-title-cell,
  .deck-title,
  .deck-meta {
    width: 100%;
    max-width: 100%;
    white-space: normal;
    overflow-wrap: anywhere;
  }
  .deck-actions {
    display: flex;
    justify-content: flex-start;
    flex-wrap: wrap;
    gap: 6px;
    width: 100%;
  }
  .flat-row {
    align-items: center;
    flex-wrap: wrap;
    gap: 4px 8px;
  }
  .flat-row-id {
    width: auto;
  }
  .flat-row-title {
    flex: 1 1 160px;
    white-space: normal;
    overflow-wrap: anywhere;
  }
  .flat-row-meta {
    margin-left: auto;
    flex-wrap: wrap;
  }
  .grid-2,
  .finding-grid,
  .meta-dl {
    grid-template-columns: 1fr;
  }
  .search-input {
    width: 100%;
    min-width: 0;
  }
  .fr-shell {
    height: auto;
  }
  .fr-topbar {
    padding: 10px 14px;
  }
  .fr-progress {
    width: 100%;
  }
  .fr-panes {
    grid-template-columns: minmax(0, 1fr);
    min-height: auto;
  }
  .fr-list-pane {
    border-right: 0;
    border-bottom: 1px solid var(--line);
    max-height: 280px;
  }
  .fr-stage-inner {
    padding: 16px 14px 32px;
  }
  .fr-thumb {
    width: calc(50% - 5px);
  }
  .fr-cmd-row {
    flex-wrap: wrap;
  }
  .fr-cmd-code {
    width: 100%;
    white-space: normal;
    word-break: break-all;
  }
}

/* Compact Mobile Topbar (<= 520px) */
@media (max-width: 520px) {
  .crumb-prefix {
    display: none;
  }
  .topbar {
    padding: 0 10px;
  }
  .ghost-btn {
    padding: 0 7px;
    font-size: 12px;
  }
  .modal-backdrop { padding: 8px; }
  .modal-dialog { padding: 14px; max-height: calc(100vh - 16px); }
}

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    transition-duration: 0.01ms !important;
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
  }
}
`;
