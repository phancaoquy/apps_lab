import { newId, nowIso, safeJsonParse } from './db.mjs';
import { querySubgraph, upsertNode } from './graph.mjs';
import { listMediaArtifacts } from './media.mjs';
import { parseEnabledModules } from './modules.mjs';
import { getSwarmLinkSummary } from './swarm.mjs';

const MANUAL_VERDICTS = new Set(['PENDING', 'PASS', 'FAIL', 'SKIPPED']);
const FINAL_DECISION_STATUS = Object.freeze({
  APPROVE: 'ACCEPTED',
  CHANGES_REQUESTED: 'ACTIVE',
  PAUSED: 'PAUSED',
});
const AC_PREFIX_RE = /^(AC-\d+)\b/i;

const ACTIVE_WRITE_STATUSES = new Set([
  'pending',
  'ready',
  'in_progress',
  'handed_back',
  'changes_requested',
]);

export function normalizeScope(raw) {
  let s = String(raw ?? '').trim().replaceAll('\\', '/');
  s = s.replace(/^\.\//, '').replace(/\/+$/, '');
  s = s.replace(/\/\*\*$/, '').replace(/\/\*$/, '');
  if (s === '.' || s === './') return '*';
  return s.toLowerCase();
}

export function findScopeOverlap(scopesA, scopesB) {
  const normA = (scopesA ?? []).map(normalizeScope).filter(Boolean);
  const normB = (scopesB ?? []).map(normalizeScope).filter(Boolean);
  if (normA.length === 0 || normB.length === 0) return null;

  for (const a of normA) {
    for (const b of normB) {
      if (a === '*' || b === '**' || b === '*' || a === '**') return `${a} <-> ${b}`;
      if (a === b) return `${a} <-> ${b}`;
      if (a.startsWith(`${b}/`) || b.startsWith(`${a}/`)) return `${a} <-> ${b}`;
    }
  }
  return null;
}

function serializeAssignment(row) {
  if (!row) return null;
  return {
    id: row.id,
    workspace_path: row.workspace_path,
    title: row.title,
    objective: row.objective,
    status: row.status,
    pattern: row.pattern,
    brief_revision: row.brief_revision,
    require_final_review: Boolean(row.require_final_review),
    constraints: safeJsonParse(row.constraints_json, []),
    acceptance_criteria: safeJsonParse(row.acceptance_criteria_json, []),
    unknowns: safeJsonParse(row.unknowns_json, []),
    owner_role: row.owner_role,
    owner_conversation_id: row.owner_conversation_id,
    handoff_offer: safeJsonParse(row.handoff_offer_json, null),
    handoff_history: safeJsonParse(row.handoff_history_json, []),
    created_at: row.created_at,
    updated_at: row.updated_at,
  };
}

function serializeTask(row) {
  if (!row) return null;
  return {
    id: row.id,
    assignment_id: row.assignment_id,
    title: row.title,
    disposition: row.disposition,
    outcome: row.outcome,
    write_scope: safeJsonParse(row.write_scope_json, []),
    depends_on: safeJsonParse(row.depends_on_json, []),
    status: row.status,
    assigned_conversation_id: row.assigned_conversation_id,
    workspace_mode: row.workspace_mode,
    model_tier: row.model_tier,
    attempts: row.attempts,
    max_attempts: row.max_attempts,
    settlement: safeJsonParse(row.settlement_json, null),
    created_at: row.created_at,
    updated_at: row.updated_at,
  };
}

function serializeHandback(row) {
  if (!row) return null;
  return {
    id: row.id,
    assignment_id: row.assignment_id,
    task_id: row.task_id,
    disposition: row.disposition,
    status: row.status,
    summary: row.summary,
    claimed_files: safeJsonParse(row.claimed_files_json, []),
    claimed_checks: safeJsonParse(row.claimed_checks_json, []),
    assumptions: safeJsonParse(row.assumptions_json, []),
    risks: safeJsonParse(row.risks_json, []),
    unknowns: safeJsonParse(row.unknowns_json, []),
    candidate_ref: row.candidate_ref,
    conversation_id: row.conversation_id,
    created_at: row.created_at,
  };
}

function serializeObservation(row) {
  if (!row) return null;
  return {
    id: row.id,
    assignment_id: row.assignment_id,
    task_id: row.task_id,
    command: row.command,
    exit_code: row.exit_code,
    output_excerpt: row.output_excerpt,
    git_head: row.git_head,
    git_diff_stat: row.git_diff_stat,
    source_ref: row.source_ref,
    created_at: row.created_at,
  };
}

function serializeReview(row) {
  if (!row) return null;
  return {
    id: row.id,
    assignment_id: row.assignment_id,
    task_id: row.task_id,
    mandate_question: row.mandate_question,
    candidate_ref: row.candidate_ref,
    brief_revision: row.brief_revision,
    verdict: row.verdict,
    findings: safeJsonParse(row.findings_json, []),
    waiver_authority: row.waiver_authority,
    reviewer_conversation_id: row.reviewer_conversation_id,
    is_stale: Boolean(row.is_stale),
    stale_reason: row.stale_reason,
    created_at: row.created_at,
    updated_at: row.updated_at,
  };
}

function requireAssignment(db, assignmentId) {
  const row = db.prepare('SELECT * FROM assignments WHERE id = ?').get(assignmentId);
  if (!row) throw new Error(`ASSIGNMENT_NOT_FOUND: ${assignmentId}`);
  return row;
}

function requireTask(db, taskId) {
  const row = db.prepare('SELECT * FROM tasks WHERE id = ?').get(taskId);
  if (!row) throw new Error(`TASK_NOT_FOUND: ${taskId}`);
  return row;
}

function touchAssignment(db, assignmentId, ts) {
  db.prepare('UPDATE assignments SET updated_at = ? WHERE id = ?').run(ts, assignmentId);
}

export function getFinalReviewSignals(db, assignmentRow) {
  const mediaRow = db
    .prepare('SELECT COUNT(*) AS n FROM media_artifacts WHERE assignment_id = ?')
    .get(assignmentRow.id);
  const media_count = Number(mediaRow?.n ?? 0);

  if (Boolean(assignmentRow.require_final_review) || media_count > 0) {
    return { final_review_enabled: true, media_count };
  }

  const mcRow = db
    .prepare('SELECT COUNT(*) AS n FROM manual_checks WHERE assignment_id = ?')
    .get(assignmentRow.id);
  if (Number(mcRow?.n ?? 0) > 0) {
    return { final_review_enabled: true, media_count };
  }

  const nodeRow = db
    .prepare(
      `SELECT 1 AS ok FROM graph_nodes
       WHERE assignment_id = ?
         AND active = 1
         AND canonical_key IN ('harness:aadr06', 'final_review:human')
       LIMIT 1`
    )
    .get(assignmentRow.id);
  return {
    final_review_enabled: Boolean(nodeRow),
    media_count,
  };
}

export function createAssignment(db, params) {
  const {
    workspace_path = '',
    title,
    objective,
    pattern = 'network',
    constraints = [],
    acceptance_criteria = [],
    unknowns = [],
    owner_role = 'lead',
    owner_conversation_id = null,
    require_final_review = false,
  } = params;

  const id = newId('asgn');
  const ts = nowIso();
  db.prepare(
    `INSERT INTO assignments
      (id, workspace_path, title, objective, status, pattern, brief_revision,
       require_final_review,
       constraints_json, acceptance_criteria_json, unknowns_json,
       owner_role, owner_conversation_id, handoff_offer_json, handoff_history_json,
       created_at, updated_at)
     VALUES (?, ?, ?, ?, 'ACTIVE', ?, 1, ?, ?, ?, ?, ?, ?, NULL, '[]', ?, ?)`
  ).run(
    id,
    String(workspace_path ?? '').replaceAll('\\', '/'),
    String(title).trim(),
    String(objective).trim(),
    pattern,
    require_final_review ? 1 : 0,
    JSON.stringify(constraints),
    JSON.stringify(acceptance_criteria),
    JSON.stringify(unknowns),
    owner_role,
    owner_conversation_id,
    ts,
    ts
  );

  upsertNode(db, {
    assignment_id: id,
    node_type: 'Artifact',
    canonical_key: 'brief:operative',
    label: `Brief rev 1: ${String(title).trim()}`,
    payload: {
      revision: 1,
      objective: String(objective).trim(),
      require_final_review: Boolean(require_final_review),
      constraints,
      acceptance_criteria,
      unknowns,
    },
    author_role: owner_role,
    conversation_id: owner_conversation_id,
  });

  return serializeAssignment(requireAssignment(db, id));
}

export function listAssignments(db, params = {}) {
  const { workspace_path = null, status = null } = params;
  const where = [];
  const args = [];
  if (workspace_path && String(workspace_path).trim()) {
    where.push('LOWER(workspace_path) = LOWER(?)');
    args.push(String(workspace_path).trim().replaceAll('\\', '/'));
  }
  if (status && String(status).trim()) {
    where.push('status = ?');
    args.push(String(status).trim());
  }
  const sql = `SELECT * FROM assignments ${where.length ? `WHERE ${where.join(' AND ')}` : ''} ORDER BY updated_at DESC`;
  const rows = db.prepare(sql).all(...args);
  return rows.map((row) => {
    const counts = db
      .prepare('SELECT status, COUNT(*) AS n FROM tasks WHERE assignment_id = ? GROUP BY status')
      .all(row.id);
    const task_counts = Object.fromEntries(counts.map((c) => [c.status, Number(c.n)]));
    const total_tasks = counts.reduce((acc, c) => acc + Number(c.n), 0);

    const obsRow = db
      .prepare(
        `SELECT COUNT(*) AS total,
                SUM(CASE WHEN exit_code = 0 THEN 1 ELSE 0 END) AS pass
         FROM observations
         WHERE assignment_id = ?`
      )
      .get(row.id);
    const checks_total = Number(obsRow?.total ?? 0);
    const checks_pass = Number(obsRow?.pass ?? 0);

    const revRow = db
      .prepare(
        `SELECT COUNT(*) AS all_total,
                SUM(CASE WHEN is_stale = 0 THEN 1 ELSE 0 END) AS fresh_total,
                SUM(CASE WHEN is_stale = 0 AND verdict = 'APPROVE' THEN 1 ELSE 0 END) AS approved
         FROM reviews
         WHERE assignment_id = ?`
      )
      .get(row.id);
    const reviews_approved = Number(revRow?.approved ?? 0);
    const fresh_reviews = Number(revRow?.fresh_total ?? 0);
    const reviews_total = fresh_reviews > 0 ? fresh_reviews : Number(revRow?.all_total ?? 0);

    const nodeRow = db
      .prepare('SELECT COUNT(*) AS n FROM graph_nodes WHERE assignment_id = ? AND active = 1')
      .get(row.id);
    const active_nodes = Number(nodeRow?.n ?? 0);

    const swarmRow = db
      .prepare(
        `SELECT payload_json FROM graph_nodes
         WHERE assignment_id = ? AND node_type = 'Run' AND canonical_key LIKE 'swarm:%' AND active = 1
         ORDER BY created_at DESC LIMIT 1`
      )
      .get(row.id);
    const swarmPayload = swarmRow ? safeJsonParse(swarmRow.payload_json, {}) : null;
    const rawHead = swarmPayload?.board_head;
    const swarm_head =
      swarmPayload && rawHead !== null && rawHead !== undefined && rawHead !== '' && Number.isFinite(Number(rawHead))
        ? Number(rawHead)
        : null;
    const rawMembers = swarmPayload?.member_count;
    const swarm_members =
      swarmPayload &&
      rawMembers !== null &&
      rawMembers !== undefined &&
      rawMembers !== '' &&
      Number.isFinite(Number(rawMembers))
        ? Number(rawMembers)
        : 0;

    const { final_review_enabled, media_count } = getFinalReviewSignals(db, row);
    const manualChecks = final_review_enabled ? listManualChecksForRow(db, row) : [];
    const manual_total = manualChecks.length;
    const manual_pass = manualChecks.filter((mc) => mc.verdict === 'PASS').length;

    return {
      ...serializeAssignment(row),
      task_counts,
      total_tasks,
      checks_pass,
      checks_total,
      reviews_approved,
      reviews_total,
      active_nodes,
      swarm_head,
      swarm_members,
      media_count,
      manual_pass,
      manual_total,
      final_review_enabled,
    };
  });
}

function serializeManualCheck(row) {
  if (!row) return null;
  return {
    id: row.id,
    assignment_id: row.assignment_id,
    ac_key: row.ac_key,
    label: row.label,
    verdict: row.verdict,
    notes: row.notes,
    reviewer: row.reviewer,
    brief_revision: Number(row.brief_revision ?? 1),
    updated_at: row.updated_at,
  };
}

function extractAcKey(criterion, idx, usedKeys) {
  const match = String(criterion ?? '').trim().match(AC_PREFIX_RE);
  const preferred = match ? match[1].toUpperCase() : `ac:${idx + 1}`;
  if (!usedKeys.has(preferred)) {
    usedKeys.add(preferred);
    return preferred;
  }
  const fallback = `ac:${idx + 1}`;
  usedKeys.add(fallback);
  return fallback;
}

function listManualChecksForRow(db, assignmentRow) {
  const criteria = safeJsonParse(assignmentRow.acceptance_criteria_json, []);
  const persistedRows = db
    .prepare('SELECT * FROM manual_checks WHERE assignment_id = ? ORDER BY updated_at ASC, ac_key ASC')
    .all(assignmentRow.id);
  const byKey = new Map(persistedRows.map((r) => [r.ac_key, serializeManualCheck(r)]));
  const usedKeys = new Set();
  const includedKeys = new Set();
  const projected = [];

  if (Array.isArray(criteria)) {
    for (let idx = 0; idx < criteria.length; idx++) {
      const label = String(criteria[idx] ?? '').trim();
      const acKey = extractAcKey(label, idx, usedKeys);
      const existing = byKey.get(acKey);
      if (existing) {
        projected.push(existing);
      } else {
        projected.push({
          id: `mc_proj_${assignmentRow.id}_${acKey}`,
          assignment_id: assignmentRow.id,
          ac_key: acKey,
          label,
          verdict: 'PENDING',
          notes: '',
          reviewer: 'human',
          brief_revision: Number(assignmentRow.brief_revision ?? 1),
          updated_at: assignmentRow.updated_at,
        });
      }
      includedKeys.add(acKey);
    }
  }

  for (const row of persistedRows) {
    if (!includedKeys.has(row.ac_key)) {
      projected.push(serializeManualCheck(row));
    }
  }
  return projected;
}

export function listManualChecks(db, assignmentId) {
  const row = requireAssignment(db, assignmentId);
  return listManualChecksForRow(db, row);
}

export function upsertManualCheck(db, params) {
  const {
    assignment_id,
    ac_key,
    label = undefined,
    verdict = 'PENDING',
    notes = '',
    reviewer = 'human',
  } = params ?? {};

  const asgnRow = requireAssignment(db, assignment_id);
  const cleanKey = typeof ac_key === 'string' ? ac_key.trim() : '';
  if (!cleanKey) {
    throw new Error('INVALID_AC_KEY: ac_key is required');
  }
  const cleanVerdict = String(verdict ?? '').trim().toUpperCase();
  if (!MANUAL_VERDICTS.has(cleanVerdict)) {
    throw new Error(
      `INVALID_VERDICT: expected one of ${Array.from(MANUAL_VERDICTS).join(', ')}, got ${verdict}`
    );
  }

  const cleanNotes = String(notes ?? '').trim();
  const cleanReviewer = String(reviewer ?? 'human').trim() || 'human';
  const ts = nowIso();
  const existing = db
    .prepare('SELECT * FROM manual_checks WHERE assignment_id = ? AND ac_key = ?')
    .get(assignment_id, cleanKey);

  if (existing) {
    const nextLabel =
      label !== undefined && String(label).trim() !== '' ? String(label).trim() : existing.label;
    db.prepare(
      `UPDATE manual_checks
       SET label = ?, verdict = ?, notes = ?, reviewer = ?, brief_revision = ?, updated_at = ?
       WHERE id = ?`
    ).run(nextLabel, cleanVerdict, cleanNotes, cleanReviewer, asgnRow.brief_revision, ts, existing.id);
    touchAssignment(db, assignment_id, ts);
    return serializeManualCheck(
      db.prepare('SELECT * FROM manual_checks WHERE id = ?').get(existing.id)
    );
  }

  let resolvedLabel =
    label !== undefined && String(label).trim() !== '' ? String(label).trim() : '';
  if (!resolvedLabel) {
    const projected = listManualChecksForRow(db, asgnRow);
    resolvedLabel = projected.find((p) => p.ac_key === cleanKey)?.label || cleanKey;
  }

  const id = newId('mc');
  db.prepare(
    `INSERT INTO manual_checks
      (id, assignment_id, ac_key, label, verdict, notes, reviewer, brief_revision, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`
  ).run(
    id,
    assignment_id,
    cleanKey,
    resolvedLabel,
    cleanVerdict,
    cleanNotes,
    cleanReviewer,
    asgnRow.brief_revision,
    ts
  );
  touchAssignment(db, assignment_id, ts);
  return serializeManualCheck(db.prepare('SELECT * FROM manual_checks WHERE id = ?').get(id));
}

export function recordFinalVerdict(db, params) {
  const { assignment_id, decision, notes = '', reviewer = 'human' } = params ?? {};
  const asgnRow = requireAssignment(db, assignment_id);
  const cleanDecision = String(decision ?? '').trim().toUpperCase();
  const nextStatus = FINAL_DECISION_STATUS[cleanDecision];
  if (!nextStatus) {
    throw new Error(
      `INVALID_DECISION: expected one of ${Object.keys(FINAL_DECISION_STATUS).join(', ')}, got ${decision}`
    );
  }

  const cleanNotes = String(notes ?? '').trim();
  const cleanReviewer = String(reviewer ?? 'human').trim() || 'human';
  const ts = nowIso();

  db.prepare('UPDATE assignments SET status = ?, updated_at = ? WHERE id = ?').run(
    nextStatus,
    ts,
    assignment_id
  );

  const checks = listManualChecksForRow(db, requireAssignment(db, assignment_id));
  const manual_summary = {
    pass: checks.filter((c) => c.verdict === 'PASS').length,
    fail: checks.filter((c) => c.verdict === 'FAIL').length,
    skipped: checks.filter((c) => c.verdict === 'SKIPPED').length,
    pending: checks.filter((c) => c.verdict === 'PENDING').length,
    total: checks.length,
  };
  const mediaRow = db
    .prepare('SELECT COUNT(*) AS n FROM media_artifacts WHERE assignment_id = ?')
    .get(assignment_id);
  const media_count = Number(mediaRow?.n ?? 0);

  const artifact = upsertNode(db, {
    assignment_id,
    node_type: 'Artifact',
    canonical_key: 'final_review:human',
    label: `Final Review (${cleanDecision}): ${asgnRow.title}`,
    payload: {
      decision: cleanDecision,
      status: nextStatus,
      notes: cleanNotes,
      reviewer: cleanReviewer,
      brief_revision: Number(asgnRow.brief_revision ?? 1),
      manual_summary,
      media_count,
      decided_at: ts,
    },
    author_role: cleanReviewer,
  });

  return {
    assignment: serializeAssignment(requireAssignment(db, assignment_id)),
    decision: cleanDecision,
    status: nextStatus,
    manual_summary,
    artifact_node_id: artifact.node.id,
  };
}

function getHarnessContext(db, assignmentId) {
  const row = db
    .prepare(
      `SELECT payload_json FROM graph_nodes
       WHERE assignment_id = ? AND canonical_key = 'harness:aadr06' AND active = 1
       ORDER BY version DESC, created_at DESC LIMIT 1`
    )
    .get(assignmentId);
  if (!row) return null;
  const parsed = safeJsonParse(row.payload_json, null);
  return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null;
}

export function getAssignmentDetail(db, assignmentId, options = {}) {
  const { include_superseded = false, graph_limit = 100 } = options;
  const assignmentRow = requireAssignment(db, assignmentId);
  const assignment = serializeAssignment(assignmentRow);
  const tasks = db
    .prepare('SELECT * FROM tasks WHERE assignment_id = ? ORDER BY created_at ASC')
    .all(assignmentId)
    .map(serializeTask);
  const handbacks = db
    .prepare('SELECT * FROM handbacks WHERE assignment_id = ? ORDER BY created_at DESC')
    .all(assignmentId)
    .map(serializeHandback);
  const observations = db
    .prepare('SELECT * FROM observations WHERE assignment_id = ? ORDER BY created_at DESC')
    .all(assignmentId)
    .map(serializeObservation);
  const reviews = db
    .prepare('SELECT * FROM reviews WHERE assignment_id = ? ORDER BY created_at DESC')
    .all(assignmentId)
    .map(serializeReview);
  const graph = querySubgraph(db, { assignment_id: assignmentId, include_superseded, limit: graph_limit });
  const media = listMediaArtifacts(db, assignmentId);
  const { final_review_enabled } = getFinalReviewSignals(db, assignmentRow);
  const manual_checks = final_review_enabled ? listManualChecksForRow(db, assignmentRow) : [];
  const harness_context = getHarnessContext(db, assignmentId);
  return {
    assignment,
    tasks,
    handbacks,
    observations,
    reviews,
    graph,
    media,
    manual_checks,
    harness_context,
    final_review_enabled,
  };
}

export function updateBrief(db, params) {
  const {
    assignment_id,
    expected_revision,
    objective,
    constraints,
    acceptance_criteria,
    unknowns,
    pattern,
    require_final_review,
    author_role = 'lead',
    conversation_id = null,
  } = params;

  const row = requireAssignment(db, assignment_id);
  if (Number(expected_revision) !== Number(row.brief_revision)) {
    throw new Error(
      `REVISION_CONFLICT: expected brief_revision=${expected_revision}, current is ${row.brief_revision}`
    );
  }

  const nextRev = Number(row.brief_revision) + 1;
  const nextObjective = objective !== undefined ? String(objective).trim() : row.objective;
  const nextConstraints = constraints !== undefined ? constraints : safeJsonParse(row.constraints_json, []);
  const nextAC = acceptance_criteria !== undefined ? acceptance_criteria : safeJsonParse(row.acceptance_criteria_json, []);
  const nextUnknowns = unknowns !== undefined ? unknowns : safeJsonParse(row.unknowns_json, []);
  const nextPattern = pattern !== undefined ? pattern : row.pattern;
  const nextRequireFinalReview =
    require_final_review !== undefined
      ? Boolean(require_final_review)
      : Boolean(row.require_final_review);
  const ts = nowIso();

  db.prepare(
    `UPDATE assignments
     SET objective = ?, constraints_json = ?, acceptance_criteria_json = ?, unknowns_json = ?,
         pattern = ?, require_final_review = ?, brief_revision = ?, updated_at = ?
     WHERE id = ?`
  ).run(
    nextObjective,
    JSON.stringify(nextConstraints),
    JSON.stringify(nextAC),
    JSON.stringify(nextUnknowns),
    nextPattern,
    nextRequireFinalReview ? 1 : 0,
    nextRev,
    ts,
    assignment_id
  );

  const staleRes = db
    .prepare(
      `UPDATE reviews
       SET is_stale = 1, stale_reason = 'brief_revision_changed', updated_at = ?
       WHERE assignment_id = ? AND is_stale = 0 AND verdict != 'WAIVED'`
    )
    .run(ts, assignment_id);

  const graphRes = upsertNode(db, {
    assignment_id,
    node_type: 'Artifact',
    canonical_key: 'brief:operative',
    label: `Brief rev ${nextRev}: ${row.title}`,
    payload: {
      revision: nextRev,
      objective: nextObjective,
      require_final_review: nextRequireFinalReview,
      constraints: nextConstraints,
      acceptance_criteria: nextAC,
      unknowns: nextUnknowns,
    },
    author_role,
    conversation_id,
  });

  return {
    assignment: serializeAssignment(requireAssignment(db, assignment_id)),
    invalidated_reviews: Number(staleRes.changes ?? 0),
    brief_node_id: graphRes.node.id,
    superseded_brief_node_id: graphRes.superseded_node_id,
  };
}

export function createTask(db, params) {
  const {
    assignment_id,
    title,
    disposition,
    outcome,
    write_scope = [],
    depends_on = [],
    workspace_mode = 'inherit',
    model_tier = 'inherit',
    max_attempts = 3,
  } = params;

  requireAssignment(db, assignment_id);

  const cleanScopes = (write_scope ?? []).map((s) => String(s).trim()).filter(Boolean);
  if (cleanScopes.length > 0) {
    const existingTasks = db
      .prepare('SELECT id, title, status, write_scope_json FROM tasks WHERE assignment_id = ?')
      .all(assignment_id);
    for (const existing of existingTasks) {
      if (!ACTIVE_WRITE_STATUSES.has(existing.status)) continue;
      const overlap = findScopeOverlap(cleanScopes, safeJsonParse(existing.write_scope_json, []));
      if (overlap) {
        throw new Error(
          `SCOPE_CONFLICT: one_writer_per_scope violated with active task ${existing.id} (${existing.title}, status=${existing.status}) on ${overlap}`
        );
      }
    }
  }

  const cleanDeps = (depends_on ?? []).map((d) => String(d).trim()).filter(Boolean);
  let allDepsAccepted = true;
  for (const depId of cleanDeps) {
    const depRow = db
      .prepare('SELECT id, status FROM tasks WHERE id = ? AND assignment_id = ?')
      .get(depId, assignment_id);
    if (!depRow) {
      throw new Error(`DEPENDENCY_NOT_FOUND: ${depId} in assignment ${assignment_id}`);
    }
    if (depRow.status !== 'accepted') {
      allDepsAccepted = false;
    }
  }

  const id = newId('task');
  const ts = nowIso();
  const initialStatus = allDepsAccepted ? 'ready' : 'pending';

  db.prepare(
    `INSERT INTO tasks
      (id, assignment_id, title, disposition, outcome, write_scope_json, depends_on_json,
       status, assigned_conversation_id, workspace_mode, model_tier, attempts, max_attempts,
       settlement_json, created_at, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, 0, ?, NULL, ?, ?)`
  ).run(
    id,
    assignment_id,
    String(title).trim(),
    disposition,
    String(outcome).trim(),
    JSON.stringify(cleanScopes),
    JSON.stringify(cleanDeps),
    initialStatus,
    workspace_mode,
    model_tier,
    Math.max(1, Math.min(10, Number(max_attempts ?? 3))),
    ts,
    ts
  );
  touchAssignment(db, assignment_id, ts);

  return serializeTask(requireTask(db, id));
}

export function dispatchTask(db, params) {
  const { task_id, assigned_conversation_id = null } = params;
  const row = requireTask(db, task_id);

  if (row.status !== 'ready' && row.status !== 'changes_requested') {
    throw new Error(`INVALID_STATE: task ${task_id} is ${row.status}; expected ready or changes_requested`);
  }
  if (Number(row.attempts) >= Number(row.max_attempts)) {
    throw new Error(
      `CIRCUIT_OPEN: task ${task_id} reached max_attempts (${row.attempts}/${row.max_attempts})`
    );
  }

  const ts = nowIso();
  const nextAttempt = Number(row.attempts) + 1;
  db.prepare(
    `UPDATE tasks
     SET status = 'in_progress', attempts = ?, assigned_conversation_id = ?, updated_at = ?
     WHERE id = ?`
  ).run(nextAttempt, assigned_conversation_id, ts, task_id);
  touchAssignment(db, row.assignment_id, ts);

  const assignment = serializeAssignment(requireAssignment(db, row.assignment_id));
  const graph = querySubgraph(db, { assignment_id: row.assignment_id, limit: 25 });

  const runNode = upsertNode(db, {
    assignment_id: row.assignment_id,
    node_type: 'Run',
    canonical_key: `run:${task_id}:a${nextAttempt}`,
    label: `Dispatch ${row.title} (attempt ${nextAttempt})`,
    payload: {
      task_id,
      disposition: row.disposition,
      attempt: nextAttempt,
      workspace_mode: row.workspace_mode,
      model_tier: row.model_tier,
      assigned_conversation_id,
    },
    author_role: 'lead',
    conversation_id: assigned_conversation_id,
  });

  const task = serializeTask(requireTask(db, task_id));
  return {
    task,
    run_node_id: runNode.node.id,
    dispatch_packet: {
      assignment_id: assignment.id,
      assignment_title: assignment.title,
      brief_revision: assignment.brief_revision,
      objective: assignment.objective,
      constraints: assignment.constraints,
      acceptance_criteria: assignment.acceptance_criteria,
      task_id: task.id,
      disposition: task.disposition,
      outcome: task.outcome,
      write_scope: task.write_scope,
      workspace_mode: task.workspace_mode,
      model_tier: task.model_tier,
      attempt: `${task.attempts}/${task.max_attempts}`,
      active_nodes: graph.nodes.slice(0, 15).map((n) => ({
        id: n.id,
        type: n.node_type,
        key: n.canonical_key,
        label: n.label,
        confidence: n.confidence,
      })),
      open_contradictions: graph.contradictions,
      handback_instruction:
        'When finished, call slp_handback_submit with your claims, checks, assumptions, risks, and unknowns. Do not spawn subagents.',
    },
  };
}

export function submitHandback(db, params) {
  const {
    task_id,
    disposition = null,
    status = 'COMPLETED',
    summary,
    claimed_files = [],
    claimed_checks = [],
    assumptions = [],
    risks = [],
    unknowns = [],
    candidate_ref = null,
    conversation_id = null,
  } = params;

  const taskRow = requireTask(db, task_id);
  const id = newId('hb');
  const ts = nowIso();
  const disp = disposition || taskRow.disposition;

  db.prepare(
    `INSERT INTO handbacks
      (id, assignment_id, task_id, disposition, status, summary,
       claimed_files_json, claimed_checks_json, assumptions_json, risks_json, unknowns_json,
       candidate_ref, conversation_id, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
  ).run(
    id,
    taskRow.assignment_id,
    task_id,
    disp,
    status,
    String(summary).trim(),
    JSON.stringify(claimed_files),
    JSON.stringify(claimed_checks),
    JSON.stringify(assumptions),
    JSON.stringify(risks),
    JSON.stringify(unknowns),
    candidate_ref,
    conversation_id,
    ts
  );

  // Handback never accepts the task; it routes to Lead review/verification.
  const nextTaskStatus = status === 'COMPLETED' ? 'handed_back' : 'blocked';
  db.prepare('UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?').run(nextTaskStatus, ts, task_id);
  touchAssignment(db, taskRow.assignment_id, ts);

  let invalidated_reviews = 0;
  if (candidate_ref) {
    const staleRes = db
      .prepare(
        `UPDATE reviews
         SET is_stale = 1, stale_reason = 'candidate_ref_changed', updated_at = ?
         WHERE assignment_id = ? AND task_id = ? AND is_stale = 0 AND verdict != 'WAIVED'
           AND (candidate_ref IS NULL OR candidate_ref != ?)`
      )
      .run(ts, taskRow.assignment_id, task_id, candidate_ref);
    invalidated_reviews = Number(staleRes.changes ?? 0);
  }

  const artifact = upsertNode(db, {
    assignment_id: taskRow.assignment_id,
    node_type: 'Artifact',
    canonical_key: `handback:${task_id}`,
    label: `Handback (${status}): ${taskRow.title}`,
    payload: {
      handback_id: id,
      status,
      summary: String(summary).trim(),
      candidate_ref,
      claimed_files,
      claimed_checks,
      risks,
      unknowns,
      is_claim_only: true,
    },
    author_role: disp,
    conversation_id,
  });

  const hbRow = db.prepare('SELECT * FROM handbacks WHERE id = ?').get(id);
  return {
    handback: serializeHandback(hbRow),
    task_status: nextTaskStatus,
    invalidated_reviews,
    artifact_node_id: artifact.node.id,
  };
}

export function recordObservation(db, params) {
  const {
    assignment_id,
    task_id = null,
    command,
    exit_code,
    output_excerpt = '',
    git_head = null,
    git_diff_stat = null,
    source_ref = null,
  } = params;

  requireAssignment(db, assignment_id);
  if (task_id) requireTask(db, task_id);

  const id = newId('obs');
  const ts = nowIso();
  const excerpt = String(output_excerpt ?? '').slice(0, 4000);
  const code = Number(exit_code);

  db.prepare(
    `INSERT INTO observations
      (id, assignment_id, task_id, command, exit_code, output_excerpt, git_head, git_diff_stat, source_ref, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
  ).run(id, assignment_id, task_id, String(command).trim(), code, excerpt, git_head, git_diff_stat, source_ref, ts);
  touchAssignment(db, assignment_id, ts);

  const sourceNode = upsertNode(db, {
    assignment_id,
    node_type: 'Source',
    canonical_key: `obs:${task_id ?? 'assignment'}:${id}`,
    label: `Check exit=${code}: ${String(command).trim().slice(0, 60)}`,
    payload: {
      observation_id: id,
      task_id,
      command: String(command).trim(),
      exit_code: code,
      git_head,
      git_diff_stat,
      source_ref,
    },
    author_role: 'lead',
  });

  const row = db.prepare('SELECT * FROM observations WHERE id = ?').get(id);
  return {
    observation: serializeObservation(row),
    source_node_id: sourceNode.node.id,
  };
}

export function manageReview(db, params) {
  const {
    action,
    assignment_id,
    review_id = null,
    task_id = null,
    mandate_question = null,
    candidate_ref = null,
    verdict = null,
    findings = [],
    waiver_authority = null,
    reviewer_conversation_id = null,
  } = params;

  const ts = nowIso();

  if (action === 'request') {
    const asgn = requireAssignment(db, assignment_id);
    if (task_id) requireTask(db, task_id);
    if (!mandate_question || !String(mandate_question).trim()) {
      throw new Error('INVALID_MANDATE: mandate_question is required for action=request');
    }
    const id = newId('rev');
    db.prepare(
      `INSERT INTO reviews
        (id, assignment_id, task_id, mandate_question, candidate_ref, brief_revision,
         verdict, findings_json, waiver_authority, reviewer_conversation_id, is_stale, stale_reason,
         created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, 'PENDING', '[]', NULL, NULL, 0, NULL, ?, ?)`
    ).run(id, assignment_id, task_id, String(mandate_question).trim(), candidate_ref, asgn.brief_revision, ts, ts);
    touchAssignment(db, assignment_id, ts);
    return serializeReview(db.prepare('SELECT * FROM reviews WHERE id = ?').get(id));
  }

  if (action === 'submit') {
    if (!review_id) throw new Error('REVIEW_ID_REQUIRED: review_id required for action=submit');
    const row = db.prepare('SELECT * FROM reviews WHERE id = ?').get(review_id);
    if (!row) throw new Error(`REVIEW_NOT_FOUND: ${review_id}`);
    if (verdict !== 'APPROVE' && verdict !== 'FINDINGS') {
      throw new Error(`INVALID_VERDICT: expected APPROVE or FINDINGS, got ${verdict}`);
    }
    const asgn = requireAssignment(db, row.assignment_id);
    db.prepare(
      `UPDATE reviews
       SET verdict = ?, findings_json = ?, candidate_ref = COALESCE(?, candidate_ref),
           brief_revision = ?, reviewer_conversation_id = COALESCE(?, reviewer_conversation_id),
           is_stale = 0, stale_reason = NULL, updated_at = ?
       WHERE id = ?`
    ).run(verdict, JSON.stringify(findings), candidate_ref, asgn.brief_revision, reviewer_conversation_id, ts, review_id);
    touchAssignment(db, row.assignment_id, ts);
    return serializeReview(db.prepare('SELECT * FROM reviews WHERE id = ?').get(review_id));
  }

  if (action === 'waive') {
    if (!review_id) throw new Error('REVIEW_ID_REQUIRED: review_id required for action=waive');
    if (!waiver_authority || !String(waiver_authority).trim()) {
      throw new Error('WAIVER_AUTHORITY_REQUIRED: non-empty waiver_authority required for action=waive');
    }
    const row = db.prepare('SELECT * FROM reviews WHERE id = ?').get(review_id);
    if (!row) throw new Error(`REVIEW_NOT_FOUND: ${review_id}`);
    db.prepare(
      `UPDATE reviews
       SET verdict = 'WAIVED', waiver_authority = ?, is_stale = 0, stale_reason = NULL, updated_at = ?
       WHERE id = ?`
    ).run(String(waiver_authority).trim(), ts, review_id);
    touchAssignment(db, row.assignment_id, ts);
    return serializeReview(db.prepare('SELECT * FROM reviews WHERE id = ?').get(review_id));
  }

  throw new Error(`INVALID_ACTION: ${action}. Expected request, submit, or waive`);
}

function promoteReadyDependents(db, assignmentId, ts) {
  const pendingRows = db
    .prepare("SELECT id, depends_on_json FROM tasks WHERE assignment_id = ? AND status = 'pending'")
    .all(assignmentId);
  const allRows = db
    .prepare('SELECT id, status FROM tasks WHERE assignment_id = ?')
    .all(assignmentId);
  const statusMap = new Map(allRows.map((r) => [r.id, r.status]));
  const promoted = [];
  for (const row of pendingRows) {
    const deps = safeJsonParse(row.depends_on_json, []);
    if (deps.every((d) => statusMap.get(d) === 'accepted')) {
      db.prepare("UPDATE tasks SET status = 'ready', updated_at = ? WHERE id = ?").run(ts, row.id);
      promoted.push(row.id);
    }
  }
  return promoted;
}

export function settleTask(db, params) {
  const { task_id, decision, reason = '', candidate_ref = null, remaining_risks = [] } = params;
  const row = requireTask(db, task_id);
  const ts = nowIso();
  const warnings = [];

  if (decision === 'ACCEPT') {
    const scopes = safeJsonParse(row.write_scope_json, []);
    if (scopes.length > 0) {
      const passingObs = db
        .prepare('SELECT id FROM observations WHERE assignment_id = ? AND task_id = ? AND exit_code = 0 LIMIT 1')
        .get(row.assignment_id, task_id);
      if (!passingObs && !String(reason).trim()) {
        throw new Error(
          `OBSERVATION_REQUIRED: writer task ${task_id} needs a passing (exit_code=0) observation or explicit reason to ACCEPT`
        );
      }
      if (!passingObs) {
        warnings.push('Accepted writer task without a passing measured observation (exit_code=0).');
      }
    }

    const blockingReviews = db
      .prepare("SELECT id, verdict, is_stale FROM reviews WHERE assignment_id = ? AND task_id = ? AND verdict != 'WAIVED'")
      .all(row.assignment_id, task_id)
      .filter((r) => r.verdict === 'PENDING' || r.verdict === 'FINDINGS' || r.is_stale);
    for (const r of blockingReviews) {
      warnings.push(`Review ${r.id} is ${r.is_stale ? 'STALE' : r.verdict}.`);
    }
  }

  const nextStatus =
    decision === 'ACCEPT'
      ? 'accepted'
      : decision === 'CHANGES_REQUESTED'
        ? 'changes_requested'
        : 'blocked';

  const settlement = {
    decision,
    reason: String(reason ?? '').trim(),
    candidate_ref,
    remaining_risks,
    warnings,
    settled_at: ts,
  };

  db.prepare('UPDATE tasks SET status = ?, settlement_json = ?, updated_at = ? WHERE id = ?').run(
    nextStatus,
    JSON.stringify(settlement),
    ts,
    task_id
  );
  const promoted_task_ids =
    decision === 'ACCEPT' ? promoteReadyDependents(db, row.assignment_id, ts) : [];
  touchAssignment(db, row.assignment_id, ts);

  return {
    task: serializeTask(requireTask(db, task_id)),
    promoted_task_ids,
    warnings,
  };
}

export function handoffOrResume(db, params) {
  const {
    action,
    assignment_id,
    new_owner_conversation_id = null,
    new_owner_role = 'lead',
    reason = '',
    recommended_next_steps = [],
  } = params;

  const row = requireAssignment(db, assignment_id);
  const ts = nowIso();

  if (action === 'offer') {
    const offer = {
      from_conversation_id: row.owner_conversation_id,
      from_role: row.owner_role,
      reason: String(reason ?? '').trim(),
      recommended_next_steps,
      offered_at: ts,
    };
    db.prepare('UPDATE assignments SET handoff_offer_json = ?, updated_at = ? WHERE id = ?').run(
      JSON.stringify(offer),
      ts,
      assignment_id
    );
    return { assignment: serializeAssignment(requireAssignment(db, assignment_id)), offer };
  }

  if (action === 'resume') {
    const history = safeJsonParse(row.handoff_history_json, []);
    const priorOffer = safeJsonParse(row.handoff_offer_json, null);
    history.push({
      previous_owner_conversation_id: row.owner_conversation_id,
      previous_owner_role: row.owner_role,
      new_owner_conversation_id,
      new_owner_role,
      reason: String(reason || priorOffer?.reason || 'session_or_account_switch').trim(),
      from_offer: Boolean(priorOffer),
      resumed_at: ts,
    });

    db.prepare(
      `UPDATE assignments
       SET owner_conversation_id = ?, owner_role = ?, handoff_offer_json = NULL,
           handoff_history_json = ?, updated_at = ?
       WHERE id = ?`
    ).run(new_owner_conversation_id, new_owner_role, JSON.stringify(history), ts, assignment_id);

    const detail = getAssignmentDetail(db, assignment_id);
    const tasks_by_status = {};
    for (const t of detail.tasks) {
      if (!tasks_by_status[t.status]) tasks_by_status[t.status] = [];
      tasks_by_status[t.status].push({
        id: t.id,
        title: t.title,
        disposition: t.disposition,
        write_scope: t.write_scope,
        attempts: `${t.attempts}/${t.max_attempts}`,
      });
    }

    const stale_in_progress_tasks = detail.tasks.filter((t) => t.status === 'in_progress');
    const pending_handbacks = detail.tasks
      .filter((t) => t.status === 'handed_back')
      .map((t) => ({
        task_id: t.id,
        title: t.title,
        latest_handback: detail.handbacks.find((h) => h.task_id === t.id) ?? null,
      }));
    const stale_or_pending_reviews = detail.reviews.filter(
      (r) => r.is_stale || r.verdict === 'PENDING' || r.verdict === 'FINDINGS'
    );
    const active_claims = detail.graph.nodes
      .filter((n) => n.node_type === 'Claim' && n.active)
      .slice(0, 15);

    const recommended_next_actions = [];
    if (stale_in_progress_tasks.length > 0) {
      recommended_next_actions.push(
        `Inspect ${stale_in_progress_tasks.length} in_progress task(s): previous subagent session may have stopped on account switch.`
      );
    }
    if (pending_handbacks.length > 0) {
      recommended_next_actions.push(
        `Verify and settle ${pending_handbacks.length} handed_back task(s) using measured observations.`
      );
    }
    if (stale_or_pending_reviews.length > 0) {
      recommended_next_actions.push(
        `Address ${stale_or_pending_reviews.length} pending/findings/stale review(s).`
      );
    }
    if (detail.graph.contradictions.length > 0) {
      recommended_next_actions.push(
        `Resolve ${detail.graph.contradictions.length} active graph contradiction(s).`
      );
    }
    const readyCount = (tasks_by_status.ready ?? []).length;
    if (readyCount > 0) {
      recommended_next_actions.push(`Dispatch ${readyCount} ready task(s).`);
    }
    if (recommended_next_actions.length === 0) {
      recommended_next_actions.push(
        priorOffer?.recommended_next_steps?.length
          ? priorOffer.recommended_next_steps.join(' | ')
          : 'All tasks settled; review evidence and present acceptance verdict to the Human.'
      );
    }

    return {
      continuity_packet: {
        assignment: detail.assignment,
        brief: {
          revision: detail.assignment.brief_revision,
          objective: detail.assignment.objective,
          constraints: detail.assignment.constraints,
          acceptance_criteria: detail.assignment.acceptance_criteria,
          unknowns: detail.assignment.unknowns,
        },
        tasks_by_status,
        stale_in_progress_tasks,
        pending_handbacks,
        recent_observations: detail.observations.slice(0, 10),
        reviews: detail.reviews,
        active_claims,
        open_contradictions: detail.graph.contradictions,
        recommended_next_actions,
      },
    };
  }

  throw new Error(`INVALID_ACTION: ${action}. Expected offer or resume`);
}

export function setAssignmentStatus(db, { assignment_id, status }) {
  const allowed = ['ACTIVE', 'ACCEPTED', 'PAUSED', 'CANCELLED'];
  if (!allowed.includes(status)) {
    throw new Error(`INVALID_STATUS: ${status}. Expected one of ${allowed.join(', ')}`);
  }
  requireAssignment(db, assignment_id);
  const ts = nowIso();
  db.prepare('UPDATE assignments SET status = ?, updated_at = ? WHERE id = ?').run(status, ts, assignment_id);
  return serializeAssignment(requireAssignment(db, assignment_id));
}

const MAX_UI_PREF_ENTRIES = 500;

function normalizeSidebarPreferences(raw) {
  const src = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  const sidebar_ws_open = {};
  if (
    src.sidebar_ws_open &&
    typeof src.sidebar_ws_open === 'object' &&
    !Array.isArray(src.sidebar_ws_open)
  ) {
    let count = 0;
    for (const [k, v] of Object.entries(src.sidebar_ws_open)) {
      if (count >= MAX_UI_PREF_ENTRIES) break;
      if (typeof k === 'string' && k.trim() && typeof v === 'boolean') {
        sidebar_ws_open[k] = v;
        count += 1;
      }
    }
  }

  const expandedSet = new Set();
  if (Array.isArray(src.sidebar_ws_expanded_all)) {
    for (const item of src.sidebar_ws_expanded_all) {
      if (expandedSet.size >= MAX_UI_PREF_ENTRIES) break;
      if (typeof item === 'string' && item.trim()) {
        expandedSet.add(item);
      }
    }
  }

  return {
    sidebar_ws_open,
    sidebar_ws_expanded_all: Array.from(expandedSet),
    sidebar_collapsed: Boolean(src.sidebar_collapsed),
  };
}

export function getUiPreferences(db) {
  const row = db.prepare("SELECT value_json FROM ui_preferences WHERE key = 'sidebar'").get();
  const parsed = safeJsonParse(row?.value_json, {});
  return normalizeSidebarPreferences(parsed);
}

export function saveUiPreferences(db, patch = {}) {
  const current = getUiPreferences(db);
  const src = patch && typeof patch === 'object' && !Array.isArray(patch) ? patch : {};

  if (
    src.sidebar_ws_open &&
    typeof src.sidebar_ws_open === 'object' &&
    !Array.isArray(src.sidebar_ws_open)
  ) {
    for (const [k, v] of Object.entries(src.sidebar_ws_open)) {
      if (typeof k !== 'string' || !k.trim()) continue;
      if (typeof v === 'boolean') {
        current.sidebar_ws_open[k] = v;
      } else if (v === null) {
        delete current.sidebar_ws_open[k];
      }
    }
  }

  if (Array.isArray(src.sidebar_ws_expanded_all)) {
    const next = new Set();
    for (const item of src.sidebar_ws_expanded_all) {
      if (typeof item === 'string' && item.trim()) next.add(item);
    }
    current.sidebar_ws_expanded_all = Array.from(next);
  }

  if (typeof src.sidebar_collapsed === 'boolean') {
    current.sidebar_collapsed = src.sidebar_collapsed;
  }

  const normalized = normalizeSidebarPreferences(current);
  db.prepare(
    `INSERT INTO ui_preferences (key, value_json, updated_at)
     VALUES ('sidebar', ?, ?)
     ON CONFLICT(key) DO UPDATE SET
       value_json = excluded.value_json,
       updated_at = excluded.updated_at`
  ).run(JSON.stringify(normalized), nowIso());
  return normalized;
}

export function getUiSnapshot(
  db,
  {
    workspace_path = null,
    assignment_id = null,
    include_superseded = true,
    web_url = null,
    brain_dir = null,
    enabled_modules = null,
  } = {}
) {
  const resolvedModules = parseEnabledModules(
    enabled_modules !== null && enabled_modules !== undefined
      ? enabled_modules
      : process.env.SLP_DESK_MODULES
  );
  const assignments = listAssignments(db, { workspace_path });
  let selectedId = assignment_id;
  if (!selectedId || !assignments.some((a) => a.id === selectedId)) {
    selectedId = assignments[0]?.id ?? null;
  }
  const active = selectedId
    ? {
        ...getAssignmentDetail(db, selectedId, { include_superseded, graph_limit: 200 }),
        swarm_link: getSwarmLinkSummary(db, selectedId, brain_dir ? { brain_dir } : {}),
      }
    : null;
  return {
    generated_at: nowIso(),
    web_url,
    enabled_modules: resolvedModules,
    ui_preferences: getUiPreferences(db),
    assignments,
    active,
  };
}
