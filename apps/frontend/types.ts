// apps/frontend/types/index.ts
//
// Shared TypeScript types for the Opella AI Decision Cockpit frontend.
// These mirror the backend's Pydantic response contracts (app/core/models.py)
// and the SSE event payloads emitted by app/api/chat.py so that every
// component (ChatMessage, KPISection, ChartPanel, SQLPanel, EvidencePanel,
// ExecutionTrace, GuidelinePanel, ActionCard) shares one source of truth.

// ── Chat Roles & Messages ────────────────────────────────────────────────

export type MessageRole = 'user' | 'assistant';

export interface Message {
  id: string;
  role: MessageRole;
  content: string;
  isStreaming?: boolean;
  response?: ChatResponse;
}

// ── Confidence ────────────────────────────────────────────────────────────

export type ConfidenceLabel = 'high' | 'medium' | 'low';

export interface Confidence {
  overall: number; // 0..1
  label: ConfidenceLabel;
  factors?: Record<string, number>;
}

// ── KPIs ──────────────────────────────────────────────────────────────────

export type TrendDirection = 'up' | 'down' | 'flat';

export interface KPI {
  label: string;
  value: string | number;
  unit?: string | null;
  trend?: number | null; // percentage change vs prior period
  trend_direction?: TrendDirection;
}

// ── Visualizations ────────────────────────────────────────────────────────

export type VisualizationType = 'bar' | 'line' | 'area' | 'scatter' | 'table' | 'kpi' | 'waterfall';

export interface VisualizationSpec {
  type: VisualizationType;
  title: string;
  x?: string;
  y?: string;
  data: Record<string, unknown>[];
  columns?: string[];
}

// ── SQL ───────────────────────────────────────────────────────────────────

export type SQLValidationStatus = 'valid' | 'warning' | 'invalid';

export interface SQLResult {
  sql: string;
  validation_status: SQLValidationStatus;
  tables: string[];
  assumptions: string[];
  rows_returned?: number | null;
  execution_time_ms?: number | null;
}

// ── Evidence / Sources ────────────────────────────────────────────────────

export type EvidenceSourceType = 'snowflake' | 'rag' | 'servicenow' | 'guideline' | 'semantic';

export interface EvidenceItem {
  source_type: EvidenceSourceType;
  source_name: string;
  summary: string;
  citation?: string | null;
}

// ── Guidelines (business rule evaluations from GuidelineAgent) ───────────

export type GuidelineSeverity = 'info' | 'warning' | 'violation';

export interface GuidelineItem {
  rule_id: string;
  title: string;
  description: string;
  severity: GuidelineSeverity;
  applicable: boolean;
  citation?: string | null;
}

// ── Proposed Actions (ServiceNow / human-in-the-loop operations) ─────────

export type ActionStatus = 'pending_approval' | 'approved' | 'rejected' | 'executed' | 'failed';
export type ActionType = 'create_incident' | 'request_approval' | 'other';

export interface ProposedAction {
  action_id: string;
  action_type: ActionType;
  title: string;
  description: string;
  status: ActionStatus;
  risk_level?: 'low' | 'medium' | 'high';
  target_system?: string;
  payload?: Record<string, unknown>;
  result?: Record<string, unknown> | null;
}

// ── Full Chat Response (assistant turn) ──────────────────────────────────

export interface ChatResponse {
  answer: string;
  confidence?: Confidence;
  kpis?: KPI[];
  visualizations?: VisualizationSpec[];
  sql?: SQLResult | null;
  sources?: EvidenceItem[];
  guidelines?: GuidelineItem[];
  actions?: ProposedAction[];
  adapter_note?: string | null;
}

// ── Execution Trace (SSE `trace` events) ─────────────────────────────────

export type NodeStatus = 'waiting' | 'running' | 'success' | 'failed' | 'skipped';

export type TraceNodeName =
  | 'security'
  | 'intent'
  | 'semantic'
  | 'analytics'
  | 'rag'
  | 'guideline'
  | 'operations'
  | 'reviewer'
  | 'visualization'
  | 'summary';

export interface ToolCallTrace {
  tool: string;
  input?: Record<string, unknown>;
  output?: unknown;
  duration_ms?: number | null;
}

export interface TraceNode {
  node: TraceNodeName | string;
  status: NodeStatus;
  timestamp: string;
  duration_ms: number | null;
  summary: string;
  error: string | null;
  // Rich trace fields populated by enhanced RequestTracer:
  input_summary?: string;
  decision?: string;
  tool_calls?: ToolCallTrace[];
  output_summary?: string;
}

// ── Raw SSE Event Envelopes (as emitted by /api/chat/stream) ────────────
// event: trace   -> data: TraceEventPayload
// event: response -> data: ChatResponse
// event: done    -> data: { conversation_id: string }

export interface TraceEventPayload {
  node: string;
  status: NodeStatus;
  timestamp: string;
  duration_ms?: number | null;
  summary?: string;
  error?: string | null;
  // NEW — populated by the enhanced RequestTracer or backend:
  input_summary?: string;
  decision?: string;
  tool_calls?: ToolCallTrace[];
  output_summary?: string;
}

export interface DoneEventPayload {
  conversation_id: string;
}
