'use client';
import React, { useState } from 'react';
import { AlertCircle, Check, X, Loader2, Clock, CheckCircle2, XCircle } from 'lucide-react';
import type { ProposedAction } from '@/types';

interface ActionCardProps {
  action: ProposedAction;
  onRespond: (actionId: string, approved: boolean) => Promise<void> | void;
}

const RISK_STYLE: Record<NonNullable<ProposedAction['risk_level']>, string> = {
  low: 'text-emerald-400 bg-emerald-500/10 border-emerald-500/20',
  medium: 'text-amber-400 bg-amber-500/10 border-amber-500/20',
  high: 'text-rose-400 bg-rose-500/10 border-rose-500/20',
};

function StatusBadge({ status }: { status: ProposedAction['status'] }) {
  switch (status) {
    case 'pending_approval':
      return (
        <span className="flex items-center gap-1 text-[10px] text-amber-400 bg-amber-500/10 px-2 py-0.5 rounded-full border border-amber-500/20">
          <Clock size={10} /> Awaiting approval
        </span>
      );
    case 'approved':
      return (
        <span className="flex items-center gap-1 text-[10px] text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded-full border border-emerald-500/20">
          <CheckCircle2 size={10} /> Approved
        </span>
      );
    case 'executed':
      return (
        <span className="flex items-center gap-1 text-[10px] text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded-full border border-emerald-500/20">
          <CheckCircle2 size={10} /> Executed
        </span>
      );
    case 'rejected':
      return (
        <span className="flex items-center gap-1 text-[10px] text-slate-400 bg-slate-800 px-2 py-0.5 rounded-full border border-slate-700">
          <XCircle size={10} /> Rejected
        </span>
      );
    case 'failed':
      return (
        <span className="flex items-center gap-1 text-[10px] text-rose-400 bg-rose-500/10 px-2 py-0.5 rounded-full border border-rose-500/20">
          <XCircle size={10} /> Failed
        </span>
      );
    default:
      return null;
  }
}

/**
 * Renders a proposed operational action (e.g. "Create ServiceNow incident")
 * that requires explicit human approval before execution — the frontend
 * surface for the backend's /api/chat/action/approve human-in-the-loop gate.
 */
export function ActionCard({ action, onRespond }: ActionCardProps) {
  const [busy, setBusy] = useState(false);
  const isPending = action.status === 'pending_approval';

  const handleClick = async (approved: boolean) => {
    setBusy(true);
    try {
      await onRespond(action.action_id, approved);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-lg border border-orange-500/30 bg-orange-500/5 px-3 py-3 space-y-2">
      <div className="flex items-center gap-1.5">
        <AlertCircle size={13} className="text-orange-400 shrink-0" />
        <span className="text-xs font-medium text-slate-200">{action.title}</span>
        {action.risk_level && (
          <span
            className={`text-[9px] uppercase tracking-wide px-1.5 py-0.5 rounded-full border ml-auto ${RISK_STYLE[action.risk_level]}`}
          >
            {action.risk_level} risk
          </span>
        )}
      </div>
      <p className="text-[11px] text-slate-400 leading-relaxed">{action.description}</p>
      {action.target_system && (
        <p className="text-[10px] text-slate-600">Target system: {action.target_system}</p>
      )}

      <div className="flex items-center justify-between pt-1">
        <StatusBadge status={action.status} />
        {isPending && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => handleClick(false)}
              className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium text-slate-300 bg-slate-800 hover:bg-slate-700 disabled:opacity-50 transition-colors"
            >
              <X size={11} /> Reject
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => handleClick(true)}
              className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium text-white bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 transition-colors"
            >
              {busy ? <Loader2 size={11} className="animate-spin" /> : <Check size={11} />}
              Approve
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
