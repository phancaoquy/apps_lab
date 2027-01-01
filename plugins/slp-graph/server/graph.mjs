import { newId, nowIso, safeJsonParse } from './db.mjs';

export const NODE_TYPES = ['Entity', 'Claim', 'Source', 'Artifact', 'Run'];
export const EDGE_TYPES = ['mentions', 'supports', 'contradicts', 'derived_from', 'supersedes'];

function serializeNode(row) {
  if (!row) return null;
  return {
    id: row.id,
    assignment_id: row.assignment_id,
    node_type: row.node_type,
    canonical_key: row.canonical_key,
    label: row.label,
    payload: safeJsonParse(row.payload_json, {}),
    confidence: row.confidence,
    version: row.version,
    active: Boolean(row.active),
    source_node_id: row.source_node_id,
    author_role: row.author_role,
    conversation_id: row.conversation_id,
    created_at: row.created_at,
  };
}

function serializeEdge(row) {
  if (!row) return null;
  return {
    id: row.id,
    assignment_id: row.assignment_id,
    from_node_id: row.from_node_id,
    to_node_id: row.to_node_id,
    edge_type: row.edge_type,
    metadata: safeJsonParse(row.metadata_json, {}),
    created_at: row.created_at,
  };
}

export function upsertNode(db, params) {
  const {
    assignment_id,
    node_type,
    canonical_key,
    label,
    payload = {},
    confidence = 1.0,
    source_node_id = null,
    author_role = 'lead',
    conversation_id = null,
    edges = [],
  } = params;

  if (!NODE_TYPES.includes(node_type)) {
    throw new Error(`INVALID_NODE_TYPE: ${node_type}. Expected one of ${NODE_TYPES.join(', ')}`);
  }
  if (!canonical_key || !String(canonical_key).trim()) {
    throw new Error('INVALID_CANONICAL_KEY: canonical_key must be non-empty');
  }
  if (!label || !String(label).trim()) {
    throw new Error('INVALID_LABEL: label must be non-empty');
  }

  const assignmentExists = db
    .prepare('SELECT id FROM assignments WHERE id = ?')
    .get(assignment_id);
  if (!assignmentExists) {
    throw new Error(`ASSIGNMENT_NOT_FOUND: ${assignment_id}`);
  }

  const key = String(canonical_key).trim();
  const clampedConfidence = Math.max(0, Math.min(1, Number(confidence ?? 1.0)));
  const ts = nowIso();
  const nodeId = newId('node');

  const prior = db
    .prepare(
      'SELECT id, version FROM graph_nodes WHERE assignment_id = ? AND node_type = ? AND canonical_key = ? AND active = 1 ORDER BY version DESC LIMIT 1'
    )
    .get(assignment_id, node_type, key);

  const version = prior ? Number(prior.version) + 1 : 1;

  if (prior) {
    db.prepare('UPDATE graph_nodes SET active = 0 WHERE id = ?').run(prior.id);
  }

  db.prepare(
    `INSERT INTO graph_nodes
      (id, assignment_id, node_type, canonical_key, label, payload_json, confidence, version, active, source_node_id, author_role, conversation_id, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)`
  ).run(
    nodeId,
    assignment_id,
    node_type,
    key,
    String(label).trim(),
    JSON.stringify(payload ?? {}),
    clampedConfidence,
    version,
    source_node_id,
    author_role,
    conversation_id,
    ts
  );

  const createdEdges = [];
  if (prior) {
    const supEdgeId = newId('edge');
    db.prepare(
      `INSERT INTO graph_edges (id, assignment_id, from_node_id, to_node_id, edge_type, metadata_json, created_at)
       VALUES (?, ?, ?, ?, 'supersedes', ?, ?)`
    ).run(supEdgeId, assignment_id, nodeId, prior.id, JSON.stringify({ auto: true, reason: 'additive_revision' }), ts);
    createdEdges.push({
      id: supEdgeId,
      assignment_id,
      from_node_id: nodeId,
      to_node_id: prior.id,
      edge_type: 'supersedes',
      metadata: { auto: true, reason: 'additive_revision' },
      created_at: ts,
    });
  }

  if (source_node_id) {
    const srcRow = db
      .prepare('SELECT id FROM graph_nodes WHERE id = ? AND assignment_id = ?')
      .get(source_node_id, assignment_id);
    if (srcRow) {
      const derEdgeId = newId('edge');
      db.prepare(
        `INSERT INTO graph_edges (id, assignment_id, from_node_id, to_node_id, edge_type, metadata_json, created_at)
         VALUES (?, ?, ?, ?, 'derived_from', '{}', ?)`
      ).run(derEdgeId, assignment_id, nodeId, source_node_id, ts);
      createdEdges.push({
        id: derEdgeId,
        assignment_id,
        from_node_id: nodeId,
        to_node_id: source_node_id,
        edge_type: 'derived_from',
        metadata: {},
        created_at: ts,
      });
    }
  }

  for (const edge of edges ?? []) {
    if (!EDGE_TYPES.includes(edge.edge_type)) {
      throw new Error(`INVALID_EDGE_TYPE: ${edge.edge_type}. Expected one of ${EDGE_TYPES.join(', ')}`);
    }
    const targetId = edge.to_node_id;
    const targetRow = db
      .prepare('SELECT id FROM graph_nodes WHERE id = ? AND assignment_id = ?')
      .get(targetId, assignment_id);
    if (!targetRow) {
      throw new Error(`TARGET_NODE_NOT_FOUND: ${targetId} in assignment ${assignment_id}`);
    }
    const edgeId = newId('edge');
    const meta = edge.metadata ?? {};
    db.prepare(
      `INSERT INTO graph_edges (id, assignment_id, from_node_id, to_node_id, edge_type, metadata_json, created_at)
       VALUES (?, ?, ?, ?, ?, ?, ?)`
    ).run(edgeId, assignment_id, nodeId, targetId, edge.edge_type, JSON.stringify(meta), ts);
    createdEdges.push({
      id: edgeId,
      assignment_id,
      from_node_id: nodeId,
      to_node_id: targetId,
      edge_type: edge.edge_type,
      metadata: meta,
      created_at: ts,
    });
  }

  const nodeRow = db.prepare('SELECT * FROM graph_nodes WHERE id = ?').get(nodeId);
  return {
    node: serializeNode(nodeRow),
    superseded_node_id: prior ? prior.id : null,
    created_edges: createdEdges,
  };
}

export function querySubgraph(db, params) {
  const {
    assignment_id,
    node_types = null,
    edge_types = null,
    search = null,
    canonical_key = null,
    include_superseded = false,
    limit = 50,
  } = params;

  const where = ['assignment_id = ?'];
  const args = [assignment_id];

  if (!include_superseded) {
    where.push('active = 1');
  }
  if (Array.isArray(node_types) && node_types.length > 0) {
    const placeholders = node_types.map(() => '?').join(', ');
    where.push(`node_type IN (${placeholders})`);
    args.push(...node_types);
  }
  if (canonical_key) {
    where.push('canonical_key = ?');
    args.push(String(canonical_key).trim());
  }

  const cap = Math.max(1, Math.min(200, Number(limit ?? 50)));
  let rows = db
    .prepare(`SELECT * FROM graph_nodes WHERE ${where.join(' AND ')} ORDER BY created_at DESC LIMIT ?`)
    .all(...args, cap);

  if (search && String(search).trim()) {
    const needle = String(search).trim().toLowerCase();
    rows = rows.filter(
      (r) =>
        r.canonical_key.toLowerCase().includes(needle) ||
        r.label.toLowerCase().includes(needle) ||
        r.payload_json.toLowerCase().includes(needle)
    );
  }

  const nodes = rows.map(serializeNode);
  const nodeIds = new Set(nodes.map((n) => n.id));
  const nodeMap = new Map(nodes.map((n) => [n.id, n]));

  const edgeWhere = ['assignment_id = ?'];
  const edgeArgs = [assignment_id];
  if (Array.isArray(edge_types) && edge_types.length > 0) {
    const placeholders = edge_types.map(() => '?').join(', ');
    edgeWhere.push(`edge_type IN (${placeholders})`);
    edgeArgs.push(...edge_types);
  }

  const allEdges = db
    .prepare(`SELECT * FROM graph_edges WHERE ${edgeWhere.join(' AND ')} ORDER BY created_at DESC`)
    .all(...edgeArgs)
    .map(serializeEdge);

  const edges = allEdges.filter((e) => nodeIds.has(e.from_node_id) || nodeIds.has(e.to_node_id));

  // Detect active contradictions across the entire assignment so they are never hidden by node filtering.
  const activeContradictionsRaw = db
    .prepare(
      `SELECT e.id AS edge_id, e.from_node_id, e.to_node_id, e.metadata_json, e.created_at,
              n1.node_type AS from_type, n1.canonical_key AS from_key, n1.label AS from_label,
              n2.node_type AS to_type, n2.canonical_key AS to_key, n2.label AS to_label
       FROM graph_edges e
       JOIN graph_nodes n1 ON n1.id = e.from_node_id
       JOIN graph_nodes n2 ON n2.id = e.to_node_id
       WHERE e.assignment_id = ? AND e.edge_type = 'contradicts' AND n1.active = 1 AND n2.active = 1
       ORDER BY e.created_at DESC`
    )
    .all(assignment_id);

  const contradictions = activeContradictionsRaw.map((c) => ({
    edge_id: c.edge_id,
    from: { id: c.from_node_id, node_type: c.from_type, canonical_key: c.from_key, label: c.from_label },
    to: { id: c.to_node_id, node_type: c.to_type, canonical_key: c.to_key, label: c.to_label },
    metadata: safeJsonParse(c.metadata_json, {}),
    created_at: c.created_at,
  }));

  // Also include referenced node summaries if an edge points to a filtered-out/superseded node.
  const referencedCount = edges.filter((e) => !nodeMap.has(e.from_node_id) || !nodeMap.has(e.to_node_id)).length;

  return { nodes, edges, contradictions, referenced_external_edges: referencedCount };
}
