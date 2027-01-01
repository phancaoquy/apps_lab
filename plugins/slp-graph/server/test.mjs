import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
import { openDatabase } from './db.mjs';
import {
  createAssignment,
  createTask,
  dispatchTask,
  getAssignmentDetail,
  getUiPreferences,
  getUiSnapshot,
  handoffOrResume,
  listAssignments,
  listManualChecks,
  manageReview,
  recordFinalVerdict,
  recordObservation,
  saveUiPreferences,
  settleTask,
  submitHandback,
  updateBrief,
  upsertManualCheck,
} from './desk.mjs';
import { querySubgraph, upsertNode } from './graph.mjs';
import { registerMediaArtifact, resolveContainedMediaPath } from './media.mjs';
import { listDeskModules, parseEnabledModules } from './modules.mjs';
import { getSwarmLinkSummary, resolveLinkedConversationId, syncSwarm } from './swarm.mjs';
import { injectConnectSelfCsp, startWebServer } from './web.mjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const SERVER_ENTRY = path.join(__dirname, 'index.mjs');

function makeTempDb() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-test-'));
  const { db, dbPath } = openDatabase(dir);
  return {
    dir,
    db,
    dbPath,
    cleanup() {
      db.close();
      fs.rmSync(dir, { recursive: true, force: true });
    },
  };
}

test('1. brief revision optimistic lock, review invalidation, and supersedes edge', () => {
  const ctx = makeTempDb();
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/demo',
      title: 'Auth refactor',
      objective: 'Migrate session tokens',
      pattern: 'graph',
      constraints: ['zero downtime'],
      acceptance_criteria: ['AC-01: old tokens valid during grace period'],
    });
    assert.equal(asgn.brief_revision, 1);

    const rev = manageReview(ctx.db, {
      action: 'request',
      assignment_id: asgn.id,
      mandate_question: 'Does rotation preserve active sessions?',
      candidate_ref: 'abc123',
    });
    assert.equal(rev.verdict, 'PENDING');
    assert.equal(rev.is_stale, false);

    assert.throws(
      () =>
        updateBrief(ctx.db, {
          assignment_id: asgn.id,
          expected_revision: 99,
          objective: 'Should fail',
        }),
      /REVISION_CONFLICT/
    );

    const updated = updateBrief(ctx.db, {
      assignment_id: asgn.id,
      expected_revision: 1,
      objective: 'Migrate session tokens with 24h dual-verify',
    });
    assert.equal(updated.assignment.brief_revision, 2);
    assert.equal(updated.invalidated_reviews, 1);

    const detail = getAssignmentDetail(ctx.db, asgn.id);
    assert.equal(detail.reviews[0].is_stale, true);
    assert.equal(detail.reviews[0].stale_reason, 'brief_revision_changed');

    const fullGraph = querySubgraph(ctx.db, {
      assignment_id: asgn.id,
      canonical_key: 'brief:operative',
      include_superseded: true,
    });
    assert.equal(fullGraph.nodes.length, 2);
    assert.ok(fullGraph.edges.some((e) => e.edge_type === 'supersedes'));
  } finally {
    ctx.cleanup();
  }
});

test('2. one_writer_per_scope blocks overlapping active scopes and allows disjoint or read-only', () => {
  const ctx = makeTempDb();
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/demo',
      title: 'Module split',
      objective: 'Split API and UI safely',
    });

    const t1 = createTask(ctx.db, {
      assignment_id: asgn.id,
      title: 'Edit backend models',
      disposition: 'engineer',
      outcome: 'Add invoice helper',
      write_scope: ['src/models/**'],
    });
    assert.equal(t1.status, 'ready');

    assert.throws(
      () =>
        createTask(ctx.db, {
          assignment_id: asgn.id,
          title: 'Conflicting edit',
          disposition: 'engineer',
          outcome: 'Also edit models',
          write_scope: ['src/models/invoice.py'],
        }),
      /SCOPE_CONFLICT/
    );

    const t2 = createTask(ctx.db, {
      assignment_id: asgn.id,
      title: 'Edit frontend views',
      disposition: 'engineer',
      outcome: 'Add button',
      write_scope: ['src/views/**'],
    });
    assert.equal(t2.status, 'ready');

    const t3 = createTask(ctx.db, {
      assignment_id: asgn.id,
      title: 'Audit models',
      disposition: 'reviewer',
      outcome: 'Check invariants',
      write_scope: [],
    });
    assert.equal(t3.status, 'ready');
  } finally {
    ctx.cleanup();
  }
});

test('3. DAG readiness promotion, circuit breaker, and Claim vs Observation separation', () => {
  const ctx = makeTempDb();
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/demo',
      title: 'Pipeline test',
      objective: 'Test DAG gating',
    });

    const t1 = createTask(ctx.db, {
      assignment_id: asgn.id,
      title: 'Core helper',
      disposition: 'engineer',
      outcome: 'Implement helper',
      write_scope: ['src/core/**'],
      max_attempts: 2,
    });
    const t2 = createTask(ctx.db, {
      assignment_id: asgn.id,
      title: 'Integration test',
      disposition: 'engineer',
      outcome: 'Wire helper into route',
      write_scope: ['src/routes/**'],
      depends_on: [t1.id],
    });
    assert.equal(t1.status, 'ready');
    assert.equal(t2.status, 'pending');

    // Attempt 1 -> handback -> changes_requested
    const d1 = dispatchTask(ctx.db, { task_id: t1.id });
    assert.equal(d1.task.attempts, 1);
    const hb = submitHandback(ctx.db, {
      task_id: t1.id,
      summary: 'Implemented helper and ran local smoke check',
      claimed_files: ['src/core/helper.js'],
      claimed_checks: ['node smoke.js -> ok'],
      candidate_ref: 'sha-1',
    });
    assert.equal(hb.task_status, 'handed_back');

    // Cannot ACCEPT writer task without measured observation or explicit reason
    assert.throws(
      () => settleTask(ctx.db, { task_id: t1.id, decision: 'ACCEPT' }),
      /OBSERVATION_REQUIRED/
    );

    settleTask(ctx.db, {
      task_id: t1.id,
      decision: 'CHANGES_REQUESTED',
      reason: 'Missing edge case test',
    });

    // Attempt 2 -> succeeds
    const d2 = dispatchTask(ctx.db, { task_id: t1.id });
    assert.equal(d2.task.attempts, 2);

    // Circuit breaker triggers if re-dispatched past max_attempts
    settleTask(ctx.db, {
      task_id: t1.id,
      decision: 'CHANGES_REQUESTED',
      reason: 'Retry test',
    });
    assert.throws(() => dispatchTask(ctx.db, { task_id: t1.id }), /CIRCUIT_OPEN/);

    // Record real passing observation -> ACCEPT promotes t2 to ready
    recordObservation(ctx.db, {
      assignment_id: asgn.id,
      task_id: t1.id,
      command: 'node --test core.test.js',
      exit_code: 0,
      output_excerpt: 'pass 5/5',
      git_head: 'sha-2',
    });

    const settled = settleTask(ctx.db, {
      task_id: t1.id,
      decision: 'ACCEPT',
      candidate_ref: 'sha-2',
    });
    assert.equal(settled.task.status, 'accepted');
    assert.deepEqual(settled.promoted_task_ids, [t2.id]);
    assert.equal(getAssignmentDetail(ctx.db, asgn.id).tasks.find((t) => t.id === t2.id).status, 'ready');
  } finally {
    ctx.cleanup();
  }
});

test('4. Knowledge Graph additive versioning and contradiction detection', () => {
  const ctx = makeTempDb();
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/demo',
      title: 'Graph provenance',
      objective: 'Track claims and conflicts',
    });

    const src = upsertNode(ctx.db, {
      assignment_id: asgn.id,
      node_type: 'Source',
      canonical_key: 'source:config.py',
      label: 'config.py:L10-L20',
      payload: { timeout: 30 },
    });

    const c1 = upsertNode(ctx.db, {
      assignment_id: asgn.id,
      node_type: 'Claim',
      canonical_key: 'claim:timeout',
      label: 'Timeout defaults to 10s',
      confidence: 0.6,
      source_node_id: src.node.id,
    });
    const c2 = upsertNode(ctx.db, {
      assignment_id: asgn.id,
      node_type: 'Claim',
      canonical_key: 'claim:timeout:alt',
      label: 'Timeout is actually 30s',
      confidence: 0.95,
      edges: [{ to_node_id: c1.node.id, edge_type: 'contradicts', metadata: { reason: 'measured' } }],
    });
    assert.ok(c2.created_edges.some((e) => e.edge_type === 'contradicts'));

    const q1 = querySubgraph(ctx.db, { assignment_id: asgn.id });
    assert.equal(q1.contradictions.length, 1);

    // Supersede c1 additively -> active contradictions clears while history remains
    const c1v2 = upsertNode(ctx.db, {
      assignment_id: asgn.id,
      node_type: 'Claim',
      canonical_key: 'claim:timeout',
      label: 'Timeout defaults to 30s (corrected)',
      confidence: 1.0,
    });
    assert.equal(c1v2.node.version, 2);
    assert.equal(c1v2.superseded_node_id, c1.node.id);

    const qActive = querySubgraph(ctx.db, { assignment_id: asgn.id, canonical_key: 'claim:timeout' });
    assert.equal(qActive.nodes.length, 1);
    assert.equal(qActive.nodes[0].version, 2);
    assert.equal(qActive.contradictions.length, 0);

    const qHistory = querySubgraph(ctx.db, {
      assignment_id: asgn.id,
      canonical_key: 'claim:timeout',
      include_superseded: true,
    });
    assert.equal(qHistory.nodes.length, 2);
  } finally {
    ctx.cleanup();
  }
});

test('5. Cross-account handoffOrResume generates complete continuity packet', () => {
  const ctx = makeTempDb();
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/demo',
      title: 'Long migration',
      objective: 'Switch accounts mid-task safely',
      owner_conversation_id: 'conv-account-A',
    });
    const t1 = createTask(ctx.db, {
      assignment_id: asgn.id,
      title: 'Migrate table A',
      disposition: 'engineer',
      outcome: 'Add column',
      write_scope: ['db/a/**'],
    });
    dispatchTask(ctx.db, { task_id: t1.id, assigned_conversation_id: 'sub-A1' });

    const offered = handoffOrResume(ctx.db, {
      action: 'offer',
      assignment_id: asgn.id,
      reason: 'quota reached on account A',
      recommended_next_steps: ['Verify partial edits in db/a/'],
    });
    assert.equal(offered.offer.from_conversation_id, 'conv-account-A');

    const resumed = handoffOrResume(ctx.db, {
      action: 'resume',
      assignment_id: asgn.id,
      new_owner_conversation_id: 'conv-account-B',
      new_owner_role: 'lead',
    });
    const pkt = resumed.continuity_packet;
    assert.equal(pkt.assignment.owner_conversation_id, 'conv-account-B');
    assert.equal(pkt.assignment.handoff_history.length, 1);
    assert.equal(pkt.stale_in_progress_tasks.length, 1);
    assert.ok(pkt.recommended_next_actions.some((a) => a.includes('in_progress')));
  } finally {
    ctx.cleanup();
  }
});

test('6. Stdio MCP server end-to-end: tools, ui:// resource, and slp_open_desk', async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-mcp-'));
  const transport = new StdioClientTransport({
    command: 'node',
    args: [SERVER_ENTRY, '--data-dir', tmpDir, '--no-web'],
  });
  const client = new Client({ name: 'slp-graph-test-client', version: '1.0.0' });
  try {
    await client.connect(transport);

    const toolsRes = await client.listTools();
    const names = toolsRes.tools.map((t) => t.name);
    for (const expected of [
      'slp_open_desk',
      'slp_ui_snapshot',
      'slp_ui_create_assignment',
      'slp_ui_set_status',
      'slp_assignment_create',
      'slp_assignment_list',
      'slp_assignment_get',
      'slp_brief_update',
      'slp_task_create',
      'slp_task_dispatch',
      'slp_handback_submit',
      'slp_observation_record',
      'slp_review_manage',
      'slp_task_settle',
      'slp_graph_upsert',
      'slp_graph_query',
      'slp_handoff_resume',
      'slp_swarm_sync',
      'slp_ui_sync_swarm',
    ]) {
      assert.ok(names.includes(expected), `Missing tool: ${expected}`);
    }

    const resList = await client.listResources();
    const uiRes = resList.resources.find((r) => r.uri === 'ui://slp-graph/desk.html');
    assert.ok(uiRes, 'Missing ui://slp-graph/desk.html resource');
    assert.equal(uiRes.mimeType, 'text/html;profile=mcp-app');
    assert.deepEqual(uiRes._meta?.ui?.csp, {
      connectDomains: [],
      resourceDomains: [],
      frameDomains: [],
      baseUriDomains: [],
    });

    const readRes = await client.readResource({ uri: 'ui://slp-graph/desk.html' });
    const html = readRes.contents[0]?.text ?? '';
    assert.ok(html.includes('Agentic Dashboard') && html.includes('<script type="module">'));
    const cspMeta = html.match(/<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]*)"/i)?.[1] ?? '';
    assert.ok(cspMeta.includes("default-src 'none'"));
    assert.equal(/connect-src/i.test(cspMeta), false);

    const created = await client.callTool({
      name: 'slp_assignment_create',
      arguments: {
        workspace_path: '/repo/e2e',
        title: 'E2E Assignment',
        objective: 'Verify stdio MCP flow',
      },
    });
    assert.equal(created.isError, undefined);
    assert.ok(created.structuredContent?.id?.startsWith('asgn_'));

    const opened = await client.callTool({ name: 'slp_open_desk', arguments: {} });
    assert.equal(opened.isError, undefined);
    assert.equal(opened.structuredContent?.assignments?.length, 1);
    assert.equal(opened.structuredContent?.active?.assignment?.title, 'E2E Assignment');

    const uiCreated = await client.callTool({
      name: 'slp_ui_create_assignment',
      arguments: {
        workspace_path: '/repo/e2e-ui',
        title: 'UI Created Assignment',
        objective: 'Verify app-only create tool',
        pattern: 'graph',
        constraints: ['strict'],
      },
    });
    assert.equal(uiCreated.isError, undefined);
    assert.equal(uiCreated.structuredContent?.assignments?.length, 2);
    assert.equal(uiCreated.structuredContent?.active?.assignment?.title, 'UI Created Assignment');
    assert.equal(uiCreated.structuredContent?.active?.assignment?.pattern, 'graph');
    const uiAsgnId = uiCreated.structuredContent?.active?.assignment?.id;
    assert.ok(uiAsgnId?.startsWith('asgn_'));

    await client.callTool({
      name: 'slp_brief_update',
      arguments: {
        assignment_id: uiAsgnId,
        expected_revision: 1,
        objective: 'Revised objective for snapshot test',
      },
    });

    const snapWithSuperseded = await client.callTool({
      name: 'slp_ui_snapshot',
      arguments: { assignment_id: uiAsgnId, include_superseded: true },
    });
    assert.equal(snapWithSuperseded.isError, undefined);
    assert.ok(snapWithSuperseded.structuredContent?.active?.graph?.nodes?.some((n) => !n.active));
    assert.ok(
      snapWithSuperseded.structuredContent?.active?.graph?.edges?.some((e) => e.edge_type === 'supersedes')
    );

    const snapActiveOnly = await client.callTool({
      name: 'slp_ui_snapshot',
      arguments: { assignment_id: uiAsgnId, include_superseded: false },
    });
    assert.equal(snapActiveOnly.isError, undefined);
    assert.ok(snapActiveOnly.structuredContent?.active?.graph?.nodes?.every((n) => n.active));
  } finally {
    await client.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('7. getAssignmentDetail defaults to active-only while include_superseded and getUiSnapshot include history', () => {
  const ctx = makeTempDb();
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/demo',
      title: 'Snapshot history',
      objective: 'Initial objective',
    });
    updateBrief(ctx.db, {
      assignment_id: asgn.id,
      expected_revision: 1,
      objective: 'Updated objective',
    });

    const detailDefault = getAssignmentDetail(ctx.db, asgn.id);
    const briefDefault = detailDefault.graph.nodes.filter((n) => n.canonical_key === 'brief:operative');
    assert.equal(briefDefault.length, 1);
    assert.equal(briefDefault[0].active, true);

    const detailWithSuperseded = getAssignmentDetail(ctx.db, asgn.id, { include_superseded: true });
    const briefWithSuperseded = detailWithSuperseded.graph.nodes.filter(
      (n) => n.canonical_key === 'brief:operative'
    );
    assert.equal(briefWithSuperseded.length, 2);
    assert.ok(briefWithSuperseded.some((n) => !n.active));
    assert.ok(detailWithSuperseded.graph.edges.some((e) => e.edge_type === 'supersedes'));

    const snapshotDefault = getUiSnapshot(ctx.db, { assignment_id: asgn.id });
    const briefSnapshot = snapshotDefault.active.graph.nodes.filter(
      (n) => n.canonical_key === 'brief:operative'
    );
    assert.equal(briefSnapshot.length, 2);
    assert.ok(briefSnapshot.some((n) => !n.active));
    assert.ok(snapshotDefault.active.graph.edges.some((e) => e.edge_type === 'supersedes'));
  } finally {
    ctx.cleanup();
  }
});

function makeTempBrain() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-brain-'));
  return {
    dir,
    swarmDir(cid) {
      return path.join(dir, cid, '.system_generated', 'swarm');
    },
    seedSwarm(cid, { membersJson, boardLines = [], planJson } = {}) {
      const sdir = path.join(dir, cid, '.system_generated', 'swarm');
      fs.mkdirSync(sdir, { recursive: true });
      if (membersJson !== undefined) {
        fs.writeFileSync(path.join(sdir, 'members.json'), JSON.stringify(membersJson, null, 2), 'utf-8');
      }
      if (boardLines.length > 0) {
        const text = boardLines
          .map((l) => (typeof l === 'string' ? l : JSON.stringify(l)))
          .join('\n');
        fs.writeFileSync(path.join(sdir, 'board.jsonl'), `${text}\n`, 'utf-8');
      }
      if (planJson !== undefined) {
        fs.writeFileSync(path.join(sdir, 'plan.json'), JSON.stringify(planJson, null, 2), 'utf-8');
      }
      return sdir;
    },
    cleanup() {
      fs.rmSync(dir, { recursive: true, force: true });
    },
  };
}

test('8. swarm export_plan produces valid plan.json, writes safely, and rejects traversal', () => {
  const ctx = makeTempDb();
  const brain = makeTempBrain();
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/swarm-demo',
      title: 'Bridge SLP',
      objective: 'Connect SLP durable graph with native Antigravity swarm state cleanly and safely',
    });
    const t1 = createTask(ctx.db, {
      assignment_id: asgn.id,
      title: 'Build Server Bridge!',
      disposition: 'engineer',
      outcome: 'Implement swarm.mjs helpers and tools',
      write_scope: ['server/**'],
    });
    createTask(ctx.db, {
      assignment_id: asgn.id,
      title: 'Build Server Bridge!',
      disposition: 'engineer',
      outcome: 'Second colliding title test',
      write_scope: ['server2/**'],
    });
    createTask(ctx.db, {
      assignment_id: asgn.id,
      title: 'Verify Integration End To End With Very Long Title Beyond Limit',
      disposition: 'reviewer',
      outcome: 'Run unit and UI tests',
      depends_on: [t1.id],
    });

    const dry = syncSwarm(ctx.db, { action: 'export_plan', assignment_id: asgn.id }, { brain_dir: brain.dir });
    assert.equal(dry.written_path, null);
    assert.equal(dry.run_node_id, null);

    const titleWords = dry.plan.goal.title.split(/\s+/).filter(Boolean);
    const lineWords = dry.plan.goal.line.split(/\s+/).filter(Boolean);
    assert.ok(titleWords.length >= 4 && titleWords.length <= 8, `title words=${titleWords.length}`);
    assert.ok(lineWords.length <= 12, `line words=${lineWords.length}`);
    const taskKeys = Object.keys(dry.plan.tasks);
    assert.equal(taskKeys.length, 3);
    for (const key of taskKeys) {
      assert.match(key, /^[a-z0-9_-]{1,24}$/);
    }
    assert.equal(dry.plan.threads.length, 2);
    assert.equal(dry.plan.threads[0].tasks.length, 2);
    assert.equal(dry.plan.threads[1].tasks.length, 1);

    for (const badCid of ['../escape', 'a/b/c', 'a\\b', 'cid%2f1', 'cid\0x', 'ab']) {
      assert.throws(
        () =>
          syncSwarm(
            ctx.db,
            { action: 'export_plan', assignment_id: asgn.id, conversation_id: badCid, write: true },
            { brain_dir: brain.dir }
          ),
        /INVALID_CONVERSATION_ID/
      );
    }

    const cid = 'conv-swarm-01';
    const exported = syncSwarm(
      ctx.db,
      { action: 'export_plan', assignment_id: asgn.id, conversation_id: cid, write: true },
      { brain_dir: brain.dir }
    );
    assert.ok(exported.written_path && fs.existsSync(exported.written_path));
    assert.ok(exported.run_node_id?.startsWith('node_'));
    const written = JSON.parse(fs.readFileSync(exported.written_path, 'utf-8'));
    assert.deepEqual(written, exported.plan);

    assert.equal(resolveLinkedConversationId(ctx.db, asgn.id, undefined, { brain_dir: brain.dir }), cid);
  } finally {
    ctx.cleanup();
    brain.cleanup();
  }
});

test('9. swarm import_board is idempotent, creates Artifact/Source nodes, and status is read-only', () => {
  const ctx = makeTempDb();
  const brain = makeTempBrain();
  try {
    const cid = 'conv-swarm-02';
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/swarm-demo',
      title: 'Swarm Import Test',
      objective: 'Verify idempotent board import',
      owner_conversation_id: cid,
    });

    // Unlinked read-only status when swarm dir does not yet exist
    const unlinkedStatus = syncSwarm(
      ctx.db,
      { action: 'status', assignment_id: asgn.id },
      { brain_dir: brain.dir }
    );
    assert.equal(unlinkedStatus.linked, false);
    assert.equal(unlinkedStatus.conversation_id, null);
    assert.equal(
      ctx.db.prepare("SELECT COUNT(*) AS n FROM graph_nodes WHERE assignment_id = ? AND canonical_key LIKE 'swarm:%'").get(asgn.id).n,
      0
    );

    brain.seedSwarm(cid, {
      membersJson: {
        title: 'Option 3 Swarm',
        members: {
          coordinator: { conversation_id: cid, role: 'coordinator', model: 'gemini', killed: false, wake_mode: 'waiting', last_read_seq: 4 },
          'server-bridge': { conversation_id: 'sub-1', role: 'worker', model: 'gemini', killed: false, wake_mode: 'working', last_read_seq: 3 },
          old: { conversation_id: 'sub-2', role: 'worker', model: 'gemini', killed: true, wake_mode: 'waiting', last_read_seq: 1 },
        },
      },
      boardLines: [
        '{malformed json line',
        { seq: 1, agent: 'coordinator', time: '2026-12-29T08:00:00Z', kind: 'brief', text: '[done] should be skipped because brief' },
        { seq: 2, agent: 'server-bridge', time: '2026-12-29T08:05:00Z', text: 'Interim progress update' },
        {
          seq: 3,
          agent: 'server-bridge',
          time: '2026-12-29T08:10:00Z',
          text: '@verifier [DONE] Implemented bridge\nScreenshot: C:/tmp/light.png | Overview light\nScreenshot: C:/tmp/dark.png | Overview dark',
        },
      ],
    });

    // Status sees owner_conversation_id with existing swarm dir, without writing DB
    const preStatus = syncSwarm(ctx.db, { action: 'status', assignment_id: asgn.id }, { brain_dir: brain.dir });
    assert.equal(preStatus.linked, true);
    assert.equal(preStatus.conversation_id, cid);
    assert.equal(preStatus.board_head, 3);
    assert.equal(preStatus.last_imported_seq, 0);
    assert.equal(preStatus.done_count, 1);
    assert.equal(preStatus.screenshot_count, 2);
    assert.equal(preStatus.members.length, 3);
    assert.equal(
      ctx.db.prepare("SELECT COUNT(*) AS n FROM graph_nodes WHERE assignment_id = ? AND canonical_key LIKE 'swarm:%'").get(asgn.id).n,
      0
    );

    const imp1 = syncSwarm(ctx.db, { action: 'import_board', assignment_id: asgn.id }, { brain_dir: brain.dir });
    assert.equal(imp1.conversation_id, cid);
    assert.equal(imp1.title, 'Option 3 Swarm');
    assert.equal(imp1.board_head, 3);
    assert.equal(imp1.effective_since, 0);
    assert.equal(imp1.imported_posts, 2);
    assert.equal(imp1.imported_done, 1);
    assert.equal(imp1.imported_screenshots, 2);
    assert.equal(imp1.roster.length, 3);

    const graph1 = querySubgraph(ctx.db, { assignment_id: asgn.id, limit: 100 });
    const runNode = graph1.nodes.find((n) => n.node_type === 'Run' && n.canonical_key === `swarm:${cid}`);
    const artNode = graph1.nodes.find((n) => n.node_type === 'Artifact' && n.canonical_key === `swarm:${cid}:post:3`);
    const shot0 = graph1.nodes.find((n) => n.node_type === 'Source' && n.canonical_key === `swarm:${cid}:shot:3:0`);
    const shot1 = graph1.nodes.find((n) => n.node_type === 'Source' && n.canonical_key === `swarm:${cid}:shot:3:1`);
    assert.ok(runNode && artNode && shot0 && shot1);
    assert.equal(artNode.payload.is_claim_only, true);
    assert.equal(artNode.source_node_id, runNode.id);
    assert.equal(shot0.source_node_id, runNode.id);
    assert.equal(shot0.payload.screenshot_path, 'C:/tmp/light.png');
    assert.equal(shot1.payload.caption, 'Overview dark');

    // Re-run import_board: completely idempotent
    const imp2 = syncSwarm(ctx.db, { action: 'import_board', assignment_id: asgn.id }, { brain_dir: brain.dir });
    assert.equal(imp2.imported_posts, 0);
    assert.equal(imp2.imported_done, 0);
    assert.equal(imp2.imported_screenshots, 0);
    assert.equal(imp2.run_node_id, imp1.run_node_id);

    // Re-exporting plan preserves last_imported_seq & board_head
    const reExport = syncSwarm(
      ctx.db,
      { action: 'export_plan', assignment_id: asgn.id, conversation_id: cid, write: true },
      { brain_dir: brain.dir }
    );
    assert.ok(reExport.written_path);
    const linkAfterExport = getSwarmLinkSummary(ctx.db, asgn.id, { brain_dir: brain.dir });
    assert.equal(linkAfterExport.last_imported_seq, 3);
    assert.equal(linkAfterExport.board_head, 3);
    assert.equal(linkAfterExport.has_plan_json, true);

    // Append new post on disk; status & getSwarmLinkSummary reflect live board_head without mutating DB
    fs.appendFileSync(
      path.join(brain.swarmDir(cid), 'board.jsonl'),
      `${JSON.stringify({ seq: 4, agent: 'verifier', time: '2026-12-29T08:15:00Z', text: '@coordinator [done] Verified' })}\n`
    );
    const liveSummary = getSwarmLinkSummary(ctx.db, asgn.id, { brain_dir: brain.dir });
    assert.equal(liveSummary.board_head, 4);
    assert.equal(liveSummary.last_imported_seq, 3);

    // Explicit since_seq overrides last_imported_seq
    const reImp = syncSwarm(
      ctx.db,
      { action: 'import_board', assignment_id: asgn.id, since_seq: 2 },
      { brain_dir: brain.dir }
    );
    assert.equal(reImp.effective_since, 2);
    assert.equal(reImp.imported_posts, 2);
    assert.equal(reImp.imported_done, 2);
    assert.equal(reImp.board_head, 4);

    // getAssignmentDetail remains backward-compatible (no swarm_link key)
    const detail = getAssignmentDetail(ctx.db, asgn.id);
    assert.equal('swarm_link' in detail, false);

    // getUiSnapshot attaches active.swarm_link
    const snap = getUiSnapshot(ctx.db, { assignment_id: asgn.id });
    assert.equal(snap.active.swarm_link.conversation_id, cid);
    assert.equal(snap.active.swarm_link.board_head, 4);
    assert.equal(snap.active.swarm_link.last_imported_seq, 4);
  } finally {
    ctx.cleanup();
    brain.cleanup();
  }
});

test('10. Stdio MCP tools slp_swarm_sync and slp_ui_sync_swarm end-to-end', async () => {
  const tmpData = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-mcp-swarm-data-'));
  const tmpAppData = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-mcp-swarm-app-'));
  const cid = 'conv-mcp-swarm-99';
  const swarmDir = path.join(tmpAppData, 'brain', cid, '.system_generated', 'swarm');
  fs.mkdirSync(swarmDir, { recursive: true });
  fs.writeFileSync(
    path.join(swarmDir, 'members.json'),
    JSON.stringify({
      title: 'MCP Swarm Link',
      members: {
        coordinator: { conversation_id: cid, role: 'coordinator', model: 'gemini', killed: false, wake_mode: 'waiting', last_read_seq: 2 },
      },
    })
  );
  fs.writeFileSync(
    path.join(swarmDir, 'board.jsonl'),
    `${JSON.stringify({ seq: 1, agent: 'coordinator', time: '2026-12-29T08:00:00Z', kind: 'brief', text: 'brief' })}\n` +
      `${JSON.stringify({ seq: 2, agent: 'server-bridge', time: '2026-12-29T08:05:00Z', text: '@verifier [done] Bridge ready\nScreenshot: C:/tmp/desk.png | Desk view' })}\n`
  );

  const transport = new StdioClientTransport({
    command: 'node',
    args: [SERVER_ENTRY, '--data-dir', tmpData, '--no-web'],
    env: { ...process.env, ANTIGRAVITY_SIDECAR_APP_DATA_DIR: tmpAppData },
  });
  const client = new Client({ name: 'slp-graph-swarm-client', version: '1.0.0' });
  try {
    await client.connect(transport);

    const toolsRes = await client.listTools();
    const uiSyncTool = toolsRes.tools.find((t) => t.name === 'slp_ui_sync_swarm');
    assert.ok(uiSyncTool, 'Missing slp_ui_sync_swarm');
    assert.deepEqual(uiSyncTool._meta?.ui?.visibility, ['app']);

    const created = await client.callTool({
      name: 'slp_assignment_create',
      arguments: {
        workspace_path: '/repo/mcp-swarm',
        title: 'MCP Swarm Assignment',
        objective: 'Test slp_swarm_sync and slp_ui_sync_swarm over stdio',
      },
    });
    const asgnId = created.structuredContent.id;

    // Unlinked snapshot has null swarm_link
    const snap0 = await client.callTool({ name: 'slp_ui_snapshot', arguments: { assignment_id: asgnId } });
    assert.equal(snap0.structuredContent.active.swarm_link, null);

    // Export plan via slp_swarm_sync
    const expRes = await client.callTool({
      name: 'slp_swarm_sync',
      arguments: { action: 'export_plan', assignment_id: asgnId, conversation_id: cid, write: true },
    });
    assert.equal(expRes.isError, undefined);
    assert.ok(fs.existsSync(expRes.structuredContent.written_path));

    // Sync via app-only slp_ui_sync_swarm
    const uiSync = await client.callTool({
      name: 'slp_ui_sync_swarm',
      arguments: { assignment_id: asgnId, conversation_id: cid },
    });
    assert.equal(uiSync.isError, undefined);
    const link = uiSync.structuredContent.active.swarm_link;
    assert.equal(link.conversation_id, cid);
    assert.equal(link.title, 'MCP Swarm Link');
    assert.equal(link.board_head, 2);
    assert.equal(link.last_imported_seq, 2);
    assert.equal(link.done_count, 1);
    assert.equal(link.screenshot_count, 1);
    assert.equal(link.has_plan_json, true);

    // Read-only status via slp_swarm_sync
    const statusRes = await client.callTool({
      name: 'slp_swarm_sync',
      arguments: { action: 'status', assignment_id: asgnId },
    });
    assert.equal(statusRes.isError, undefined);
    assert.equal(statusRes.structuredContent.linked, true);
    assert.equal(statusRes.structuredContent.board_head, 2);
  } finally {
    await client.close();
    fs.rmSync(tmpData, { recursive: true, force: true });
    fs.rmSync(tmpAppData, { recursive: true, force: true });
  }
});

test('11. startWebServer serves CSP connect-src self, guards POSTs with X-SLP-Request, and mutates state', async () => {
  const ctx = makeTempDb();
  const brain = makeTempBrain();
  const cid = 'conv-web-01';
  brain.seedSwarm(cid, {
    membersJson: {
      title: 'Web Sync Swarm',
      members: {
        coordinator: { conversation_id: cid, role: 'coordinator', model: 'gemini', killed: false, wake_mode: 'waiting', last_read_seq: 1 },
      },
    },
    boardLines: [
      { seq: 1, agent: 'verifier', time: '2026-12-29T09:00:00Z', text: '@coordinator [done] Web sync ok' },
    ],
  });

  const web = await startWebServer(ctx.db, { preferredPort: 0, brainDir: brain.dir });
  const web2 = await startWebServer(ctx.db, { preferredPort: web.port, brainDir: brain.dir });
  try {
    assert.match(web.url, /^http:\/\/127\.0\.0\.1:\d+$/);
    assert.notEqual(web2.port, web.port, 'EADDRINUSE should fall back to an ephemeral port');

    // GET / injects connect-src 'self' while preserving exact SHA-256 hashes
    const htmlRes = await fetch(`${web.url}/`);
    assert.equal(htmlRes.status, 200);
    assert.match(htmlRes.headers.get('content-type') || '', /text\/html/i);
    const html = await htmlRes.text();
    const cspMatch = html.match(/<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]*)"/i);
    assert.ok(cspMatch, 'Missing CSP meta tag');
    const csp = cspMatch[1];
    assert.ok(csp.includes("connect-src 'self'"), `Missing connect-src 'self' in CSP: ${csp}`);
    const scriptHashMatch = csp.match(/script-src 'sha256-([^']+)'/);
    const styleHashMatch = csp.match(/style-src 'sha256-([^']+)'/);
    const scriptBody = html.match(/<script type="module">([\s\S]*?)<\/script>/);
    const styleBody = html.match(/<style>([\s\S]*?)<\/style>/);
    assert.ok(scriptHashMatch && styleHashMatch && scriptBody && styleBody);
    assert.equal(
      crypto.createHash('sha256').update(scriptBody[1], 'utf-8').digest('base64'),
      scriptHashMatch[1]
    );
    assert.equal(
      crypto.createHash('sha256').update(styleBody[1], 'utf-8').digest('base64'),
      styleHashMatch[1]
    );

    // GET /api/snapshot returns web_url
    const snap0Res = await fetch(`${web.url}/api/snapshot`);
    assert.equal(snap0Res.status, 200);
    const snap0 = await snap0Res.json();
    assert.equal(snap0.web_url, web.url);
    assert.deepEqual(snap0.assignments, []);

    // POST /api/create without X-SLP-Request: 1 -> 403
    const forbiddenRes = await fetch(`${web.url}/api/create`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: 'Blocked', objective: 'Missing header' }),
    });
    assert.equal(forbiddenRes.status, 403);

    // POST /api/create with invalid JSON -> 400
    const badJsonRes = await fetch(`${web.url}/api/create`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: '{bad json',
    });
    assert.equal(badJsonRes.status, 400);

    // POST /api/create with oversized body (> 256 KB) -> 413
    const bigRes = await fetch(`${web.url}/api/create`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({ title: 'Big', objective: 'x'.repeat(270 * 1024) }),
    });
    assert.equal(bigRes.status, 413);

    // POST /api/create with X-SLP-Request: 1 -> 200
    const createRes = await fetch(`${web.url}/api/create`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({
        title: 'Web Created',
        objective: 'Verify local HTTP mutations',
        pattern: 'graph',
        constraints: ['127.0.0.1 only'],
      }),
    });
    assert.equal(createRes.status, 200);
    const createdSnap = await createRes.json();
    assert.equal(createdSnap.web_url, web.url);
    const asgnId = createdSnap.active?.assignment?.id;
    assert.ok(asgnId?.startsWith('asgn_'));
    assert.equal(createdSnap.active.assignment.status, 'ACTIVE');

    // POST /api/status persists status change
    const statusRes = await fetch(`${web.url}/api/status`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({ assignment_id: asgnId, status: 'PAUSED' }),
    });
    assert.equal(statusRes.status, 200);
    const statusSnap = await statusRes.json();
    assert.equal(statusSnap.active.assignment.status, 'PAUSED');
    assert.equal(getAssignmentDetail(ctx.db, asgnId).assignment.status, 'PAUSED');

    // POST /api/sync-swarm imports board via temp brainDir
    const syncRes = await fetch(`${web.url}/api/sync-swarm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({ assignment_id: asgnId, conversation_id: cid }),
    });
    assert.equal(syncRes.status, 200);
    const syncSnap = await syncRes.json();
    assert.equal(syncSnap.active.swarm_link.conversation_id, cid);
    assert.equal(syncSnap.active.swarm_link.done_count, 1);

    // Unknown route -> 404
    const notFoundRes = await fetch(`${web.url}/api/nope`);
    assert.equal(notFoundRes.status, 404);
  } finally {
    await web2.close();
    await web.close();
    ctx.cleanup();
    brain.cleanup();
  }
});

test('12. listAssignments and getUiSnapshot().assignments expose read-only summary counts', () => {
  const ctx = makeTempDb();
  try {
    // Assignment A: observations (2 pass, 1 fail), fresh reviews (1 APPROVE, 1 FINDINGS), stale review, swarm Run node
    const a = createAssignment(ctx.db, {
      workspace_path: '/repo/v3',
      title: 'Summary A',
      objective: 'Verify summary counts with fresh reviews and swarm',
    });
    recordObservation(ctx.db, { assignment_id: a.id, command: 'npm test', exit_code: 0 });
    recordObservation(ctx.db, { assignment_id: a.id, command: 'npm run build', exit_code: 0 });
    recordObservation(ctx.db, { assignment_id: a.id, command: 'lint', exit_code: 1 });

    const r1 = manageReview(ctx.db, { action: 'request', assignment_id: a.id, mandate_question: 'Stale Q' });
    updateBrief(ctx.db, { assignment_id: a.id, expected_revision: 1, objective: 'Revised objective' });
    // r1 is now stale; add 2 fresh reviews
    const r2 = manageReview(ctx.db, { action: 'request', assignment_id: a.id, mandate_question: 'Q2' });
    manageReview(ctx.db, { action: 'submit', review_id: r2.id, verdict: 'APPROVE' });
    const r3 = manageReview(ctx.db, { action: 'request', assignment_id: a.id, mandate_question: 'Q3' });
    manageReview(ctx.db, { action: 'submit', review_id: r3.id, verdict: 'FINDINGS', findings: ['x'] });

    upsertNode(ctx.db, {
      assignment_id: a.id,
      node_type: 'Run',
      canonical_key: 'swarm:conv-v3-summary',
      label: 'Swarm: v3',
      payload: { conversation_id: 'conv-v3-summary', board_head: 42, member_count: 5 },
    });

    // Assignment B: stale-only review fallback (0/1), no observations, no swarm node
    const b = createAssignment(ctx.db, {
      workspace_path: '/repo/v3',
      title: 'Summary B',
      objective: 'Verify stale-only review fallback and null swarm',
    });
    manageReview(ctx.db, { action: 'request', assignment_id: b.id, mandate_question: 'Only stale' });
    updateBrief(ctx.db, { assignment_id: b.id, expected_revision: 1, objective: 'Stale trigger' });
    assert.ok(r1.id);

    const expectedActiveA = ctx.db
      .prepare('SELECT COUNT(*) AS n FROM graph_nodes WHERE assignment_id = ? AND active = 1')
      .get(a.id).n;
    const expectedActiveB = ctx.db
      .prepare('SELECT COUNT(*) AS n FROM graph_nodes WHERE assignment_id = ? AND active = 1')
      .get(b.id).n;

    const listed = listAssignments(ctx.db, { workspace_path: '/repo/v3' });
    const snap = getUiSnapshot(ctx.db, { workspace_path: '/repo/v3', assignment_id: a.id });

    for (const rows of [listed, snap.assignments]) {
      const rowA = rows.find((x) => x.id === a.id);
      const rowB = rows.find((x) => x.id === b.id);
      assert.ok(rowA && rowB);

      assert.equal(rowA.checks_pass, 2);
      assert.equal(rowA.checks_total, 3);
      assert.equal(rowA.reviews_approved, 1);
      assert.equal(rowA.reviews_total, 2);
      assert.equal(rowA.active_nodes, Number(expectedActiveA));
      assert.equal(rowA.swarm_head, 42);
      assert.equal(rowA.swarm_members, 5);

      assert.equal(rowB.checks_pass, 0);
      assert.equal(rowB.checks_total, 0);
      assert.equal(rowB.reviews_approved, 0);
      assert.equal(rowB.reviews_total, 1);
      assert.equal(rowB.active_nodes, Number(expectedActiveB));
      assert.equal(rowB.swarm_head, null);
      assert.equal(rowB.swarm_members, 0);
    }
  } finally {
    ctx.cleanup();
  }
});

test('13. desk.html mobile sidebar drawer enforces visibility over sidebar-collapsed and opaque fallback', () => {
  const deskHtmlPath = path.join(__dirname, '..', 'ui', 'dist', 'desk.html');
  const html = fs.readFileSync(deskHtmlPath, 'utf-8');

  const styleMatch = html.match(/<style>([\s\S]*?)<\/style>/);
  assert.ok(styleMatch, 'Missing <style> block in desk.html');
  const css = styleMatch[1];

  const scriptMatch = html.match(/<script type="module">([\s\S]*?)<\/script>/);
  assert.ok(scriptMatch, 'Missing <script type="module"> block in desk.html');
  const js = scriptMatch[1];

  const openSidebarBlockMatch = css.match(
    /\.app-shell\.sidebar-collapsed\.mobile-open\s+\.sidebar\s*\{([^}]*)\}/
  );
  assert.ok(
    openSidebarBlockMatch,
    'Missing .app-shell.sidebar-collapsed.mobile-open .sidebar rule in <style>'
  );
  const openSidebarDecls = openSidebarBlockMatch[1];
  assert.match(openSidebarDecls, /visibility\s*:\s*visible/);
  assert.match(openSidebarDecls, /transform\s*:\s*translateX\(0\)/);

  assert.ok(css.includes('--surface-solid'), 'Missing --surface-solid token in <style>');
  assert.ok(
    css.includes('linear-gradient(var(--sidebar-bg)'),
    'Missing layered linear-gradient(var(--sidebar-bg) opaque fallback in <style>'
  );

  assert.ok(
    js.includes('max-width: 860px'),
    'Missing max-width: 860px matchMedia query in <script type="module">'
  );
  assert.ok(
    js.includes('sb-mobile-close'),
    'Missing sb-mobile-close button class in <script type="module">'
  );

  const staticShell = html
    .replace(/<style>[\s\S]*?<\/style>/gi, '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '');
  assert.equal(
    /\sstyle\s*=\s*["']/i.test(staticShell),
    false,
    'Found forbidden inline style= attribute in static HTML shell'
  );
});

test('14. recent_posts projection, missing swarm dir fallback, and live member statuses', () => {
  const ctx = makeTempDb();
  const brain = makeTempBrain();
  try {
    const cid = 'conv-recent-posts-14';
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/board',
      title: 'Recent Posts Projection',
      objective: 'Verify last 50 non-brief posts and live member status updates',
      owner_conversation_id: cid,
    });

    const boardLines = [
      '{malformed json line that must be skipped',
      {
        seq: 1,
        agent: 'coordinator',
        time: '2026-12-30T10:00:00Z',
        kind: 'brief',
        text: '[done] Brief entry must be excluded\nScreenshot: C:/tmp/brief.png | Brief shot',
      },
    ];
    for (let seq = 2; seq <= 61; seq++) {
      const lines = [`Post body #${seq}`];
      if (seq === 20 || seq === 61) {
        lines[0] = `@coordinator [done] Milestone at #${seq}`;
      }
      if (seq === 55) {
        lines.push('Screenshot: C:/tmp/board-55.png | Board evidence 55');
      }
      boardLines.push({
        seq,
        agent: seq % 2 === 0 ? 'worker-a' : 'worker-b',
        time: `2026-12-30T10:${String(Math.floor(seq / 60)).padStart(2, '0')}:${String(seq % 60).padStart(2, '0')}Z`,
        text: lines.join('\n'),
      });
    }

    brain.seedSwarm(cid, {
      membersJson: {
        title: 'Live Board Swarm',
        members: {
          coordinator: { conversation_id: cid, role: 'coordinator', model: 'gemini', killed: false, wake_mode: 'waiting', last_read_seq: 61 },
          'worker-a': { conversation_id: 'sub-a', role: 'worker', model: 'gemini', killed: false, wake_mode: 'waiting', last_read_seq: 50 },
          'worker-b': { conversation_id: 'sub-b', role: 'worker', model: 'gemini', killed: false, wake_mode: 'waiting', last_read_seq: 40 },
        },
      },
      boardLines,
    });

    // Import initial state so the Run node exists with old member statuses
    syncSwarm(ctx.db, { action: 'import_board', assignment_id: asgn.id }, { brain_dir: brain.dir });

    // Update members.json on disk WITHOUT importing again
    fs.writeFileSync(
      path.join(brain.swarmDir(cid), 'members.json'),
      JSON.stringify({
        title: 'Live Board Swarm',
        members: {
          coordinator: { conversation_id: cid, role: 'coordinator', model: 'gemini', killed: false, wake_mode: 'waiting', last_read_seq: 61 },
          'worker-a': { conversation_id: 'sub-a', role: 'worker', model: 'gemini', killed: false, wake_mode: 'working', last_read_seq: 61 },
          'worker-b': { conversation_id: 'sub-b', role: 'worker', model: 'gemini', killed: true, wake_mode: 'waiting', last_read_seq: 58 },
        },
      }),
      'utf-8'
    );

    const directSummary = getSwarmLinkSummary(ctx.db, asgn.id, { brain_dir: brain.dir });
    const snapSummary = getUiSnapshot(ctx.db, { assignment_id: asgn.id, brain_dir: brain.dir }).active.swarm_link;

    for (const summary of [directSummary, snapSummary]) {
      assert.ok(summary, 'Expected swarm_link summary');
      assert.equal(summary.board_head, 61);
      assert.ok(Array.isArray(summary.recent_posts), 'recent_posts must be an array');
      assert.equal(summary.recent_posts.length, 50);

      // Last 50 of seq 2..61 are seq 12..61 in ascending seq order
      const seqs = summary.recent_posts.map((p) => p.seq);
      assert.equal(seqs[0], 12);
      assert.equal(seqs[49], 61);
      for (let i = 1; i < seqs.length; i++) {
        assert.ok(seqs[i] > seqs[i - 1], `Expected ascending seq order at index ${i}`);
      }
      assert.equal(seqs.includes(1), false, 'Brief post seq 1 must be excluded');

      // Validate exact shape of every entry
      for (const p of summary.recent_posts) {
        assert.deepEqual(
          Object.keys(p).sort(),
          ['agent', 'isDone', 'screenshots', 'seq', 'text', 'time']
        );
        assert.equal(typeof p.seq, 'number');
        assert.equal(typeof p.agent, 'string');
        assert.equal(typeof p.time, 'string');
        assert.equal(typeof p.text, 'string');
        assert.equal(typeof p.isDone, 'boolean');
        assert.ok(Array.isArray(p.screenshots));
      }

      const p20 = summary.recent_posts.find((p) => p.seq === 20);
      const p55 = summary.recent_posts.find((p) => p.seq === 55);
      const p61 = summary.recent_posts.find((p) => p.seq === 61);
      assert.equal(p20.isDone, true);
      assert.equal(p61.isDone, true);
      assert.equal(p55.isDone, false);
      assert.deepEqual(p55.screenshots, [
        { screenshot_path: 'C:/tmp/board-55.png', caption: 'Board evidence 55' },
      ]);
      assert.equal(
        summary.recent_posts.some((p) => p.text.includes('malformed')),
        false,
        'Malformed JSON line must be excluded'
      );

      // Verify live member statuses updated from members.json without import
      assert.equal(summary.member_count, 3);
      const coord = summary.members.find((m) => m.name === 'coordinator');
      const workerA = summary.members.find((m) => m.name === 'worker-a');
      const workerB = summary.members.find((m) => m.name === 'worker-b');
      assert.equal(coord.wake_mode, 'waiting');
      assert.equal(coord.killed, false);
      assert.equal(workerA.wake_mode, 'working');
      assert.equal(workerA.killed, false);
      assert.equal(workerB.killed, true);
    }

    // Linked assignment whose swarm dir does NOT exist on disk -> recent_posts is []
    const missingCid = 'conv-missing-dir-14';
    const asgnMissing = createAssignment(ctx.db, {
      workspace_path: '/repo/board',
      title: 'Missing Swarm Dir',
      objective: 'Verify empty recent_posts when dir does not exist',
    });
    upsertNode(ctx.db, {
      assignment_id: asgnMissing.id,
      node_type: 'Run',
      canonical_key: `swarm:${missingCid}`,
      label: 'Swarm: Missing',
      payload: {
        conversation_id: missingCid,
        board_head: 7,
        last_imported_seq: 5,
        member_count: 2,
      },
    });
    const missingSummary = getSwarmLinkSummary(ctx.db, asgnMissing.id, { brain_dir: brain.dir });
    const missingSnap = getUiSnapshot(ctx.db, {
      assignment_id: asgnMissing.id,
      brain_dir: brain.dir,
    }).active.swarm_link;
    assert.deepEqual(missingSummary.recent_posts, []);
    assert.deepEqual(missingSnap.recent_posts, []);
    assert.equal(missingSummary.board_head, 7);
    assert.equal(missingSummary.member_count, 2);
  } finally {
    ctx.cleanup();
    brain.cleanup();
  }
});

test('15. idempotent auto-sync polling flow via web server and built Live Board UI assertions', async () => {
  const ctx = makeTempDb();
  const brain = makeTempBrain();
  const cid = 'conv-autosync-15';
  brain.seedSwarm(cid, {
    membersJson: {
      title: 'Auto Sync Swarm',
      members: {
        coordinator: { conversation_id: cid, role: 'coordinator', model: 'gemini', killed: false, wake_mode: 'waiting', last_read_seq: 2 },
        worker: { conversation_id: 'sub-w', role: 'worker', model: 'gemini', killed: false, wake_mode: 'working', last_read_seq: 2 },
      },
    },
    boardLines: [
      { seq: 1, agent: 'coordinator', time: '2026-12-30T11:00:00Z', kind: 'brief', text: 'Initial brief' },
      { seq: 2, agent: 'worker', time: '2026-12-30T11:01:00Z', text: '@coordinator [done] Initial milestone' },
    ],
  });

  const web = await startWebServer(ctx.db, { preferredPort: 0, brainDir: brain.dir });
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/autosync',
      title: 'Auto Sync Flow',
      objective: 'Test idempotent board polling and delta sync',
    });

    const countSwarmNodes = () =>
      ctx.db
        .prepare("SELECT COUNT(*) AS n FROM graph_nodes WHERE assignment_id = ? AND canonical_key LIKE 'swarm:%'")
        .get(asgn.id).n;
    const countSwarmArtifacts = () =>
      ctx.db
        .prepare("SELECT COUNT(*) AS n FROM graph_nodes WHERE assignment_id = ? AND node_type = 'Artifact' AND canonical_key LIKE 'swarm:%'")
        .get(asgn.id).n;

    // Initial link & sync via POST /api/sync-swarm
    const initRes = await fetch(`${web.url}/api/sync-swarm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({ assignment_id: asgn.id, conversation_id: cid }),
    });
    assert.equal(initRes.status, 200);
    const initSnap = await initRes.json();
    assert.equal(initSnap.active.swarm_link.board_head, 2);
    assert.equal(initSnap.active.swarm_link.last_imported_seq, 2);
    const initialRunNodeId = initSnap.active.swarm_link.run_node_id;
    assert.equal(countSwarmArtifacts(), 1);

    // Append posts #3 and #4 on disk so board_head > last_imported_seq
    fs.appendFileSync(
      path.join(brain.swarmDir(cid), 'board.jsonl'),
      `${JSON.stringify({ seq: 3, agent: 'worker', time: '2026-12-30T11:02:00Z', text: 'Interim update #3' })}\n` +
        `${JSON.stringify({ seq: 4, agent: 'worker', time: '2026-12-30T11:03:00Z', text: '@coordinator [done] Completed #4' })}\n`
    );

    // GET /api/snapshot reports board_head > last_imported_seq and includes recent_posts
    const poll1Res = await fetch(`${web.url}/api/snapshot?assignment_id=${encodeURIComponent(asgn.id)}`);
    assert.equal(poll1Res.status, 200);
    const poll1 = await poll1Res.json();
    assert.equal(poll1.active.swarm_link.board_head, 4);
    assert.equal(poll1.active.swarm_link.last_imported_seq, 2);
    assert.ok(poll1.active.swarm_link.board_head > poll1.active.swarm_link.last_imported_seq);
    assert.equal(poll1.active.swarm_link.recent_posts.length, 3); // seq 2, 3, 4 (seq 1 is brief)

    // POST /api/sync-swarm imports delta and advances last_imported_seq === board_head
    const sync2Res = await fetch(`${web.url}/api/sync-swarm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({ assignment_id: asgn.id }),
    });
    assert.equal(sync2Res.status, 200);
    const sync2 = await sync2Res.json();
    assert.equal(sync2.active.swarm_link.board_head, 4);
    assert.equal(sync2.active.swarm_link.last_imported_seq, 4);
    const swarmNodesAfterSync2 = countSwarmNodes();
    const runNodeAfterSync2 = sync2.active.swarm_link.run_node_id;
    assert.equal(countSwarmArtifacts(), 2);

    // Repeated GET /api/snapshot + redundant POST /api/sync-swarm must be 100% idempotent
    const pollIdleRes = await fetch(`${web.url}/api/snapshot?assignment_id=${encodeURIComponent(asgn.id)}`);
    assert.equal(pollIdleRes.status, 200);
    const pollIdle = await pollIdleRes.json();
    assert.equal(pollIdle.active.swarm_link.board_head, 4);
    assert.equal(pollIdle.active.swarm_link.last_imported_seq, 4);

    const redundantRes = await fetch(`${web.url}/api/sync-swarm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({ assignment_id: asgn.id }),
    });
    assert.equal(redundantRes.status, 200);
    const redundant = await redundantRes.json();
    assert.equal(redundant.active.swarm_link.run_node_id, runNodeAfterSync2);
    assert.equal(countSwarmNodes(), swarmNodesAfterSync2);
    assert.notEqual(initialRunNodeId, null);

    // Append post #5 ([done]): snapshot shows 5 vs 4; next sync imports only +1 Artifact (no duplicates)
    fs.appendFileSync(
      path.join(brain.swarmDir(cid), 'board.jsonl'),
      `${JSON.stringify({ seq: 5, agent: 'worker', time: '2026-12-30T11:04:00Z', text: '@coordinator [done] Delta post #5' })}\n`
    );
    const pollDeltaRes = await fetch(`${web.url}/api/snapshot?assignment_id=${encodeURIComponent(asgn.id)}`);
    assert.equal(pollDeltaRes.status, 200);
    const pollDelta = await pollDeltaRes.json();
    assert.equal(pollDelta.active.swarm_link.board_head, 5);
    assert.equal(pollDelta.active.swarm_link.last_imported_seq, 4);

    const syncDeltaRes = await fetch(`${web.url}/api/sync-swarm`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({ assignment_id: asgn.id }),
    });
    assert.equal(syncDeltaRes.status, 200);
    const syncDelta = await syncDeltaRes.json();
    assert.equal(syncDelta.active.swarm_link.board_head, 5);
    assert.equal(syncDelta.active.swarm_link.last_imported_seq, 5);
    assert.equal(countSwarmArtifacts(), 3);
    const allArtNodes = querySubgraph(ctx.db, { assignment_id: asgn.id, limit: 100 }).nodes.filter(
      (n) => n.node_type === 'Artifact' && n.canonical_key.startsWith(`swarm:${cid}:post:`)
    );
    assert.deepEqual(
      allArtNodes.map((n) => n.canonical_key).sort(),
      [`swarm:${cid}:post:2`, `swarm:${cid}:post:4`, `swarm:${cid}:post:5`]
    );

    // Built UI Live Board assertions on ui/dist/desk.html
    const deskHtmlPath = path.join(__dirname, '..', 'ui', 'dist', 'desk.html');
    const html = fs.readFileSync(deskHtmlPath, 'utf-8');
    assert.ok(html.includes('Live Board'), 'Missing Live Board view in desk.html');
    assert.ok(html.includes('CLAIM ONLY'), 'Missing CLAIM ONLY badge in desk.html');
    assert.ok(html.includes('VERIFIED PASS'), 'Missing VERIFIED PASS badge in desk.html');
    assert.ok(html.includes('VERIFIED FAIL'), 'Missing VERIFIED FAIL badge in desk.html');
    assert.ok(html.includes('slp_ui_sync_swarm'), 'Missing slp_ui_sync_swarm auto-sync logic in desk.html');
  } finally {
    await web.close();
    ctx.cleanup();
    brain.cleanup();
  }
});

test('16. server/web.mjs is strictly non-executing (routes return 404 and static audit clean)', async () => {
  const ctx = makeTempDb();
  const brain = makeTempBrain();
  const web = await startWebServer(ctx.db, { preferredPort: 0, brainDir: brain.dir });
  try {
    const blockedRoutes = [
      '/api/spawn',
      '/api/kill',
      '/api/exec',
      '/api/run',
      '/api/swarm/add',
      '/api/swarm/kill',
    ];
    for (const route of blockedRoutes) {
      const res = await fetch(`${web.url}${route}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
        body: JSON.stringify({}),
      });
      assert.equal(res.status, 404, `Expected 404 for POST ${route}, got ${res.status}`);
    }

    const webSource = fs.readFileSync(path.join(__dirname, 'web.mjs'), 'utf-8');
    assert.equal(
      /\b(?:node:)?child_process\b/.test(webSource),
      false,
      'server/web.mjs must not import child_process'
    );
    assert.equal(
      /\b(?:node:)?worker_threads\b/.test(webSource),
      false,
      'server/web.mjs must not import worker_threads'
    );
    for (const callRe of [/\bspawn\s*\(/, /\bexec\s*\(/, /\bexecFile\s*\(/, /\bfork\s*\(/]) {
      assert.equal(
        callRe.test(webSource),
        false,
        `server/web.mjs must not invoke ${callRe}`
      );
    }
  } finally {
    await web.close();
    ctx.cleanup();
    brain.cleanup();
  }
});

test('17. media_artifacts registration + GET /api/media/:id full 200 + Range 206 + containment 403', async () => {
  const ctx = makeTempDb();
  const brain = makeTempBrain();
  const wsDir = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-ws-'));
  const outsideDir = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-outside-'));
  const web = await startWebServer(ctx.db, {
    preferredPort: 0,
    dataDir: ctx.dir,
    brainDir: brain.dir,
  });
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: wsDir,
      title: 'Media Artifact Review',
      objective: 'Verify containment, SHA-256, and Range 206 streaming',
    });

    // 1. copy_to_managed copies an external PNG into ${dataDir}/media/<asgn>/<id>.png
    const srcBytes = Buffer.from('0123456789ABCDEF-png-payload');
    const externalPng = path.join(outsideDir, 'capture.png');
    fs.writeFileSync(externalPng, srcBytes);
    const managed = registerMediaArtifact(ctx.db, {
      assignment_id: asgn.id,
      file_path: externalPng,
      caption: 'Managed screenshot',
      ac_key: 'AC-01',
      task_id: 'T-01',
      copy_to_managed: true,
      metadata: { viewport: '1280x720' },
      dataDir: ctx.dir,
    });
    assert.ok(managed.id.startsWith('med_'));
    assert.equal(managed.kind, 'image');
    assert.equal(managed.mime_type, 'image/png');
    assert.equal(managed.url, `/api/media/${managed.id}`);
    assert.equal(managed.byte_size, srcBytes.length);
    assert.equal(
      managed.sha256,
      crypto.createHash('sha256').update(srcBytes).digest('hex')
    );
    assert.ok(managed.file_path.includes(path.join('media', asgn.id).replaceAll('\\', '/')));

    // Source node linked in Knowledge Graph
    const graphNodes = querySubgraph(ctx.db, {
      assignment_id: asgn.id,
      canonical_key: `media:${managed.id}`,
    }).nodes;
    assert.equal(graphNodes.length, 1);
    assert.equal(graphNodes[0].node_type, 'Source');

    // Full 200 OK streaming
    const fullRes = await fetch(`${web.url}${managed.url}`);
    assert.equal(fullRes.status, 200);
    assert.equal(fullRes.headers.get('content-type'), 'image/png');
    assert.equal(fullRes.headers.get('accept-ranges'), 'bytes');
    assert.equal(fullRes.headers.get('x-content-type-options'), 'nosniff');
    assert.equal(fullRes.headers.get('cache-control'), 'no-store');
    assert.equal(Number(fullRes.headers.get('content-length')), srcBytes.length);
    assert.deepEqual(Buffer.from(await fullRes.arrayBuffer()), srcBytes);

    // HEAD request works
    const headRes = await fetch(`${web.url}${managed.url}`, { method: 'HEAD' });
    assert.equal(headRes.status, 200);
    assert.equal(Number(headRes.headers.get('content-length')), srcBytes.length);

    // HTTP Range 206 Partial Content (explicit range)
    const rangeRes = await fetch(`${web.url}${managed.url}`, {
      headers: { Range: 'bytes=2-7' },
    });
    assert.equal(rangeRes.status, 206);
    assert.equal(rangeRes.headers.get('content-range'), `bytes 2-7/${srcBytes.length}`);
    assert.equal(Number(rangeRes.headers.get('content-length')), 6);
    assert.deepEqual(Buffer.from(await rangeRes.arrayBuffer()), srcBytes.subarray(2, 8));

    // HTTP Range suffix (bytes=-4)
    const suffixRes = await fetch(`${web.url}${managed.url}`, {
      headers: { Range: 'bytes=-4' },
    });
    assert.equal(suffixRes.status, 206);
    assert.equal(
      suffixRes.headers.get('content-range'),
      `bytes ${srcBytes.length - 4}-${srcBytes.length - 1}/${srcBytes.length}`
    );
    assert.deepEqual(
      Buffer.from(await suffixRes.arrayBuffer()),
      srcBytes.subarray(srcBytes.length - 4)
    );

    // Invalid range -> 416
    const badRangeRes = await fetch(`${web.url}${managed.url}`, {
      headers: { Range: `bytes=${srcBytes.length + 10}-${srcBytes.length + 20}` },
    });
    assert.equal(badRangeRes.status, 416);

    // 2. Direct file inside workspace .harness/evidence/
    const evidenceDir = path.join(wsDir, '.harness', 'evidence');
    fs.mkdirSync(evidenceDir, { recursive: true });
    const wsWebm = path.join(evidenceDir, 'walkthrough.webm');
    const vidBytes = Buffer.from('WEBM-VIDEO-STREAM-BYTES');
    fs.writeFileSync(wsWebm, vidBytes);
    const direct = registerMediaArtifact(ctx.db, {
      assignment_id: asgn.id,
      file_path: wsWebm,
      caption: 'E2E video',
      ac_key: 'AC-02',
    });
    assert.equal(direct.kind, 'video');
    assert.equal(direct.mime_type, 'video/webm');
    const directRes = await fetch(`${web.url}${direct.url}`, {
      headers: { Range: 'bytes=0-3' },
    });
    assert.equal(directRes.status, 206);
    assert.equal(directRes.headers.get('content-type'), 'video/webm');
    assert.equal(Buffer.from(await directRes.arrayBuffer()).toString(), 'WEBM');

    // 3. Direct file inside brainDir
    const brainShot = path.join(brain.dir, 'conv-1', 'shot.webp');
    fs.mkdirSync(path.dirname(brainShot), { recursive: true });
    fs.writeFileSync(brainShot, Buffer.from('WEBP-BRAIN-DATA'));
    const brainMedia = registerMediaArtifact(ctx.db, {
      assignment_id: asgn.id,
      file_path: brainShot,
      caption: 'Brain shot',
    });
    const brainRes = await fetch(`${web.url}${brainMedia.url}`);
    assert.equal(brainRes.status, 200);
    assert.equal(brainRes.headers.get('content-type'), 'image/webp');

    // 4. Path outside all allowed roots -> 403
    const outsideMedia = registerMediaArtifact(ctx.db, {
      assignment_id: asgn.id,
      file_path: externalPng,
      caption: 'Uncontained outside file',
      copy_to_managed: false,
    });
    const escRes = await fetch(`${web.url}${outsideMedia.url}`);
    assert.equal(escRes.status, 403);

    // 5. Symlink escape from allowed root to outside file -> 403 (skip only if OS forbids symlinks)
    const linkPath = path.join(evidenceDir, 'escape-link.png');
    let symlinkCreated = false;
    try {
      fs.symlinkSync(externalPng, linkPath);
      symlinkCreated = true;
    } catch {
      symlinkCreated = false;
    }
    if (symlinkCreated) {
      assert.throws(
        () =>
          resolveContainedMediaPath(linkPath, {
            dataDir: ctx.dir,
            workspacePath: wsDir,
            brainDir: brain.dir,
          }),
        /MEDIA_PATH_FORBIDDEN/
      );
      const symArtifact = registerMediaArtifact(ctx.db, {
        assignment_id: asgn.id,
        file_path: linkPath,
        caption: 'Symlink escape',
        copy_to_managed: false,
      });
      const symRes = await fetch(`${web.url}${symArtifact.url}`);
      assert.equal(symRes.status, 403);
    }

    // 6. Disallowed extension (.txt / .html) -> 403 even inside allowed root
    const badTxt = path.join(evidenceDir, 'secret.txt');
    fs.writeFileSync(badTxt, 'nope');
    assert.throws(
      () =>
        registerMediaArtifact(ctx.db, {
          assignment_id: asgn.id,
          file_path: badTxt,
          caption: 'Forbidden',
        }),
      /MEDIA_TYPE_FORBIDDEN/
    );
    ctx.db
      .prepare(
        `INSERT INTO media_artifacts
          (id, assignment_id, task_id, ac_key, kind, mime_type, file_path, caption, sha256, byte_size, metadata_json, created_at)
         VALUES ('med_bad_ext', ?, NULL, NULL, 'image', 'text/plain', ?, 'Bad', '', 4, '{}', ?)`
      )
      .run(asgn.id, badTxt, new Date().toISOString());
    const badExtRes = await fetch(`${web.url}/api/media/med_bad_ext`);
    assert.equal(badExtRes.status, 403);

    // 7. Unknown ID -> 404
    const missRes = await fetch(`${web.url}/api/media/med_does_not_exist`);
    assert.equal(missRes.status, 404);

    // Snapshot & listAssignments expose media and media_count
    const snap = await (await fetch(`${web.url}/api/snapshot?assignment_id=${asgn.id}`)).json();
    assert.ok(snap.active.media.length >= 4);
    assert.equal(snap.assignments[0].media_count, snap.active.media.length);
  } finally {
    await web.close();
    ctx.cleanup();
    brain.cleanup();
    fs.rmSync(wsDir, { recursive: true, force: true });
    fs.rmSync(outsideDir, { recursive: true, force: true });
  }
});

test('18. manual_checks auto-projection + POST /api/manual-check + POST /api/final-verdict + harness_context', async () => {
  const ctx = makeTempDb();
  const brain = makeTempBrain();
  const web = await startWebServer(ctx.db, {
    preferredPort: 0,
    dataDir: ctx.dir,
    brainDir: brain.dir,
  });
  try {
    const asgn = createAssignment(ctx.db, {
      workspace_path: '/repo/review',
      title: 'Final Review Test',
      objective: 'Verify manual checks and human final verdict',
      acceptance_criteria: [
        'AC-01: Light and dark theme contrast holds',
        'Fallback criterion without AC prefix',
      ],
    });

    upsertNode(ctx.db, {
      assignment_id: asgn.id,
      node_type: 'Artifact',
      canonical_key: 'harness:aadr06',
      label: 'AADR-06 Harness Context',
      payload: {
        unit: 'sale_demo',
        task_id: 'T-05',
        commit_sha: 'deadbeef',
        proof_status: 'STAGE1_PASSED',
        ui_probe_mode: 'playwright',
        security_changed: false,
        approve_cmd: 'uv run odoo-harness approve feature sale_demo',
        reject_cmd: 'uv run odoo-harness debug start',
        report_path: '.harness/evidence/latest-sale_demo.md',
      },
    });

    // Auto-projected PENDING checks before anything is persisted
    const initial = listManualChecks(ctx.db, asgn.id);
    assert.equal(initial.length, 2);
    assert.equal(initial[0].ac_key, 'AC-01');
    assert.equal(initial[0].verdict, 'PENDING');
    assert.equal(initial[1].ac_key, 'ac:2');
    assert.equal(initial[1].verdict, 'PENDING');

    const snap0 = await (await fetch(`${web.url}/api/snapshot?assignment_id=${asgn.id}`)).json();
    assert.equal(snap0.assignments[0].manual_pass, 0);
    assert.equal(snap0.assignments[0].manual_total, 2);
    assert.equal(snap0.active.manual_checks.length, 2);
    assert.equal(snap0.active.harness_context.unit, 'sale_demo');
    assert.equal(snap0.active.harness_context.commit_sha, 'deadbeef');

    // Missing X-SLP-Request header -> 403
    const unauthCheck = await fetch(`${web.url}/api/manual-check`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ assignment_id: asgn.id, ac_key: 'AC-01', verdict: 'PASS' }),
    });
    assert.equal(unauthCheck.status, 403);

    const unauthVerdict = await fetch(`${web.url}/api/final-verdict`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ assignment_id: asgn.id, decision: 'APPROVE' }),
    });
    assert.equal(unauthVerdict.status, 403);

    // POST /api/manual-check persists PASS and FAIL verdicts
    const passRes = await fetch(`${web.url}/api/manual-check`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({
        assignment_id: asgn.id,
        ac_key: 'AC-01',
        verdict: 'PASS',
        notes: 'Verified visually',
        reviewer: 'qa-human',
      }),
    });
    assert.equal(passRes.status, 200);
    const passSnap = await passRes.json();
    assert.equal(passSnap.assignments[0].manual_pass, 1);
    assert.equal(passSnap.assignments[0].manual_total, 2);
    assert.equal(passSnap.active.manual_checks[0].verdict, 'PASS');
    assert.equal(passSnap.active.manual_checks[0].notes, 'Verified visually');
    assert.equal(passSnap.active.manual_checks[0].reviewer, 'qa-human');

    const failRes = await fetch(`${web.url}/api/manual-check`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({
        assignment_id: asgn.id,
        ac_key: 'ac:2',
        verdict: 'FAIL',
        notes: 'Overlap on narrow screen',
      }),
    });
    assert.equal(failRes.status, 200);
    const failSnap = await failRes.json();
    assert.equal(failSnap.assignments[0].manual_pass, 1);
    assert.equal(failSnap.active.manual_checks[1].verdict, 'FAIL');

    // Invalid verdict -> 400
    const badVerdictRes = await fetch(`${web.url}/api/manual-check`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({ assignment_id: asgn.id, ac_key: 'AC-01', verdict: 'MAYBE' }),
    });
    assert.equal(badVerdictRes.status, 400);

    // POST /api/final-verdict decision mappings + final_review:human node
    for (const [decision, expectedStatus] of [
      ['APPROVE', 'ACCEPTED'],
      ['CHANGES_REQUESTED', 'ACTIVE'],
      ['PAUSED', 'PAUSED'],
    ]) {
      const vRes = await fetch(`${web.url}/api/final-verdict`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
        body: JSON.stringify({
          assignment_id: asgn.id,
          decision,
          notes: `Decision ${decision}`,
          reviewer: 'lead-human',
        }),
      });
      assert.equal(vRes.status, 200);
      const vSnap = await vRes.json();
      assert.equal(vSnap.active.assignment.status, expectedStatus);
      const frNodes = vSnap.active.graph.nodes.filter(
        (n) => n.canonical_key === 'final_review:human' && n.active
      );
      assert.equal(frNodes.length, 1);
      assert.equal(frNodes[0].node_type, 'Artifact');
      assert.equal(frNodes[0].payload.decision, decision);
      assert.equal(frNodes[0].payload.manual_summary.pass, 1);
      assert.equal(frNodes[0].payload.manual_summary.fail, 1);
      assert.equal(frNodes[0].payload.manual_summary.total, 2);
      assert.equal(frNodes[0].payload.notes, `Decision ${decision}`);
    }
  } finally {
    await web.close();
    ctx.cleanup();
    brain.cleanup();
  }
});

test('19. --modules / enabledModules / GET /api/modules toggling', async () => {
  assert.deepEqual(parseEnabledModules(undefined), ['live-board', 'slp', 'final-review']);
  assert.deepEqual(parseEnabledModules(''), ['live-board', 'slp', 'final-review']);
  assert.deepEqual(parseEnabledModules('final-review'), ['final-review']);
  assert.deepEqual(parseEnabledModules('slp, unknown, live-board, final-review, slp'), [
    'slp',
    'live-board',
    'final-review',
  ]);
  assert.deepEqual(parseEnabledModules([]), []);

  const listedOnlyReview = listDeskModules(['live-board', 'final-review']);
  assert.equal(listedOnlyReview.find((m) => m.id === 'live-board').enabled, true);
  assert.equal(listedOnlyReview.find((m) => m.id === 'slp').enabled, false);
  assert.equal(listedOnlyReview.find((m) => m.id === 'final-review').enabled, true);
  assert.equal(listedOnlyReview.find((m) => m.id === 'final-review').default_tab, 'final-review');

  const ctx = makeTempDb();
  const brain = makeTempBrain();
  const webDefault = await startWebServer(ctx.db, { preferredPort: 0, brainDir: brain.dir });
  const webOnly = await startWebServer(ctx.db, {
    preferredPort: 0,
    brainDir: brain.dir,
    enabledModules: 'live-board,final-review',
  });
  try {
    const defMod = await (await fetch(`${webDefault.url}/api/modules`)).json();
    assert.deepEqual(
      defMod.modules.map((m) => ({ id: m.id, enabled: m.enabled })),
      [
        { id: 'live-board', enabled: true },
        { id: 'slp', enabled: true },
        { id: 'final-review', enabled: true },
      ]
    );
    const defSnap = await (await fetch(`${webDefault.url}/api/snapshot`)).json();
    assert.deepEqual(defSnap.enabled_modules, ['live-board', 'slp', 'final-review']);

    const onlyMod = await (await fetch(`${webOnly.url}/api/modules`)).json();
    assert.deepEqual(
      onlyMod.modules.map((m) => ({ id: m.id, enabled: m.enabled })),
      [
        { id: 'live-board', enabled: true },
        { id: 'slp', enabled: false },
        { id: 'final-review', enabled: true },
      ]
    );
    const onlySnap = await (await fetch(`${webOnly.url}/api/snapshot`)).json();
    assert.deepEqual(onlySnap.enabled_modules, ['live-board', 'final-review']);
  } finally {
    await webOnly.close();
    await webDefault.close();
    ctx.cleanup();
    brain.cleanup();
  }
});

test('20. web CSP includes connect-src self, img-src self data blob, and media-src self blob', async () => {
  const sampleHtml =
    '<!doctype html><html><head>' +
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'sha256-abc\'; style-src \'sha256-def\'; img-src data: blob:; font-src data:;" />' +
    '</head><body></body></html>';
  const injected = injectConnectSelfCsp(sampleHtml);
  const cspMeta = injected.match(/<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]*)"/i)?.[1] ?? '';
  assert.ok(cspMeta.includes("default-src 'none'"));
  assert.ok(cspMeta.includes("connect-src 'self'"));
  assert.ok(cspMeta.includes("img-src 'self' data: blob:"));
  assert.ok(cspMeta.includes("media-src 'self' blob:"));
  assert.ok(cspMeta.includes("script-src 'sha256-abc'"));
  assert.ok(cspMeta.includes("style-src 'sha256-def'"));
  assert.ok(cspMeta.includes('font-src data:'));
  assert.equal((cspMeta.match(/img-src/gi) || []).length, 1);

  const ctx = makeTempDb();
  const brain = makeTempBrain();
  const web = await startWebServer(ctx.db, { preferredPort: 0, brainDir: brain.dir });
  try {
    const html = await (await fetch(`${web.url}/`)).text();
    const liveCsp = html.match(/<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]*)"/i)?.[1] ?? '';
    assert.ok(liveCsp.includes("connect-src 'self'"));
    assert.ok(liveCsp.includes("img-src 'self' data: blob:"));
    assert.ok(liveCsp.includes("media-src 'self' blob:"));
    const favRes = await fetch(`${web.url}/favicon.ico`);
    assert.equal(favRes.status, 200);
    assert.ok((favRes.headers.get('content-type') || '').includes('image/x-icon'));
    const favBytes = Buffer.from(await favRes.arrayBuffer());
    assert.ok(favBytes.length > 22, 'Expected non-empty favicon.ico payload');
    assert.deepEqual(Array.from(favBytes.subarray(0, 4)), [0, 0, 1, 0], 'Expected ICO magic bytes 00 00 01 00');

    const favSvgRes = await fetch(`${web.url}/favicon.svg`);
    assert.equal(favSvgRes.status, 200);
    assert.ok((favSvgRes.headers.get('content-type') || '').includes('image/svg+xml'));
    const favSvgBody = await favSvgRes.text();
    assert.ok(favSvgBody.includes('<svg') && favSvgBody.includes('</svg>'), 'favicon.svg must return valid SVG markup');
  } finally {
    await web.close();
    ctx.cleanup();
    brain.cleanup();
  }
});

test('21. MCP stdio tools slp_media_register, slp_manual_check_list, slp_ui_manual_check, slp_ui_final_verdict', async () => {
  const tmpData = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-mcp-media-data-'));
  const tmpMedia = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-mcp-media-src-'));
  const shotPath = path.join(tmpMedia, 'evidence.png');
  const shotBytes = Buffer.from('MCP-PNG-EVIDENCE-BYTES');
  fs.writeFileSync(shotPath, shotBytes);

  const transport = new StdioClientTransport({
    command: 'node',
    args: [SERVER_ENTRY, '--data-dir', tmpData, '--no-web'],
  });
  const client = new Client({ name: 'slp-graph-media-client', version: '1.0.0' });
  try {
    await client.connect(transport);

    const toolsRes = await client.listTools();
    const byName = new Map(toolsRes.tools.map((t) => [t.name, t]));
    assert.ok(byName.has('slp_media_register'), 'Missing slp_media_register');
    assert.ok(byName.has('slp_manual_check_list'), 'Missing slp_manual_check_list');
    assert.ok(byName.has('slp_ui_manual_check'), 'Missing slp_ui_manual_check');
    assert.ok(byName.has('slp_ui_final_verdict'), 'Missing slp_ui_final_verdict');
    assert.deepEqual(byName.get('slp_ui_manual_check')._meta?.ui?.visibility, ['app']);
    assert.deepEqual(byName.get('slp_ui_final_verdict')._meta?.ui?.visibility, ['app']);

    const created = await client.callTool({
      name: 'slp_assignment_create',
      arguments: {
        workspace_path: '/repo/mcp-review',
        title: 'MCP Media & Manual Review',
        objective: 'Test new MCP tools over stdio',
        acceptance_criteria: ['AC-01: Render preview', 'AC-02: Export report'],
      },
    });
    const asgnId = created.structuredContent.id;

    const regRes = await client.callTool({
      name: 'slp_media_register',
      arguments: {
        assignment_id: asgnId,
        file_path: shotPath,
        caption: 'MCP Screenshot',
        ac_key: 'AC-01',
        copy_to_managed: true,
        metadata: { source: 'test21' },
      },
    });
    assert.equal(regRes.isError, undefined);
    assert.ok(regRes.structuredContent.id.startsWith('med_'));
    assert.equal(regRes.structuredContent.byte_size, shotBytes.length);
    assert.equal(regRes.structuredContent.ac_key, 'AC-01');
    assert.ok(fs.existsSync(regRes.structuredContent.file_path));

    const listRes = await client.callTool({
      name: 'slp_manual_check_list',
      arguments: { assignment_id: asgnId },
    });
    assert.equal(listRes.isError, undefined);
    assert.equal(listRes.structuredContent.manual_checks.length, 2);
    assert.equal(listRes.structuredContent.manual_checks[0].ac_key, 'AC-01');
    assert.equal(listRes.structuredContent.manual_checks[0].verdict, 'PENDING');

    const checkRes = await client.callTool({
      name: 'slp_ui_manual_check',
      arguments: {
        assignment_id: asgnId,
        ac_key: 'AC-01',
        verdict: 'PASS',
        notes: 'Looks sharp',
      },
    });
    assert.equal(checkRes.isError, undefined);
    assert.equal(checkRes.structuredContent.active.manual_checks[0].verdict, 'PASS');
    assert.equal(checkRes.structuredContent.assignments[0].manual_pass, 1);

    const verdictRes = await client.callTool({
      name: 'slp_ui_final_verdict',
      arguments: {
        assignment_id: asgnId,
        decision: 'APPROVE',
        notes: 'Ship it',
      },
    });
    assert.equal(verdictRes.isError, undefined);
    assert.equal(verdictRes.structuredContent.active.assignment.status, 'ACCEPTED');
  } finally {
    await client.close();
    fs.rmSync(tmpData, { recursive: true, force: true });
    fs.rmSync(tmpMedia, { recursive: true, force: true });
  }
});

test('22. ui_preferences SQLite persistence, restart durability, web POST /api/ui-preferences, and MCP slp_ui_save_preferences', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-uiprefs-'));
  const reopened = [];
  try {
    let { db } = openDatabase(dir);
    reopened.push(db);

    assert.deepEqual(getUiPreferences(db), {
      sidebar_ws_open: {},
      sidebar_ws_expanded_all: [],
      sidebar_collapsed: false,
    });

    const saved1 = saveUiPreferences(db, {
      sidebar_ws_open: { 'c:/repo/alpha': false, 'c:/repo/beta': true },
      sidebar_ws_expanded_all: ['c:/repo/beta', 'c:/repo/beta', ''],
      sidebar_collapsed: true,
    });
    assert.deepEqual(saved1, {
      sidebar_ws_open: { 'c:/repo/alpha': false, 'c:/repo/beta': true },
      sidebar_ws_expanded_all: ['c:/repo/beta'],
      sidebar_collapsed: true,
    });

    // Merge preserves unrelated keys and null deletes a key
    const saved2 = saveUiPreferences(db, {
      sidebar_ws_open: { 'c:/repo/gamma': false, 'c:/repo/beta': null },
    });
    assert.deepEqual(saved2, {
      sidebar_ws_open: { 'c:/repo/alpha': false, 'c:/repo/gamma': false },
      sidebar_ws_expanded_all: ['c:/repo/beta'],
      sidebar_collapsed: true,
    });

    // Close and reopen SQLite to prove restart durability
    db.close();
    reopened.pop();
    ({ db } = openDatabase(dir));
    reopened.push(db);

    assert.deepEqual(getUiPreferences(db), saved2);
    assert.deepEqual(getUiSnapshot(db).ui_preferences, saved2);

    // Web server route validation + CSRF header guard + persistence
    const web = await startWebServer(db, { preferredPort: 0 });
    try {
      const noHeader = await fetch(`${web.url}/api/ui-preferences`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sidebar_collapsed: false }),
      });
      assert.equal(noHeader.status, 403);

      const badType = await fetch(`${web.url}/api/ui-preferences`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
        body: JSON.stringify({ sidebar_ws_open: ['bad'] }),
      });
      assert.equal(badType.status, 400);

      const badCollapsed = await fetch(`${web.url}/api/ui-preferences`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
        body: JSON.stringify({ sidebar_collapsed: 'yes' }),
      });
      assert.equal(badCollapsed.status, 400);

      const okResp = await fetch(`${web.url}/api/ui-preferences`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
        body: JSON.stringify({
          sidebar_ws_open: { 'c:/repo/alpha': true },
          sidebar_collapsed: false,
        }),
      });
      assert.equal(okResp.status, 200);
      const okJson = await okResp.json();
      assert.deepEqual(okJson.ui_preferences, {
        sidebar_ws_open: { 'c:/repo/alpha': true, 'c:/repo/gamma': false },
        sidebar_ws_expanded_all: ['c:/repo/beta'],
        sidebar_collapsed: false,
      });

      const snapResp = await fetch(`${web.url}/api/snapshot`);
      assert.equal(snapResp.status, 200);
      const snapJson = await snapResp.json();
      assert.deepEqual(snapJson.ui_preferences, okJson.ui_preferences);
    } finally {
      await web.close();
    }

    // MCP stdio server exposes slp_ui_save_preferences (app-only) and persists to snapshot
    const tmpMcpData = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-mcp-prefs-'));
    const transport = new StdioClientTransport({
      command: process.execPath,
      args: [SERVER_ENTRY, '--data-dir', tmpMcpData],
      stderr: 'pipe',
    });
    const client = new Client({ name: 'test-prefs-client', version: '1.0.0' }, { capabilities: {} });
    try {
      await client.connect(transport);
      const toolsRes = await client.listTools();
      const prefsTool = toolsRes.tools.find((t) => t.name === 'slp_ui_save_preferences');
      assert.ok(prefsTool, 'Missing slp_ui_save_preferences');
      assert.deepEqual(prefsTool._meta?.ui?.visibility, ['app']);

      const saveRes = await client.callTool({
        name: 'slp_ui_save_preferences',
        arguments: {
          sidebar_ws_open: { 'c:/mcp/proj': false },
          sidebar_ws_expanded_all: ['c:/mcp/proj'],
          sidebar_collapsed: true,
        },
      });
      assert.equal(saveRes.isError, undefined);
      assert.deepEqual(saveRes.structuredContent.ui_preferences, {
        sidebar_ws_open: { 'c:/mcp/proj': false },
        sidebar_ws_expanded_all: ['c:/mcp/proj'],
        sidebar_collapsed: true,
      });

      const snapRes = await client.callTool({
        name: 'slp_ui_snapshot',
        arguments: {},
      });
      assert.equal(snapRes.isError, undefined);
      assert.deepEqual(snapRes.structuredContent.ui_preferences, {
        sidebar_ws_open: { 'c:/mcp/proj': false },
        sidebar_ws_expanded_all: ['c:/mcp/proj'],
        sidebar_collapsed: true,
      });
    } finally {
      await client.close();
      fs.rmSync(tmpMcpData, { recursive: true, force: true });
    }

    const deskHtml = fs.readFileSync(path.join(__dirname, '..', 'ui', 'dist', 'desk.html'), 'utf-8');
    assert.ok(deskHtml.includes('slp_ui_save_preferences'), 'Built desk.html must call slp_ui_save_preferences');
    const lbImgMatch = deskHtml.match(/\.fr-lightbox-img\s*\{([^}]*)\}/);
    assert.ok(lbImgMatch, 'Missing .fr-lightbox-img CSS rule in built desk.html');
    assert.ok(
      lbImgMatch[1].includes('max-height: none') || lbImgMatch[1].includes('max-height:none'),
      `.fr-lightbox-img must use max-height: none for unlimited scroll, got: ${lbImgMatch[1]}`
    );
    assert.equal(
      lbImgMatch[1].includes('100vh - 160px'),
      false,
      '.fr-lightbox-img must not cap default height to 100vh - 160px'
    );
  } finally {
    for (const d of reopened) {
      try {
        d.close();
      } catch {}
    }
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('23. Per-assignment opt-in Final Review, signal auto-activation, POST /api/create, and legacy DB migration', async () => {
  const ctx = makeTempDb();
  const brain = makeTempBrain();
  const mediaDir = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-optin-media-'));
  const legacyDir = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-legacy-db-'));
  const mcpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-graph-mcp-optin-'));
  const web = await startWebServer(ctx.db, {
    preferredPort: 0,
    dataDir: ctx.dir,
    brainDir: brain.dir,
  });
  let legacyDb1 = null;
  let legacyDb2 = null;
  const mcpClient = new Client({ name: 'slp-graph-optin-client', version: '1.0.0' });
  let mcpConnected = false;

  try {
    // 1. Routine createAssignment with ACs -> Final Review disabled, no phantom PENDING counts
    const routine = createAssignment(ctx.db, {
      workspace_path: '/repo/optin',
      title: 'Routine SLP Task',
      objective: 'No human final review required',
      acceptance_criteria: ['AC-01: Unit tests pass', 'AC-02: Zero lint errors'],
    });
    assert.equal(routine.require_final_review, false);
    const routineSnap = getUiSnapshot(ctx.db, { assignment_id: routine.id, brain_dir: brain.dir });
    const routineSummary = routineSnap.assignments.find((a) => a.id === routine.id);
    assert.equal(routineSummary.final_review_enabled, false);
    assert.equal(routineSummary.manual_total, 0);
    assert.equal(routineSummary.manual_pass, 0);
    assert.equal(routineSnap.active.final_review_enabled, false);
    assert.deepEqual(routineSnap.active.manual_checks, []);
    // Explicit slp_manual_check_list projection remains available on demand
    assert.equal(listManualChecks(ctx.db, routine.id).length, 2);

    // 2. Explicit opt-in with 0 media -> Final Review enabled and projects ACs
    const optIn = createAssignment(ctx.db, {
      workspace_path: '/repo/optin',
      title: 'Explicit Opt-In Deck',
      objective: 'Human sign-off required without media',
      require_final_review: true,
      acceptance_criteria: ['AC-01: Manual copy check', 'AC-02: Security checklist'],
    });
    assert.equal(optIn.require_final_review, true);
    const optInSnap = getUiSnapshot(ctx.db, { assignment_id: optIn.id, brain_dir: brain.dir });
    const optInSummary = optInSnap.assignments.find((a) => a.id === optIn.id);
    assert.equal(optInSummary.final_review_enabled, true);
    assert.equal(optInSummary.manual_total, 2);
    assert.equal(optInSummary.media_count, 0);
    assert.equal(optInSnap.active.final_review_enabled, true);
    assert.equal(optInSnap.active.manual_checks.length, 2);
    const optInBrief = optInSnap.active.graph.nodes.find(
      (n) => n.canonical_key === 'brief:operative' && n.active
    );
    assert.equal(optInBrief.payload.require_final_review, true);

    // 3. updateBrief toggling true -> omit (preserve true) -> false
    const upd1 = updateBrief(ctx.db, {
      assignment_id: routine.id,
      expected_revision: 1,
      require_final_review: true,
    });
    assert.equal(upd1.assignment.require_final_review, true);
    const afterOn = getUiSnapshot(ctx.db, { assignment_id: routine.id, brain_dir: brain.dir });
    assert.equal(afterOn.active.final_review_enabled, true);
    assert.equal(afterOn.active.manual_checks.length, 2);
    assert.equal(
      afterOn.active.graph.nodes.find((n) => n.canonical_key === 'brief:operative' && n.active)
        .payload.require_final_review,
      true
    );

    const upd2 = updateBrief(ctx.db, {
      assignment_id: routine.id,
      expected_revision: 2,
      objective: 'Preserves require_final_review when omitted',
    });
    assert.equal(upd2.assignment.require_final_review, true);

    const upd3 = updateBrief(ctx.db, {
      assignment_id: routine.id,
      expected_revision: 3,
      require_final_review: false,
    });
    assert.equal(upd3.assignment.require_final_review, false);
    const afterOff = getUiSnapshot(ctx.db, { assignment_id: routine.id, brain_dir: brain.dir });
    assert.equal(afterOff.active.final_review_enabled, false);
    assert.deepEqual(afterOff.active.manual_checks, []);
    assert.equal(afterOff.assignments.find((a) => a.id === routine.id).manual_total, 0);
    assert.equal(
      afterOff.active.graph.nodes.find((n) => n.canonical_key === 'brief:operative' && n.active)
        .payload.require_final_review,
      false
    );

    // 4. Auto-activation signals even when require_final_review === false
    const makeRoutine = (label) =>
      createAssignment(ctx.db, {
        workspace_path: '/repo/optin',
        title: `Auto ${label}`,
        objective: `Verify auto-activation via ${label}`,
        acceptance_criteria: ['AC-01: First check', 'AC-02: Second check'],
      });

    // 4a. registerMediaArtifact
    const sigMedia = makeRoutine('media');
    const shotPath = path.join(mediaDir, 'auto.png');
    fs.writeFileSync(shotPath, Buffer.from('AUTO-PNG'));
    registerMediaArtifact(ctx.db, {
      assignment_id: sigMedia.id,
      file_path: shotPath,
      caption: 'Auto screenshot',
      ac_key: 'AC-01',
      copy_to_managed: true,
      dataDir: ctx.dir,
    });
    const mediaSnap = getUiSnapshot(ctx.db, { assignment_id: sigMedia.id, brain_dir: brain.dir });
    const mediaSummary = mediaSnap.assignments.find((a) => a.id === sigMedia.id);
    assert.equal(mediaSummary.final_review_enabled, true);
    assert.equal(mediaSummary.media_count, 1);
    assert.equal(mediaSummary.manual_total, 2);

    // 4b. harness:aadr06 graph node
    const sigHarness = makeRoutine('harness');
    upsertNode(ctx.db, {
      assignment_id: sigHarness.id,
      node_type: 'Artifact',
      canonical_key: 'harness:aadr06',
      label: 'AADR-06 context',
      payload: { unit: 'demo_mod', task_id: 'T-01' },
    });
    const harnessSnap = getUiSnapshot(ctx.db, { assignment_id: sigHarness.id, brain_dir: brain.dir });
    const harnessSummary = harnessSnap.assignments.find((a) => a.id === sigHarness.id);
    assert.equal(harnessSummary.final_review_enabled, true);
    assert.equal(harnessSummary.manual_total, 2);

    // 4c. upsertManualCheck
    const sigCheck = makeRoutine('manual_check');
    upsertManualCheck(ctx.db, {
      assignment_id: sigCheck.id,
      ac_key: 'AC-01',
      verdict: 'PASS',
      notes: 'Manually verified',
    });
    const checkSnap = getUiSnapshot(ctx.db, { assignment_id: sigCheck.id, brain_dir: brain.dir });
    const checkSummary = checkSnap.assignments.find((a) => a.id === sigCheck.id);
    assert.equal(checkSummary.final_review_enabled, true);
    assert.equal(checkSummary.manual_total, 2);
    assert.equal(checkSummary.manual_pass, 1);

    // 4d. recordFinalVerdict
    const sigVerdict = makeRoutine('final_verdict');
    recordFinalVerdict(ctx.db, {
      assignment_id: sigVerdict.id,
      decision: 'PAUSED',
      notes: 'Waiting for QA',
    });
    const verdictSnap = getUiSnapshot(ctx.db, { assignment_id: sigVerdict.id, brain_dir: brain.dir });
    const verdictSummary = verdictSnap.assignments.find((a) => a.id === sigVerdict.id);
    assert.equal(verdictSummary.final_review_enabled, true);
    assert.equal(verdictSummary.manual_total, 2);

    // 5. POST /api/create defaults to false and honors require_final_review: true
    const webDefaultRes = await fetch(`${web.url}/api/create`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({
        title: 'Web Routine',
        objective: 'Default false via HTTP API',
        acceptance_criteria: ['AC-01: A', 'AC-02: B'],
      }),
    });
    assert.equal(webDefaultRes.status, 200);
    const webDefaultSnap = await webDefaultRes.json();
    assert.equal(webDefaultSnap.active.assignment.require_final_review, false);
    assert.equal(webDefaultSnap.active.final_review_enabled, false);
    assert.deepEqual(webDefaultSnap.active.manual_checks, []);

    const webOptInRes = await fetch(`${web.url}/api/create`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-SLP-Request': '1' },
      body: JSON.stringify({
        title: 'Web Opt-In',
        objective: 'Explicit true via HTTP API',
        acceptance_criteria: ['AC-01: A', 'AC-02: B'],
        require_final_review: true,
      }),
    });
    assert.equal(webOptInRes.status, 200);
    const webOptInSnap = await webOptInRes.json();
    assert.equal(webOptInSnap.active.assignment.require_final_review, true);
    assert.equal(webOptInSnap.active.final_review_enabled, true);
    assert.equal(webOptInSnap.active.manual_checks.length, 2);

    // 6. Stdio MCP tools accept require_final_review
    const transport = new StdioClientTransport({
      command: 'node',
      args: [SERVER_ENTRY, '--data-dir', mcpDataDir, '--no-web'],
    });
    await mcpClient.connect(transport);
    mcpConnected = true;

    const mcpCreated = await mcpClient.callTool({
      name: 'slp_assignment_create',
      arguments: {
        workspace_path: '/repo/mcp-optin',
        title: 'MCP Opt-In',
        objective: 'Verify require_final_review over stdio',
        acceptance_criteria: ['AC-01: Check'],
        require_final_review: true,
      },
    });
    assert.equal(mcpCreated.isError, undefined);
    assert.equal(mcpCreated.structuredContent.require_final_review, true);

    const mcpUiCreated = await mcpClient.callTool({
      name: 'slp_ui_create_assignment',
      arguments: {
        workspace_path: '/repo/mcp-optin',
        title: 'MCP UI Routine',
        objective: 'Verify default false on UI create',
        acceptance_criteria: ['AC-01: Check'],
      },
    });
    assert.equal(mcpUiCreated.isError, undefined);
    assert.equal(mcpUiCreated.structuredContent.active.assignment.require_final_review, false);
    assert.equal(mcpUiCreated.structuredContent.active.final_review_enabled, false);

    const mcpUpdated = await mcpClient.callTool({
      name: 'slp_brief_update',
      arguments: {
        assignment_id: mcpUiCreated.structuredContent.active.assignment.id,
        expected_revision: 1,
        require_final_review: true,
      },
    });
    assert.equal(mcpUpdated.isError, undefined);
    assert.equal(mcpUpdated.structuredContent.assignment.require_final_review, true);

    // 7. Legacy DB migration (missing require_final_review column) is idempotent and preserves apps_lab writes
    const legacyDbPath = path.join(legacyDir, 'slp-graph.db');
    const seed = new DatabaseSync(legacyDbPath);
    const ts = new Date().toISOString();
    seed.exec(`
      CREATE TABLE assignments (
        id TEXT PRIMARY KEY,
        workspace_path TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        objective TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ACCEPTED','PAUSED','CANCELLED')),
        pattern TEXT NOT NULL DEFAULT 'network' CHECK (pattern IN ('loop','chain','network','graph')),
        brief_revision INTEGER NOT NULL DEFAULT 1,
        constraints_json TEXT NOT NULL DEFAULT '[]',
        acceptance_criteria_json TEXT NOT NULL DEFAULT '[]',
        unknowns_json TEXT NOT NULL DEFAULT '[]',
        owner_role TEXT NOT NULL DEFAULT 'lead',
        owner_conversation_id TEXT,
        handoff_offer_json TEXT,
        handoff_history_json TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
      );
    `);
    seed
      .prepare(
        `INSERT INTO assignments
          (id, workspace_path, title, objective, status, pattern, brief_revision, acceptance_criteria_json, created_at, updated_at)
         VALUES ('asgn_legacy_1', '/repo/legacy', 'Legacy Row', 'Pre-migration assignment', 'ACTIVE', 'network', 1, '["AC-01: Old"]', ?, ?)`
      )
      .run(ts, ts);
    seed.close();

    // First open runs ALTER TABLE; second open confirms idempotency
    legacyDb1 = openDatabase(legacyDir).db;
    const cols1 = legacyDb1.prepare('PRAGMA table_info(assignments)').all();
    assert.ok(cols1.some((c) => c.name === 'require_final_review'));
    const legacySnap = getUiSnapshot(legacyDb1, { assignment_id: 'asgn_legacy_1' });
    assert.equal(legacySnap.active.assignment.require_final_review, false);
    assert.equal(legacySnap.active.final_review_enabled, false);
    assert.deepEqual(legacySnap.active.manual_checks, []);

    // Simulate apps_lab INSERT without require_final_review + harness:aadr06 node
    legacyDb1
      .prepare(
        `INSERT INTO assignments
          (id, workspace_path, title, objective, status, pattern, brief_revision, acceptance_criteria_json, created_at, updated_at)
         VALUES ('asgn_apps_lab', '/repo/apps_lab', 'Apps Lab Sync', 'Synced without column', 'ACTIVE', 'network', 1, '["AC-01: UI check"]', ?, ?)`
      )
      .run(ts, ts);
    upsertNode(legacyDb1, {
      assignment_id: 'asgn_apps_lab',
      node_type: 'Artifact',
      canonical_key: 'harness:aadr06',
      label: 'AADR-06 Harness Context',
      payload: { unit: 'apps_lab_mod', task_id: 'T-99' },
    });
    legacyDb1.close();
    legacyDb1 = null;

    legacyDb2 = openDatabase(legacyDir).db;
    const appsLabSnap = getUiSnapshot(legacyDb2, { assignment_id: 'asgn_apps_lab' });
    assert.equal(appsLabSnap.active.assignment.require_final_review, false);
    assert.equal(appsLabSnap.active.final_review_enabled, true);
    assert.equal(appsLabSnap.active.manual_checks.length, 1);
  } finally {
    if (mcpConnected) await mcpClient.close().catch(() => {});
    if (legacyDb1) legacyDb1.close();
    if (legacyDb2) legacyDb2.close();
    await web.close();
    ctx.cleanup();
    brain.cleanup();
    fs.rmSync(mediaDir, { recursive: true, force: true });
    fs.rmSync(legacyDir, { recursive: true, force: true });
    fs.rmSync(mcpDataDir, { recursive: true, force: true });
  }
});

test('24. Original icons restored, favicon assets present, and desk.html bundle constraints', () => {
  const rootDir = path.join(__dirname, '..');
  const logoSvg = fs.readFileSync(path.join(rootDir, 'assets', 'logo.svg'), 'utf-8');
  assert.ok(logoSvg.includes('SLP Graph emblem'), 'assets/logo.svg must be restored to original SLP Graph emblem');
  assert.equal(
    fs.existsSync(path.join(rootDir, 'assets', 'icons', 'linear-ai')),
    false,
    'Vendored assets/icons/linear-ai directory should be removed'
  );

  const deskHtmlPath = path.join(rootDir, 'ui', 'dist', 'desk.html');
  const deskHtml = fs.readFileSync(deskHtmlPath, 'utf-8');
  const byteSize = Buffer.byteLength(deskHtml, 'utf-8');
  assert.ok(byteSize < 512000, `desk.html exceeds 512000 bytes: ${byteSize}`);
  assert.equal(deskHtml.includes('.lai-icon'), false, 'desk.html must not contain .lai-icon styles');
  assert.equal(deskHtml.includes('--lai-accent'), false, 'desk.html must not contain --lai-accent CSS token');
  assert.ok(
    deskHtml.includes('brand-swirl-clip'),
    'desk.html must include favicon swirl brand-swirl-clip header icon'
  );
  assert.equal(
    deskHtml.includes('<span class="brand-mark" aria-hidden="true">A</span>'),
    false,
    'desk.html must not contain old letter A brand-mark'
  );
  assert.ok(
    fs.readFileSync(path.join(rootDir, 'ui', 'src', 'app.ts'), 'utf-8').includes(
      '<span class="brand-mark" aria-hidden="true">${iconBrandMark()}</span>'
    ),
    'app.ts must use iconBrandMark() inside .brand-mark'
  );
  assert.ok(fs.existsSync(path.join(rootDir, 'assets', 'favicon.svg')), 'Missing assets/favicon.svg');
  assert.ok(fs.existsSync(path.join(rootDir, 'assets', 'favicon.ico')), 'Missing assets/favicon.ico');

  const headHtml = deskHtml.split('<script')[0];
  const linkTags = headHtml.match(/<link\b[^>]*>/gi) ?? [];
  assert.equal(linkTags.length, 1, `Expected exactly 1 inline favicon <link> tag, found ${linkTags.length}`);
  assert.match(
    linkTags[0],
    /^<link rel="icon" type="image\/svg\+xml" href="data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+" \/>$/,
    'Expected strictly inline base64 SVG favicon <link> tag'
  );
});
