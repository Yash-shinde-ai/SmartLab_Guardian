import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Navigate, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AssistantPage from './AssistantPage';
import type {
  CopilotConversationDetail,
  CopilotConversationSummary,
  CopilotMessageItem,
} from '../services/api';

type MockRecord = CopilotConversationDetail;

function createCopilotServerMock(options?: { failNextChat?: boolean }) {
  const store = new Map<string, MockRecord>();
  let failOnce = Boolean(options?.failNextChat);

  const seed = (conv: MockRecord) => {
    store.set(conv.conversation_id, conv);
  };

  const toSummary = (conv: MockRecord): CopilotConversationSummary => ({
    conversation_id: conv.conversation_id,
    title: conv.title,
    created_at: conv.created_at,
    updated_at: conv.updated_at,
    message_count: conv.messages.length,
    last_message_preview: conv.messages.at(-1)?.content.slice(0, 140) ?? null,
  });

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const rawUrl = String(input);
    const url = new URL(rawUrl, 'http://localhost');
    const path = url.pathname;
    const method = (init?.method || 'GET').toUpperCase();
    const json = (data: unknown, status = 200) =>
      new Response(JSON.stringify(data), {
        status,
        headers: { 'Content-Type': 'application/json' },
      });

    if (path === '/api/v1/assistant/status') {
      return json({
        enabled: true,
        ready: true,
        documents_indexed: 12,
        chunks_indexed: 48,
        embedding_provider_configured: false,
        llm_provider_configured: false,
        provider_status: 'available',
        vector_store: 'SimpleVectorStore',
      });
    }

    if (path === '/api/v1/assistant/conversations' && method === 'GET') {
      const needle = (url.searchParams.get('q') || '').trim().toLowerCase();
      const items = Array.from(store.values())
        .filter((conv) => {
          if (!needle) return true;
          return (
            conv.title.toLowerCase().includes(needle) ||
            conv.messages.some((m) => m.content.toLowerCase().includes(needle))
          );
        })
        .map(toSummary);
      return json(items);
    }

    if (path.startsWith('/api/v1/assistant/conversations/') && method === 'GET') {
      const id = decodeURIComponent(path.replace('/api/v1/assistant/conversations/', ''));
      const conv = store.get(id);
      if (!conv) return json({ detail: 'Conversation not found' }, 404);
      return json(conv);
    }

    if (path.startsWith('/api/v1/assistant/conversations/') && method === 'PATCH') {
      const id = decodeURIComponent(path.replace('/api/v1/assistant/conversations/', ''));
      const conv = store.get(id);
      if (!conv) return json({ detail: 'Conversation not found' }, 404);
      const body = JSON.parse(String(init?.body || '{}'));
      const title = String(body.title || '').trim();
      if (!title) return json({ detail: 'Conversation title must not be empty' }, 422);
      conv.title = title;
      conv.updated_at = '2026-12-09T10:15:00Z';
      return json(conv);
    }

    if (path.startsWith('/api/v1/assistant/conversations/') && method === 'DELETE') {
      const id = decodeURIComponent(path.replace('/api/v1/assistant/conversations/', ''));
      if (!store.has(id)) return json({ detail: 'Conversation not found' }, 404);
      store.delete(id);
      return json({ deleted: true, conversation_id: id });
    }

    if (path === '/api/v1/assistant/chat' && method === 'POST') {
      if (failOnce) {
        failOnce = false;
        return json({ detail: 'Temporary backend interruption' }, 503);
      }

      const body = JSON.parse(String(init?.body || '{}'));
      const message = String(body.message || '').trim();
      const requestedId = body.conversation_id ? String(body.conversation_id) : null;
      const convId = requestedId || `conv-${store.size + 1}`;
      let conv = store.get(convId);
      if (!conv) {
        conv = {
          conversation_id: convId,
          title: message.slice(0, 60),
          created_at: '2026-12-09T10:00:00Z',
          updated_at: '2026-12-09T10:00:00Z',
          message_count: 0,
          messages: [],
        };
        store.set(convId, conv);
      }

      const nextSeq = conv.messages.length;
      const userMsg: CopilotMessageItem = {
        message_id: `${convId}-u-${nextSeq}`,
        conversation_id: convId,
        sequence_index: nextSeq,
        role: 'user',
        content: message,
        source: null,
        actions: [],
        sources: [],
        created_at: '2026-12-09T10:01:00Z',
      };

      const lower = message.toLowerCase();
      let reply = 'Default live response.';
      let source: string = 'built-in';
      let actions: CopilotMessageItem['actions'] = [];
      let sources: CopilotMessageItem['sources'] = [];

      if (lower.includes('offline') && conv.messages.some((m) => m.content.toLowerCase().includes('online'))) {
        reply = '### Live Fleet Follow-Up\n- **Offline (1):** `PC-02` in Lab B';
      } else if (lower.includes('online')) {
        reply =
          '### Live Fleet Status\n1 of 2 workstations are online right now.\n- **Online:** `PC-01` (Lab A)\n- **Offline (1):** `PC-02`';
        actions = [{ type: 'navigate', label: 'Open Workstations', path: '/computers' }];
      } else if (lower.includes('decision engine')) {
        reply =
          '### Decision Engine\nEvaluates **telemetry freshness**, active **lab schedules**, and `WorkstationOverride` rules before queueing shutdowns.';
        source = 'rag';
        sources = [
          {
            source_type: 'doc',
            file: 'architecture.md',
            section: 'Decision Engine',
            snippet: 'The Decision Engine evaluates telemetry freshness and active overrides.',
          },
        ];
      } else if (lower.includes('keep pc-01 on')) {
        reply = '### Override Proposal\nPrepared a 60-minute override on `PC-01`.';
        actions = [
          {
            type: 'create_override',
            label: 'Keep PC-01 on (60m)',
            device_id: 'PC-01',
            minutes: 60,
            reason: 'Exam session',
          },
        ];
      }

      const assistantMsg: CopilotMessageItem = {
        message_id: `${convId}-a-${nextSeq + 1}`,
        conversation_id: convId,
        sequence_index: nextSeq + 1,
        role: 'assistant',
        content: reply,
        source,
        actions,
        sources,
        created_at: '2026-12-09T10:01:02Z',
      };

      conv.messages.push(userMsg, assistantMsg);
      conv.message_count = conv.messages.length;
      conv.updated_at = assistantMsg.created_at;

      return json({
        conversation_id: conv.conversation_id,
        conversation_title: conv.title,
        user_message: userMsg,
        assistant_message: assistantMsg,
        reply,
        answer: reply,
        actions,
        sources,
        source,
        retrieval: { top_k: 5 },
      });
    }

    if (path === '/api/v1/devices/PC-01/overrides' && method === 'POST') {
      return json({ override_id: 'ov-1', device_id: 'PC-01', active: true }, 201);
    }

    return json({ detail: `Unhandled ${method} ${path}` }, 404);
  });

  vi.stubGlobal('fetch', fetchMock);
  return { fetchMock, store, seed };
}

function renderCopilot(initialPath = '/copilot') {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route path="/copilot" element={<AssistantPage />} />
        <Route path="/assistant" element={<Navigate to="/copilot" replace />} />
        <Route path="/computers" element={<div>Workstations Destination</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('Unified SmartLab Copilot', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    window.localStorage.setItem('access_token', 'test-token');
    window.localStorage.setItem('admin_id', 'admin-1');
    window.localStorage.setItem('role', 'LAB_ADMIN');
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('redirects /assistant, renders Markdown cleanly, separates conversations, and persists across reload', async () => {
    createCopilotServerMock();
    const view = renderCopilot('/assistant');

    expect(await screen.findByRole('heading', { level: 1, name: 'Lab Copilot' })).toBeInTheDocument();

    // Ask live status question
    const composer = screen.getByRole('textbox', { name: 'Message Lab Copilot' });
    await userEvent.type(composer, 'Which PCs are online?{Enter}');

    // Markdown heading & code formatting rendered as HTML elements instead of raw ### / `...`
    const heading = await screen.findByRole('heading', { level: 4, name: 'Live Fleet Status' });
    expect(heading).toBeInTheDocument();
    expect(screen.getByText('PC-01')).toBeInTheDocument();

    // Follow-up in same conversation maintains context
    await userEvent.type(composer, 'And offline?{Enter}');
    expect(await screen.findByRole('heading', { level: 4, name: 'Live Fleet Follow-Up' })).toBeInTheDocument();
    expect(screen.getAllByText('PC-02').length).toBeGreaterThanOrEqual(2);

    // Start New Chat creates separate conversation without mixing messages
    await userEvent.click(screen.getByRole('button', { name: 'New Chat' }));
    expect(screen.queryByRole('heading', { level: 4, name: 'Live Fleet Status' })).not.toBeInTheDocument();

    await userEvent.type(
      screen.getByRole('textbox', { name: 'Message Lab Copilot' }),
      'How does the Decision Engine work?{Enter}',
    );
    expect(await screen.findByRole('heading', { level: 4, name: 'Decision Engine' })).toBeInTheDocument();

    // Source citation opens evidence drawer
    await userEvent.click(screen.getByRole('button', { name: /architecture\.md/i }));
    const drawer = await screen.findByRole('dialog', { name: 'Source evidence' });
    expect(within(drawer).getByText(/evaluates telemetry freshness/i)).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole('button', { name: 'Close source details' }));

    // Simulate page refresh -> active conversation (Decision Engine) automatically restores
    view.unmount();
    renderCopilot('/copilot');
    expect(await screen.findByRole('heading', { level: 4, name: 'Decision Engine' })).toBeInTheDocument();

    // Switch back to the first conversation from history sidebar -> original turns intact
    const sidebar = screen.getByRole('complementary', { name: 'Conversation history' });
    await userEvent.click(within(sidebar).getByText('Which PCs are online?'));
    expect(await screen.findByRole('heading', { level: 4, name: 'Live Fleet Status' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 4, name: 'Live Fleet Follow-Up' })).toBeInTheDocument();
  });

  it('supports searching, renaming, deleting history, confirmable actions, and draft recovery on API failure', async () => {
    const mock = createCopilotServerMock({ failNextChat: true });
    mock.seed({
      conversation_id: 'conv-seed',
      title: 'Lab A Status Check',
      created_at: '2026-12-09T09:00:00Z',
      updated_at: '2026-12-09T09:00:00Z',
      message_count: 2,
      messages: [
        {
          message_id: 'm1',
          conversation_id: 'conv-seed',
          sequence_index: 0,
          role: 'user',
          content: 'Check status',
          source: null,
          actions: [],
          sources: [],
          created_at: '2026-12-09T09:00:00Z',
        },
        {
          message_id: 'm2',
          conversation_id: 'conv-seed',
          sequence_index: 1,
          role: 'assistant',
          content: 'All systems nominal.',
          source: 'built-in',
          actions: [],
          sources: [],
          created_at: '2026-12-09T09:00:02Z',
        },
      ],
    });

    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderCopilot('/copilot');

    expect(await screen.findByText('Lab A Status Check')).toBeInTheDocument();

    // Mobile history toggle updates aria-expanded
    const historyBtn = screen.getByRole('button', { name: 'Toggle conversation history' });
    expect(historyBtn).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(historyBtn);
    expect(historyBtn).toHaveAttribute('aria-expanded', 'true');

    // Failed chat preserves draft in composer and lets user retry cleanly
    const composer = screen.getByRole('textbox', { name: 'Message Lab Copilot' });
    await userEvent.type(composer, 'keep PC-01 on{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent(/Temporary backend interruption/i);
    expect(composer).toHaveValue('keep PC-01 on');

    await userEvent.click(screen.getByRole('button', { name: /Retry/i }));
    const overrideBtn = await screen.findByRole('button', { name: /Keep PC-01 on \(60m\)/i });
    await userEvent.click(overrideBtn);
    expect(await screen.findByRole('button', { name: /Done/i })).toBeInTheDocument();

    // Search conversations filters list
    const sidebar = screen.getByRole('complementary', { name: 'Conversation history' });
    const searchInput = screen.getByRole('searchbox', { name: 'Search conversations' });
    await userEvent.type(searchInput, 'Lab A');
    await waitFor(() => {
      expect(within(sidebar).getByText('Lab A Status Check')).toBeInTheDocument();
      expect(within(sidebar).queryByText('keep PC-01 on')).not.toBeInTheDocument();
    });
    await userEvent.clear(searchInput);

    // Rename & delete conversation
    await userEvent.click(await screen.findByRole('button', { name: 'Rename Lab A Status Check' }));
    const renameInput = screen.getByRole('textbox', { name: 'Rename conversation title' });
    await userEvent.clear(renameInput);
    await userEvent.type(renameInput, 'Morning Lab A Audit{Enter}');
    expect(await screen.findByText('Morning Lab A Audit')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Delete Morning Lab A Audit' }));
    await waitFor(() => {
      expect(screen.queryByText('Morning Lab A Audit')).not.toBeInTheDocument();
    });
  });
});
