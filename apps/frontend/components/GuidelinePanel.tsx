'use client';
import React from 'react';
import { BookOpen, AlertTriangle, Info, ShieldAlert } from 'lucide-react';
import type { GuidelineItem } from '@/types';

interface GuidelinePanelProps {
  guidelines: GuidelineItem[];
}

const SEVERITY_STYLE: Record<GuidelineItem['severity'], string> = {
  info: 'border-slate-700/40 bg-slate-900/40 text-slate-300',
  warning: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
  violation: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
};

const SEVERITY_ICON: Record<GuidelineItem['severity'], React.ReactNode> = {
  info: <Info size={12} />,
  warning: <AlertTriangle size={12} />,
  violation: <ShieldAlert size={12} />,
};

export function GuidelinePanel({ guidelines }: GuidelinePanelProps) {
  if (!guidelines || guidelines.length === 0) return null;

  const applicable = guidelines.filter((g) => g.applicable);
  if (applicable.length === 0) return null;

  return (
    <div className="space-y-2">
      <h3 className="text-xs font-semibold text-slate-400 uppercase tracking-wider flex items-center gap-1.5">
        <BookOpen size={12} className="text-emerald-400" />
        Applicable Guidelines
      </h3>
      <div className="space-y-2">
        {applicable.map((g) => (
          <div
            key={g.rule_id}
            className={`rounded-lg border px-3 py-2.5 ${SEVERITY_STYLE[g.severity]}`}
          >
            <div className="flex items-center gap-1.5 mb-1">
              {SEVERITY_ICON[g.severity]}
              <span className="text-[11px] font-medium">{g.title}</span>
              <span className="text-[9px] uppercase tracking-wide opacity-70 ml-auto">
                {g.severity}
              </span>
            </div>
            <p className="text-[11px] opacity-90 leading-relaxed">{g.description}</p>
            {g.citation && (
              <p className="text-[10px] opacity-60 mt-1 italic">{g.citation}</p>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
