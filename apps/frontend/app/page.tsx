// Target path: apps/frontend/app/page.tsx
//
// v2 changes vs previous version:
//   1. Sidebar is now tabbed: "Execution Trace" | "Knowledge Base" — this is
//      where DocumentUpload.tsx (built earlier but never placed anywhere)
//      now actually lives and is reachable.
//   2. Visual polish: animated gradient backdrop, glowing accent on the
//      active nav tab, softer card elevation, subtle entrance animations
//      on the welcome screen, nicer empty-state iconography.
'use client';
import React, { useState, useEffect, useRef } from 'react';
import { Header } from '@/components/Header';
import { ChatMessage } from '@/components/ChatMessage';
import { ChatInput } from '@/components/ChatInput';
import { ExecutionTrace } from '@/components/ExecutionTrace';
import { DocumentUpload } from '@/components/DocumentUpload';
import { useChat } from '@/hooks/useChat';
import { BarChart2, Database, ShieldCheck, Layers, Activity, BookOpen } from 'lucide-react';

type SidebarTab = 'trace' | 'knowledge';

export default function CockpitPage() {
  const [conversationId, setConversationId] = useState<string>('');
  const [activeDomain, setActiveDomain] = useState<string>('commercial');
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>('trace');
  const chatBottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setConversationId(crypto.randomUUID());
  }, []);

  const { messages, isStreaming, traceNodes, sendMessage, stopStreaming, respondToAction } =
    useChat(conversationId);

  useEffect(() => {
    chatBottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, traceNodes]);

  return (
    <div className="flex flex-col h-screen text-slate-900 overflow-hidden font-sans relative" style={{background: 'linear-gradient(135deg, #eef2ff 0%, #faf5ff 45%, #ecfdf5 100%)'}}>
      {/* Decorative mesh blobs */}
      <div className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -top-32 -left-32 w-[40rem] h-[40rem] rounded-full bg-indigo-400/20 blur-[160px]" />
        <div className="absolute top-1/4 -right-32 w-[36rem] h-[36rem] rounded-full bg-violet-400/15 blur-[160px]" />
        <div className="absolute bottom-10 left-1/4 w-[32rem] h-[32rem] rounded-full bg-emerald-300/20 blur-[140px]" />
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 w-[20rem] h-[20rem] rounded-full bg-sky-300/10 blur-[120px]" />
      </div>

      <Header activeDomain={activeDomain} onSelectDomain={setActiveDomain} />

      <div className="flex flex-1 overflow-hidden relative z-10">
        <main className="flex-1 flex flex-col h-full overflow-hidden">
          <div className="flex-1 overflow-y-auto px-4 sm:px-8 py-6 space-y-6">
            {messages.length === 0 ? (
              <div className="h-full flex flex-col items-center justify-center max-w-3xl mx-auto text-center space-y-8 py-10 animate-fade-in">
                {/* Hero icon with glow ring */}
                <div className="relative animate-float">
                  <div className="absolute inset-0 rounded-[2rem] bg-gradient-to-br from-indigo-400 to-violet-500 blur-3xl opacity-50 scale-125" />
                  <div className="relative p-6 rounded-[2rem] bg-gradient-to-br from-indigo-500 via-violet-500 to-purple-600 text-white shadow-2xl shadow-indigo-300/70">
                    <BarChart2 className="w-14 h-14" />
                  </div>
                </div>

                <div className="space-y-4">
                  <h1 className="text-4xl sm:text-5xl lg:text-6xl font-extrabold tracking-tight text-shimmer leading-[1.1]" style={{fontFamily: 'var(--font-display)'}}>
                    AI Decision Intelligence Cockpit
                  </h1>
                  <p className="text-base sm:text-lg text-slate-500 max-w-2xl mx-auto leading-relaxed font-medium">
                    Multimodal AI & data platform answering governed enterprise commercial, finance,
                    and supply chain questions through multi-agent orchestration, validated SQL, and
                    retrieval-augmented knowledge.
                  </p>
                </div>

                {/* Feature cards */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-5 w-full text-left pt-2">
                  {[
                    {
                      icon: Database,
                      gradient: 'from-indigo-500 to-blue-500',
                      cardBg: 'from-indigo-50/80 to-blue-50/60',
                      border: 'border-indigo-100',
                      title: 'Governed SQL Agent',
                      desc: 'Validated text-to-SQL against your warehouse with column-level authorization.',
                    },
                    {
                      icon: ShieldCheck,
                      gradient: 'from-emerald-500 to-teal-500',
                      cardBg: 'from-emerald-50/80 to-teal-50/60',
                      border: 'border-emerald-100',
                      title: 'Security & Privacy',
                      desc: 'Automated PII masking, prompt-injection defense, and compliance guardrails.',
                    },
                    {
                      icon: Layers,
                      gradient: 'from-violet-500 to-purple-500',
                      cardBg: 'from-violet-50/80 to-purple-50/60',
                      border: 'border-violet-100',
                      title: 'Execution Trace',
                      desc: 'Full transparency into multi-agent execution, evidence, and retrieved sources.',
                    },
                  ].map((card, i) => (
                    <div
                      key={card.title}
                      style={{ animationDelay: `${i * 80}ms` }}
                      className={`group rounded-2xl p-4 border ${card.border} bg-gradient-to-br ${card.cardBg} backdrop-blur-sm hover:shadow-xl hover:-translate-y-1 transition-all duration-300 animate-fade-in-up cursor-default`}
                    >
                      <div className={`inline-flex p-3 rounded-2xl bg-gradient-to-br ${card.gradient} mb-4 shadow-lg group-hover:scale-110 transition-transform duration-300`}>
                        <card.icon className="w-5 h-5 text-white" />
                      </div>
                      <h3 className="text-sm font-bold text-slate-800 mb-1.5" style={{fontFamily: 'var(--font-display)'}}>{card.title}</h3>
                      <p className="text-xs text-slate-500 leading-relaxed">{card.desc}</p>
                    </div>
                  ))}
                </div>

                {/* Suggested prompts hint */}
                <p className="text-sm text-slate-400 pt-1 font-medium">
                  Try a prompt below or type your own business question
                </p>
              </div>
            ) : (
              <>
                {messages.map((msg) => (
                  <ChatMessage key={msg.id} message={msg} onRespondToAction={respondToAction} />
                ))}
                <div ref={chatBottomRef} />
              </>
            )}
          </div>

          {/* Input bar */}
          <div className="p-4 sm:px-8 border-t border-white/60 bg-white/70 backdrop-blur shadow-[0_-4px_24px_rgba(99,102,241,0.10)]">
            <div className="max-w-4xl mx-auto">
              <ChatInput onSend={sendMessage} isStreaming={isStreaming} onStop={stopStreaming} />
            </div>
          </div>
        </main>

        {/* Sidebar */}
        <aside className="w-80 lg:w-96 border-l border-indigo-100/60 bg-white/80 backdrop-blur flex flex-col hidden md:flex shadow-[-6px_0_32px_rgba(99,102,241,0.08)]">
          {/* Tab switcher */}
          <div className="flex border-b border-indigo-100/60 shrink-0 bg-white/95">
            <button
              onClick={() => setSidebarTab('trace')}
              className={`flex-1 flex items-center justify-center gap-1.5 py-3 text-xs font-semibold transition-colors relative ${
                sidebarTab === 'trace' ? 'text-indigo-600' : 'text-slate-400 hover:text-slate-600'
              }`}
            >
              <Activity size={13} /> Execution Trace
              {sidebarTab === 'trace' && (
                <span className="absolute bottom-0 left-0 right-0 h-0.5 bg-gradient-to-r from-indigo-500 to-violet-500 rounded-full" />
              )}
            </button>
            <button
              onClick={() => setSidebarTab('knowledge')}
              className={`flex-1 flex items-center justify-center gap-1.5 py-3 text-xs font-semibold transition-colors relative ${
                sidebarTab === 'knowledge' ? 'text-indigo-600' : 'text-slate-400 hover:text-slate-600'
              }`}
            >
              <BookOpen size={13} /> Knowledge Base
              {sidebarTab === 'knowledge' && (
                <span className="absolute bottom-0 left-0 right-0 h-0.5 bg-gradient-to-r from-indigo-500 to-violet-500 rounded-full" />
              )}
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-4">
            {sidebarTab === 'trace' ? (
              <ExecutionTrace nodes={traceNodes} />
            ) : (
              <DocumentUpload />
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
