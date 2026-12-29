'use client';

import React, { useState, KeyboardEvent } from 'react';
import { Send, Mic, Sparkles, StopCircle } from 'lucide-react';

interface ChatInputProps {
  onSend: (message: string) => void;
  isStreaming: boolean;
  onStop?: () => void;
}

const SUGGESTIONS = [
  'Show sales by product line for 2024',
  'What is the inventory level of Doliprane?',
  'Top 5 margin brands across Europe',
  'Compare commercial performance Q2 vs Q3',
];

export function ChatInput({ onSend, isStreaming, onStop }: ChatInputProps) {
  const [input, setInput] = useState('');

  const handleSend = () => {
    const trimmed = input.trim();
    if (!trimmed || isStreaming) return;
    onSend(trimmed);
    setInput('');
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="w-full space-y-3">
      {/* Prompt Suggestions */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1 no-scrollbar text-xs">
        <span className="text-slate-400 flex items-center gap-1 shrink-0 text-[11px] font-semibold uppercase tracking-wider">
          <Sparkles size={12} className="text-violet-500" /> Prompts:
        </span>
        {SUGGESTIONS.map((s, idx) => (
          <button
            key={idx}
            disabled={isStreaming}
            onClick={() => onSend(s)}
            className="px-4 py-2 rounded-full bg-white border border-indigo-100 text-slate-600 hover:text-indigo-700 hover:border-indigo-300 hover:bg-indigo-50 hover:shadow-md transition-all text-sm shrink-0 disabled:opacity-40 disabled:cursor-not-allowed font-semibold shadow-sm whitespace-nowrap"
          >
            {s}
          </button>
        ))}
      </div>

      {/* Input Box */}
      <div className="relative rounded-2xl border border-slate-200 bg-white shadow-lg shadow-indigo-100/60 p-3 focus-within:border-indigo-400 focus-within:ring-2 focus-within:ring-indigo-100 transition-all">
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask a commercial, finance, or supply chain question... (e.g., 'Show sales by product')"
          rows={2}
          className="w-full bg-transparent resize-none outline-none text-base text-slate-800 placeholder-slate-400 px-2 py-1 leading-relaxed font-medium"
        />

        <div className="flex items-center justify-between pt-2 border-t border-slate-100 px-1 mt-1">
          <div className="flex items-center gap-2 text-[11px] text-slate-400">
            <span>Press <kbd className="px-1.5 py-0.5 rounded-md bg-slate-100 border border-slate-200 text-slate-500 font-mono">Enter ↵</kbd> to submit</span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              title="Voice Input (Multimodal)"
              className="p-2 rounded-xl text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 transition-colors"
            >
              <Mic size={17} />
            </button>

            {isStreaming ? (
              <button
                type="button"
                onClick={onStop}
                className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-rose-500 hover:bg-rose-400 text-white text-xs font-semibold transition-all shadow-md shadow-rose-200"
              >
                <StopCircle size={15} />
                <span>Stop</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={handleSend}
                disabled={!input.trim()}
                className="flex items-center gap-1.5 px-4 py-1.5 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 hover:from-indigo-500 hover:to-violet-500 disabled:from-slate-200 disabled:to-slate-200 disabled:text-slate-400 text-white text-xs font-semibold transition-all shadow-md shadow-indigo-200"
              >
                <Send size={14} />
                <span>Send</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
