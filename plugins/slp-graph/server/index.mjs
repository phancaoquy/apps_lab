import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod';
import { openDatabase } from './db.mjs';
import {
  createAssignment,
  createTask,
  dispatchTask,
  getAssignmentDetail,
  getUiSnapshot,
  handoffOrResume,
  listAssignments,
  listManualChecks,
  manageReview,
  recordFinalVerdict,
  recordObservation,
  saveUiPreferences,
  setAssignmentStatus,
  settleTask,
  submitHandback,
  updateBrief,
  upsertManualCheck,
} from './desk.mjs';
import { EDGE_TYPES, NODE_TYPES, querySubgraph, upsertNode } from './graph.mjs';
import { registerMediaArtifact } from './media.mjs';
import { syncSwarm } from './swarm.mjs';
import { startWebServer } from './web.mjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PLUGIN_ROOT = path.resolve(__dirname, '..');

function resolveDataDir() {
  const args = process.argv.slice(2);
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === '--data-dir' && args[i + 1]) {
      const val = args[i + 1];
      if (!val.includes('${')) return val;
    } else if (a.startsWith('--data-dir=')) {
      const val = a.slice('--data-dir='.length);
      if (val && !val.includes('${')) return val;
    }
  }
  return path.join(os.homedir(), '.gemini', 'slp-graph-data');
}

const DATA_DIR = resolveDataDir();
const { db, dbPath } = openDatabase(DATA_DIR);
console.error(`[slp-graph] desk server ready, db=${dbPath}`);

const APP_URI = 'ui://slp-graph/desk.html';

function readDeskHtml() {
  const overridePath = process.env.SLP_GRAPH_DESK_HTML;
  const htmlPath = overridePath || path.join(PLUGIN_ROOT, 'ui', 'dist', 'desk.html');
  if (fs.existsSync(htmlPath)) {
    return fs.readFileSync(htmlPath, 'utf-8');
  }
  return '<!doctype html><html><body><p>Agentic Dashboard UI not built yet. Run <code>npm run build:ui</code>.</p></body></html>';
}

const disableWeb =
  process.argv.slice(2).includes('--no-web') || process.env.SLP_GRAPH_NO_WEB === '1';

let webServer = null;
let webUrl = null;
if (!disableWeb) {
  try {
    webServer = await startWebServer(db, { readDeskHtml, dataDir: DATA_DIR });
    webUrl = webServer.url;
    console.error(`[slp-graph] web desk listening at ${webUrl}`);
  } catch (err) {
    console.error(
      `[slp-graph] web desk skipped: ${err instanceof Error ? err.message : String(err)}`
    );
  }
}

let webClosed = false;
function closeWebCleanly() {
  if (webClosed || !webServer) return;
  webClosed = true;
  webServer.close().catch(() => {});
}
process.stdin.once('end', closeWebCleanly);
process.stdin.once('close', closeWebCleanly);

function ok(payload, summaryText) {
  const text = summaryText ?? JSON.stringify(payload, null, 2);
  return {
    content: [{ type: 'text', text }],
    structuredContent: payload,
  };
}

function wrap(fn) {
  return async (args) => {
    try {
      return await fn(args ?? {});
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      return {
        isError: true,
        content: [{ type: 'text', text: message }],
      };
    }
  };
}

const server = new McpServer({
  name: 'slp-graph-desk',
  version: '1.0.0',
});

// UI Resource
server.registerResource(
  'slp-graph-desk-ui',
  APP_URI,
  {
    title: 'Agentic Dashboard',
    description: 'Interactive modular dashboard for Live Board, SLP Graph, and Human Final Review.',
    mimeType: 'text/html;profile=mcp-app',
    _meta: {
      ui: {
        prefersBorder: false,
        csp: {
          connectDomains: [],
          resourceDomains: [],
          frameDomains: [],
          baseUriDomains: [],
        },
      },
    },
  },
  async () => ({
    contents: [
      {
        uri: APP_URI,
        mimeType: 'text/html;profile=mcp-app',
        text: readDeskHtml(),
      },
    ],
  })
);

// 1. Open Desk UI (inline + side pane + global sidebar)
server.registerTool(
  'slp_open_desk',
  {
    title: 'Agentic Dashboard',
    description:
      'Open the interactive Agentic Dashboard UI showing Live Board, SLP Graph (briefs, task DAG, scope locks, provenance, reviews), and Human Final Review.',
    inputSchema: {
      workspace_path: z.string().optional(),
      assignment_id: z.string().optional(),
    },
    _meta: {
      ui: { resourceUri: APP_URI },
      'com.google.antigravity/ui': {
        entrypoints: [
          { type: 'aux_pane', title: 'Agentic Dashboard' },
          { type: 'global', title: 'Agentic Dashboard' },
        ],
      },
    },
  },
  wrap(async ({ workspace_path, assignment_id }) => {
    const snapshot = getUiSnapshot(db, { workspace_path, assignment_id, web_url: webUrl });
    const count = snapshot.assignments.length;
    const activeLabel = snapshot.active
      ? `Active: ${snapshot.active.assignment.title} (${snapshot.active.assignment.id}, ${snapshot.active.tasks.length} tasks)`
      : 'No assignments yet.';
    const webLine = webUrl ? ` Web URL: ${webUrl}` : '';
    return ok(snapshot, `Agentic Dashboard loaded: ${count} assignment(s). ${activeLabel}${webLine}`);
  })
);

// App-only UI tools
server.registerTool(
  'slp_ui_snapshot',
  {
    title: 'UI Snapshot',
    description: 'Fetch full assignment snapshot for the SLP Graph Desk UI.',
    inputSchema: {
      workspace_path: z.string().optional(),
      assignment_id: z.string().optional(),
      include_superseded: z.boolean().optional(),
    },
    _meta: { ui: { visibility: ['app'] } },
  },
  wrap(async ({ workspace_path, assignment_id, include_superseded }) =>
    ok(getUiSnapshot(db, { workspace_path, assignment_id, include_superseded, web_url: webUrl }))
  )
);

server.registerTool(
  'slp_ui_create_assignment',
  {
    title: 'UI Create Assignment',
    description: 'Create a durable SLP assignment from the Desk UI and return the refreshed snapshot.',
    inputSchema: {
      title: z.string().trim().min(1),
      objective: z.string().trim().min(1),
      workspace_path: z.string().default(''),
      pattern: z.enum(['loop', 'chain', 'network', 'graph']).default('network'),
      constraints: z.array(z.string()).default([]),
      acceptance_criteria: z.array(z.string()).default([]),
      unknowns: z.array(z.string()).default([]),
      owner_role: z.string().default('lead'),
      require_final_review: z.boolean().default(false),
    },
    _meta: { ui: { visibility: ['app'] } },
  },
  wrap(async (args) => {
    const asgn = createAssignment(db, args);
    return ok(getUiSnapshot(db, { assignment_id: asgn.id, web_url: webUrl }));
  })
);

server.registerTool(
  'slp_ui_set_status',
  {
    title: 'UI Set Assignment Status',
    description: 'Update assignment status (ACTIVE/ACCEPTED/PAUSED/CANCELLED) from the Desk UI.',
    inputSchema: {
      assignment_id: z.string(),
      status: z.enum(['ACTIVE', 'ACCEPTED', 'PAUSED', 'CANCELLED']),
    },
    _meta: { ui: { visibility: ['app'] } },
  },
  wrap(async ({ assignment_id, status }) => {
    setAssignmentStatus(db, { assignment_id, status });
    return ok(getUiSnapshot(db, { assignment_id, web_url: webUrl }));
  })
);

server.registerTool(
  'slp_ui_sync_swarm',
  {
    title: 'UI Sync Linked Swarm',
    description: 'Import new board posts from the linked native swarm and return the refreshed UI snapshot.',
    inputSchema: {
      assignment_id: z.string(),
      conversation_id: z.string().optional(),
    },
    _meta: { ui: { visibility: ['app'] } },
  },
  wrap(async ({ assignment_id, conversation_id }) => {
    syncSwarm(db, { action: 'import_board', assignment_id, conversation_id });
    return ok(getUiSnapshot(db, { assignment_id, web_url: webUrl }));
  })
);

server.registerTool(
  'slp_ui_manual_check',
  {
    title: 'UI Save Manual Check',
    description: 'Upsert a manual AC verification verdict from the Desk UI and return the refreshed snapshot.',
    inputSchema: {
      assignment_id: z.string(),
      ac_key: z.string().trim().min(1),
      label: z.string().optional(),
      verdict: z.enum(['PENDING', 'PASS', 'FAIL', 'SKIPPED']),
      notes: z.string().default(''),
      reviewer: z.string().default('human'),
    },
    _meta: { ui: { visibility: ['app'] } },
  },
  wrap(async (args) => {
    upsertManualCheck(db, args);
    return ok(getUiSnapshot(db, { assignment_id: args.assignment_id, web_url: webUrl }));
  })
);

server.registerTool(
  'slp_ui_final_verdict',
  {
    title: 'UI Record Final Verdict',
    description: 'Record the human final review decision (APPROVE/CHANGES_REQUESTED/PAUSED) from the Desk UI and return the refreshed snapshot.',
    inputSchema: {
      assignment_id: z.string(),
      decision: z.enum(['APPROVE', 'CHANGES_REQUESTED', 'PAUSED']),
      notes: z.string().default(''),
      reviewer: z.string().default('human'),
    },
    _meta: { ui: { visibility: ['app'] } },
  },
  wrap(async (args) => {
    recordFinalVerdict(db, args);
    return ok(getUiSnapshot(db, { assignment_id: args.assignment_id, web_url: webUrl }));
  })
);

server.registerTool(
  'slp_ui_save_preferences',
  {
    title: 'UI Save Preferences',
    description: 'Persist Desk UI sidebar project collapse/open and layout preferences in SQLite.',
    inputSchema: {
      sidebar_ws_open: z.record(z.string(), z.boolean().nullable()).optional(),
      sidebar_ws_expanded_all: z.array(z.string()).optional(),
      sidebar_collapsed: z.boolean().optional(),
    },
    _meta: { ui: { visibility: ['app'] } },
  },
  wrap(async (args) => ok({ ui_preferences: saveUiPreferences(db, args) }))
);

// 2. Assignment Create
server.registerTool(
  'slp_assignment_create',
  {
    title: 'Create Assignment',
    description: 'Create a durable SLP assignment and seed its initial operative brief Artifact node.',
    inputSchema: {
      workspace_path: z.string().default(''),
      title: z.string(),
      objective: z.string(),
      pattern: z.enum(['loop', 'chain', 'network', 'graph']).default('network'),
      constraints: z.array(z.string()).default([]),
      acceptance_criteria: z.array(z.string()).default([]),
      unknowns: z.array(z.string()).default([]),
      owner_role: z.string().default('lead'),
      owner_conversation_id: z.string().optional(),
      require_final_review: z.boolean().default(false),
    },
  },
  wrap(async (args) => {
    const asgn = createAssignment(db, args);
    return ok(asgn, `Created assignment ${asgn.id} (${asgn.pattern}, brief rev ${asgn.brief_revision}): ${asgn.title}`);
  })
);

// 3. Assignment List
server.registerTool(
  'slp_assignment_list',
  {
    title: 'List Assignments',
    description: 'List durable SLP assignments across workspaces or filtered by workspace/status.',
    inputSchema: {
      workspace_path: z.string().optional(),
      status: z.enum(['ACTIVE', 'ACCEPTED', 'PAUSED', 'CANCELLED']).optional(),
    },
  },
  wrap(async (args) => {
    const assignments = listAssignments(db, args);
    return ok({ assignments }, JSON.stringify({ assignments }, null, 2));
  })
);

// 4. Assignment Get
server.registerTool(
  'slp_assignment_get',
  {
    title: 'Get Assignment Detail',
    description: 'Fetch an assignment with its tasks, handbacks, measured observations, reviews, and active graph.',
    inputSchema: {
      assignment_id: z.string(),
    },
  },
  wrap(async ({ assignment_id }) => ok(getAssignmentDetail(db, assignment_id)))
);

// 5. Brief Update
server.registerTool(
  'slp_brief_update',
  {
    title: 'Update Operative Brief',
    description:
      'Revise an assignment brief with optimistic concurrency (expected_revision). Automatically marks non-waived reviews stale and creates a superseding Artifact node.',
    inputSchema: {
      assignment_id: z.string(),
      expected_revision: z.number().int(),
      objective: z.string().optional(),
      constraints: z.array(z.string()).optional(),
      acceptance_criteria: z.array(z.string()).optional(),
      unknowns: z.array(z.string()).optional(),
      pattern: z.enum(['loop', 'chain', 'network', 'graph']).optional(),
      require_final_review: z.boolean().optional(),
      author_role: z.string().default('lead'),
      conversation_id: z.string().optional(),
    },
  },
  wrap(async (args) => ok(updateBrief(db, args)))
);

// 6. Task Create
server.registerTool(
  'slp_task_create',
  {
    title: 'Create Task',
    description:
      'Add a task to the assignment DAG. Enforces one_writer_per_scope against active tasks and computes ready vs pending status from depends_on.',
    inputSchema: {
      assignment_id: z.string(),
      title: z.string(),
      disposition: z.enum(['engineer', 'architect', 'reviewer', 'scout', 'lead']),
      outcome: z.string(),
      write_scope: z.array(z.string()).default([]),
      depends_on: z.array(z.string()).default([]),
      workspace_mode: z.enum(['inherit', 'branch', 'share']).default('inherit'),
      model_tier: z.enum(['inherit', 'flash_lite', 'flash', 'pro']).default('inherit'),
      max_attempts: z.number().int().min(1).max(10).default(3),
    },
  },
  wrap(async (args) => ok(createTask(db, args)))
);

// 7. Task Dispatch
server.registerTool(
  'slp_task_dispatch',
  {
    title: 'Dispatch Task',
    description:
      'Mark a ready/changes_requested task in_progress, increment attempts (enforcing CIRCUIT_OPEN at max_attempts), record a Run node, and return a bounded dispatch packet for invoke_subagent.',
    inputSchema: {
      task_id: z.string(),
      assigned_conversation_id: z.string().optional(),
    },
  },
  wrap(async (args) => ok(dispatchTask(db, args)))
);

// 8. Handback Submit
server.registerTool(
  'slp_handback_submit',
  {
    title: 'Submit Peer Handback',
    description:
      'Record a Peer claim/handback separately from measured observations. Never accepts the task. Invalidates task reviews when candidate_ref changes.',
    inputSchema: {
      task_id: z.string(),
      disposition: z.enum(['engineer', 'architect', 'reviewer', 'scout', 'lead']).optional(),
      status: z.enum(['COMPLETED', 'BLOCKED', 'REOPEN_REQUEST', 'DEPENDENCY_REQUEST']).default('COMPLETED'),
      summary: z.string(),
      claimed_files: z.array(z.string()).default([]),
      claimed_checks: z.array(z.string()).default([]),
      assumptions: z.array(z.string()).default([]),
      risks: z.array(z.string()).default([]),
      unknowns: z.array(z.string()).default([]),
      candidate_ref: z.string().optional(),
      conversation_id: z.string().optional(),
    },
  },
  wrap(async (args) => ok(submitHandback(db, args)))
);

// 9. Observation Record
server.registerTool(
  'slp_observation_record',
  {
    title: 'Record Measured Observation',
    description:
      'Record a real verifier/command measurement (command, exit_code, output_excerpt, git_head) and link a Source node in the Knowledge Graph.',
    inputSchema: {
      assignment_id: z.string(),
      task_id: z.string().optional(),
      command: z.string(),
      exit_code: z.number().int(),
      output_excerpt: z.string().default(''),
      git_head: z.string().optional(),
      git_diff_stat: z.string().optional(),
      source_ref: z.string().optional(),
    },
  },
  wrap(async (args) => ok(recordObservation(db, args)))
);

// 10. Review Manage
server.registerTool(
  'slp_review_manage',
  {
    title: 'Manage Review Mandate',
    description: 'Request, submit (APPROVE/FINDINGS), or authority-waive an independent review mandate pinned to brief revision and candidate_ref.',
    inputSchema: {
      action: z.enum(['request', 'submit', 'waive']),
      assignment_id: z.string().optional(),
      review_id: z.string().optional(),
      task_id: z.string().optional(),
      mandate_question: z.string().optional(),
      candidate_ref: z.string().optional(),
      verdict: z.enum(['APPROVE', 'FINDINGS']).optional(),
      findings: z.array(z.any()).default([]),
      waiver_authority: z.string().optional(),
      reviewer_conversation_id: z.string().optional(),
    },
  },
  wrap(async (args) => ok(manageReview(db, args)))
);

// 11. Task Settle
server.registerTool(
  'slp_task_settle',
  {
    title: 'Settle Task',
    description:
      'Record Lead decision (ACCEPT/CHANGES_REQUESTED/BLOCKED). Requires passing observation or explicit reason for writer ACCEPT and automatically promotes ready dependent tasks.',
    inputSchema: {
      task_id: z.string(),
      decision: z.enum(['ACCEPT', 'CHANGES_REQUESTED', 'BLOCKED']),
      reason: z.string().default(''),
      candidate_ref: z.string().optional(),
      remaining_risks: z.array(z.string()).default([]),
    },
  },
  wrap(async (args) => ok(settleTask(db, args)))
);

// 12. Graph Upsert
server.registerTool(
  'slp_graph_upsert',
  {
    title: 'Upsert Graph Node & Edges',
    description:
      'Additively upsert a Knowledge Graph node (Entity/Claim/Source/Artifact/Run). Revisions supersede active nodes with the same canonical_key instead of overwriting history.',
    inputSchema: {
      assignment_id: z.string(),
      node_type: z.enum(NODE_TYPES),
      canonical_key: z.string(),
      label: z.string(),
      payload: z.record(z.string(), z.any()).default({}),
      confidence: z.number().min(0).max(1).default(1.0),
      source_node_id: z.string().optional(),
      author_role: z.string().default('lead'),
      conversation_id: z.string().optional(),
      edges: z
        .array(
          z.object({
            to_node_id: z.string(),
            edge_type: z.enum(EDGE_TYPES),
            metadata: z.record(z.string(), z.any()).default({}),
          })
        )
        .default([]),
    },
  },
  wrap(async (args) => ok(upsertNode(db, args)))
);

// 13. Graph Query
server.registerTool(
  'slp_graph_query',
  {
    title: 'Query Knowledge Graph Subgraph',
    description:
      'Retrieve bounded subgraphs with optional filters (node_types, edge_types, search, canonical_key, include_superseded) and highlight active contradicts edges.',
    inputSchema: {
      assignment_id: z.string(),
      node_types: z.array(z.enum(NODE_TYPES)).optional(),
      edge_types: z.array(z.enum(EDGE_TYPES)).optional(),
      search: z.string().optional(),
      canonical_key: z.string().optional(),
      include_superseded: z.boolean().default(false),
      limit: z.number().int().min(1).max(200).default(50),
    },
  },
  wrap(async (args) => ok(querySubgraph(db, args)))
);

// 14. Handoff / Resume
server.registerTool(
  'slp_handoff_resume',
  {
    title: 'Handoff or Resume Assignment',
    description:
      'Offer a planned handoff or immediately resume an assignment in a new conversation/account, returning a complete continuity packet with zero dependency on prior chat sessions.',
    inputSchema: {
      action: z.enum(['offer', 'resume']),
      assignment_id: z.string(),
      new_owner_conversation_id: z.string().optional(),
      new_owner_role: z.string().default('lead'),
      reason: z.string().default(''),
      recommended_next_steps: z.array(z.string()).default([]),
    },
  },
  wrap(async (args) => ok(handoffOrResume(db, args)))
);

// 15. Swarm Sync
server.registerTool(
  'slp_swarm_sync',
  {
    title: 'Sync Native Swarm',
    description:
      'Bridge SLP assignments with native Antigravity swarms without schema migrations. Actions: export_plan (generate/write plan.json), import_board (idempotently ingest [done] milestones as Artifact and Screenshot: evidence as Source, claim-only), and status (read-only).',
    inputSchema: {
      action: z.enum(['export_plan', 'import_board', 'status']),
      assignment_id: z.string(),
      conversation_id: z.string().optional(),
      write: z.boolean().default(false),
      since_seq: z.number().int().min(0).optional(),
    },
  },
  wrap(async (args) => ok(syncSwarm(db, args)))
);

// 16. Media Register
server.registerTool(
  'slp_media_register',
  {
    title: 'Register Media Artifact',
    description:
      'Register a verified image or video artifact (.png/.jpg/.jpeg/.webp/.webm/.mp4) for an assignment, compute SHA-256 and byte size, optionally copy into managed storage, and link a Source node in the Knowledge Graph.',
    inputSchema: {
      assignment_id: z.string(),
      file_path: z.string(),
      caption: z.string().default(''),
      ac_key: z.string().optional(),
      task_id: z.string().optional(),
      copy_to_managed: z.boolean().default(false),
      metadata: z.record(z.string(), z.any()).default({}),
    },
  },
  wrap(async (args) => ok(registerMediaArtifact(db, { ...args, dataDir: DATA_DIR })))
);

// 17. Manual Check List
server.registerTool(
  'slp_manual_check_list',
  {
    title: 'List Manual AC Checks',
    description:
      'List manual acceptance-criteria checks for an assignment, auto-projecting unpersisted acceptance criteria as PENDING.',
    inputSchema: {
      assignment_id: z.string(),
    },
  },
  wrap(async ({ assignment_id }) =>
    ok({ assignment_id, manual_checks: listManualChecks(db, assignment_id) })
  )
);

const transport = new StdioServerTransport();
await server.connect(transport);
