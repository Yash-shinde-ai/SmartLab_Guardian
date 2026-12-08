import { useEffect, useMemo, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { ArrowRight, Bot, BrainCircuit, Check, ChevronsRight, FileText, Info, LoaderCircle, ShieldCheck, Sparkles, X } from 'lucide-react';
import { ApiClient } from '../services/api';

type Source = {
    document?: string;
    section?: string;
    chunk_id?: string;
    source_path?: string;
    content?: string;
};

type Message = {
    role: 'user' | 'assistant';
    content: string;
    sources?: Source[];
};

type AssistantStatus = {
    enabled?: boolean;
    ready?: boolean;
    documents_indexed?: number;
    chunks_indexed?: number;
    embedding_provider_configured?: boolean;
    llm_provider_configured?: boolean;
    vector_store?: { backend?: string; indexed_chunks?: number };
};

const exampleQuestions = [
    'How does the Decision Engine work?',
    'What prevents an unsafe shutdown?',
    'How does the LD2410C detect presence?',
    'What data does the workstation agent collect?',
    'What is BACKGROUND_WORK?',
    'Which SmartLab Guardian features are currently simulated?',
];

const knowledgeCategories = ['Architecture', 'Monitoring', 'Decision Engine', 'Shutdown Safety', 'Workstation Agent', 'IoT / Presence', 'Security', 'Maintenance'];

export default function AssistantPage() {
    const [status, setStatus] = useState<AssistantStatus | null>(null);
    const [messages, setMessages] = useState<Message[]>([]);
    const [input, setInput] = useState('');
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [selectedSource, setSelectedSource] = useState<Source | null>(null);
    const [loadingPhase, setLoadingPhase] = useState(0);

    const loadStatus = async () => {
        try {
            const data = await ApiClient.getAssistantStatus();
            setStatus(data);
            setError(null);
        } catch {
            setStatus(null);
        }
    };

    useEffect(() => {
        void loadStatus();
    }, []);

    useEffect(() => {
        if (!loading) {
            setLoadingPhase(0);
            return;
        }

        const interval = window.setInterval(() => {
            setLoadingPhase((current) => (current + 1) % 3);
        }, 1100);

        return () => window.clearInterval(interval);
    }, [loading]);

    const statusState = useMemo(() => {
        if (!status) {
            return { label: 'KNOWLEDGE OFFLINE', tone: 'offline', dotClass: 'assistant-status-offline' };
        }
        if (status.enabled && status.ready) {
            return { label: 'RAG ONLINE', tone: 'online', dotClass: 'assistant-status-online' };
        }
        if (status.enabled) {
            return { label: 'LIMITED MODE', tone: 'limited', dotClass: 'assistant-status-limited' };
        }
        return { label: 'KNOWLEDGE OFFLINE', tone: 'offline', dotClass: 'assistant-status-offline' };
    }, [status]);

    const latestAssistantSources = useMemo(
        () => [...messages].reverse().find((message) => message.role === 'assistant' && (message.sources?.length ?? 0) > 0)?.sources ?? [],
        [messages],
    );

    const sendMessage = async (overrideQuestion?: string) => {
        const query = (overrideQuestion ?? input).trim();
        if (!query || loading) return;

        setLoading(true);
        setError(null);
        setMessages((current) => [...current, { role: 'user', content: query }]);
        setInput('');

        try {
            const response = await ApiClient.askAssistant(query);
            const answer = typeof response?.answer === 'string' ? response.answer : 'No answer was returned by the assistant.';
            const sourceList = Array.isArray(response?.sources) ? response.sources : [];
            setMessages((current) => [...current, { role: 'assistant', content: answer, sources: sourceList }]);
            await loadStatus();
        } catch {
            setError('SmartLab Intelligence is currently unavailable. Core SmartLab Guardian monitoring remains operational.');
            setMessages((current) => [...current, { role: 'assistant', content: 'SmartLab Intelligence is currently unavailable.' }]);
        } finally {
            setLoading(false);
        }
    };

    const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
        if (event.key === 'Enter' && !event.shiftKey) {
            event.preventDefault();
            void sendMessage();
        }
    };

    const loadingMessages = ['Understanding question...', 'Searching SmartLab knowledge...', 'Grounding response...'];

    return (
        <div className="assistant-page-shell">
            <div className="assistant-page" role="main" aria-label="SmartLab Intelligence interface">
                <header className="assistant-header">
                    <div className="assistant-header-main">
                        <div className="assistant-branding">
                            <div className="assistant-brand-icon">
                                <BrainCircuit size={18} />
                            </div>
                            <div>
                                <div className="assistant-eyebrow">Maintenance & Knowledge Assistant</div>
                                <h1>SmartLab Intelligence</h1>
                            </div>
                        </div>
                        <div className="assistant-header-copy">Grounded maintenance and knowledge assistance for SmartLab Guardian</div>
                    </div>

                    <div className={`assistant-live-badge ${statusState.tone}`}>
                        <span className={`assistant-live-dot ${statusState.dotClass}`} />
                        {statusState.label}
                    </div>
                </header>

                <section className="assistant-status-row" aria-label="Knowledge status">
                    <div className="assistant-status-card">
                        <div className="assistant-card-label">AI ENGINE</div>
                        <div className="assistant-card-value">{status ? (status.ready ? 'READY' : 'LIMITED') : 'OFFLINE'}</div>
                        <div className="assistant-card-foot">{status ? (status.ready ? 'Grounded answers enabled' : 'Not fully configured') : 'Unavailable'}</div>
                    </div>

                    <div className="assistant-status-card">
                        <div className="assistant-card-label">KNOWLEDGE BASE</div>
                        <div className="assistant-card-value">{typeof status?.documents_indexed === 'number' ? String(status.documents_indexed) : 'Available'}</div>
                        <div className="assistant-card-foot">
                            {typeof status?.chunks_indexed === 'number' ? `${status.chunks_indexed} indexed chunks` : 'Documentation available'}
                        </div>
                    </div>

                    <div className="assistant-status-card security-card">
                        <div className="assistant-card-label">SECURITY</div>
                        <div className="assistant-card-value">Read Only</div>
                        <div className="assistant-card-foot">Control actions disabled</div>
                    </div>
                </section>

                <div className="assistant-surface">
                    <section className="assistant-chat-panel">
                        <div className="assistant-chat-header">
                            <div className="assistant-inline-title">
                                <Bot size={15} />
                                <span>SmartLab Intelligence</span>
                            </div>
                            <div className="assistant-header-meta">Grounded in authorized project documentation</div>
                        </div>

                        <div className="assistant-message-stream" aria-live="polite">
                            {messages.length === 0 && !loading && !error && (
                                <div className="assistant-empty-state">
                                    <div className="assistant-empty-icon">
                                        <Sparkles size={24} />
                                    </div>
                                    <h2>Ask SmartLab Intelligence</h2>
                                    <p>
                                        Explore the architecture, maintenance procedures, safety rules, monitoring system, and technical documentation of SmartLab Guardian.
                                    </p>
                                    <div className="assistant-suggestion-grid">
                                        {exampleQuestions.map((question) => (
                                            <button key={question} type="button" className="assistant-suggestion" onClick={() => void sendMessage(question)}>
                                                <span>{question}</span>
                                                <ArrowRight size={14} />
                                            </button>
                                        ))}
                                    </div>
                                </div>
                            )}

                            {messages.map((message, index) => {
                                const isUser = message.role === 'user';

                                return (
                                    <div key={`${message.role}-${index}`} className={`assistant-message-row ${isUser ? 'user' : 'assistant'}`}>
                                        {!isUser && (
                                            <div className="assistant-avatar">
                                                <Bot size={15} />
                                            </div>
                                        )}

                                        <div className={`assistant-message-card ${isUser ? 'user' : 'assistant'}`}>
                                            {!isUser && (
                                                <div className="assistant-message-meta">
                                                    <span className="assistant-meta-label">
                                                        <Bot size={12} />
                                                        SmartLab Intelligence
                                                    </span>
                                                    <span className="assistant-meta-pill">Grounded response</span>
                                                    {message.sources && message.sources.length > 0 && (
                                                        <span className="assistant-meta-pill">Based on {message.sources.length} source{message.sources.length === 1 ? '' : 's'}</span>
                                                    )}
                                                    <span className="assistant-meta-pill muted">Read-only</span>
                                                </div>
                                            )}

                                            <div className="assistant-message-content">{message.content}</div>

                                            {message.sources && message.sources.length > 0 && (
                                                <div className="assistant-source-stack">
                                                    {message.sources.map((source, sourceIndex) => (
                                                        <button
                                                            key={`${source.document ?? 'source'}-${source.chunk_id ?? sourceIndex}`}
                                                            type="button"
                                                            className="assistant-source-chip"
                                                            onClick={() => setSelectedSource(source)}
                                                        >
                                                            <span className="source-order">{sourceIndex + 1}</span>
                                                            <span className="source-copy">
                                                                <strong>{source.document || 'Document'}</strong>
                                                                <span>{source.section || 'Knowledge section'}</span>
                                                            </span>
                                                            <ChevronsRight size={14} />
                                                        </button>
                                                    ))}
                                                </div>
                                            )}
                                        </div>
                                    </div>
                                );
                            })}

                            {loading && (
                                <div className="assistant-message-row assistant">
                                    <div className="assistant-avatar">
                                        <Bot size={15} />
                                    </div>
                                    <div className="assistant-message-card assistant assistant-progress">
                                        <div className="assistant-message-meta">
                                            <span className="assistant-meta-label">
                                                <LoaderCircle size={12} className="assistant-spinner" />
                                                SmartLab Intelligence
                                            </span>
                                        </div>
                                        <div className="assistant-progress-title">{loadingMessages[loadingPhase]}</div>
                                        {loadingPhase === 2 && <div className="assistant-progress-subtitle">Still searching the knowledge base...</div>}
                                    </div>
                                </div>
                            )}
                        </div>

                        <div className="assistant-input-panel">
                            {error && (
                                <div className="assistant-error-banner" role="alert">
                                    <Info size={16} />
                                    <div>
                                        <strong>SmartLab Intelligence is currently unavailable.</strong>
                                        <span>Core SmartLab Guardian monitoring remains operational.</span>
                                    </div>
                                </div>
                            )}

                            <div className="assistant-input-row">
                                <textarea
                                    value={input}
                                    onChange={(event) => setInput(event.target.value)}
                                    onKeyDown={handleKeyDown}
                                    placeholder="Ask about SmartLab Guardian..."
                                    rows={1}
                                    aria-label="Ask SmartLab Intelligence"
                                    className="assistant-textarea"
                                />
                                <button type="button" className="assistant-send-button" onClick={() => void sendMessage()} disabled={loading || !input.trim()}>
                                    <ArrowRight size={15} />
                                </button>
                            </div>

                            <div className="assistant-input-footer">
                                <span>Answers are grounded in SmartLab Guardian knowledge.</span>
                            </div>
                        </div>
                    </section>

                    <aside className="assistant-side-panel">
                        <div className="assistant-side-header">
                            <div className="assistant-inline-title">
                                <FileText size={15} />
                                <span>Knowledge Sources</span>
                            </div>
                        </div>

                        <div className="assistant-category-row" aria-label="Knowledge categories">
                            {knowledgeCategories.map((category) => (
                                <button
                                    type="button"
                                    key={category}
                                    className="assistant-category-pill"
                                    onClick={() => setInput(`How does ${category.toLowerCase()} work in SmartLab Guardian?`)}
                                >
                                    {category}
                                </button>
                            ))}
                        </div>

                        <div className="assistant-sources-list">
                            {latestAssistantSources.length === 0 && (
                                <div className="assistant-side-empty">
                                    <ShieldCheck size={20} />
                                    <strong>Retrieved sources</strong>
                                    <span>Sources appear here after a grounded response.</span>
                                </div>
                            )}

                            {latestAssistantSources.map((source, index) => (
                                <button key={`${source.document ?? 'source'}-${source.chunk_id ?? index}`} type="button" className="assistant-source-card" onClick={() => setSelectedSource(source)}>
                                    <div className="assistant-source-number">{index + 1}</div>
                                    <div className="assistant-source-copy">
                                        <strong>{source.document || 'SmartLab Guardian document'}</strong>
                                        <span>{source.section || 'Knowledge section'}</span>
                                        {source.content && <small>{source.content}</small>}
                                    </div>
                                    <div className="assistant-source-action">VIEW SOURCE</div>
                                </button>
                            ))}
                        </div>

                        <div className="assistant-safety-box">
                            <div className="assistant-safety-header">
                                <ShieldCheck size={15} />
                                <span>AI Safety Boundary</span>
                            </div>
                            <ul>
                                <li><Check size={14} /> Knowledge and maintenance assistance</li>
                                <li><Check size={14} /> Documentation-grounded answers</li>
                                <li><Check size={14} /> Source citations</li>
                                <li><X size={14} /> No PC control</li>
                                <li><X size={14} /> No shutdown execution</li>
                                <li><X size={14} /> No policy modification</li>
                                <li><X size={14} /> No admin access changes</li>
                                <li><X size={14} /> No privileged commands</li>
                            </ul>
                        </div>
                    </aside>
                </div>
            </div>

            {selectedSource && (
                <div className="assistant-drawer-overlay" onClick={() => setSelectedSource(null)} role="presentation">
                    <aside className="assistant-drawer" onClick={(event) => event.stopPropagation()} aria-label="Source details">
                        <div className="assistant-drawer-header">
                            <div>
                                <div className="assistant-drawer-eyebrow">SOURCE DOCUMENT</div>
                                <h3>{selectedSource.document || 'SmartLab Guardian document'}</h3>
                            </div>
                            <button type="button" className="assistant-drawer-close" onClick={() => setSelectedSource(null)} aria-label="Close source details">
                                <X size={18} />
                            </button>
                        </div>

                        <div className="assistant-drawer-block">
                            <label>SECTION</label>
                            <div>{selectedSource.section || 'Knowledge section'}</div>
                        </div>

                        <div className="assistant-drawer-block">
                            <label>CHUNK</label>
                            <div>{selectedSource.chunk_id || selectedSource.source_path || 'Unavailable'}</div>
                        </div>

                        <div className="assistant-drawer-block">
                            <label>RETRIEVED KNOWLEDGE</label>
                            <div className="assistant-drawer-content">
                                {selectedSource.content || 'Source content is provided for verification.'}
                            </div>
                        </div>

                        {selectedSource.source_path && (
                            <div className="assistant-drawer-block">
                                <label>PATH</label>
                                <div>{selectedSource.source_path}</div>
                            </div>
                        )}
                    </aside>
                </div>
            )}
        </div>
    );
}
