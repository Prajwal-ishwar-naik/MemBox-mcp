import { useEffect, useRef, useState } from 'react';
import {
  Brain,
  ChevronDown,
  ChevronUp,
  Loader2,
  MessageSquare,
  Plus,
  Send,
  Sparkles,
  Trash2,
  X,
  Zap,
} from 'lucide-react';
import { api } from './api';

const STORAGE_SESSIONS_KEY = 'membox_chat_sessions_v1';
const STORAGE_ACTIVE_KEY = 'membox_chat_active_id_v1';

function createNewSession() {
  const id =
    typeof crypto !== 'undefined' && crypto.randomUUID
      ? crypto.randomUUID()
      : `chat-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const now = new Date().toISOString();
  return {
    id,
    title: 'New Chat',
    createdAt: now,
    updatedAt: now,
    messages: [],
  };
}

function loadStoredSessions() {
  try {
    const raw = localStorage.getItem(STORAGE_SESSIONS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && parsed.length > 0) {
        return parsed;
      }
    }
  } catch {
    // Ignore corrupted localStorage
  }
  return [createNewSession()];
}

function MemoryBadge({ meta }) {
  const [open, setOpen] = useState(false);
  if (!meta) return null;

  const counts = meta.counts || {};
  const totalRecalled =
    (counts.factual || 0) +
    (counts.stm || 0) +
    (counts.episodic || 0) +
    (counts.semantic || 0);

  if (!meta.cache_hit && totalRecalled === 0) return null;

  return (
    <div className="mt-2">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs transition-colors ${
          meta.cache_hit
            ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20'
            : 'border-zinc-700 bg-zinc-800/70 text-zinc-300 hover:bg-zinc-800'
        }`}
      >
        {meta.cache_hit ? (
          <>
            <Zap className="h-3 w-3" />
            <span>Tier 0 Cache Hit</span>
          </>
        ) : (
          <>
            <Brain className="h-3 w-3 text-indigo-400" />
            <span>
              Recalled {totalRecalled} {totalRecalled === 1 ? 'memory' : 'memories'}
            </span>
          </>
        )}
        {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
      </button>

      {open && meta.recalled && (
        <div className="mt-2 space-y-2 rounded-xl border border-zinc-800 bg-zinc-900/90 p-3 text-xs text-zinc-300">
          {['factual', 'stm', 'episodic', 'semantic'].map((tier) => {
            const items = meta.recalled[tier] || [];
            if (!items.length) return null;
            return (
              <div key={tier}>
                <div className="mb-1 font-medium uppercase tracking-wider text-zinc-400">
                  {tier} ({items.length})
                </div>
                <ul className="space-y-1 text-zinc-300">
                  {items.map((item, idx) => (
                    <li
                      key={idx}
                      className="rounded-lg bg-zinc-950/70 px-2.5 py-1.5 font-mono text-[11px] text-zinc-300"
                    >
                      {typeof item === 'string'
                        ? item
                        : item.content ||
                          (item.key ? `${item.key}: ${item.value ?? ''}` : null) ||
                          (item.subject
                            ? `${item.subject} → ${item.relation} → ${item.object || item.obj}`
                            : JSON.stringify(item))}
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default function App() {
  const [sessions, setSessions] = useState(() => loadStoredSessions());
  const [activeSessionId, setActiveSessionId] = useState(() => {
    const savedId = localStorage.getItem(STORAGE_ACTIVE_KEY);
    const initial = loadStoredSessions();
    if (savedId && initial.some((s) => s.id === savedId)) {
      return savedId;
    }
    return initial[0].id;
  });
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');

  const bottomRef = useRef(null);
  const userId = 'default';

  const activeSession = sessions.find((s) => s.id === activeSessionId) || sessions[0];
  const messages = activeSession?.messages || [];

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_SESSIONS_KEY, JSON.stringify(sessions));
    } catch {
      // Ignore storage quota errors
    }
  }, [sessions]);

  useEffect(() => {
    if (activeSessionId) {
      localStorage.setItem(STORAGE_ACTIVE_KEY, activeSessionId);
    }
  }, [activeSessionId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, sending]);

  function handleNewChat() {
    setError('');
    const created = createNewSession();
    setSessions((prev) => [created, ...prev]);
    setActiveSessionId(created.id);
  }

  function handleDeleteSession(e, sessionId) {
    e.stopPropagation();
    setError('');
    const remaining = sessions.filter((s) => s.id !== sessionId);
    if (remaining.length === 0) {
      const fresh = createNewSession();
      setSessions([fresh]);
      setActiveSessionId(fresh.id);
      return;
    }
    setSessions(remaining);
    if (activeSessionId === sessionId) {
      setActiveSessionId(remaining[0].id);
    }
  }

  async function handleSend(e) {
    e?.preventDefault();
    const text = input.trim();
    if (!text || sending || !activeSession) return;

    setError('');
    setInput('');
    setSending(true);

    const targetId = activeSession.id;
    const priorMessages = activeSession.messages || [];
    const userMsg = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: text,
      createdAt: new Date().toISOString(),
    };

    const nextTitle =
      activeSession.title === 'New Chat'
        ? text.slice(0, 48) + (text.length > 48 ? '...' : '')
        : activeSession.title;

    setSessions((prev) =>
      prev.map((s) =>
        s.id === targetId
          ? {
              ...s,
              title: nextTitle,
              updatedAt: new Date().toISOString(),
              messages: [...s.messages, userMsg],
            }
          : s
      )
    );

    try {
      const res = await api.sendMessage({
        sessionId: targetId,
        message: text,
        history: priorMessages,
        userId,
      });

      const assistantMsg = {
        id: `assistant-${Date.now()}`,
        role: 'assistant',
        content: res.reply,
        memory_meta: res.memory,
        createdAt: new Date().toISOString(),
      };

      setSessions((prev) =>
        prev
          .map((s) =>
            s.id === targetId
              ? {
                  ...s,
                  updatedAt: new Date().toISOString(),
                  messages: [...s.messages, assistantMsg],
                }
              : s
          )
          .sort((a, b) => (b.updatedAt || '').localeCompare(a.updatedAt || ''))
      );
    } catch (err) {
      setSessions((prev) =>
        prev.map((s) =>
          s.id === targetId
            ? {
                ...s,
                messages: s.messages.filter((m) => m.id !== userMsg.id),
              }
            : s
        )
      );
      setInput(text);
      setError(err.message);
    } finally {
      setSending(false);
    }
  }

  function handleKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  }

  return (
    <div className="flex h-screen bg-zinc-950 text-zinc-100">
      {/* Sidebar */}
      <aside className="flex w-72 shrink-0 flex-col border-r border-zinc-800/80 bg-zinc-900/50">
        <div className="flex items-center justify-between border-b border-zinc-800/80 px-4 py-3.5">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-600/20 text-indigo-400">
              <Brain className="h-4 w-4" />
            </div>
            <span className="text-sm font-semibold tracking-tight">MemBox Chat</span>
          </div>
          <button
            type="button"
            onClick={handleNewChat}
            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700/80 bg-zinc-800/70 px-2.5 py-1 text-xs font-medium text-zinc-200 transition-colors hover:bg-zinc-800"
          >
            <Plus className="h-3.5 w-3.5" />
            New
          </button>
        </div>

        {/* Session List */}
        <div className="flex-1 space-y-1 overflow-y-auto p-2">
          {sessions.map((s) => {
            const active = s.id === activeSession?.id;
            return (
              <div
                key={s.id}
                onClick={() => setActiveSessionId(s.id)}
                className={`group flex cursor-pointer items-center justify-between rounded-xl px-3 py-2 text-sm transition-colors ${
                  active
                    ? 'bg-zinc-800 text-zinc-100'
                    : 'text-zinc-400 hover:bg-zinc-800/50 hover:text-zinc-200'
                }`}
              >
                <div className="flex min-w-0 items-center gap-2">
                  <MessageSquare className="h-3.5 w-3.5 shrink-0 opacity-60" />
                  <span className="truncate">{s.title}</span>
                </div>
                <button
                  type="button"
                  onClick={(e) => handleDeleteSession(e, s.id)}
                  title="Delete chat"
                  className="rounded-md p-1 text-zinc-500 opacity-0 transition-opacity hover:bg-zinc-700 hover:text-red-400 group-hover:opacity-100"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      </aside>

      {/* Main Chat Pane */}
      <main className="flex min-w-0 flex-1 flex-col">
        {/* Header */}
        <header className="flex items-center border-b border-zinc-800/80 px-6 py-3.5">
          <h1 className="truncate text-sm font-medium text-zinc-200">
            {activeSession?.title || 'New Chat'}
          </h1>
        </header>

        {/* Error Banner */}
        {error && (
          <div className="mx-6 mt-4 flex items-center justify-between rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-xs text-red-300">
            <span>{error}</span>
            <button type="button" onClick={() => setError('')} className="ml-4 hover:text-red-100">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* Messages */}
        <div className="flex-1 overflow-y-auto px-6 py-6">
          <div className="mx-auto max-w-3xl space-y-6">
            {messages.length === 0 && !sending && (
              <div className="flex flex-col items-center justify-center py-24 text-center">
                <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl border border-zinc-800 bg-zinc-900 text-indigo-400">
                  <Sparkles className="h-6 w-6" />
                </div>
                <h2 className="text-base font-medium text-zinc-200">
                  Persistent Memory AI Chat
                </h2>
                <p className="mt-1 max-w-sm text-xs text-zinc-500">
                  Powered by <code className="text-zinc-300">membox-mcp</code>. Conversations are
                  automatically indexed into episodic memory and recalled across sessions.
                </p>
              </div>
            )}

            {messages.map((msg) => {
              const isUser = msg.role === 'user';
              return (
                <div
                  key={msg.id}
                  className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}
                >
                  <div className={`max-w-[82%] ${isUser ? 'items-end' : 'items-start'}`}>
                    <div
                      className={`whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
                        isUser
                          ? 'bg-indigo-600 text-white'
                          : 'border border-zinc-800 bg-zinc-900 text-zinc-100'
                      }`}
                    >
                      {msg.content}
                    </div>
                    {!isUser && <MemoryBadge meta={msg.memory_meta} />}
                  </div>
                </div>
              );
            })}

            {sending && (
              <div className="flex justify-start">
                <div className="inline-flex items-center gap-2 rounded-2xl border border-zinc-800 bg-zinc-900 px-4 py-2.5 text-xs text-zinc-400">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-400" />
                  <span>Recalling memory & thinking…</span>
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        </div>

        {/* Composer */}
        <div className="border-t border-zinc-800/80 px-6 py-4">
          <form onSubmit={handleSend} className="mx-auto flex max-w-3xl items-end gap-2">
            <textarea
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Message MemBox AI…"
              className="max-h-40 flex-1 resize-none rounded-2xl border border-zinc-800 bg-zinc-900 px-4 py-3 text-sm text-zinc-100 placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-indigo-600 text-white transition-colors hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Send className="h-4 w-4" />
            </button>
          </form>
        </div>
      </main>
    </div>
  );
}
