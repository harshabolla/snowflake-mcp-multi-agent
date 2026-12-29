'use client';

import React from 'react';
import { Activity, ShieldCheck, Database, Layers, Sparkles } from 'lucide-react';

interface HeaderProps {
  activeDomain?: string;
  onSelectDomain?: (domain: string) => void;
}

export function Header({ activeDomain = 'commercial', onSelectDomain }: HeaderProps) {
  const domains = [
    { id: 'commercial', label: 'Commercial & Sales' },
    { id: 'finance', label: 'Finance & P&L' },
    { id: 'supply_chain', label: 'Supply Chain & Inventory' },
  ];

  return (
    <header className="border-b border-slate-200 bg-white/90 backdrop-blur px-6 py-3 flex items-center justify-between sticky top-0 z-30 shadow-sm">
      <div className="flex items-center gap-4">
        <div className="flex items-center gap-2.5">
          {/* Logo */}
          <div className="h-9 w-9 rounded-xl bg-gradient-to-tr from-indigo-600 via-violet-500 to-purple-500 flex items-center justify-center shadow-md shadow-indigo-200">
            <Sparkles className="w-5 h-5 text-white" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-extrabold text-lg text-slate-900 tracking-tight" style={{fontFamily: 'var(--font-display)'}}>OPELLA</span>
              <span className="text-xs px-2.5 py-0.5 rounded-full font-bold bg-indigo-50 text-indigo-600 border border-indigo-100">
                AI Cockpit
              </span>
            </div>
            <p className="text-[11px] text-slate-400 font-medium leading-tight">
              Enterprise Conversational Analytics & Decision Intelligence
            </p>
          </div>
        </div>

        {/* Domain selector tabs */}
        <div className="hidden md:flex items-center gap-1 ml-6 bg-slate-100 p-1 rounded-xl border border-slate-200">
          {domains.map((d) => (
            <button
              key={d.id}
              onClick={() => onSelectDomain?.(d.id)}
              className={`px-4 py-1.5 text-sm rounded-lg font-semibold transition-all duration-200 ${
                activeDomain === d.id
                  ? 'bg-white text-indigo-600 shadow-sm border border-indigo-100'
                  : 'text-slate-500 hover:text-slate-700 hover:bg-white/60'
              }`}
            >
              {d.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex items-center gap-2">
        {/* Warehouse Status */}
        <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold bg-indigo-50 border border-indigo-100 text-indigo-700">
          <Database size={12} className="text-indigo-500" />
          <span>Local DuckDB</span>
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
        </div>

        {/* Guardrail Status */}
        <div className="hidden sm:flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold bg-emerald-50 border border-emerald-100 text-emerald-700">
          <ShieldCheck size={12} className="text-emerald-500" />
          <span>Guardrails Active</span>
        </div>
      </div>
    </header>
  );
}
