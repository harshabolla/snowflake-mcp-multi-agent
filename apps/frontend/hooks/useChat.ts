// apps/frontend/hooks/useChat.ts
//
// Chat hook: sends a message to the backend's SSE endpoint
// (POST /api/chat/stream) and incrementally updates:
//   - messages:   full conversation (user + assistant turns)
//   - traceNodes: live multi-agent execution trace (ExecutionTrace.tsx)
//   - isStreaming: whether a response is currently being generated
//
// Why fetch + manual SSE parsing instead of EventSource:
//   EventSource only supports GET requests with no custom body, but our
//   backend's /api/chat/stream is a POST carrying { message, conversation_id }.
//   We therefore read the response body as a stream and parse the
//   "event: ...\ndata: ...\n\n" frames ourselves. This also lets us support
//   aborting mid-stream via AbortController (the Stop button).
'use client';

import { useCallback, useRef, useState } from 'react';
import type { ChatResponse, Message, TraceNode, TraceEventPayload, ToolCallTrace } from '@/types';

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

function uid(): string {
  return typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

interface SSEFrame {
  event: string;
  data: string;
}

/**
 * Incrementally parses Server-Sent Events frames out of a raw text buffer.
 * SSE frames are separated by a blank line ("\n\n") and each frame has
 * one or more "event: X" / "data: Y" lines. Returns parsed frames plus
 * the remaining (incomplete) buffer tail to carry over to the next chunk.
 */
function parseSSEChunk(buffer: string): { frames: SSEFrame[]; rest: string } {
  const frames: SSEFrame[] = [];
  const parts = buffer.split('\n\n');
  // Last part may be incomplete (no trailing blank line yet) — keep it.
  const rest = parts.pop() ?? '';

  for (const part of parts) {
    if (!part.trim()) continue;
    let event = 'message';
    const dataLines: string[] = [];
    for (const line of part.split('\n')) {
      if (line.startsWith('event:')) {
        event = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length > 0) {
      frames.push({ event, data: dataLines.join('\n') });
    }
  }
  return { frames, rest };
}

export function useChat(conversationId: string) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [traceNodes, setTraceNodes] = useState<TraceNode[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);

  const abortRef = useRef<AbortController | null>(null);

  const stopStreaming = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
  }, []);

  const sendMessage = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || isStreaming) return;

      const userMessage: Message = { id: uid(), role: 'user', content: trimmed };
      const assistantId = uid();
      const assistantPlaceholder: Message = {
        id: assistantId,
        role: 'assistant',
        content: '',
        isStreaming: true,
      };

      setMessages((prev) => [...prev, userMessage, assistantPlaceholder]);
      setTraceNodes([]);
      setIsStreaming(true);

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        const res = await fetch(`${API_BASE}/api/chat/stream`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            message: trimmed,
            conversation_id: conversationId,
          }),
          signal: controller.signal,
        });

        if (!res.ok || !res.body) {
          throw new Error(`Chat request failed: ${res.status} ${res.statusText}`);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let answerText = '';
        let finalResponse: ChatResponse | undefined;

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const { frames, rest } = parseSSEChunk(buffer);
          buffer = rest;

          for (const frame of frames) {
            if (frame.event === 'trace') {
              try {
                const payload: TraceEventPayload = JSON.parse(frame.data);
                setTraceNodes((prev) => {
                  const next = prev.filter((n) => n.node !== payload.node);
                  next.push({
                    node: payload.node,
                    status: payload.status,
                    timestamp: payload.timestamp,
                    duration_ms: payload.duration_ms ?? null,
                    summary: payload.summary ?? '',
                    error: payload.error ?? null,
                    // NEW:
                    input_summary: payload.input_summary,
                    decision: payload.decision,
                    tool_calls: payload.tool_calls,
                    output_summary: payload.output_summary,
                  });
                  return next;
                });
              } catch {
                // ignore malformed trace frame
              }
            } else if (frame.event === 'response') {
              try {
                finalResponse = JSON.parse(frame.data) as ChatResponse;
                answerText = finalResponse.answer ?? '';
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantId
                      ? { ...m, content: answerText, response: finalResponse, isStreaming: false }
                      : m
                  )
                );
              } catch {
                // ignore malformed response frame
              }
            } else if (frame.event === 'response.delta') {
              // Optional incremental text streaming, if backend emits deltas.
              answerText += frame.data;
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantId ? { ...m, content: answerText } : m))
              );
            } else if (frame.event === 'done') {
              // Stream finished — ensure the placeholder is no longer marked streaming.
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantId ? { ...m, isStreaming: false } : m))
              );
            }
          }
        }
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    isStreaming: false,
                    content:
                      m.content ||
                      '⚠️ Something went wrong reaching the Opella backend. Please try again.',
                  }
                : m
            )
          );
        }
      } finally {
        setIsStreaming(false);
        abortRef.current = null;
      }
    },
    [conversationId, isStreaming]
  );

  /** Approve or reject a proposed human-in-the-loop action (e.g. ServiceNow incident). */
  const respondToAction = useCallback(
    async (actionId: string, approved: boolean, messageId: string) => {
      try {
        const res = await fetch(`${API_BASE}/api/chat/action/approve`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action_id: actionId, approved }),
        });
        const result = await res.json().catch(() => ({}));

        setMessages((prev) =>
          prev.map((m) => {
            if (m.id !== messageId || !m.response?.actions) return m;
            return {
              ...m,
              response: {
                ...m.response,
                actions: m.response.actions.map((a) =>
                  a.action_id === actionId
                    ? {
                        ...a,
                        status: approved ? (result.status ?? 'approved') : 'rejected',
                        result: result.result ?? a.result,
                      }
                    : a
                ),
              },
            };
          })
        );
      } catch {
        // Surface failure inline on the specific action card rather than globally.
        setMessages((prev) =>
          prev.map((m) => {
            if (m.id !== messageId || !m.response?.actions) return m;
            return {
              ...m,
              response: {
                ...m.response,
                actions: m.response.actions.map((a) =>
                  a.action_id === actionId ? { ...a, status: 'failed' } : a
                ),
              },
            };
          })
        );
      }
    },
    []
  );

  return { messages, isStreaming, traceNodes, sendMessage, stopStreaming, respondToAction };
}
