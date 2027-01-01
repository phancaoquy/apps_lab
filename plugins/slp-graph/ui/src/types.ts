export type TabId = 'decks' | 'final-review' | 'overview' | 'board' | 'dag' | 'graph' | 'reviews';

export type ManualVerdict = 'PENDING' | 'PASS' | 'FAIL' | 'SKIPPED';

export type FinalDecision = 'APPROVE' | 'CHANGES_REQUESTED' | 'PAUSED';

export interface ManualCheckItem {
  id: string;
  assignment_id: string;
  ac_key: string;
  label: string;
  verdict: ManualVerdict;
  notes: string;
  reviewer: string;
  brief_revision: number;
  updated_at: string;
}

export interface MediaArtifactItem {
  id: string;
  assignment_id: string;
  task_id: string | null;
  ac_key: string | null;
  kind: 'image' | 'video';
  mime_type: string;
  file_path: string;
  url: string;
  caption: string;
  sha256: string;
  byte_size: number;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface HarnessAadr06Context {
  unit: string;
  task_id: string;
  commit_sha: string;
  proof_status: string;
  ui_probe_mode: string;
  security_changed: boolean;
  approve_cmd: string;
  reject_cmd: string;
  report_path: string;
}

export interface DeskModuleMeta {
  id: string;
  label: string;
  enabled: boolean;
  default_tab?: TabId;
}

export type NodeType = 'Entity' | 'Claim' | 'Source' | 'Artifact' | 'Run';

export type EdgeType =
  | 'mentions'
  | 'supports'
  | 'contradicts'
  | 'derived_from'
  | 'supersedes';

export type ObsFilter = 'all' | 'pass' | 'fail';

export type AssignmentStatus = 'ACTIVE' | 'ACCEPTED' | 'PAUSED' | 'CANCELLED';

export type AssignmentPattern = 'network' | 'chain' | 'loop' | 'graph';

export interface GraphNode {
  id: string;
  node_type: NodeType;
  canonical_key: string;
  label: string;
  payload: Record<string, unknown>;
  confidence: number;
  version: number;
  active: boolean;
  author_role: string;
  source_node_id?: string | null;
  created_at: string;
}

export interface GraphEdge {
  id: string;
  from_node_id: string;
  to_node_id: string;
  edge_type: EdgeType;
  metadata?: Record<string, unknown>;
  created_at?: string;
}

export interface GraphContradiction {
  edge_id: string;
  from: {
    id?: string;
    node_type?: NodeType;
    label: string;
    canonical_key: string;
  };
  to: {
    id?: string;
    node_type?: NodeType;
    label: string;
    canonical_key: string;
  };
  created_at?: string;
}

export interface HandoffOffer {
  from_conversation_id?: string | null;
  from_role?: string;
  reason?: string;
  recommended_next_steps?: string[];
  offered_at?: string;
}

export interface HandoffHistoryItem {
  previous_owner_conversation_id?: string | null;
  previous_owner_role?: string;
  new_owner_conversation_id?: string | null;
  new_owner_role?: string;
  reason?: string;
  from_offer?: boolean;
  resumed_at?: string;
}

export interface AssignmentSummary {
  id: string;
  title: string;
  status: string;
  pattern: string;
  brief_revision: number;
  total_tasks?: number;
  workspace_path: string;
  task_counts?: Record<string, number>;
  checks_pass?: number;
  checks_total?: number;
  reviews_approved?: number;
  reviews_total?: number;
  active_nodes?: number;
  swarm_head?: number | null;
  swarm_members?: number;
  media_count?: number;
  manual_pass?: number;
  manual_total?: number;
  require_final_review?: boolean;
  final_review_enabled?: boolean;
  updated_at?: string;
}

export interface AssignmentDetail {
  id: string;
  title: string;
  objective: string;
  status: string;
  pattern: string;
  brief_revision: number;
  require_final_review?: boolean;
  constraints: string[];
  acceptance_criteria: string[];
  unknowns: string[];
  owner_role: string;
  owner_conversation_id: string | null;
  handoff_offer?: HandoffOffer | null;
  handoff_history: HandoffHistoryItem[];
  workspace_path: string;
  created_at?: string;
  updated_at: string;
}

export interface TaskSettlement {
  decision?: string;
  reason?: string;
  candidate_ref?: string | null;
  remaining_risks?: string[];
  warnings?: string[];
  settled_at?: string;
}

export interface TaskItem {
  id: string;
  title: string;
  disposition: string;
  outcome: string;
  write_scope: string[];
  depends_on: string[];
  status: string;
  workspace_mode: string;
  model_tier: string;
  attempts: number;
  max_attempts: number;
  settlement: TaskSettlement | null;
  assigned_conversation_id?: string | null;
}

export interface HandbackItem {
  id: string;
  task_id: string;
  disposition: string;
  status: string;
  summary: string;
  candidate_ref: string | null;
  claimed_files: string[];
  claimed_checks: string[];
  assumptions?: string[];
  risks: string[];
  unknowns: string[];
  created_at: string;
}

export interface ObservationItem {
  id: string;
  task_id: string | null;
  command: string;
  exit_code: number;
  output_excerpt: string;
  git_head: string | null;
  git_diff_stat?: string | null;
  source_ref?: string | null;
  created_at: string;
}

export interface ReviewFinding {
  severity?: string;
  title?: string;
  location?: string;
  trigger?: string;
  consequence?: string;
  evidence?: string;
  counterevidence_or_unknown?: string;
}

export interface ReviewItem {
  id: string;
  task_id: string | null;
  mandate_question: string;
  candidate_ref: string | null;
  brief_revision: number;
  verdict: string;
  findings: unknown[];
  waiver_authority: string | null;
  is_stale: boolean;
  stale_reason: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface SwarmMemberSummary {
  name: string;
  role: string;
  model?: string | null;
  killed: boolean;
  wake_mode?: string | null;
  last_read_seq?: number;
}

export interface SwarmScreenshotRef {
  screenshot_path: string;
  caption: string;
}

export interface SwarmPostSummary {
  seq: number;
  agent: string;
  time: string;
  text: string;
  isDone: boolean;
  screenshots: SwarmScreenshotRef[];
}

export interface SwarmLinkSummary {
  conversation_id: string;
  title: string;
  board_head: number;
  last_imported_seq: number;
  member_count: number;
  members: SwarmMemberSummary[];
  done_count: number;
  screenshot_count: number;
  has_plan_json: boolean;
  run_node_id?: string | null;
  recent_posts?: SwarmPostSummary[];
}

export interface SnapshotActive {
  assignment: AssignmentDetail;
  tasks: TaskItem[];
  handbacks: HandbackItem[];
  observations: ObservationItem[];
  reviews: ReviewItem[];
  media?: MediaArtifactItem[];
  manual_checks?: ManualCheckItem[];
  harness_context?: HarnessAadr06Context | null;
  final_review_enabled?: boolean;
  swarm_link?: SwarmLinkSummary | null;
  graph: {
    nodes: GraphNode[];
    edges: GraphEdge[];
    contradictions: GraphContradiction[];
    referenced_external_edges?: number;
  };
}

export interface UiPreferences {
  sidebar_ws_open: Record<string, boolean>;
  sidebar_ws_expanded_all: string[];
  sidebar_collapsed: boolean;
}

export interface Snapshot {
  generated_at: string;
  web_url?: string | null;
  enabled_modules?: string[];
  ui_preferences?: UiPreferences;
  assignments: AssignmentSummary[];
  active: SnapshotActive | null;
}

export interface HostCaps {
  message: boolean;
  serverTools: boolean;
  openLinks?: boolean;
}
