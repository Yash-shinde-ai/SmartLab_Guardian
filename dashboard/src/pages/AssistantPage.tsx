import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent, MouseEvent } from 'react';
import {
  ArrowRight,
  Check,
  FileText,
  History,
  KeyRound,
  Menu,
  MessageSquarePlus,
  Pencil,
  Power,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  X,
} from 'lucide-react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import MarkdownText from '../components/MarkdownText';
import './CopilotPage.css';
import {
  ApiClient,
  ApiError,
  type CopilotAction,
  type CopilotConversationSummary,
  type CopilotMessageItem,
  type CopilotSource,
} from '../services/api';
import { useSession } from '../services/session';

const SUGGESTIONS = [
  'How many PCs are online?',
  'Which workstations are offline?',
  'Any security alerts right now?',
  'Which PCs are under heavy load?',
  'How do I block a website?',
  'Keep a PC on for a render',
  'Which labs are currently active?',
  'How does the Decision Engine work?',
];

function activeConversationStorageKey(): string {
  const adminId = ApiClient.getAdminId() || 'default';
  return `smartlab-copilot-active:${adminId}`;
}

function formatTimestamp(value?: string | null): string {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function sourceFooterText(source?: string | null): string {
  if (source === 'gemini') return 'Gemini · your lab data';
  if (source === 'rag') return 'Documentation guidance';
  return 'Built-in guidance';
}

export default function AssistantPage() {
  const session = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();

  const [statusReady, setStatusReady] = useState<boolean | null>(null);
  const [conversations, setConversations] = useState<CopilotConversationSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historySearch, setHistorySearch] = useState('');
  const [historyDrawerOpen, setHistoryDrawerOpen] = useState(false);

  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [activeTitle, setActiveTitle] = useState('New Conversation');
  const [messages, setMessages] = useState<CopilotMessageItem[]>([]);
  const [conversationLoading, setConversationLoading] = useState(false);

  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');
  const [renameBusy, setRenameBusy] = useState(false);

  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [pendingUserText, setPendingUserText] = useState<string | null>(null);
  const [sendError, setSendError] = useState<string | null>(null);

  const [done, setDone] = useState<Record<string, string>>({});
  const [actionBusyKey, setActionBusyKey] = useState<string | null>(null);
  const [selectedSource, setSelectedSource] = useState<CopilotSource | null>(null);

  const bodyRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const initializedRef = useRef(false);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  useEffect(() => {
    const queryDraft = searchParams.get('q');
    const storedDraft = sessionStorage.getItem('copilot-draft');
    const prefill = queryDraft || storedDraft;
    if (prefill) {
      setDraft(prefill);
      sessionStorage.removeItem('copilot-draft');
      if (queryDraft) {
        const next = new URLSearchParams(searchParams);
        next.delete('q');
        setSearchParams(next, { replace: true });
      }
    }
  }, [searchParams, setSearchParams]);

  useEffect(() => {
    if (bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
    }
  }, [messages, pendingUserText, busy]);

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (selectedSource) setSelectedSource(null);
        else if (historyDrawerOpen) setHistoryDrawerOpen(false);
        else if (renamingId) setRenamingId(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [selectedSource, historyDrawerOpen, renamingId]);

  const loadStatus = useCallback(async () => {
    try {
      const data = await ApiClient.getAssistantStatus();
      setStatusReady(Boolean(data?.enabled));
    } catch {
      setStatusReady(false);
    }
  }, []);

  const openConversation = useCallback(async (conversationId: string) => {
    setConversationLoading(true);
    setSendError(null);
    setDone({});
    try {
      const detail = await ApiClient.getCopilotConversation(conversationId);
      setActiveConversationId(detail.conversation_id);
      setActiveTitle(detail.title);
      setMessages(detail.messages || []);
      sessionStorage.setItem(activeConversationStorageKey(), detail.conversation_id);
      setHistoryDrawerOpen(false);
    } catch (cause) {
      setHistoryError(
        cause instanceof ApiError ? cause.message : 'Unable to open the selected conversation.',
      );
    } finally {
      setConversationLoading(false);
    }
  }, []);

  const loadConversations = useCallback(
    async (query: string, attemptReopen = false) => {
      setHistoryLoading(true);
      setHistoryError(null);
      try {
        const list = await ApiClient.listCopilotConversations(query);
        setConversations(list);
        if (attemptReopen && !initializedRef.current) {
          initializedRef.current = true;
          const savedId = sessionStorage.getItem(activeConversationStorageKey());
          if (savedId && list.some((item) => item.conversation_id === savedId)) {
            await openConversation(savedId);
          }
        }
      } catch (cause) {
        setHistoryError(
          cause instanceof Error ? cause.message : 'Unable to load conversation history.',
        );
      } finally {
        setHistoryLoading(false);
      }
    },
    [openConversation],
  );

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadConversations(historySearch, !initializedRef.current);
    }, historySearch ? 180 : 0);
    return () => window.clearTimeout(timer);
  }, [historySearch, loadConversations]);

  function startNewChat() {
    setActiveConversationId(null);
    setActiveTitle('New Conversation');
    setMessages([]);
    setPendingUserText(null);
    setSendError(null);
    setDone({});
    setSelectedSource(null);
    sessionStorage.removeItem(activeConversationStorageKey());
    setHistoryDrawerOpen(false);
    inputRef.current?.focus();
  }

  async function ask(text: string) {
    const question = text.trim();
    if (!question || busy) return;

    setBusy(true);
    setSendError(null);
    setPendingUserText(question);
    setDraft('');

    try {
      const turn = await ApiClient.sendCopilotTurn({
        conversation_id: activeConversationId,
        message: question,
        page: location.pathname,
      });

      const returnedConvId = turn.conversation_id;
      const userMsg: CopilotMessageItem = turn.user_message ?? {
        message_id: `u-${Date.now()}`,
        conversation_id: returnedConvId || 'local',
        sequence_index: messages.length,
        role: 'user',
        content: question,
        source: null,
        actions: [],
        sources: [],
        created_at: new Date().toISOString(),
      };
      const assistantContent = turn.reply || turn.answer || '';
      const assistantMsg: CopilotMessageItem = turn.assistant_message ?? {
        message_id: `a-${Date.now()}`,
        conversation_id: returnedConvId || 'local',
        sequence_index: messages.length + 1,
        role: 'assistant',
        content: assistantContent,
        source: turn.source || 'built-in',
        actions: turn.actions || [],
        sources: turn.sources || [],
        created_at: new Date().toISOString(),
      };

      setPendingUserText(null);
      setMessages((current) => [...current, userMsg, assistantMsg]);

      if (returnedConvId) {
        setActiveConversationId(returnedConvId);
        setActiveTitle(turn.conversation_title || activeTitle);
        sessionStorage.setItem(activeConversationStorageKey(), returnedConvId);
        void loadConversations(historySearch, false);
      }
    } catch (cause) {
      setPendingUserText(null);
      setDraft(question);
      setSendError(
        cause instanceof Error
          ? `I couldn't reach the server: ${cause.message}`
          : 'I could not reach the server.',
      );
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void ask(draft);
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      void ask(draft);
    }
  }

  function beginRename(conv: CopilotConversationSummary, event: MouseEvent) {
    event.stopPropagation();
    setRenamingId(conv.conversation_id);
    setRenameDraft(conv.title);
  }

  async function saveRename(conversationId: string, event?: FormEvent) {
    if (event) event.preventDefault();
    const trimmed = renameDraft.trim();
    if (!trimmed || renameBusy) return;
    setRenameBusy(true);
    try {
      const updated = await ApiClient.renameCopilotConversation(conversationId, trimmed);
      setConversations((prev) =>
        prev.map((item) =>
          item.conversation_id === conversationId ? { ...item, title: updated.title } : item,
        ),
      );
      if (activeConversationId === conversationId) {
        setActiveTitle(updated.title);
      }
      setRenamingId(null);
    } catch (cause) {
      setHistoryError(cause instanceof Error ? cause.message : 'Unable to rename conversation.');
    } finally {
      setRenameBusy(false);
    }
  }

  async function removeConversation(conv: CopilotConversationSummary, event: MouseEvent) {
    event.stopPropagation();
    if (
      !window.confirm(
        `Delete "${conv.title}" from your saved Copilot history? This cannot be undone.`,
      )
    ) {
      return;
    }
    try {
      await ApiClient.deleteCopilotConversation(conv.conversation_id);
      setConversations((prev) =>
        prev.filter((item) => item.conversation_id !== conv.conversation_id),
      );
      if (activeConversationId === conv.conversation_id) {
        startNewChat();
      }
    } catch (cause) {
      setHistoryError(cause instanceof Error ? cause.message : 'Unable to delete conversation.');
    }
  }

  async function runAction(action: CopilotAction, key: string) {
    try {
      if (action.type === 'navigate' && action.path) {
        navigate(action.path);
        setDone((state) => ({ ...state, [key]: 'Opened' }));
        return;
      }
      if (!action.device_id) return;

      setActionBusyKey(key);
      if (action.type === 'create_override') {
        const minutes = Math.min(Math.max(action.minutes ?? 60, 1), 1440);
        if (!window.confirm(`Keep ${action.device_id} switched on for ${minutes} minutes?`)) {
          return;
        }
        await ApiClient.createOverride(action.device_id, {
          reason: action.reason ?? 'Requested through Lab Copilot',
          expires_at: new Date(Date.now() + minutes * 60_000).toISOString(),
        });
      } else if (action.type === 'cancel_shutdown') {
        if (!window.confirm(`Cancel the pending shutdown on ${action.device_id}?`)) {
          return;
        }
        await ApiClient.cancelShutdown(
          action.device_id,
          action.reason ?? 'Cancelled through Lab Copilot',
        );
      }
      setDone((state) => ({ ...state, [key]: 'Done' }));
    } catch (cause) {
      setDone((state) => ({
        ...state,
        [key]: cause instanceof Error ? cause.message : 'Failed',
      }));
    } finally {
      setActionBusyKey(null);
    }
  }

  const iconForAction = (type: CopilotAction['type']) =>
    type === 'create_override' ? (
      <KeyRound size={14} />
    ) : type === 'cancel_shutdown' ? (
      <Power size={14} />
    ) : (
      <ArrowRight size={14} />
    );

  return (
    <div className="sg-copilot-page-shell">
      <section className="sg-copilot-page" aria-label="AI Lab Copilot">
        <div className="sg-copilot-layout">
          {/* Persistent Conversation History Sidebar (Liquid Glass Light Rail) */}
          <aside
            className={`sg-copilot-history ${historyDrawerOpen ? 'is-mobile-open' : ''}`}
            aria-label="Conversation history"
          >
            <div className="sg-copilot-history-top">
              <button type="button" className="sg-btn primary sm sg-new-chat" onClick={startNewChat}>
                <MessageSquarePlus size={15} />
                <span>New Chat</span>
              </button>
              <button
                type="button"
                className="sg-icon-btn sg-history-close"
                aria-label="Close conversation history"
                onClick={() => setHistoryDrawerOpen(false)}
              >
                <X size={16} />
              </button>
            </div>

            <div className="sg-copilot-search-box">
              <Search size={14} className="sg-copilot-search-icon" aria-hidden="true" />
              <input
                type="search"
                value={historySearch}
                onChange={(e) => setHistorySearch(e.target.value)}
                placeholder="Search conversations…"
                aria-label="Search conversations"
              />
            </div>

            {historyError && (
              <div className="sg-copilot-history-error" role="alert">
                <ShieldAlert size={14} />
                <span>{historyError}</span>
                <button
                  type="button"
                  className="sg-btn sm"
                  onClick={() => void loadConversations(historySearch, false)}
                >
                  <RefreshCw size={12} /> Retry
                </button>
              </div>
            )}

            <div className="sg-copilot-history-list">
              {historyLoading ? (
                <div className="sg-copilot-history-empty">Loading saved conversations…</div>
              ) : conversations.length === 0 ? (
                <div className="sg-copilot-history-empty">
                  {historySearch.trim()
                    ? 'No conversations match your search.'
                    : 'No saved conversations yet. Ask a question to start a thread.'}
                </div>
              ) : (
                conversations.map((conv) => {
                  const isActive = conv.conversation_id === activeConversationId;
                  const isRenaming = renamingId === conv.conversation_id;

                  return (
                    <div
                      key={conv.conversation_id}
                      className={`sg-copilot-conv-row ${isActive ? 'is-active' : ''}`}
                    >
                      {isRenaming ? (
                        <form
                          className="sg-copilot-rename-form"
                          onSubmit={(e) => void saveRename(conv.conversation_id, e)}
                        >
                          <input
                            type="text"
                            value={renameDraft}
                            onChange={(e) => setRenameDraft(e.target.value)}
                            maxLength={200}
                            aria-label="Rename conversation title"
                            autoFocus
                            onKeyDown={(e) => {
                              if (e.key === 'Escape') setRenamingId(null);
                            }}
                          />
                          <button
                            type="submit"
                            className="sg-icon-btn"
                            aria-label="Save conversation name"
                            disabled={renameBusy || !renameDraft.trim()}
                          >
                            <Check size={14} />
                          </button>
                          <button
                            type="button"
                            className="sg-icon-btn"
                            aria-label="Cancel rename"
                            onClick={() => setRenamingId(null)}
                          >
                            <X size={14} />
                          </button>
                        </form>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="sg-copilot-conv-btn"
                            aria-current={isActive ? 'true' : undefined}
                            onClick={() => void openConversation(conv.conversation_id)}
                          >
                            <span className="sg-copilot-conv-title">{conv.title}</span>
                            <span className="sg-copilot-conv-meta">
                              <span>
                                {conv.message_count} {conv.message_count === 1 ? 'msg' : 'msgs'}
                              </span>
                              {conv.updated_at && <span>{formatTimestamp(conv.updated_at)}</span>}
                            </span>
                          </button>
                          <div className="sg-copilot-conv-actions">
                            <button
                              type="button"
                              className="sg-icon-btn"
                              aria-label={`Rename ${conv.title}`}
                              onClick={(e) => beginRename(conv, e)}
                            >
                              <Pencil size={13} />
                            </button>
                            <button
                              type="button"
                              className="sg-icon-btn danger"
                              aria-label={`Delete ${conv.title}`}
                              onClick={(e) => void removeConversation(conv, e)}
                            >
                              <Trash2 size={13} />
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </aside>

          {/* Main Restored Original Lab Copilot Workspace */}
          <div className="sg-copilot-main-pane">
            <header className="sg-copilot-head">
              <div className="sg-brand-mark" aria-hidden="true">
                <ShieldCheck size={18} />
              </div>
              <div className="sg-copilot-head-copy">
                <h1>Lab Copilot</h1>
                <p>Answers from your labs&apos; live data · actions need your confirmation</p>
              </div>
              <div className="sg-copilot-head-tools">
                <button
                  type="button"
                  className="sg-btn sm sg-history-toggle-btn"
                  aria-expanded={historyDrawerOpen}
                  aria-label="Toggle conversation history"
                  onClick={() => setHistoryDrawerOpen((open) => !open)}
                >
                  <Menu size={15} />
                  <span>History ({conversations.length})</span>
                </button>
                <span
                  className={`sg-live-pill ${
                    statusReady === true ? 'live' : statusReady === false ? 'stale' : 'polling'
                  }`}
                >
                  <i />
                  {statusReady === true
                    ? 'Live'
                    : statusReady === false
                    ? 'Limited'
                    : 'Connecting'}
                </span>
                {activeConversationId && (
                  <span className="sg-copilot-thread-tag" title={activeTitle}>
                    <History size={12} />
                    <span>{activeTitle}</span>
                  </span>
                )}
              </div>
            </header>

            <div className="sg-copilot-body" ref={bodyRef} aria-live="polite">
              {conversationLoading ? (
                <div className="sg-msg assistant">
                  <span className="sg-typing" aria-label="Loading conversation">
                    <i />
                    <i />
                    <i />
                  </span>
                </div>
              ) : !messages.length && !pendingUserText ? (
                <>
                  <div className="sg-msg assistant">
                    Hi {session.username || 'there'}! I can check workstation status, explain
                    alerts, find pages, and prepare actions like keeping a PC on. What do you need?
                  </div>
                  <div className="sg-chips">
                    {SUGGESTIONS.map((text) => (
                      <button
                        key={text}
                        type="button"
                        className="sg-chip"
                        onClick={() => void ask(text)}
                      >
                        {text}
                      </button>
                    ))}
                  </div>
                </>
              ) : (
                <>
                  {messages.map((message, index) => {
                    const isUser = message.role === 'user';
                    const hasSources = !isUser && message.sources && message.sources.length > 0;
                    return (
                      <div key={message.message_id || index} className={`sg-msg ${message.role}`}>
                        {isUser ? (
                          <div className="sg-msg-plain">{message.content}</div>
                        ) : (
                          <div className="sg-copilot-md">
                            <MarkdownText content={message.content} />
                          </div>
                        )}

                        {!isUser && message.actions && message.actions.length > 0 && (
                          <div className="sg-msg-actions">
                            {message.actions.map((action, actionIndex) => {
                              const key = `${message.message_id || index}:${actionIndex}`;
                              const completedLabel = done[key];
                              const isBusy = actionBusyKey === key;
                              return (
                                <button
                                  key={key}
                                  type="button"
                                  className={`sg-btn sm${
                                    action.type === 'navigate' ? '' : ' primary'
                                  }`}
                                  disabled={Boolean(completedLabel) || isBusy}
                                  onClick={() => void runAction(action, key)}
                                >
                                  {completedLabel ? <Check size={14} /> : iconForAction(action.type)}{' '}
                                  {isBusy ? 'Running…' : completedLabel ?? action.label}
                                </button>
                              );
                            })}
                          </div>
                        )}

                        {hasSources && (
                          <div className="sg-source-chips">
                            {message.sources.map((src, sIdx) => (
                              <button
                                key={`${message.message_id}-src-${sIdx}`}
                                type="button"
                                className="sg-chip sg-source-chip"
                                onClick={() => setSelectedSource(src)}
                              >
                                <FileText size={12} />
                                <span>
                                  {src.file || src.workstation_id || 'Reference'}
                                  {src.section ? ` · ${src.section}` : ''}
                                </span>
                              </button>
                            ))}
                          </div>
                        )}

                        {(!isUser || message.created_at) && (
                          <small>
                            {!isUser ? sourceFooterText(message.source) : 'You'}
                            {message.created_at ? ` · ${formatTimestamp(message.created_at)}` : ''}
                          </small>
                        )}
                      </div>
                    );
                  })}

                  {pendingUserText && (
                    <div className="sg-msg user">
                      <div className="sg-msg-plain">{pendingUserText}</div>
                    </div>
                  )}

                  {busy && (
                    <div className="sg-msg assistant">
                      <span className="sg-typing" aria-label="Copilot is thinking">
                        <i />
                        <i />
                        <i />
                      </span>
                    </div>
                  )}
                </>
              )}
            </div>

            {sendError && (
              <div className="sg-copilot-send-error" role="alert">
                <span>{sendError}</span>
                <button
                  type="button"
                  className="sg-btn sm"
                  onClick={() => void ask(draft)}
                  disabled={!draft.trim() || busy}
                >
                  <RefreshCw size={12} /> Retry
                </button>
              </div>
            )}

            <form className="sg-copilot-input" onSubmit={submit}>
              <textarea
                ref={inputRef}
                value={draft}
                rows={1}
                maxLength={2000}
                placeholder="Ask about your labs…"
                aria-label="Message Lab Copilot"
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={handleComposerKeyDown}
                disabled={busy}
              />
              <button
                type="submit"
                className="sg-btn primary icon"
                style={{ width: 44, height: 44 }}
                disabled={busy || !draft.trim()}
                aria-label="Send"
              >
                <Send size={18} />
              </button>
            </form>
          </div>
        </div>
      </section>

      {selectedSource && (
        <div
          className="sg-source-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Source evidence"
          onClick={() => setSelectedSource(null)}
        >
          <div className="sg-source-modal" onClick={(e) => e.stopPropagation()}>
            <header className="sg-copilot-head">
              <div style={{ flex: 1, minWidth: 0 }}>
                <h2>{selectedSource.file || selectedSource.workstation_id || 'Source'}</h2>
                {selectedSource.section && <p>{selectedSource.section}</p>}
              </div>
              <button
                type="button"
                className="sg-icon-btn"
                aria-label="Close source details"
                onClick={() => setSelectedSource(null)}
              >
                <X size={18} />
              </button>
            </header>
            <div className="sg-source-modal-body">
              {selectedSource.status && (
                <p className="sg-source-status">
                  Status: <strong>{selectedSource.status}</strong>
                  {selectedSource.issue_type ? ` · ${selectedSource.issue_type}` : ''}
                </p>
              )}
              <div className="sg-source-snippet">{selectedSource.snippet}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
