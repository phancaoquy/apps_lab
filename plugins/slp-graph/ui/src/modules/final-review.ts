import {
  iconAlert,
  iconChevronLeft,
  iconChevronRight,
  iconClose,
  iconCopy,
  iconExternalLink,
  iconImage,
  iconMinus,
  iconPlus,
  iconStatus,
  iconTerminal,
  iconVideo,
} from '../icons';
import type {
  HarnessAadr06Context,
  HostCaps,
  ManualCheckItem,
  MediaArtifactItem,
  ObservationItem,
  SnapshotActive,
} from '../types';
import { esc, shortHash, shortTime, truncate } from '../utils';

export type ReviewFilter = 'all' | 'pending' | 'pass' | 'fail';

export interface FinalReviewState {
  filter: ReviewFilter;
  selectedAcKey: string | null;
  noteDrafts: Map<string, string>;
  lightboxMediaId: string | null;
  isBusy: boolean;
  isStandaloneWeb: boolean;
  slpEnabled: boolean;
}

export interface FinalReviewRenderResult {
  html: string;
  visibleAcKeys: string[];
  activeAcKey: string | null;
  lightboxImageIds: string[];
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function matchesAcToken(haystack: string, acKey: string): boolean {
  const key = acKey.trim();
  if (!key || !haystack) return false;
  const re = new RegExp(`(^|[^a-z0-9])${escapeRegExp(key)}([^a-z0-9]|$)`, 'i');
  return re.test(haystack);
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function getProjectedManualChecks(active: SnapshotActive): ManualCheckItem[] {
  if (Array.isArray(active.manual_checks) && active.manual_checks.length > 0) {
    return active.manual_checks;
  }
  const acs = active.assignment.acceptance_criteria ?? [];
  return acs.map((label, idx) => {
    const m = String(label ?? '').match(/^(AC-\d+)\b/i);
    const acKey = m ? m[1].toUpperCase() : `ac:${idx + 1}`;
    return {
      id: `proj_${active.assignment.id}_${acKey}`,
      assignment_id: active.assignment.id,
      ac_key: acKey,
      label: String(label ?? acKey),
      verdict: 'PENDING',
      notes: '',
      reviewer: 'human',
      brief_revision: active.assignment.brief_revision,
      updated_at: active.assignment.updated_at,
    };
  });
}

function findMatchingObservations(
  active: SnapshotActive,
  acKey: string,
  acMedia: MediaArtifactItem[]
): ObservationItem[] {
  const mediaIds = new Set(acMedia.map((m) => m.id));
  return active.observations.filter((o) => {
    if (o.source_ref && (mediaIds.has(o.source_ref) || matchesAcToken(o.source_ref, acKey))) {
      return true;
    }
    if (matchesAcToken(o.command, acKey)) return true;
    if (matchesAcToken(o.output_excerpt, acKey)) return true;
    return false;
  });
}

function getProofStatus(
  active: SnapshotActive,
  acKey: string,
  matchingObs: ObservationItem[]
): 'VERIFIED' | 'FAIL' | 'CLAIM ONLY' {
  if (matchingObs.some((o) => o.exit_code === 0)) return 'VERIFIED';
  if (matchingObs.length > 0) return 'FAIL';
  const claimed = active.handbacks.some(
    (hb) =>
      hb.claimed_checks.some((c) => matchesAcToken(c, acKey)) ||
      matchesAcToken(hb.summary, acKey)
  );
  if (claimed) return 'CLAIM ONLY';
  return 'CLAIM ONLY';
}

function renderProofBadge(status: 'VERIFIED' | 'FAIL' | 'CLAIM ONLY'): string {
  if (status === 'VERIFIED') {
    return '<span class="fr-proof fr-proof-verified">VERIFIED</span>';
  }
  if (status === 'FAIL') {
    return '<span class="fr-proof fr-proof-fail">OBS FAIL</span>';
  }
  return '<span class="fr-proof fr-proof-claim">CLAIM ONLY</span>';
}

function stripAcPrefix(label: string, acKey: string): string {
  const clean = String(label ?? '').trim();
  const key = String(acKey ?? '').trim();
  if (!clean || !key) return clean;
  const re = new RegExp(`^${escapeRegExp(key)}(?:\\s*[:\\-–—]\\s*|\\s+)`, 'i');
  const stripped = clean.replace(re, '').trim();
  return stripped || clean;
}

function renderMediaCounts(media: MediaArtifactItem[]): string {
  const imgCount = media.filter((m) => m.kind === 'image').length;
  const vidCount = media.filter((m) => m.kind === 'video').length;
  const parts: string[] = [];
  if (imgCount > 0) parts.push(`${imgCount} img`);
  if (vidCount > 0) parts.push(`${vidCount} vid`);
  if (parts.length === 0) return '';
  return `<span class="fr-media-count mono">${parts.join(' · ')}</span>`;
}

function renderVideoBlock(
  videos: MediaArtifactItem[],
  isStandaloneWeb: boolean,
  heading: string
): string {
  if (videos.length === 0) return '';
  return `
    <div class="fr-section">
      <div class="insp-label row gap-2xs">${iconVideo()}<span>${esc(heading)} (${videos.length})</span></div>
      <div class="stack gap-sm">
        ${videos
          .map((v) => {
            const metaLine = [
              v.ac_key ? `<span class="mono">${esc(v.ac_key)}</span>` : '',
              v.sha256 ? `<span class="mono">sha256:${esc(shortHash(v.sha256))}</span>` : '',
              v.byte_size > 0 ? `<span class="mono">${esc(formatBytes(v.byte_size))}</span>` : '',
            ]
              .filter(Boolean)
              .join('<span>·</span>');

            if (isStandaloneWeb) {
              return `
                <figure class="fr-video-wrap">
                  <video class="fr-video" controls preload="auto" src="${esc(v.url)}"></video>
                  <figcaption class="fr-media-meta">
                    <span class="fr-media-caption">${esc(v.caption || v.ac_key || v.id)}</span>
                    <span class="fr-media-sub">${metaLine}</span>
                  </figcaption>
                </figure>`;
            }
            return `
              <div class="fr-video-fallback">
                <div class="row between gap-sm wrap">
                  <div class="row gap-xs grow">
                    ${iconVideo()}
                    <div class="stack">
                      <span class="small">${esc(v.caption || v.ac_key || v.id)}</span>
                      <span class="fr-media-sub">${metaLine}</span>
                    </div>
                  </div>
                  <button type="button" class="btn btn-sm" data-action="open-browser">
                    ${iconExternalLink()}
                    <span>Open in Browser</span>
                  </button>
                </div>
              </div>`;
          })
          .join('')}
      </div>
    </div>
  `;
}

function renderFilmstripBlock(images: MediaArtifactItem[], heading: string): string {
  if (images.length === 0) return '';
  return `
    <div class="fr-section">
      <div class="insp-label row gap-2xs">${iconImage()}<span>${esc(heading)} (${images.length})</span></div>
      <div class="fr-filmstrip">
        ${images
          .map(
            (img) => `
            <button type="button" class="fr-thumb" data-lightbox-media="${esc(img.id)}" aria-label="Open screenshot ${esc(img.caption || img.ac_key || img.id)}">
              <img class="fr-thumb-img" src="${esc(img.url)}" alt="${esc(img.caption || img.ac_key || 'Review screenshot')}" />
              <span class="fr-thumb-meta">
                <span class="fr-thumb-cap">${esc(truncate(img.caption || img.ac_key || img.id, 30))}</span>
                ${img.sha256 ? `<span class="mono fr-thumb-sha">${esc(shortHash(img.sha256))}</span>` : ''}
              </span>
            </button>`
          )
          .join('')}
      </div>
    </div>
  `;
}

function renderHarnessStrip(ctx: HarnessAadr06Context): string {
  const shortCommit = ctx.commit_sha ? shortHash(ctx.commit_sha) : 'n/a';
  return `
    <div class="fr-section fr-harness-strip">
      <div class="row between gap-sm wrap">
        <div class="insp-label row gap-2xs">
          ${iconTerminal()}
          <span>AADR-06 SSH Sign-Off</span>
        </div>
        <div class="row gap-xs wrap mono xs faint">
          <span>${esc(ctx.unit)}</span>
          ${ctx.task_id ? `<span>·</span><span>${esc(ctx.task_id)}</span>` : ''}
          <span>·</span>
          <span>${esc(shortCommit)}</span>
          ${ctx.proof_status ? `<span>·</span><span>${esc(ctx.proof_status)}</span>` : ''}
          ${ctx.ui_probe_mode ? `<span>·</span><span>${esc(ctx.ui_probe_mode)}</span>` : ''}
        </div>
      </div>

      ${
        ctx.security_changed
          ? `<div class="alert-danger small row gap-xs mt-xs" role="alert">
               ${iconAlert()}
               <span>Security-sensitive paths changed in this candidate. Inspect ACLs, record rules, and controllers before signing off.</span>
             </div>`
          : ''
      }

      <div class="fr-cmd-list mt-xs">
        <div class="fr-cmd-row">
          <span class="fr-cmd-label">Approve</span>
          <code class="fr-cmd-code">${esc(ctx.approve_cmd)}</code>
          <button type="button" class="copy-btn" data-copy-text="${esc(ctx.approve_cmd)}" aria-label="Copy approve command">
            ${iconCopy()}
            <span>Copy</span>
          </button>
        </div>
        <div class="fr-cmd-row">
          <span class="fr-cmd-label">Reject</span>
          <code class="fr-cmd-code">${esc(ctx.reject_cmd)}</code>
          <button type="button" class="copy-btn" data-copy-text="${esc(ctx.reject_cmd)}" aria-label="Copy reject command">
            ${iconCopy()}
            <span>Copy</span>
          </button>
        </div>
      </div>

      ${
        ctx.report_path
          ? `<div class="xs faint mono mt-xs">Report: ${esc(ctx.report_path)}</div>`
          : ''
      }
    </div>
  `;
}

function renderObsDisclosure(
  acKey: string,
  matchingObs: ObservationItem[],
  allObs: ObservationItem[],
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean,
  slpEnabled: boolean
): string {
  const detailKey = `fr-obs:${acKey}`;
  const open = isDetailOpen(detailKey, matchingObs.length > 0);
  const obsToShow = matchingObs.length > 0 ? matchingObs : allObs;
  const heading =
    matchingObs.length > 0
      ? `Measured Proof (${matchingObs.length} matched)`
      : `Measured Proof (0 matched · ${allObs.length} deck obs)`;

  return `
    <div class="fr-section">
      <details class="disclosure" data-detail-key="${esc(detailKey)}" ${open ? 'open' : ''}>
        <summary>
          ${iconChevronRight()}
          <span>${esc(heading)}</span>
        </summary>
        <div class="disclosure-body">
          ${
            obsToShow.length === 0
              ? '<div class="small muted">No measured observations recorded yet.</div>'
              : `<div class="stack gap-xs">
                   ${obsToShow
                     .slice(0, 6)
                     .map((o) => {
                       const pass = o.exit_code === 0;
                       return `
                         <div class="fr-obs-row">
                           <div class="row between gap-xs wrap">
                             <span class="row gap-xs">
                               ${iconStatus(pass ? 'pass' : 'fail')}
                               <span class="check-tag ${pass ? '' : 'check-tag-fail'}">${pass ? 'PASS' : 'FAIL'} exit=${o.exit_code}</span>
                             </span>
                             <span class="mono xs faint">${esc(shortTime(o.created_at))}${o.git_head ? ` · ${esc(shortHash(o.git_head))}` : ''}</span>
                           </div>
                           <code class="fr-obs-cmd">${esc(truncate(o.command, 140))}</code>
                           ${
                             o.output_excerpt
                               ? `<pre class="insp-code fr-obs-out">${esc(truncate(o.output_excerpt, 360))}</pre>`
                               : ''
                           }
                         </div>`;
                     })
                     .join('')}
                   ${
                     slpEnabled
                       ? '<div class="mt-2xs"><button type="button" class="crumb-link xs" data-jump-tab="reviews">Open all in Reviews &amp; Checks</button></div>'
                       : ''
                   }
                 </div>`
          }
        </div>
      </details>
    </div>
  `;
}

export function renderFinalReview(
  active: SnapshotActive,
  state: FinalReviewState,
  caps: HostCaps,
  isDetailOpen: (key: string, defaultOpen: boolean) => boolean = (_k, d) => d
): FinalReviewRenderResult {
  const checks = getProjectedManualChecks(active);
  const allMedia = active.media ?? [];
  const lightboxImageIds = allMedia.filter((m) => m.kind === 'image').map((m) => m.id);

  const passCount = checks.filter((c) => c.verdict === 'PASS').length;
  const failCount = checks.filter((c) => c.verdict === 'FAIL').length;
  const pendingCount = checks.filter((c) => c.verdict === 'PENDING').length;
  const totalCount = checks.length;

  const filteredChecks = checks.filter((c) => {
    if (state.filter === 'pending') return c.verdict === 'PENDING';
    if (state.filter === 'pass') return c.verdict === 'PASS';
    if (state.filter === 'fail') return c.verdict === 'FAIL';
    return true;
  });

  const visibleAcKeys = filteredChecks.map((c) => c.ac_key);
  const activeCheck =
    (state.selectedAcKey
      ? filteredChecks.find((c) => c.ac_key === state.selectedAcKey)
      : undefined) ??
    filteredChecks[0] ??
    null;

  const controlsDisabled = !caps.serverTools || state.isBusy;

  const headerHtml = `
    <div class="fr-topbar">
      <div class="fr-topbar-main">
        <div class="fr-summary">
          <span class="fr-ratio mono"><strong>${passCount}/${totalCount}</strong> Verified</span>
          <span class="faint">·</span>
          <span class="fr-stat${failCount > 0 ? ' is-fail' : ''}">${failCount} Failed</span>
          <span class="faint">·</span>
          <span class="fr-stat">${pendingCount} Pending</span>
        </div>
        <progress class="fr-progress" value="${passCount}" max="${Math.max(1, totalCount)}" aria-label="Verified acceptance criteria progress"></progress>
      </div>

      <div class="fr-topbar-actions">
        <div class="kg-pill-tabs" role="group" aria-label="Checklist filter">
          <button type="button" class="kg-filter${state.filter === 'all' ? ' is-active' : ''}" data-fr-filter="all">All (${totalCount})</button>
          <button type="button" class="kg-filter${state.filter === 'pending' ? ' is-active' : ''}" data-fr-filter="pending">Pending (${pendingCount})</button>
          <button type="button" class="kg-filter${state.filter === 'pass' ? ' is-active' : ''}" data-fr-filter="pass">Pass (${passCount})</button>
          <button type="button" class="kg-filter${state.filter === 'fail' ? ' is-active' : ''}" data-fr-filter="fail">Fail (${failCount})</button>
        </div>

        <div class="row gap-xs">
          <button type="button" class="btn btn-sm fr-btn-changes" data-fr-final="CHANGES_REQUESTED" ${controlsDisabled ? 'disabled' : ''}>Request Changes</button>
          <button type="button" class="btn btn-sm btn-primary" data-fr-final="APPROVE" ${controlsDisabled ? 'disabled' : ''}>Approve Deck</button>
        </div>
      </div>
    </div>
  `;

  const listHtml =
    checks.length === 0
      ? `<div class="empty">
           <p class="empty-title">No acceptance criteria defined</p>
           <p class="empty-copy">Add acceptance criteria to the assignment brief or run <code>review-ui</code> to populate checks.</p>
         </div>`
      : filteredChecks.length === 0
        ? `<div class="empty">
             <p class="empty-title">No checks match "${esc(state.filter)}"</p>
             <button type="button" class="btn btn-sm" data-fr-filter="all">Show all (${totalCount})</button>
           </div>`
        : filteredChecks
            .map((c) => {
              const isSel = activeCheck?.ac_key === c.ac_key;
              const acMedia = allMedia.filter((m) => m.ac_key === c.ac_key);
              const matchingObs = findMatchingObservations(active, c.ac_key, acMedia);
              const proofStatus = getProofStatus(active, c.ac_key, matchingObs);
              return `
                <button
                  type="button"
                  class="fr-row${isSel ? ' is-selected' : ''}"
                  data-fr-ac="${esc(c.ac_key)}"
                  ${isSel ? 'aria-current="true"' : ''}
                >
                  ${iconStatus(c.verdict)}
                  <span class="fr-row-key mono">${esc(c.ac_key)}</span>
                  <span class="fr-row-label">${esc(stripAcPrefix(c.label, c.ac_key))}</span>
                  <span class="fr-row-meta">
                    ${renderMediaCounts(acMedia)}
                    ${renderProofBadge(proofStatus)}
                  </span>
                </button>`;
            })
            .join('');

  let stageHtml = '';
  if (!activeCheck) {
    const deckVideos = allMedia.filter((m) => m.kind === 'video');
    const deckImages = allMedia.filter((m) => m.kind === 'image');
    stageHtml = `
      <div class="fr-stage-inner">
        ${
          allMedia.length === 0
            ? `<div class="empty">
                 <p class="empty-title">Select a criterion to review</p>
                 <p class="empty-copy">Captured screenshots and session videos will appear here once attached.</p>
               </div>`
            : `${renderVideoBlock(deckVideos, state.isStandaloneWeb, 'Deck Video Evidence')}
               ${renderFilmstripBlock(deckImages, 'Deck Screenshots')}`
        }
        ${active.harness_context ? renderHarnessStrip(active.harness_context) : ''}
      </div>
    `;
  } else {
    const acMedia = allMedia.filter((m) => m.ac_key === activeCheck.ac_key);
    const acVideos = acMedia.filter((m) => m.kind === 'video');
    const acImages = acMedia.filter((m) => m.kind === 'image');
    const unassignedMedia = allMedia.filter((m) => !m.ac_key);
    const unassignedVideos = unassignedMedia.filter((m) => m.kind === 'video');
    const unassignedImages = unassignedMedia.filter((m) => m.kind === 'image');
    const matchingObs = findMatchingObservations(active, activeCheck.ac_key, acMedia);
    const proofStatus = getProofStatus(active, activeCheck.ac_key, matchingObs);
    const noteValue = state.noteDrafts.has(activeCheck.ac_key)
      ? state.noteDrafts.get(activeCheck.ac_key)!
      : activeCheck.notes;

    stageHtml = `
      <div class="fr-stage-inner">
        <div class="fr-stage-head">
          <div class="row wrap gap-xs">
            ${iconStatus(activeCheck.verdict)}
            <span class="mono fr-stage-key">${esc(activeCheck.ac_key)}</span>
            <span class="badge status-${activeCheck.verdict.toLowerCase()}">${esc(activeCheck.verdict)}</span>
            ${renderProofBadge(proofStatus)}
          </div>
          <h2 class="fr-stage-title">${esc(activeCheck.label)}</h2>
          <div class="fr-verdict-bar">
            <div class="row wrap gap-xs" role="group" aria-label="Quick verdict for ${esc(activeCheck.ac_key)}">
              <button type="button" class="btn btn-sm fr-vbtn${activeCheck.verdict === 'PASS' ? ' is-pass' : ''}" data-fr-verdict="PASS" data-fr-target="${esc(activeCheck.ac_key)}" ${controlsDisabled ? 'disabled' : ''}>
                <span>Pass</span><kbd class="kbd">P</kbd>
              </button>
              <button type="button" class="btn btn-sm fr-vbtn${activeCheck.verdict === 'FAIL' ? ' is-fail' : ''}" data-fr-verdict="FAIL" data-fr-target="${esc(activeCheck.ac_key)}" ${controlsDisabled ? 'disabled' : ''}>
                <span>Fail</span><kbd class="kbd">F</kbd>
              </button>
              <button type="button" class="btn btn-sm fr-vbtn${activeCheck.verdict === 'PENDING' ? ' is-reset' : ''}" data-fr-verdict="PENDING" data-fr-target="${esc(activeCheck.ac_key)}" ${controlsDisabled ? 'disabled' : ''}>
                <span>Reset</span><kbd class="kbd">U</kbd>
              </button>
            </div>
            <span class="xs faint mono">rev ${activeCheck.brief_revision}${activeCheck.updated_at ? ` · ${esc(shortTime(activeCheck.updated_at))}` : ''}</span>
          </div>
        </div>

        ${
          acVideos.length > 0
            ? renderVideoBlock(acVideos, state.isStandaloneWeb, 'Video Capture')
            : ''
        }
        ${
          acImages.length > 0
            ? renderFilmstripBlock(acImages, 'Screenshots')
            : acVideos.length === 0 && unassignedMedia.length === 0
              ? `<div class="fr-section">
                   <div class="fr-empty-media small muted">No media captured for ${esc(activeCheck.ac_key)} yet.</div>
                 </div>`
              : ''
        }
        ${
          unassignedVideos.length > 0
            ? renderVideoBlock(unassignedVideos, state.isStandaloneWeb, 'Deck Video Evidence')
            : ''
        }
        ${
          unassignedImages.length > 0
            ? renderFilmstripBlock(unassignedImages, 'Deck Screenshots')
            : ''
        }

        ${renderObsDisclosure(activeCheck.ac_key, matchingObs, active.observations, isDetailOpen, state.slpEnabled)}

        <div class="fr-section">
          <div class="row between gap-xs mb-xs">
            <label for="fr-note-input" class="insp-label">Manual Review Note</label>
            <span class="xs faint">Reviewer: ${esc(activeCheck.reviewer || 'human')}</span>
          </div>
          <textarea
            id="fr-note-input"
            class="textarea textarea-full"
            data-fr-note="${esc(activeCheck.ac_key)}"
            placeholder="Record human verification findings, edge cases, or sign-off notes..."
            ${controlsDisabled ? 'disabled' : ''}
          >${esc(noteValue)}</textarea>
          <div class="row between gap-xs mt-xs">
            <span class="xs faint">Verdicts and notes persist directly to SQLite.</span>
            <button type="button" class="btn btn-sm btn-primary" data-fr-save-note="${esc(activeCheck.ac_key)}" ${controlsDisabled ? 'disabled' : ''}>Save Note</button>
          </div>
        </div>

        ${active.harness_context ? renderHarnessStrip(active.harness_context) : ''}
      </div>
    `;
  }

  return {
    html: `
      <div class="fr-shell">
        ${headerHtml}
        <div class="fr-panes">
          <div class="fr-list-pane" aria-label="Acceptance criteria checklist">
            ${listHtml}
          </div>
          <section class="fr-stage-pane inspector-pane" aria-label="Evidence stage" tabindex="-1">
            ${stageHtml}
          </section>
        </div>
      </div>
    `,
    visibleAcKeys,
    activeAcKey: activeCheck?.ac_key ?? null,
    lightboxImageIds,
  };
}

export type LightboxViewMode = 'scroll' | 'actual' | 'fit' | 'custom';

export function renderMediaLightbox(
  active: SnapshotActive | null,
  lightboxMediaId: string | null,
  viewMode: LightboxViewMode = 'scroll',
  zoom: number | null = null
): string {
  if (!active || !lightboxMediaId) return '';
  const images = (active.media ?? []).filter((m) => m.kind === 'image');
  const idx = images.findIndex((m) => m.id === lightboxMediaId);
  if (idx === -1) return '';
  const img = images[idx];
  const isZoomed = viewMode === 'actual' || viewMode === 'custom' || zoom !== null;
  const imgClass = isZoomed
    ? 'fr-lightbox-img is-zoomed'
    : viewMode === 'fit'
      ? 'fr-lightbox-img is-fit'
      : 'fr-lightbox-img';
  const zoomLabel =
    zoom !== null
      ? `${Math.round(zoom * 100)}%`
      : viewMode === 'actual'
        ? '100%'
        : viewMode === 'fit'
          ? 'Fit'
          : 'Width';

  return `
    <div class="modal-backdrop fr-lightbox-backdrop" id="media-lightbox-backdrop" data-action="close-lightbox-backdrop">
      <div class="fr-lightbox-dialog" role="dialog" aria-modal="true" aria-label="Screenshot lightbox">
        <div class="row between gap-sm mb-xs wrap">
          <div class="row gap-xs wrap">
            ${img.ac_key ? `<span class="mono badge badge-neutral">${esc(img.ac_key)}</span>` : ''}
            <strong class="small">${esc(img.caption || img.id)}</strong>
            ${img.sha256 ? `<span class="mono xs faint">sha256:${esc(shortHash(img.sha256))}</span>` : ''}
          </div>
          <div class="row gap-xs wrap">
            <div class="row gap-2xs" role="group" aria-label="Image zoom controls">
              <button type="button" class="btn btn-xs" data-lightbox-zoom="out" aria-label="Zoom out image" title="Zoom out (-)">${iconMinus()}</button>
              <span id="fr-lightbox-zoom-label" class="mono xs faint fr-lightbox-zoom-label">${zoomLabel}</span>
              <button type="button" class="btn btn-xs" data-lightbox-zoom="in" aria-label="Zoom in image" title="Zoom in (+)">${iconPlus()}</button>
              <button type="button" class="btn btn-xs${viewMode === 'scroll' ? ' is-active' : ''}" data-lightbox-mode="scroll" aria-pressed="${viewMode === 'scroll' ? 'true' : 'false'}" title="Fit width with unlimited vertical scroll">Scroll</button>
              <button type="button" class="btn btn-xs${viewMode === 'actual' ? ' is-active' : ''}" data-lightbox-mode="actual" aria-pressed="${viewMode === 'actual' ? 'true' : 'false'}" title="Actual 1:1 pixels (1)">1:1</button>
              <button type="button" class="btn btn-xs${viewMode === 'fit' ? ' is-active' : ''}" data-lightbox-mode="fit" aria-pressed="${viewMode === 'fit' ? 'true' : 'false'}" title="Fit entire image in viewport (0)">Fit</button>
            </div>
            <span class="mono xs faint">${idx + 1} / ${images.length}</span>
            <button type="button" class="btn btn-xs" data-lightbox-step="-1" ${images.length <= 1 ? 'disabled' : ''} aria-label="Previous screenshot">
              ${iconChevronLeft()}<span>Prev</span>
            </button>
            <button type="button" class="btn btn-xs" data-lightbox-step="1" ${images.length <= 1 ? 'disabled' : ''} aria-label="Next screenshot">
              <span>Next</span>${iconChevronRight()}
            </button>
            <button type="button" class="btn btn-ghost btn-xs" data-action="close-lightbox" aria-label="Close lightbox">
              ${iconClose()}<span>Esc</span>
            </button>
          </div>
        </div>
        <div class="fr-lightbox-frame" id="fr-lightbox-frame" tabindex="0">
          <img class="${imgClass}" src="${esc(img.url)}" alt="${esc(img.caption || img.ac_key || 'Review screenshot')}" draggable="false" />
        </div>
        <div class="row between gap-sm mt-xs mono xs faint wrap">
          <span>${esc(img.mime_type)}${img.byte_size > 0 ? ` · ${esc(formatBytes(img.byte_size))}` : ''}</span>
          <span>Scroll to zoom · Drag to pan · Double-click to fit · ← → switch · Esc close</span>
          <span>${esc(shortTime(img.created_at))}</span>
        </div>
      </div>
    </div>
  `;
}
