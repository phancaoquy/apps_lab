import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';

export function newId(prefix) {
  return `${prefix}_${crypto.randomUUID().slice(0, 8)}`;
}

export function nowIso() {
  return new Date().toISOString();
}

export function safeJsonParse(raw, fallback) {
  if (raw == null || raw === '') return fallback;
  try {
    return JSON.parse(raw);
  } catch {
    return fallback;
  }
}

export function openDatabase(dataDir) {
  fs.mkdirSync(dataDir, { recursive: true });
  const dbPath = path.join(dataDir, 'slp-graph.db');
  const db = new DatabaseSync(dbPath);
  db.exec(`
    PRAGMA journal_mode = WAL;
    PRAGMA foreign_keys = ON;
    PRAGMA busy_timeout = 5000;

    CREATE TABLE IF NOT EXISTS assignments (
      id TEXT PRIMARY KEY,
      workspace_path TEXT NOT NULL DEFAULT '',
      title TEXT NOT NULL,
      objective TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ACCEPTED','PAUSED','CANCELLED')),
      pattern TEXT NOT NULL DEFAULT 'network' CHECK (pattern IN ('loop','chain','network','graph')),
      brief_revision INTEGER NOT NULL DEFAULT 1,
      require_final_review INTEGER NOT NULL DEFAULT 0,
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

    CREATE TABLE IF NOT EXISTS tasks (
      id TEXT PRIMARY KEY,
      assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
      title TEXT NOT NULL,
      disposition TEXT NOT NULL CHECK (disposition IN ('engineer','architect','reviewer','scout','lead')),
      outcome TEXT NOT NULL,
      write_scope_json TEXT NOT NULL DEFAULT '[]',
      depends_on_json TEXT NOT NULL DEFAULT '[]',
      status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','ready','in_progress','handed_back','accepted','changes_requested','blocked')),
      assigned_conversation_id TEXT,
      workspace_mode TEXT NOT NULL DEFAULT 'inherit' CHECK (workspace_mode IN ('inherit','branch','share')),
      model_tier TEXT NOT NULL DEFAULT 'inherit' CHECK (model_tier IN ('inherit','flash_lite','flash','pro')),
      attempts INTEGER NOT NULL DEFAULT 0,
      max_attempts INTEGER NOT NULL DEFAULT 3,
      settlement_json TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS handbacks (
      id TEXT PRIMARY KEY,
      assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
      task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
      disposition TEXT NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('COMPLETED','BLOCKED','REOPEN_REQUEST','DEPENDENCY_REQUEST')),
      summary TEXT NOT NULL,
      claimed_files_json TEXT NOT NULL DEFAULT '[]',
      claimed_checks_json TEXT NOT NULL DEFAULT '[]',
      assumptions_json TEXT NOT NULL DEFAULT '[]',
      risks_json TEXT NOT NULL DEFAULT '[]',
      unknowns_json TEXT NOT NULL DEFAULT '[]',
      candidate_ref TEXT,
      conversation_id TEXT,
      created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS observations (
      id TEXT PRIMARY KEY,
      assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
      task_id TEXT,
      command TEXT NOT NULL,
      exit_code INTEGER NOT NULL,
      output_excerpt TEXT NOT NULL DEFAULT '',
      git_head TEXT,
      git_diff_stat TEXT,
      source_ref TEXT,
      created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS reviews (
      id TEXT PRIMARY KEY,
      assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
      task_id TEXT,
      mandate_question TEXT NOT NULL,
      candidate_ref TEXT,
      brief_revision INTEGER NOT NULL,
      verdict TEXT NOT NULL DEFAULT 'PENDING' CHECK (verdict IN ('PENDING','APPROVE','FINDINGS','WAIVED')),
      findings_json TEXT NOT NULL DEFAULT '[]',
      waiver_authority TEXT,
      reviewer_conversation_id TEXT,
      is_stale INTEGER NOT NULL DEFAULT 0,
      stale_reason TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS graph_nodes (
      id TEXT PRIMARY KEY,
      assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
      node_type TEXT NOT NULL CHECK (node_type IN ('Entity','Claim','Source','Artifact','Run')),
      canonical_key TEXT NOT NULL,
      label TEXT NOT NULL,
      payload_json TEXT NOT NULL DEFAULT '{}',
      confidence REAL NOT NULL DEFAULT 1.0,
      version INTEGER NOT NULL DEFAULT 1,
      active INTEGER NOT NULL DEFAULT 1,
      source_node_id TEXT,
      author_role TEXT NOT NULL DEFAULT 'lead',
      conversation_id TEXT,
      created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS graph_edges (
      id TEXT PRIMARY KEY,
      assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
      from_node_id TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
      to_node_id TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
      edge_type TEXT NOT NULL CHECK (edge_type IN ('mentions','supports','contradicts','derived_from','supersedes')),
      metadata_json TEXT NOT NULL DEFAULT '{}',
      created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS media_artifacts (
      id TEXT PRIMARY KEY,
      assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
      task_id TEXT,
      ac_key TEXT,
      kind TEXT NOT NULL CHECK (kind IN ('image','video')),
      mime_type TEXT NOT NULL,
      file_path TEXT NOT NULL,
      caption TEXT NOT NULL DEFAULT '',
      sha256 TEXT NOT NULL DEFAULT '',
      byte_size INTEGER NOT NULL DEFAULT 0,
      metadata_json TEXT NOT NULL DEFAULT '{}',
      created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS manual_checks (
      id TEXT PRIMARY KEY,
      assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
      ac_key TEXT NOT NULL,
      label TEXT NOT NULL,
      verdict TEXT NOT NULL DEFAULT 'PENDING' CHECK (verdict IN ('PENDING','PASS','FAIL','SKIPPED')),
      notes TEXT NOT NULL DEFAULT '',
      reviewer TEXT NOT NULL DEFAULT 'human',
      brief_revision INTEGER NOT NULL DEFAULT 1,
      require_final_review INTEGER NOT NULL DEFAULT 0,
      updated_at TEXT NOT NULL,
      UNIQUE(assignment_id, ac_key)
    );

    CREATE TABLE IF NOT EXISTS ui_preferences (
      key TEXT PRIMARY KEY,
      value_json TEXT NOT NULL DEFAULT '{}',
      updated_at TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_tasks_assignment ON tasks(assignment_id);
    CREATE INDEX IF NOT EXISTS idx_handbacks_task ON handbacks(task_id);
    CREATE INDEX IF NOT EXISTS idx_observations_assignment ON observations(assignment_id, task_id);
    CREATE INDEX IF NOT EXISTS idx_reviews_assignment ON reviews(assignment_id, task_id);
    CREATE INDEX IF NOT EXISTS idx_nodes_lookup ON graph_nodes(assignment_id, node_type, canonical_key, active);
    CREATE INDEX IF NOT EXISTS idx_edges_assignment ON graph_edges(assignment_id, edge_type);
    CREATE INDEX IF NOT EXISTS idx_media_assignment ON media_artifacts(assignment_id, ac_key);
    CREATE INDEX IF NOT EXISTS idx_manual_checks_assignment ON manual_checks(assignment_id);
  `);
  const assignmentCols = db.prepare('PRAGMA table_info(assignments)').all();
  if (!assignmentCols.some((c) => c.name === 'require_final_review')) {
    db.exec('ALTER TABLE assignments ADD COLUMN require_final_review INTEGER NOT NULL DEFAULT 0');
  }
  return { db, dbPath };
}
