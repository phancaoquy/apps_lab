import { iconChevronRight, iconCopy, iconStatus } from './icons';
import type { ObsFilter, ObservationItem, ReviewFinding, ReviewItem, SnapshotActive } from './types';
import { esc, safeSlug, shortHash, shortTime, truncate } from './utils';

function severityClass(sev: string | undefined): string {
  const s = safeSlug(sev);
  if (s === 'critical' || s === 'p0' || s === 'blocker') return 'sev-critical';
  if (s === 'high' || s === 'p1') return 'sev-high';
  if (s === 'medium' || s === 'p2' || s === 'warn' || s === 'warning') return 'sev-medium';
  if (s === 'low' || s === 'p3') return 'sev-low';
  return 'sev-info';
}

function isHighSeverity(sev: string | undefined): boolean {
  const s = safeSlug(sev);
  return (
    s === 'critical' ||
    s === 'p0' ||
    s === 'blocker' ||
    s === 'high' ||
    s === 'p1' ||
    s === 'medium' ||
    s === 'p2' ||
    s === 'warn' ||
    s === 'warning'
  );
}

function isStructuredFinding(value: unknown): value is ReviewFinding {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const r = value as Record<string, unknown>;
  return (
    'severity' in r ||
    'title' in r ||
    'location' in r ||
    'trigger' in r ||
    'consequence' in r ||
    'evidence' in r ||
    'counterevidence_or_unknown' in r
  );
}

function renderFinding(
  item: unknown,
  reviewId: string,
  index: number,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean
): string {
  if (typeof item === 'string') {
    return `<div class="finding-row small">${esc(item)}</div>`;
  }
  if (!isStructuredFinding(item)) {
    return `<div class="finding-row"><pre class="insp-code">${esc(JSON.stringify(item, null, 2))}</pre></div>`;
  }

  const sev = item.severity ? String(item.severity) : 'info';
  const fields: Array<[string, unknown]> = [
    ['Location', item.location],
    ['Trigger', item.trigger],
    ['Consequence', item.consequence],
    ['Evidence', item.evidence],
    ['Counterevidence / Unknown', item.counterevidence_or_unknown],
  ];
  const visibleFields = fields.filter(
    ([, val]) => val !== undefined && val !== null && String(val).trim() !== ''
  );
  const fKey = `finding:${reviewId}:${index}`;
  const open = isDetailOpen(fKey, isHighSeverity(sev));

  return `
    <details class="finding-row" data-detail-key="${esc(fKey)}" ${open ? 'open' : ''}>
      <summary>
        ${iconChevronRight()}
        <div class="row-summary-main">
          <div class="row wrap gap-xs">
            <span class="badge ${severityClass(sev)}">${esc(sev.toUpperCase())}</span>
            ${item.title ? `<strong class="small">${esc(item.title)}</strong>` : ''}
          </div>
          ${item.location ? `<div class="mono xs subtle">${esc(truncate(String(item.location), 90))}</div>` : ''}
        </div>
      </summary>
      ${
        visibleFields.length > 0
          ? `<div class="finding-body">
               <div class="finding-grid">
                 ${visibleFields
                   .map(
                     ([label, val]) => `
                     <div>
                       <div class="finding-field-label">${esc(label)}</div>
                       <div>${esc(typeof val === 'string' ? val : JSON.stringify(val))}</div>
                     </div>`
                   )
                   .join('')}
               </div>
             </div>`
          : ''
      }
    </details>
  `;
}

function renderReviewInspector(
  r: ReviewItem,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean
): string {
  return `
    <aside class="split-right inspector-pane" aria-label="Review inspector" tabindex="-1">
      <div class="row wrap between gap-xs">
        <div class="row wrap gap-xs">
          ${iconStatus(r.verdict)}
          <span class="badge status-${safeSlug(r.verdict)}">${esc(r.verdict)}</span>
          ${r.is_stale ? '<span class="badge status-blocked">STALE</span>' : ''}
          <span class="xs muted">${r.findings.length} finding${r.findings.length === 1 ? '' : 's'}</span>
          ${r.candidate_ref ? `<span class="badge badge-head">${esc(shortHash(r.candidate_ref))}</span>` : ''}
        </div>
        <button type="button" class="btn btn-xs copy-btn" data-copy-text="${esc(r.id)}" aria-label="Copy review ID ${esc(r.id)}" title="Copy full review ID">
          ${iconCopy()}
          <span class="mono xs">${esc(truncate(r.id, 18))}</span>
        </button>
      </div>

      <h2 class="insp-title prose">${esc(r.mandate_question)}</h2>

      <div class="meta-row mono xs faint">
        <span>${esc(r.task_id ?? 'assignment')}</span>
        <span>·</span>
        <span>rev ${r.brief_revision}</span>
        ${r.stale_reason ? `<span>·</span><span>${esc(r.stale_reason)}</span>` : ''}
      </div>

      ${r.waiver_authority ? `<div class="alert-warning small mt-sm">Waived by: <strong>${esc(r.waiver_authority)}</strong></div>` : ''}

      <div class="insp-block">
        <div class="insp-label">Findings (${r.findings.length})</div>
        ${
          r.findings.length > 0
            ? `<div class="finding-list">
                 ${r.findings.map((f, idx) => renderFinding(f, r.id, idx, isDetailOpen)).join('')}
               </div>`
            : '<div class="small muted mt-xs">No findings reported.</div>'
        }
      </div>
    </aside>
  `;
}

function renderObsInspector(
  o: ObservationItem,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean
): string {
  const obsKey = `obs:${o.id}`;
  const isPass = o.exit_code === 0;
  const isOpen = isDetailOpen(obsKey, true);

  return `
    <aside class="split-right inspector-pane" aria-label="Observation inspector" tabindex="-1">
      <div class="row wrap between gap-xs">
        <div class="row wrap gap-xs">
          ${iconStatus(isPass ? 'pass' : 'fail')}
          <span class="check-tag ${isPass ? '' : 'check-tag-fail'}">${isPass ? 'PASS' : 'FAIL'} · exit=${o.exit_code}</span>
          ${o.git_head ? `<span class="badge badge-head">HEAD ${esc(shortHash(o.git_head))}</span>` : ''}
          <span class="chip chip-muted">${esc(o.task_id ?? 'assignment')}</span>
        </div>
        <button type="button" class="btn btn-xs copy-btn" data-copy-text="${esc(o.id)}" aria-label="Copy observation ID ${esc(o.id)}" title="Copy full observation ID">
          ${iconCopy()}
          <span class="mono xs">${esc(truncate(o.id, 18))}</span>
        </button>
      </div>

      <div class="insp-block">
        <div class="insp-label">Command</div>
        <div><code>${esc(o.command)}</code></div>
        <div class="meta-row mono xs faint mt-xs">
          <span>${esc(shortTime(o.created_at))}</span>
          ${o.git_diff_stat ? `<span>·</span><span>${esc(o.git_diff_stat)}</span>` : ''}
        </div>
      </div>

      <div class="insp-block">
        <div class="insp-label">Output Excerpt</div>
        ${
          o.output_excerpt
            ? `<details class="sub-disclosure mt-xs" data-detail-key="${esc(obsKey)}" ${isOpen ? 'open' : ''}>
                 <summary>${iconChevronRight()}<span>Toggle output excerpt</span></summary>
                 <div class="sub-disclosure-body">
                   <pre class="insp-code">${esc(o.output_excerpt)}</pre>
                 </div>
               </details>`
            : '<div class="small muted mt-xs">No output excerpt recorded.</div>'
        }
      </div>
    </aside>
  `;
}

export function renderReviews(
  active: SnapshotActive,
  obsFilter: ObsFilter,
  obsSearch: string,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean = (_k, d) => d,
  selectedReviewId: string | null = null,
  selectedObsId: string | null = null
): { html: string; visibleReviewIds: string[]; visibleObsIds: string[] } {
  const allObs = active.observations;
  const passCount = allObs.filter((o) => o.exit_code === 0).length;
  const failCount = allObs.filter((o) => o.exit_code !== 0).length;
  const needle = obsSearch.trim().toLowerCase();

  const filteredObs = allObs.filter((o) => {
    if (obsFilter === 'pass' && o.exit_code !== 0) return false;
    if (obsFilter === 'fail' && o.exit_code === 0) return false;
    if (!needle) return true;
    return (
      o.command.toLowerCase().includes(needle) ||
      o.output_excerpt.toLowerCase().includes(needle) ||
      (o.task_id ?? '').toLowerCase().includes(needle) ||
      (o.git_head ?? '').toLowerCase().includes(needle) ||
      o.id.toLowerCase().includes(needle)
    );
  });

  const sortedReviews = [...active.reviews].sort((a, b) => {
    if (a.is_stale !== b.is_stale) return a.is_stale ? 1 : -1;
    return 0;
  });

  const visibleReviewIds = sortedReviews.map((r) => r.id);
  const visibleObsIds = filteredObs.map((o) => o.id);

  const activeObs = selectedObsId
    ? filteredObs.find((o) => o.id === selectedObsId) ?? null
    : null;
  const activeReview = activeObs
    ? null
    : (selectedReviewId
        ? sortedReviews.find((r) => r.id === selectedReviewId)
        : undefined) ??
      sortedReviews[0] ??
      null;
  const fallbackObs = !activeObs && !activeReview ? filteredObs[0] ?? null : null;
  const shownObs = activeObs ?? fallbackObs;

  const reviewsHtml =
    sortedReviews.length === 0
      ? `<div class="empty">
           <p class="empty-title">No reviews requested</p>
           <p class="empty-copy">Use <code>slp_review_manage</code> to request an independent review pinned to a brief revision.</p>
         </div>`
      : sortedReviews
          .map((r) => {
            const isSel = activeReview?.id === r.id;
            return `
              <button
                type="button"
                class="flat-row ${isSel ? 'is-selected' : ''}"
                data-review-id="${esc(r.id)}"
                ${isSel ? 'aria-current="true"' : ''}
              >
                ${iconStatus(r.verdict)}
                <span class="flat-row-id">${esc(truncate(r.id, 13))}</span>
                <span class="flat-row-title">${esc(truncate(r.mandate_question, 72))}</span>
                <span class="flat-row-meta">
                  ${r.is_stale ? '<span class="faint">STALE</span>' : ''}
                  <span class="mono faint">${r.findings.length}f</span>
                  ${r.candidate_ref ? `<span class="badge badge-head">${esc(shortHash(r.candidate_ref))}</span>` : ''}
                </span>
              </button>`;
          })
          .join('');

  const obsHtml =
    allObs.length === 0
      ? `<div class="empty">
           <p class="empty-title">No observations recorded</p>
           <p class="empty-copy">Run verification commands and log them via <code>slp_observation_record</code>.</p>
         </div>`
      : filteredObs.length === 0
        ? `<div class="empty">
             <p class="empty-title">No matching observations</p>
             <p class="empty-copy">Current filter hides all ${allObs.length} recorded observation(s).</p>
             <button type="button" class="btn btn-sm" data-action="clear-obs-filters">Reset filters</button>
           </div>`
        : filteredObs
            .map((o) => {
              const isSel = shownObs?.id === o.id;
              const isPass = o.exit_code === 0;
              return `
                <button
                  type="button"
                  class="flat-row ${isSel ? 'is-selected' : ''}"
                  data-obs-id="${esc(o.id)}"
                  ${isSel ? 'aria-current="true"' : ''}
                >
                  ${iconStatus(isPass ? 'pass' : 'fail')}
                  <span class="flat-row-id">${esc(truncate(o.id, 13))}</span>
                  <span class="flat-row-title mono">${esc(truncate(o.command, 68))}</span>
                  <span class="flat-row-meta">
                    ${o.git_head ? `<span class="badge badge-head">${esc(shortHash(o.git_head))}</span>` : ''}
                    <span class="check-tag ${isPass ? '' : 'check-tag-fail'}">${isPass ? 'PASS' : 'FAIL'}</span>
                  </span>
                </button>`;
            })
            .join('');

  const inspectorHtml = shownObs
    ? renderObsInspector(shownObs, isDetailOpen)
    : activeReview
      ? renderReviewInspector(activeReview, isDetailOpen)
      : `<aside class="split-right inspector-pane" aria-label="Inspector">
           <div class="empty">
             <p class="empty-title">Nothing selected</p>
             <p class="empty-copy">Select a review mandate or measured observation to inspect details.</p>
           </div>
         </aside>`;

  const html = `
    <div class="split-full split-full-reviews">
      <div class="split-left">
        <div class="ov-section-head">
          <h3 class="insp-label">Review Mandates (${active.reviews.length})</h3>
          <span class="xs faint">Non-stale first</span>
        </div>
        <div>
          ${reviewsHtml}
        </div>

        <div class="ov-section-head mt-sm">
          <h3 class="insp-label">Measured Observations (${filteredObs.length}/${allObs.length})</h3>
          <div class="row wrap gap-xs">
            <div class="kg-pill-tabs" role="group" aria-label="Observation filter">
              <button type="button" class="kg-filter ${obsFilter === 'all' ? 'is-active' : ''}" data-obs-filter="all">All (${allObs.length})</button>
              <button type="button" class="kg-filter ${obsFilter === 'pass' ? 'is-active' : ''}" data-obs-filter="pass">Pass (${passCount})</button>
              <button type="button" class="kg-filter ${obsFilter === 'fail' ? 'is-active' : ''}" data-obs-filter="fail">Fail (${failCount})</button>
            </div>
            <input id="obs-search" type="search" class="search-input" placeholder="Filter checks..." value="${esc(obsSearch)}" aria-label="Filter observations" />
          </div>
        </div>
        <div>
          ${obsHtml}
        </div>
      </div>

      ${inspectorHtml}
    </div>
  `;

  return { html, visibleReviewIds, visibleObsIds };
}
