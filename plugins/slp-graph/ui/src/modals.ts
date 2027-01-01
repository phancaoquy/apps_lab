import { iconAlert, iconClose } from './icons';
import type { AssignmentPattern } from './types';
import { esc } from './utils';

export interface NewAssignmentDraft {
  title: string;
  objective: string;
  workspace_path: string;
  pattern: AssignmentPattern;
  constraints: string;
  acceptance_criteria: string;
  unknowns: string;
  require_final_review: boolean;
}

export const EMPTY_DRAFT = (): NewAssignmentDraft => ({
  title: '',
  objective: '',
  workspace_path: '',
  pattern: 'network',
  constraints: '',
  acceptance_criteria: '',
  unknowns: '',
  require_final_review: false,
});

export interface NewAssignmentModalState {
  show: boolean;
  draft: NewAssignmentDraft;
  error: string;
  isSubmitting: boolean;
}

export function renderNewAssignmentModal(state: NewAssignmentModalState): string {
  if (!state.show) return '';

  return `
    <div class="modal-backdrop" id="new-asgn-backdrop" data-action="close-modal-backdrop">
      <div class="modal-dialog" role="dialog" aria-modal="true" aria-labelledby="new-asgn-title">
        <div class="row between gap-sm mb-xs">
          <h2 id="new-asgn-title" class="modal-title">New Deck</h2>
          <button type="button" class="btn btn-ghost btn-xs btn-icon" data-action="close-new-modal" aria-label="Close modal">${iconClose()}</button>
        </div>

        ${
          state.error
            ? `<div class="alert-danger small mb-xs row gap-xs" role="alert">${iconAlert()}<span>${esc(state.error)}</span></div>`
            : ''
        }

        <form id="new-assignment-form" class="stack gap-sm">
          <label class="form-field">
            <span class="form-label">Title *</span>
            <input type="text" name="title" class="input input-full" required maxlength="160" placeholder="Short outcome-focused title" value="${esc(state.draft.title)}" />
          </label>

          <label class="form-field">
            <span class="form-label">Objective *</span>
            <textarea name="objective" class="textarea textarea-full" required placeholder="What concrete outcome must this assignment deliver?">${esc(state.draft.objective)}</textarea>
          </label>

          <div class="grid-2">
            <label class="form-field">
              <span class="form-label">Workspace Path</span>
              <input type="text" name="workspace_path" class="input input-full mono" placeholder="C:/path/to/repo" value="${esc(state.draft.workspace_path)}" />
            </label>
            <label class="form-field">
              <span class="form-label">Coordination Pattern</span>
              <select name="pattern" class="select select-full">
                ${(['network', 'chain', 'loop', 'graph'] as AssignmentPattern[])
                  .map(
                    (p) =>
                      `<option value="${p}" ${state.draft.pattern === p ? 'selected' : ''}>${p}</option>`
                  )
                  .join('')}
              </select>
            </label>
          </div>

          <label class="form-field">
            <span class="form-label">Constraints</span>
            <textarea name="constraints" class="textarea textarea-full" placeholder="One constraint per line">${esc(state.draft.constraints)}</textarea>
            <span class="form-hint">One item per line.</span>
          </label>

          <label class="form-field">
            <span class="form-label">Acceptance Criteria</span>
            <textarea name="acceptance_criteria" class="textarea textarea-full" placeholder="One criterion per line">${esc(state.draft.acceptance_criteria)}</textarea>
          </label>

          <label class="form-field">
            <span class="form-label">Unknowns</span>
            <textarea name="unknowns" class="textarea textarea-full" placeholder="One open question per line">${esc(state.draft.unknowns)}</textarea>
          </label>

          <label class="row gap-xs small">
            <input type="checkbox" name="require_final_review" ${state.draft.require_final_review ? 'checked' : ''} />
            <span>Require Human Final Review (show Final Review checklist tab)</span>
          </label>

          <div class="row between gap-xs mt-xs">
            <button type="button" class="btn" data-action="close-new-modal" ${state.isSubmitting ? 'disabled' : ''}>Cancel</button>
            <button type="submit" class="btn btn-primary" ${state.isSubmitting ? 'disabled' : ''}>${state.isSubmitting ? 'Creating…' : 'Create Deck'}</button>
          </div>
        </form>
      </div>
    </div>
  `;
}

export function renderShortcutsModal(show: boolean): string {
  if (!show) return '';

  const row = (keys: string[], desc: string) => `
    <div class="kbd-row">
      <span>${esc(desc)}</span>
      <span class="row gap-xs">${keys.map((k) => `<kbd class="kbd">${esc(k)}</kbd>`).join('')}</span>
    </div>
  `;

  return `
    <div class="modal-backdrop" id="shortcuts-backdrop" data-action="close-shortcuts-backdrop">
      <div class="modal-dialog" role="dialog" aria-modal="true" aria-labelledby="shortcuts-title">
        <div class="row between gap-sm mb-xs">
          <h2 id="shortcuts-title" class="modal-title">Keyboard Shortcuts</h2>
          <button type="button" class="btn btn-ghost btn-xs btn-icon" data-action="close-shortcuts" aria-label="Close shortcuts">${iconClose()}</button>
        </div>
        <div class="kbd-list">
          ${row(['0'], 'Open All Decks manager')}
          ${row(['1'], 'Open Live Board')}
          ${row(['2', '3', '4', '5'], 'Switch SLP views (Overview, DAG, Graph, Reviews)')}
          ${row(['6'], 'Open Final Review')}
          ${row(['['], 'Toggle sidebar')}
          ${row(['j', 'k'], 'Next / previous item in active list')}
          ${row(['p', 'f', 'u'], 'Final Review quick verdict (Pass, Fail, Reset)')}
          ${row(['←', '→'], 'Previous / next image in lightbox')}
          ${row(['Enter'], 'Open deck or focus inspector pane')}
          ${row(['/'], 'Focus search (Decks, Live Board, Graph, or Reviews)')}
          ${row(['r'], 'Reload snapshot')}
          ${row(['n'], 'New deck')}
          ${row(['?'], 'Toggle this shortcuts guide')}
          ${row(['Esc'], 'Close lightbox, modal, drawer, or blur search')}
        </div>
      </div>
    </div>
  `;
}
