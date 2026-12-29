'use client';
import React from 'react';
import { CheckCircle, XCircle, Loader2, Clock, SkipForward } from 'lucide-react';
import type { TraceNode, NodeStatus } from '@/types';

interface ExecutionTraceProps {
  nodes: TraceNode[];
}

// FIX: 'guardrail' node never existed in the backend LangGraph (supervisor_agent.py's
// 9 nodes are security/intent/semantic/analytics/rag/guideline/operations/reviewer/
// visualization, plus summary_agent.py). It was replaced with 'operations' so the
// OperationsAgent's SSE trace events (e.g. ServiceNow incident checks) actually render
// instead of being silently dropped, and the placeholder no longer sits stuck "waiting".
const NODE_LABELS: Record<string, string> = {
  security: 'Security Gateway',
  intent: 'Intent Detection',
  semantic: 'Semantic Resolver',
  analytics: 'Analytics Agent',
  rag: 'Knowledge RAG',
  guideline: 'Guideline Engine',
  operations: 'Operations Agent',
  reviewer: 'Reviewer Agent',
  visualization: 'Visualization Agent',
  summary: 'Response Generator',
};

const NODE_ORDER = [
  'security', 'intent', 'semantic', 'analytics',
  'rag', 'guideline', 'operations', 'reviewer', 'visualization', 'summary',
];

function StatusIcon({ status }: { status: NodeStatus }) {
  switch (status) {
    case 'running':
      return <Loader2 size={14} className="animate-spin text-indigo-600" />;
    case 'success':
      return <CheckCircle size={14} className="text-emerald-600" />;
    case 'failed':
      return <XCircle size={14} className="text-red-600" />;
    case 'skipped':
      return <SkipForward size={14} className="text-slate-400" />;
    default:
      return <Clock size={14} className="text-slate-300" />;
  }
}

function statusBg(status: NodeStatus): string {
  switch (status) {
    case 'running': return 'border-l-[3px] border-l-indigo-500 border border-indigo-100 bg-indigo-50';
    case 'success': return 'border-l-[3px] border-l-emerald-500 border border-emerald-100 bg-emerald-50';
    case 'failed':  return 'border-l-[3px] border-l-red-500 border border-red-100 bg-red-50';
    case 'skipped': return 'border-l-[3px] border-l-slate-300 border border-slate-100 bg-slate-50';
    default:        return 'border border-slate-100 bg-white';
  }
}

export function ExecutionTrace({ nodes }: ExecutionTraceProps) {
  const nodeMap = new Map(nodes.map(n => [n.node, n]));

  const displayNodes: TraceNode[] = nodes.length > 0
    ? NODE_ORDER
        .map(key => nodeMap.get(key))
        .filter((n): n is TraceNode => n !== undefined)
        .concat(nodes.filter(n => !NODE_ORDER.includes(n.node))) // unknown/extra nodes appended
    : NODE_ORDER.map(key => ({
        node: key, status: 'waiting' as NodeStatus,
        timestamp: '', duration_ms: null, summary: '', error: null,
      }));

  return (
    <div className="space-y-1.5">
      <h3 className="text-xs font-bold text-slate-400 uppercase tracking-widest mb-4 flex items-center gap-2" style={{fontFamily: 'var(--font-display)'}}>
        <span className="w-2 h-2 rounded-full bg-gradient-to-br from-indigo-500 to-violet-500 inline-block" />
        AI Execution Pipeline
      </h3>
      {displayNodes.map((n, i) => {
        const label = NODE_LABELS[n.node] ?? n.node;
        const status = n.status as NodeStatus;
        return (
          <div key={n.node} className={`relative flex items-start gap-3 rounded-xl px-3 py-2.5 transition-all duration-300 shadow-sm ${statusBg(status)}`}>
            {i < displayNodes.length - 1 && (
              <div className="absolute left-[1.35rem] top-full w-px h-1.5 bg-slate-200 z-0" />
            )}
            <div className="mt-0.5 shrink-0 z-10">
              <StatusIcon status={status} />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between gap-2">
                <span className={`text-sm font-semibold ${
                  status === 'running'  ? 'text-indigo-700' :
                  status === 'success'  ? 'text-emerald-700' :
                  status === 'failed'   ? 'text-red-700' :
                  status === 'skipped'  ? 'text-slate-400' :
                                          'text-slate-500'
                }`}>
                  {label}
                </span>
                {n.duration_ms != null && (
                  <span className="text-[10px] text-slate-400 shrink-0 font-mono bg-white/70 px-1.5 py-0.5 rounded-full border border-slate-100">
                    {n.duration_ms < 1000 ? `${Math.round(n.duration_ms)}ms` : `${(n.duration_ms / 1000).toFixed(1)}s`}
                  </span>
                )}
              </div>
              {n.summary && status !== 'waiting' && (
                <p className="text-[10px] text-slate-500 mt-0.5 truncate">{n.summary}</p>
              )}
              {n.error && (
                <p className="text-[10px] text-red-500 mt-0.5 truncate">{n.error}</p>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
