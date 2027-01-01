function svg(paths: string, extraClass = ''): string {
  const cls = extraClass ? `icon ${extraClass}` : 'icon';
  return `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" class="${cls}" aria-hidden="true">${paths}</svg>`;
}

export function iconChevronRight(): string {
  return svg('<path d="M6 3.5l4.5 4.5L6 12.5" />', 'icon-chevron');
}

export function iconClose(): string {
  return svg('<path d="M4 4l8 8M12 4l-8 8" />');
}

export function iconPlus(): string {
  return svg('<path d="M8 3.2v9.6M3.2 8h9.6" />');
}

export function iconMinus(): string {
  return svg('<path d="M3.2 8h9.6" />');
}

export function iconMaximize(): string {
  return svg('<path d="M6 2.5H2.5V6M10 2.5h3.5V6M13.5 10v3.5H10M2.5 10v3.5H6" />');
}

export function iconRefresh(): string {
  return svg(
    '<path d="M13 6.5A5.2 5.2 0 1 0 13.2 9.5" /><path d="M13 3v3.5H9.5" />'
  );
}

export function iconPulse(): string {
  return svg('<path d="M1.8 8h2.6l1.8-4.2 3.2 8.4L11.2 8h3" />');
}

export function iconLock(): string {
  return svg(
    '<rect x="3.2" y="7" width="9.6" height="6.2" rx="1.4" /><path d="M5.4 7V5.2a2.6 2.6 0 0 1 5.2 0V7" />'
  );
}

export function iconCheck(): string {
  return svg('<path d="M3.2 8.4l3.1 3.1 6.5-6.8" />');
}

export function iconAlert(): string {
  return svg(
    '<path d="M8 2.4L14 13H2L8 2.4z" /><path d="M8 6.4v3.2" /><circle cx="8" cy="11.4" r="0.4" fill="currentColor" stroke="none" />'
  );
}

export function iconArrowRight(): string {
  return svg('<path d="M3 8h9.5M9 4.5L12.5 8 9 11.5" />', 'icon-inline');
}

export function iconSwap(): string {
  return svg(
    '<path d="M2.5 5.5h10.5M10.5 3l2.5 2.5L10.5 8M13.5 10.5H3M5.5 8L3 10.5 5.5 13" />',
    'icon-inline'
  );
}

export function iconSearch(): string {
  return svg('<circle cx="7" cy="7" r="4.2" /><path d="M10.2 10.2L13.5 13.5" />');
}

export function iconInbox(): string {
  return svg(
    '<path d="M2.4 9.2L4.2 3.5h7.6l1.8 5.7v3.4a1.2 1.2 0 0 1-1.2 1.2H3.6a1.2 1.2 0 0 1-1.2-1.2V9.2z" /><path d="M2.4 9.2h3.4l1.1 1.6h2.2l1.1-1.6h3.4" />',
    'icon-lg'
  );
}

export function iconStatus(status: string): string {
  const slug =
    String(status || '')
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9_]+/g, '_')
      .replace(/^_+|_+$/g, '') || 'pending';
  let inner: string;
  switch (slug) {
    case 'accepted':
    case 'approve':
    case 'pass':
      inner = '<circle cx="8" cy="8" r="5.6" /><path d="M5.5 8.1l1.7 1.7 3.3-3.5" />';
      break;
    case 'in_progress':
      inner =
        '<circle cx="8" cy="8" r="5.6" /><path d="M8 2.4a5.6 5.6 0 0 1 0 11.2z" fill="currentColor" stroke="none" />';
      break;
    case 'ready':
    case 'active':
      inner =
        '<circle cx="8" cy="8" r="5.6" /><circle cx="8" cy="8" r="2.2" fill="currentColor" stroke="none" />';
      break;
    case 'paused':
      inner = '<circle cx="8" cy="8" r="5.6" /><path d="M6.4 5.8v4.4M9.6 5.8v4.4" />';
      break;
    case 'cancelled':
      inner = '<circle cx="8" cy="8" r="5.6" /><path d="M5.9 5.9l4.2 4.2M10.1 5.9l-4.2 4.2" />';
      break;
    case 'blocked':
    case 'findings':
    case 'changes_requested':
    case 'fail':
      inner =
        '<circle cx="8" cy="8" r="5.6" /><path d="M8 5.1v3.3" /><circle cx="8" cy="10.9" r="0.7" fill="currentColor" stroke="none" />';
      break;
    case 'pending':
    case 'handed_back':
    case 'waived':
    default:
      inner = '<circle cx="8" cy="8" r="5.6" stroke-dasharray="2.6 2.2" />';
      break;
  }
  return svg(inner, `icon-status status-glyph-${slug}`);
}

export function iconKeyboard(): string {
  return svg(
    '<rect x="1.8" y="3.8" width="12.4" height="8.4" rx="1.5" /><path d="M4.6 6.7h.6M7.2 6.7h.6M9.8 6.7h.6M5 9.4h6" />'
  );
}

export function iconCopy(): string {
  return svg(
    '<rect x="5.4" y="5.4" width="7.8" height="7.8" rx="1.4" /><path d="M3.4 10.6H3a1.2 1.2 0 0 1-1.2-1.2V3A1.2 1.2 0 0 1 3 1.8h6.4A1.2 1.2 0 0 1 10.6 3v.4" />'
  );
}

export function iconHub(): string {
  return svg(
    '<circle cx="8" cy="8" r="2.1" /><circle cx="8" cy="2.6" r="1.4" /><circle cx="3.3" cy="11.4" r="1.4" /><circle cx="12.7" cy="11.4" r="1.4" /><path d="M8 4v1.9M6.2 9.1L4.5 10.6M9.8 9.1l1.7 1.5" />'
  );
}

export function iconExternalLink(): string {
  return svg(
    '<path d="M9.5 2.5h4v4M13.5 2.5L7.6 8.4M12.2 9.2v3a1.3 1.3 0 0 1-1.3 1.3H3.8a1.3 1.3 0 0 1-1.3-1.3V5.1a1.3 1.3 0 0 1 1.3-1.3h3" />'
  );
}

export function iconSun(): string {
  return svg(
    '<circle cx="8" cy="8" r="2.8" /><path d="M8 1.8v1.4M8 12.8v1.4M1.8 8h1.4M12.8 8h1.4M3.6 3.6l1 1M11.4 11.4l1 1M12.4 3.6l-1 1M4.6 11.4l-1 1" />'
  );
}

export function iconMoon(): string {
  return svg(
    '<path d="M13 9.7A5.4 5.4 0 0 1 6.3 3a5.4 5.4 0 1 0 6.7 6.7z" />'
  );
}

export function iconSidebar(): string {
  return svg(
    '<rect x="2" y="2.6" width="12" height="10.8" rx="1.6" /><path d="M5.8 2.6v10.8" />'
  );
}

export function iconGrid(): string {
  return svg(
    '<rect x="2.2" y="2.2" width="4.8" height="4.8" rx="1" /><rect x="9" y="2.2" width="4.8" height="4.8" rx="1" /><rect x="2.2" y="9" width="4.8" height="4.8" rx="1" /><rect x="9" y="9" width="4.8" height="4.8" rx="1" />'
  );
}

export function iconHome(): string {
  return svg(
    '<path d="M2.4 7.2L8 2.4l5.6 4.8v5.2a1.2 1.2 0 0 1-1.2 1.2H3.6a1.2 1.2 0 0 1-1.2-1.2V7.2z" /><path d="M6.2 13.6V9.4h3.6v4.2" />'
  );
}

export function iconDag(): string {
  return svg(
    '<circle cx="3.6" cy="4.4" r="1.6" /><circle cx="3.6" cy="11.6" r="1.6" /><circle cx="12.4" cy="8" r="1.6" /><path d="M5.2 4.4h2a1.6 1.6 0 0 1 1.6 1.6v.4a1.6 1.6 0 0 0 1.6 1.6h.4M5.2 11.6h2a1.6 1.6 0 0 0 1.6-1.6v-.4a1.6 1.6 0 0 1 1.6-1.6h.4" />'
  );
}

export function iconGraph(): string {
  return svg(
    '<circle cx="4" cy="8" r="1.7" /><circle cx="11.8" cy="4" r="1.7" /><circle cx="11.8" cy="12" r="1.7" /><path d="M5.5 7.2l4.8-2.4M5.5 8.8l4.8 2.4M11.8 5.7v4.6" />'
  );
}

export function iconReviews(): string {
  return svg(
    '<path d="M8 2.2l4.8 2v3.6c0 3-2 5.1-4.8 6-2.8-.9-4.8-3-4.8-6V4.2L8 2.2z" /><path d="M5.9 8.1l1.5 1.5 2.8-3" />'
  );
}

export function iconBoard(): string {
  return svg(
    '<rect x="2" y="2.5" width="12" height="11" rx="1.6" /><path d="M5 6h6M5 8.5h4.5M5 11h3" /><circle cx="11.2" cy="11" r="0.8" fill="currentColor" stroke="none" />'
  );
}

export function iconFinalReview(): string {
  return svg(
    '<rect x="2.2" y="2.4" width="11.6" height="11.2" rx="1.6" /><path d="M5 6.4l1.4 1.4 2.4-2.6M5 10.6h6" />'
  );
}

export function iconVideo(): string {
  return svg(
    '<rect x="1.8" y="3.6" width="9.2" height="8.8" rx="1.4" /><path d="M11 6.5l3.2-1.8v6.6L11 9.5z" />'
  );
}

export function iconImage(): string {
  return svg(
    '<rect x="2" y="2.6" width="12" height="10.8" rx="1.4" /><circle cx="5.4" cy="6" r="1" /><path d="M2.6 11.6l3.2-3.2 2.4 2.4 2.2-2.2 3 3" />'
  );
}

export function iconChevronLeft(): string {
  return svg('<path d="M10 3.5L5.5 8 10 12.5" />');
}

export function iconTerminal(): string {
  return svg(
    '<rect x="1.8" y="2.6" width="12.4" height="10.8" rx="1.5" /><path d="M4.6 6.2l2 1.8-2 1.8M8.2 9.8h3.2" />'
  );
}

export function iconBrandMark(): string {
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" class="icon icon-brand" aria-hidden="true"><defs><clipPath id="brand-swirl-clip"><circle cx="12" cy="12" r="9.5" /></clipPath></defs><g stroke="currentColor" stroke-width="1.45" clip-path="url(#brand-swirl-clip)"><path d="M10.50 8.39L20.79 8.39" /><path d="M8.39 10.50L13.07 5.83L19.22 5.83" /><path d="M8.39 7.21L13.05 2.56" /><path d="M15.61 10.50L15.61 20.79" /><path d="M13.50 8.39L18.18 13.07L18.18 19.22" /><path d="M16.79 8.39L21.44 13.05" /><path d="M13.50 15.61L3.21 15.61" /><path d="M15.61 13.50L10.93 18.18L4.78 18.18" /><path d="M15.61 16.79L10.95 21.44" /><path d="M8.39 13.50L8.39 3.21" /><path d="M10.50 15.61L5.83 10.93L5.83 4.78" /><path d="M7.21 15.61L2.56 10.95" /></g><circle cx="12" cy="12" r="9.5" stroke="currentColor" stroke-width="1.45" /></svg>';
}
