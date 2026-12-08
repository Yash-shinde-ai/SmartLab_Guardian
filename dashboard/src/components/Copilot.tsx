import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { ArrowRight, Check, KeyRound, Power, Send, ShieldCheck, X } from 'lucide-react';
import { ApiClient } from '../services/api';
import type { CopilotAction } from '../services/api';
import { useSession } from '../services/session';

type Message = { role: 'user' | 'assistant'; content: string; actions?: CopilotAction[]; source?: string };

const suggestions = [
  'Which workstations are offline?',
  'Any security alerts right now?',
  'Which PCs are under heavy load?',
  'How do I block a website?',
  'Keep a PC on for a render',
];

const STORAGE_KEY = 'copilot-conversation';

export default function Copilot({ onClose }: { onClose: () => void }) {
  const session = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const [messages, setMessages] = useState<Message[]>(() => {
    try { return JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? '[]'); } catch { return []; }
  });
  const [draft, setDraft] = useState(() => {
    const stored = sessionStorage.getItem('copilot-draft') ?? '';
    sessionStorage.removeItem('copilot-draft');
    return stored;
  });
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<Record<string, string>>({});
  const body = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(messages.slice(-20)));
    body.current?.scrollTo?.({ top: body.current.scrollHeight, behavior: 'smooth' });
  }, [messages, busy]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  async function ask(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    const history: Message[] = [...messages, { role: 'user', content: question }];
    setMessages(history);
    setDraft('');
    setBusy(true);
    try {
      const reply = await ApiClient.assistantChat(
        history.slice(-10).map(({ role, content }) => ({ role, content: content.slice(0, 2000) })), location.pathname,
      );
      setMessages(current => [...current, { role: 'assistant', content: reply.reply, actions: reply.actions, source: reply.source }]);
    } catch (cause) {
      setMessages(current => [...current, { role: 'assistant', content: cause instanceof Error ? `I couldn't reach the server: ${cause.message}` : 'I could not reach the server.' }]);
    } finally {
      setBusy(false);
    }
  }

  async function run(action: CopilotAction, key: string) {
    try {
      if (action.type === 'navigate' && action.path) {
        navigate(action.path);
        setDone(state => ({ ...state, [key]: 'Opened' }));
        return;
      }
      if (!action.device_id) return;
      if (action.type === 'create_override') {
        if (!window.confirm(`Keep ${action.device_id} switched on for ${action.minutes} minutes?`)) return;
        await ApiClient.createOverride(action.device_id, {
          reason: action.reason ?? 'Requested through Lab Copilot',
          expires_at: new Date(Date.now() + (action.minutes ?? 60) * 60000).toISOString(),
        });
      } else if (action.type === 'cancel_shutdown') {
        if (!window.confirm(`Cancel the pending shutdown on ${action.device_id}?`)) return;
        await ApiClient.cancelShutdown(action.device_id, action.reason ?? 'Cancelled through Lab Copilot');
      }
      setDone(state => ({ ...state, [key]: 'Done' }));
    } catch (cause) {
      setDone(state => ({ ...state, [key]: cause instanceof Error ? cause.message : 'Failed' }));
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void ask(draft);
  }

  const icon = (type: CopilotAction['type']) => type === 'create_override' ? <KeyRound size={14} /> : type === 'cancel_shutdown' ? <Power size={14} /> : <ArrowRight size={14} />;

  return (
    <aside className="sg-copilot" role="dialog" aria-label="AI Lab Copilot">
      <header className="sg-copilot-head">
        <div className="sg-brand-mark"><ShieldCheck size={18} /></div>
        <div style={{ flex: 1 }}>
          <h2>Lab Copilot</h2>
          <p>Answers from your labs' live data · actions need your confirmation</p>
        </div>
        <button type="button" className="sg-icon-btn" aria-label="Close Copilot" onClick={onClose}><X size={18} /></button>
      </header>
      <div className="sg-copilot-body" ref={body} aria-live="polite">
        {!messages.length && (
          <>
            <div className="sg-msg assistant">
              Hi {session.username}! I can check workstation status, explain alerts, find pages, and prepare actions like keeping a PC on. What do you need?
            </div>
            <div className="sg-chips">
              {suggestions.map(text => <button key={text} type="button" className="sg-chip" onClick={() => void ask(text)}>{text}</button>)}
            </div>
          </>
        )}
        {messages.map((message, index) => (
          <div key={index} className={`sg-msg ${message.role}`}>
            {message.content}
            {message.actions && message.actions.length > 0 && (
              <div className="sg-msg-actions">
                {message.actions.map((action, actionIndex) => {
                  const key = `${index}:${actionIndex}`;
                  return (
                    <button key={key} type="button" className={`sg-btn sm${action.type === 'navigate' ? '' : ' primary'}`} disabled={Boolean(done[key])} onClick={() => void run(action, key)}>
                      {done[key] ? <Check size={14} /> : icon(action.type)} {done[key] ?? action.label}
                    </button>
                  );
                })}
              </div>
            )}
            {message.source && <small>{message.source === 'gemini' ? 'Gemini · your lab data' : 'Built-in guidance'}</small>}
          </div>
        ))}
        {busy && <div className="sg-msg assistant"><span className="sg-typing" aria-label="Copilot is thinking"><i /><i /><i /></span></div>}
      </div>
      <form className="sg-copilot-input" onSubmit={submit}>
        <input ref={input} value={draft} maxLength={2000} placeholder="Ask about your labs…" aria-label="Message Lab Copilot" onChange={event => setDraft(event.target.value)} />
        <button type="submit" className="sg-btn primary icon" style={{ width: 44, height: 44 }} disabled={busy || !draft.trim()} aria-label="Send"><Send size={18} /></button>
      </form>
    </aside>
  );
}
