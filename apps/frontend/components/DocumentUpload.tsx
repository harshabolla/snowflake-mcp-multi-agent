// Target path: apps/frontend/components/DocumentUpload.tsx
//
// Frontend surface for RAG document ingestion. Until now, documents could
// only enter the knowledge base via a backend CLI command — business users
// had no way to upload a policy/guideline document themselves. This
// component calls the new POST /api/documents/upload endpoint.
'use client';
import React, { useState, useRef } from 'react';
import { UploadCloud, FileText, CheckCircle2, XCircle, Loader2, Trash2 } from 'lucide-react';

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

interface DocumentSummary {
  document_id: string;
  document_name: string;
  domain: string;
  product?: string | null;
  version: string;
  status: string;
  chunk_count: number;
  ingested_at?: string | null;
}

type UploadState = 'idle' | 'uploading' | 'success' | 'error';

const DOMAINS = ['commercial', 'finance', 'supply_chain', 'general'];

export function DocumentUpload() {
  const [file, setFile] = useState<File | null>(null);
  const [domain, setDomain] = useState('commercial');
  const [product, setProduct] = useState('');
  const [state, setState] = useState<UploadState>('idle');
  const [message, setMessage] = useState('');
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  const loadDocuments = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/documents`);
      if (res.ok) setDocuments(await res.json());
    } catch {
      // non-fatal; list just stays empty/stale
    }
  };

  React.useEffect(() => {
    loadDocuments();
  }, []);

  const handleUpload = async () => {
    if (!file) return;
    setState('uploading');
    setMessage('');

    const formData = new FormData();
    formData.append('file', file);
    formData.append('domain', domain);
    if (product.trim()) formData.append('product', product.trim());

    try {
      const res = await fetch(`${API_BASE}/api/documents/upload`, {
        method: 'POST',
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data?.detail ?? 'Upload failed.');
      }
      setState('success');
      setMessage(data.message ?? `Ingested ${data.chunks_created} chunks.`);
      setFile(null);
      if (inputRef.current) inputRef.current.value = '';
      loadDocuments();
    } catch (err) {
      setState('error');
      setMessage(err instanceof Error ? err.message : 'Upload failed.');
    }
  };

  const handleDelete = async (documentId: string) => {
    try {
      await fetch(`${API_BASE}/api/documents/${encodeURIComponent(documentId)}`, {
        method: 'DELETE',
      });
      loadDocuments();
    } catch {
      // non-fatal
    }
  };

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/40 p-4 space-y-3">
        <div className="flex items-center gap-2 text-slate-300">
          <UploadCloud size={16} className="text-indigo-400" />
          <span className="text-xs font-semibold uppercase tracking-wider">
            Upload Knowledge Document
          </span>
        </div>

        <input
          ref={inputRef}
          type="file"
          accept=".md,.txt,.pdf"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          className="block w-full text-xs text-slate-400 file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-medium file:bg-indigo-600 file:text-white hover:file:bg-indigo-500 cursor-pointer"
        />

        <div className="flex gap-2">
          <select
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            className="flex-1 text-xs bg-slate-800 border border-slate-700 rounded-lg px-2 py-1.5 text-slate-200"
          >
            {DOMAINS.map((d) => (
              <option key={d} value={d}>{d}</option>
            ))}
          </select>
          <input
            type="text"
            placeholder="Product (optional)"
            value={product}
            onChange={(e) => setProduct(e.target.value)}
            className="flex-1 text-xs bg-slate-800 border border-slate-700 rounded-lg px-2 py-1.5 text-slate-200 placeholder:text-slate-500"
          />
        </div>

        <button
          type="button"
          disabled={!file || state === 'uploading'}
          onClick={handleUpload}
          className="w-full flex items-center justify-center gap-1.5 py-2 rounded-lg text-xs font-medium text-white bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
        >
          {state === 'uploading' ? (
            <>
              <Loader2 size={13} className="animate-spin" /> Embedding & Ingesting...
            </>
          ) : (
            <>
              <UploadCloud size={13} /> Ingest Document
            </>
          )}
        </button>

        {state === 'success' && (
          <div className="flex items-center gap-1.5 text-[11px] text-emerald-400">
            <CheckCircle2 size={12} /> {message}
          </div>
        )}
        {state === 'error' && (
          <div className="flex items-center gap-1.5 text-[11px] text-rose-400">
            <XCircle size={12} /> {message}
          </div>
        )}
      </div>

      {documents.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
            Knowledge Base ({documents.length})
          </h4>
          {documents.map((doc) => (
            <div
              key={doc.document_id}
              className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-slate-900/60 border border-slate-800 text-[11px]"
            >
              <div className="flex items-center gap-1.5 min-w-0">
                <FileText size={12} className="text-slate-500 shrink-0" />
                <span className="text-slate-300 truncate">{doc.document_name}</span>
                <span className="text-slate-600 shrink-0">· {doc.chunk_count} chunks</span>
              </div>
              <button
                type="button"
                onClick={() => handleDelete(doc.document_id)}
                className="text-slate-600 hover:text-rose-400 shrink-0"
              >
                <Trash2 size={12} />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
