import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { safeJsonParse } from './db.mjs';
import { upsertNode } from './graph.mjs';

const CONVERSATION_ID_RE = /^[a-zA-Z0-9_-]{4,80}$/;
const DONE_RE = /\[done\]/i;
const SCREENSHOT_LINE_RE = /^Screenshot:\s*(.+?)\s*\|\s*(.+)$/i;

export function resolveBrainDir(options = {}) {
  if (options?.brain_dir) {
    return path.resolve(String(options.brain_dir));
  }
  const appDataDir =
    process.env.ANTIGRAVITY_SIDECAR_APP_DATA_DIR ||
    process.env.ANTIGRAVITY_EXECUTABLE_DATA_DIR ||
    path.join(os.homedir(), '.gemini', 'antigravity');
  return path.resolve(appDataDir, 'brain');
}

export function validateConversationId(raw) {
  if (typeof raw !== 'string' || !CONVERSATION_ID_RE.test(raw)) {
    throw new Error(
      `INVALID_CONVERSATION_ID: expected /^[a-zA-Z0-9_-]{4,80}$/, got ${JSON.stringify(raw)}`
    );
  }
  return raw;
}

export function getSwarmDir(brainDir, conversationId) {
  const validId = validateConversationId(conversationId);
  const resolvedBrain = path.resolve(brainDir);
  const resolvedSwarm = path.resolve(resolvedBrain, validId, '.system_generated', 'swarm');
  const normBrain = process.platform === 'win32' ? resolvedBrain.toLowerCase() : resolvedBrain;
  const normSwarm = process.platform === 'win32' ? resolvedSwarm.toLowerCase() : resolvedSwarm;
  const prefix = normBrain.endsWith(path.sep) ? normBrain : normBrain + path.sep;
  if (!normSwarm.startsWith(prefix)) {
    throw new Error(`INVALID_CONVERSATION_ID: resolved path escapes brain dir`);
  }
  return resolvedSwarm;
}

function getLatestSwarmRunRow(db, assignmentId, conversationId = null) {
  if (conversationId) {
    return db
      .prepare(
        `SELECT * FROM graph_nodes
         WHERE assignment_id = ? AND node_type = 'Run' AND canonical_key = ? AND active = 1
         ORDER BY created_at DESC LIMIT 1`
      )
      .get(assignmentId, `swarm:${conversationId}`);
  }
  return db
    .prepare(
      `SELECT * FROM graph_nodes
       WHERE assignment_id = ? AND node_type = 'Run' AND canonical_key LIKE 'swarm:%' AND active = 1
       ORDER BY created_at DESC LIMIT 1`
    )
    .get(assignmentId);
}

export function resolveLinkedConversationId(db, assignmentId, explicitId, options = {}) {
  if (explicitId !== undefined && explicitId !== null && explicitId !== '') {
    return validateConversationId(explicitId);
  }
  if (explicitId === '') {
    return validateConversationId(explicitId);
  }

  const runRow = getLatestSwarmRunRow(db, assignmentId);
  if (runRow && typeof runRow.canonical_key === 'string' && runRow.canonical_key.startsWith('swarm:')) {
    const candidate = runRow.canonical_key.slice('swarm:'.length);
    if (CONVERSATION_ID_RE.test(candidate)) {
      return candidate;
    }
  }

  const asgnRow = db
    .prepare('SELECT owner_conversation_id FROM assignments WHERE id = ?')
    .get(assignmentId);
  const ownerId = asgnRow?.owner_conversation_id;
  if (typeof ownerId === 'string' && CONVERSATION_ID_RE.test(ownerId)) {
    const brainDir = resolveBrainDir(options);
    const swarmDir = getSwarmDir(brainDir, ownerId);
    if (fs.existsSync(swarmDir)) {
      return ownerId;
    }
  }
  return null;
}

function requireAssignmentRow(db, assignmentId) {
  const row = db.prepare('SELECT * FROM assignments WHERE id = ?').get(assignmentId);
  if (!row) throw new Error(`ASSIGNMENT_NOT_FOUND: ${assignmentId}`);
  return row;
}

function tokenizeWords(text) {
  return String(text ?? '')
    .replace(/\s+/g, ' ')
    .trim()
    .split(' ')
    .filter(Boolean);
}

function clampGoalTitle(title, objective) {
  const words = tokenizeWords(title);
  if (words.length < 4) {
    for (const w of tokenizeWords(objective)) {
      if (words.length >= 4) break;
      words.push(w);
    }
  }
  const fallback = ['execution', 'plan', 'swarm', 'workflow'];
  let idx = 0;
  while (words.length < 4 && idx < fallback.length) {
    words.push(fallback[idx++]);
  }
  return words.slice(0, 8).join(' ');
}

function clampGoalLine(objective, title) {
  const words = tokenizeWords(objective);
  const base = words.length > 0 ? words : tokenizeWords(title);
  return base.slice(0, 12).join(' ') || 'Execute assignment tasks';
}

function makeTaskSlug(title, usedSlugs) {
  let base = String(title ?? '')
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 24);
  if (!base) base = 'task';
  let slug = base;
  let n = 2;
  while (usedSlugs.has(slug)) {
    const suffix = `-${n++}`;
    slug = `${base.slice(0, Math.max(1, 24 - suffix.length))}${suffix}`;
  }
  usedSlugs.add(slug);
  return slug;
}

function computeTopologicalStages(taskRows) {
  const byId = new Map(taskRows.map((t) => [t.id, t]));
  const inDegree = new Map();
  const dependents = new Map();

  for (const t of taskRows) {
    inDegree.set(t.id, 0);
    dependents.set(t.id, []);
  }

  for (const t of taskRows) {
    const deps = safeJsonParse(t.depends_on_json, []);
    for (const depId of deps) {
      if (byId.has(depId)) {
        inDegree.set(t.id, inDegree.get(t.id) + 1);
        dependents.get(depId).push(t.id);
      }
    }
  }

  const stages = [];
  const visited = new Set();
  let frontier = taskRows.filter((t) => inDegree.get(t.id) === 0).map((t) => t.id);

  while (frontier.length > 0) {
    stages.push(frontier.map((id) => byId.get(id)));
    const next = [];
    for (const id of frontier) {
      visited.add(id);
      for (const depId of dependents.get(id)) {
        const rem = inDegree.get(depId) - 1;
        inDegree.set(depId, rem);
        if (rem === 0) next.push(depId);
      }
    }
    frontier = next;
  }

  const remaining = taskRows.filter((t) => !visited.has(t.id));
  if (remaining.length > 0) {
    stages.push(remaining);
  }
  return stages;
}

function buildPlanFromAssignment(asgnRow, taskRows) {
  const usedSlugs = new Set();
  const slugByTaskId = new Map();
  const tasks = {};

  for (const row of taskRows) {
    const slug = makeTaskSlug(row.title, usedSlugs);
    slugByTaskId.set(row.id, slug);
    const summaryWords = tokenizeWords(row.outcome || row.title).slice(0, 12);
    tasks[slug] = summaryWords.join(' ').slice(0, 120) || slug;
  }

  const stages = computeTopologicalStages(taskRows);
  const threads = stages.map((stageTasks, i) => {
    const slugs = stageTasks.map((t) => slugByTaskId.get(t.id));
    const goalText =
      stageTasks.length === 1
        ? tokenizeWords(stageTasks[0].title).slice(0, 10).join(' ')
        : `Complete ${stageTasks.length} parallel task(s)`;
    return {
      id: `stage-${i + 1}`,
      title: `Stage ${i + 1}`,
      goal: goalText,
      tasks: slugs,
    };
  });

  return {
    goal: {
      title: clampGoalTitle(asgnRow.title, asgnRow.objective),
      line: clampGoalLine(asgnRow.objective, asgnRow.title),
    },
    tasks,
    threads,
  };
}

function mapMemberEntry(name, entry) {
  return {
    name,
    role: String(entry?.role ?? 'worker'),
    model: entry?.model ?? null,
    killed: Boolean(entry?.killed),
    wake_mode: entry?.wake_mode ?? null,
    last_read_seq: Number(entry?.last_read_seq ?? 0),
  };
}

function extractScreenshots(text) {
  const shots = [];
  const lines = String(text ?? '').split(/\r?\n/);
  for (const line of lines) {
    const m = line.trim().match(SCREENSHOT_LINE_RE);
    if (m) {
      shots.push({
        screenshot_path: m[1].trim(),
        caption: m[2].trim(),
      });
    }
  }
  return shots;
}

function readSwarmState(swarmDir) {
  const has_plan_json = fs.existsSync(path.join(swarmDir, 'plan.json'));
  let title = '';
  let members = [];

  const membersPath = path.join(swarmDir, 'members.json');
  if (fs.existsSync(membersPath)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(membersPath, 'utf-8'));
      if (parsed && typeof parsed === 'object') {
        title = typeof parsed.title === 'string' ? parsed.title : '';
        if (parsed.members && typeof parsed.members === 'object' && !Array.isArray(parsed.members)) {
          members = Object.entries(parsed.members).map(([name, info]) => mapMemberEntry(name, info));
        }
      }
    } catch {
      // Tolerate malformed members.json
    }
  }

  const posts = [];
  let board_head = 0;
  let done_count = 0;
  let screenshot_count = 0;

  const boardPath = path.join(swarmDir, 'board.jsonl');
  if (fs.existsSync(boardPath)) {
    let raw = '';
    try {
      raw = fs.readFileSync(boardPath, 'utf-8');
    } catch {
      raw = '';
    }
    for (const line of raw.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      let post;
      try {
        post = JSON.parse(trimmed);
      } catch {
        continue;
      }
      if (!post || typeof post !== 'object') continue;
      const seq = Number(post.seq);
      if (!Number.isFinite(seq) || seq < 0) continue;
      if (seq > board_head) board_head = seq;
      if (post.kind === 'brief') continue;
      const text = typeof post.text === 'string' ? post.text : '';
      const isDone = DONE_RE.test(text);
      const screenshots = extractScreenshots(text);
      if (isDone) done_count += 1;
      screenshot_count += screenshots.length;
      posts.push({
        seq,
        agent: typeof post.agent === 'string' ? post.agent : 'swarm',
        time: typeof post.time === 'string' ? post.time : '',
        text,
        isDone,
        screenshots,
      });
    }
    posts.sort((a, b) => a.seq - b.seq);
  }

  return { title, members, board_head, has_plan_json, done_count, screenshot_count, posts };
}

function payloadsEqual(a, b) {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function syncSwarm(db, params, options = {}) {
  const { action, assignment_id, conversation_id: explicitCid, write = false, since_seq } = params ?? {};
  const asgnRow = requireAssignmentRow(db, assignment_id);
  const brainDir = resolveBrainDir(options);

  if (action === 'export_plan') {
    const taskRows = db
      .prepare('SELECT * FROM tasks WHERE assignment_id = ? ORDER BY created_at ASC')
      .all(assignment_id);
    const plan = buildPlanFromAssignment(asgnRow, taskRows);

    let written_path = null;
    let run_node_id = null;

    if (explicitCid !== undefined && explicitCid !== null) {
      const cid = validateConversationId(explicitCid);
      const swarmDir = getSwarmDir(brainDir, cid);
      if (write) {
        fs.mkdirSync(swarmDir, { recursive: true });
        written_path = path.join(swarmDir, 'plan.json');
        fs.writeFileSync(written_path, `${JSON.stringify(plan, null, 2)}\n`, 'utf-8');
      }

      const priorRow = getLatestSwarmRunRow(db, assignment_id, cid);
      const priorPayload = priorRow ? safeJsonParse(priorRow.payload_json, {}) : {};
      const title = priorPayload.title || asgnRow.title;
      const members = Array.isArray(priorPayload.members) ? priorPayload.members : [];
      const has_plan_json = Boolean(written_path) || fs.existsSync(path.join(swarmDir, 'plan.json'));
      const nextPayload = {
        conversation_id: cid,
        title,
        board_head: Number(priorPayload.board_head ?? 0),
        last_imported_seq: Number(priorPayload.last_imported_seq ?? 0),
        member_count: Number(priorPayload.member_count ?? members.length),
        members,
        done_count: Number(priorPayload.done_count ?? 0),
        screenshot_count: Number(priorPayload.screenshot_count ?? 0),
        has_plan_json,
      };

      if (priorRow && payloadsEqual(priorPayload, nextPayload)) {
        run_node_id = priorRow.id;
      } else {
        const upserted = upsertNode(db, {
          assignment_id,
          node_type: 'Run',
          canonical_key: `swarm:${cid}`,
          label: `Swarm: ${title}`,
          payload: nextPayload,
          author_role: 'lead',
          conversation_id: cid,
        });
        run_node_id = upserted.node.id;
      }
    }

    return { plan, written_path, run_node_id };
  }

  if (action === 'import_board') {
    const cid = resolveLinkedConversationId(db, assignment_id, explicitCid, options);
    if (!cid) {
      throw new Error('SWARM_NOT_LINKED: provide conversation_id or link a swarm Run node first');
    }
    const swarmDir = getSwarmDir(brainDir, cid);
    const priorRow = getLatestSwarmRunRow(db, assignment_id, cid);
    const priorPayload = priorRow ? safeJsonParse(priorRow.payload_json, {}) : {};
    const effective_since =
      since_seq !== undefined && since_seq !== null
        ? Number(since_seq)
        : Number(priorPayload.last_imported_seq ?? 0);

    const state = readSwarmState(swarmDir);
    const title = state.title || priorPayload.title || cid;
    const last_imported_seq = Math.max(Number(priorPayload.last_imported_seq ?? 0), state.board_head);

    const nextPayload = {
      conversation_id: cid,
      title,
      board_head: state.board_head,
      last_imported_seq,
      member_count: state.members.length,
      members: state.members,
      done_count: state.done_count,
      screenshot_count: state.screenshot_count,
      has_plan_json: state.has_plan_json,
    };

    let run_node_id;
    if (priorRow && payloadsEqual(priorPayload, nextPayload)) {
      run_node_id = priorRow.id;
    } else {
      const upserted = upsertNode(db, {
        assignment_id,
        node_type: 'Run',
        canonical_key: `swarm:${cid}`,
        label: `Swarm: ${title}`,
        payload: nextPayload,
        author_role: 'lead',
        conversation_id: cid,
      });
      run_node_id = upserted.node.id;
    }

    let imported_posts = 0;
    let imported_done = 0;
    let imported_screenshots = 0;

    for (const post of state.posts) {
      if (post.seq <= effective_since) continue;
      imported_posts += 1;

      if (post.isDone) {
        imported_done += 1;
        const snippet = post.text.replace(/\s+/g, ' ').trim().slice(0, 60);
        upsertNode(db, {
          assignment_id,
          node_type: 'Artifact',
          canonical_key: `swarm:${cid}:post:${post.seq}`,
          label: `Swarm [done] #${post.seq} (${post.agent}): ${snippet}`,
          payload: {
            seq: post.seq,
            agent: post.agent,
            time: post.time,
            summary: post.text.slice(0, 600),
            is_claim_only: true,
          },
          source_node_id: run_node_id,
          author_role: post.agent,
          conversation_id: cid,
        });
      }

      for (let idx = 0; idx < post.screenshots.length; idx++) {
        const shot = post.screenshots[idx];
        imported_screenshots += 1;
        upsertNode(db, {
          assignment_id,
          node_type: 'Source',
          canonical_key: `swarm:${cid}:shot:${post.seq}:${idx}`,
          label: `Screenshot #${post.seq}: ${shot.caption.slice(0, 60)}`,
          payload: {
            seq: post.seq,
            agent: post.agent,
            screenshot_path: shot.screenshot_path,
            caption: shot.caption,
            time: post.time,
          },
          source_node_id: run_node_id,
          author_role: post.agent,
          conversation_id: cid,
        });
      }
    }

    return {
      conversation_id: cid,
      title,
      board_head: state.board_head,
      effective_since,
      imported_posts,
      imported_done,
      imported_screenshots,
      roster: state.members,
      run_node_id,
    };
  }

  if (action === 'status') {
    const cid = resolveLinkedConversationId(db, assignment_id, explicitCid, options);
    if (!cid) {
      return {
        linked: false,
        conversation_id: null,
        title: null,
        board_head: 0,
        has_plan_json: false,
        members: [],
        done_count: 0,
        screenshot_count: 0,
        last_imported_seq: 0,
      };
    }

    const priorRow = getLatestSwarmRunRow(db, assignment_id, cid);
    const priorPayload = priorRow ? safeJsonParse(priorRow.payload_json, {}) : {};
    const swarmDir = getSwarmDir(brainDir, cid);
    const hasDir = fs.existsSync(swarmDir);
    const live = hasDir ? readSwarmState(swarmDir) : null;

    return {
      linked: Boolean(priorRow) || hasDir,
      conversation_id: cid,
      title: live?.title || priorPayload.title || cid,
      board_head: live ? live.board_head : Number(priorPayload.board_head ?? 0),
      has_plan_json: live ? live.has_plan_json : Boolean(priorPayload.has_plan_json),
      members: live
        ? live.members
        : Array.isArray(priorPayload.members)
          ? priorPayload.members
          : [],
      done_count: live ? live.done_count : Number(priorPayload.done_count ?? 0),
      screenshot_count: live ? live.screenshot_count : Number(priorPayload.screenshot_count ?? 0),
      last_imported_seq: Number(priorPayload.last_imported_seq ?? 0),
    };
  }

  throw new Error(`INVALID_ACTION: ${action}. Expected export_plan, import_board, or status`);
}

export function getSwarmLinkSummary(db, assignmentId, options = {}) {
  const row = getLatestSwarmRunRow(db, assignmentId);
  if (!row) return null;
  const payload = safeJsonParse(row.payload_json, {});
  const rawCid =
    typeof payload.conversation_id === 'string' && payload.conversation_id
      ? payload.conversation_id
      : row.canonical_key.startsWith('swarm:')
        ? row.canonical_key.slice('swarm:'.length)
        : '';

  let live = null;
  if (CONVERSATION_ID_RE.test(rawCid)) {
    const brainDir = resolveBrainDir(options);
    const swarmDir = getSwarmDir(brainDir, rawCid);
    if (fs.existsSync(swarmDir)) {
      live = readSwarmState(swarmDir);
    }
  }

  const hasLiveMembers = Boolean(live && live.members.length > 0);
  const members = hasLiveMembers
    ? live.members
    : Array.isArray(payload.members)
      ? payload.members
      : [];
  const recent_posts = live ? live.posts.slice(-50) : [];
  return {
    conversation_id: rawCid,
    title: payload.title || live?.title || rawCid,
    board_head: live ? live.board_head : Number(payload.board_head ?? 0),
    last_imported_seq: Number(payload.last_imported_seq ?? 0),
    member_count: hasLiveMembers ? live.members.length : Number(payload.member_count ?? members.length),
    members,
    done_count: Number(payload.done_count ?? 0),
    screenshot_count: Number(payload.screenshot_count ?? 0),
    has_plan_json: live ? live.has_plan_json : Boolean(payload.has_plan_json),
    recent_posts,
    run_node_id: row.id,
  };
}
