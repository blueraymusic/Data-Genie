import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from './App';
import { Confirmation, Translation, ResultOutput } from './components/CommandResult';
import AskPage from './pages/AskPage';
import { SqlBlock } from './components/SqlBlock';
import { normalizeCommand } from './hooks/useWorkbench';
import { Router } from './lib/router';
import { walkthroughSteps } from './data/workspaceWalkthrough';

const user = {
  account_id: 1,
  first_name: 'Test',
  last_name: 'Reader',
  email: 'reader@example.test',
};
const session = {
  ...user,
  session_id: 'session-1',
  database_id: 1,
  database: 'shop.sqlite',
  source: 'demo',
  started_at: new Date().toISOString(),
  tables: ['customers'],
  table_details: [
    {
      name: 'customers',
      row_count: 6,
      columns: [{ name: 'customer_id', type: 'INTEGER', primary_key: true }],
    },
  ],
  ai: { enabled: true },
};
const response = (data, status = 200) =>
  Promise.resolve({ ok: status < 400, status, json: async () => data });

function switchingFixture({ failures = 0, recovery = 'retry', restore = true } = {}) {
  history.replaceState({}, '', '/app');
  if (restore)
    sessionStorage.setItem(
      'data-genie-session',
      JSON.stringify({ session_id: session.session_id }),
    );
  const remote = {
    ...session,
    session_id: 'pg-session',
    database_id: 2,
    database: 'Remote shop',
    source: 'postgresql',
    provider: 'postgresql',
  };
  let attempts = 0;
  fetch.mockImplementation((path) => {
    if (path === '/api/auth/session') return response({ user, csrf_token: 'csrf-test' });
    if (path === '/api/status') return response(session);
    if (path.startsWith('/api/history')) return response({ requests: [] });
    if (path === '/api/sessions')
      return response({
        sessions: [session, remote, { ...remote, session_id: 'older-pg-session' }],
      });
    if (path === '/api/sessions/resume') {
      attempts++;
      return attempts <= failures
        ? response(
            {
              error: 'The PostgreSQL server is unavailable.',
              code: 'postgres_unavailable',
              recovery,
            },
            recovery === 'reconnect' ? 409 : 503,
          )
        : response(remote);
    }
    return response({});
  });
  return remote;
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  history.replaceState({}, '', '/');
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
  );
  window.scrollTo = vi.fn();
  Element.prototype.scrollIntoView = vi.fn();
  Element.prototype.scrollTo = vi.fn();
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  window.GenieTheme = {
    current: 'dark',
    toggle() {
      this.current = this.current === 'dark' ? 'light' : 'dark';
      window.dispatchEvent(new Event('genie-theme'));
    },
  };
  vi.stubGlobal(
    'fetch',
    vi.fn((path) => response(path === '/api/auth/session' ? { user: null } : { sessions: [] })),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe('React pages and account flow', () => {
  it.each([
    ['local', true],
    ['hosted', false],
  ])('opens %s observability from Databases and the user menu', async (_mode, local) => {
    vi.stubEnv('DEV', local);
    history.replaceState({}, '', '/databases');
    fetch.mockImplementation((path) =>
      response(
        path === '/api/auth/session'
          ? {
              user: local ? user : { ...user, developer_observability: true },
              csrf_token: 'csrf-test',
            }
          : path === '/api/workspaces'
            ? { workspaces: [{ workspace_id: 'local', name: 'Test workspace', role: 'owner' }] }
            : path === '/api/workspaces/local/observability'
              ? { events: [], end: Date.now(), active: { editors: 0, reports: 0, sessions: 0 } }
              : { sessions: [] },
      ),
    );
    const events = userEvent.setup();
    render(<App />);
    await screen.findByRole('heading', { name: 'Choose your database.' }, { timeout: 4000 });
    await events.click(screen.getByRole('link', { name: 'Developer observability' }));
    await screen.findByRole('heading', { name: 'Developer observability' }, { timeout: 4000 });
    await screen.findByText('No events have been recorded for this workspace.');
    expect(screen.queryByText('Synthetic test events')).toBeNull();
    expect(Boolean(screen.queryByRole('link', { name: 'View demonstration' }))).toBe(local);
    await events.click(screen.getByRole('button', { name: 'Open user menu' }));
    await events.click(screen.getByRole('button', { name: 'Account & preferences' }));
    await screen.findByRole('heading', { name: 'Account & preferences' });
    await events.click(screen.getByRole('button', { name: 'Open user menu' }));
    await events.click(screen.getByRole('button', { name: 'Developer observability' }));
    await screen.findByText('No events have been recorded for this workspace.');
    const navigation = within(screen.getByRole('navigation', { name: 'Main navigation' }));
    await events.click(navigation.getByRole('button', { name: 'Databases' }));
    await screen.findByRole('heading', { name: 'Choose your database.' });
  });

  it.each([
    ['/databases', false, 'Choose your database.'],
    ['/databases', true, 'Your databases'],
    ['/workspaces?workspace=team', true, 'Your workspaces'],
    ['/account', true, 'Account & preferences'],
    ['/app?view=ask', true, 'Ask your database.'],
    ['/app?view=sql', true, 'Run SQL.'],
  ])(
    'opens the real authenticated app at %s (restored database: %s)',
    async (path, restore, title) => {
      history.replaceState({}, '', path);
      if (restore)
        sessionStorage.setItem(
          'data-genie-session',
          JSON.stringify({ session_id: session.session_id }),
        );
      const personal = {
        workspace_id: 'personal',
        name: 'Personal workspace',
        role: 'owner',
        personal: true,
      };
      const team = { workspace_id: 'team', name: 'Operations', role: 'owner', personal: false };
      fetch.mockImplementation((url) => {
        if (url === '/api/auth/session') return response({ user, csrf_token: 'csrf-test' });
        if (url === '/api/auth/providers') return response({ google: { enabled: false } });
        if (url === '/api/status') return response(session);
        if (url.startsWith('/api/history')) return response({ requests: [] });
        if (url === '/api/sessions') return response({ sessions: [session] });
        if (url === '/api/workspaces')
          return response({
            workspaces: [personal, team],
            invitations: [],
            ownership_transfers: [],
          });
        if (url === '/api/workspaces/personal' || url === '/api/workspaces/team')
          return response({
            workspace: url.endsWith('/team') ? team : personal,
            databases: [],
            members: [],
            invitations: [],
          });
        throw new Error('Unexpected smoke-test request: ' + url);
      });
      const errors = vi.spyOn(console, 'error').mockImplementation(() => {});
      const events = userEvent.setup();
      render(<App />);
      expect(
        await screen.findByRole('heading', { name: title, exact: true }, { timeout: 4000 }),
      ).toBeTruthy();
      if (path.startsWith('/workspaces'))
        await waitFor(() => expect(screen.getByLabelText('Select workspace').value).toBe('team'));
      // Exercise a route transition in the same mounted lazy workspace, not only its first render.
      if (path === '/account') {
        await events.click(
          within(screen.getByRole('navigation', { name: 'Main navigation' })).getByRole('button', {
            name: /Teams/,
          }),
        );
        expect(
          await screen.findByRole('heading', { name: 'Your workspaces', exact: true }),
        ).toBeTruthy();
      }
      expect(screen.queryByText('The page could not be displayed.')).toBeNull();
      expect(errors).not.toHaveBeenCalled();
      errors.mockRestore();
    },
  );

  it.each([
    ['/app?view=sql', 'Run SQL.'],
    ['/connect-agent?flow=' + 'a'.repeat(43), 'Example client'],
  ])(
    'reopens %s in place when a login check failed during a gateway outage',
    async (path, title) => {
      history.replaceState({}, '', path);
      const saved = JSON.stringify({ session_id: session.session_id });
      sessionStorage.setItem('data-genie-session', saved);
      let loginChecks = 0;
      fetch.mockImplementation((url) => {
        if (url === '/api/auth/session') {
          if (++loginChecks <= 2)
            return Promise.resolve({
              ok: false,
              status: 504,
              json: async () => {
                throw new SyntaxError('Expected JSON');
              },
            });
          return response({ user, csrf_token: 'csrf-test' });
        }
        if (url.startsWith('/api/oauth/flow'))
          return response({ client_name: 'Example client', scopes: [], workspaces: [] });
        if (url === '/api/status') return response(session);
        if (url.startsWith('/api/history')) return response({ requests: [] });
        return response({ sessions: [] });
      });

      const events = userEvent.setup();
      render(<App />);
      expect((await screen.findByRole('alert')).textContent).toContain('temporarily unavailable');
      expect(location.pathname + location.search).toBe(path);
      expect(sessionStorage.getItem('data-genie-session')).toBe(saved);
      await events.click(screen.getByRole('button', { name: 'Retry connection', exact: true }));
      expect(
        await screen.findByRole('heading', { name: title, exact: true }, { timeout: 5000 }),
      ).toBeTruthy();
      expect(location.pathname + location.search).toBe(path);
      expect(sessionStorage.getItem('data-genie-session')).toBe(saved);
      expect(loginChecks).toBe(3);
      expect(fetch.mock.calls.every(([, options]) => options.method === 'GET')).toBe(true);
    },
    8000,
  );

  it.each(['/signin', '/signup'])(
    'retries an initial connection error on %s with only a GET and preserves form drafts',
    async (path) => {
      history.replaceState({}, '', path);
      let reads = 0,
        finishCheck;
      fetch.mockImplementation((path) =>
        path === '/api/auth/providers'
          ? response({ google: { enabled: false } })
          : ++reads <= 2
            ? response({ error: 'Cloud storage is starting. Please try again.' }, 503)
            : new Promise((resolve) => {
                finishCheck = resolve;
              }),
      );
      const events = userEvent.setup();
      render(<App />);
      await screen.findByText('Cloud storage is starting. Please try again.');
      const email = screen.getByLabelText('Email', { exact: true }),
        password = screen.getByLabelText('Password', { exact: true });
      await events.type(email, user.email);
      if (path === '/signup') {
        await events.type(screen.getByRole('textbox', { name: 'First name', exact: true }), 'Test');
        await events.type(
          screen.getByRole('textbox', { name: 'Last name', exact: true }),
          'Reader',
        );
        await events.click(screen.getByRole('button', { name: 'Continue', exact: true }));
      }
      await events.type(password, 'a long test passphrase');
      if (path === '/signup') {
        await events.type(
          screen.getByLabelText('Confirm password', { exact: true }),
          'a long test passphrase',
        );
      }
      await events.click(screen.getByRole('button', { name: 'Retry connection', exact: true }));
      expect(screen.getByRole('button', { name: 'Checking connection…' }).disabled).toBe(true);
      expect(email.value).toBe(user.email);
      await act(async () => {
        finishCheck(await response({ user: null }));
      });
      expect(screen.queryByText('Cloud storage is starting. Please try again.')).toBeNull();
      expect(screen.queryByRole('button', { name: 'Retry connection', exact: true })).toBeNull();
      expect(screen.getByLabelText('Email', { exact: true })).toBe(email);
      expect(email.value).toBe(user.email);
      expect(password.value).toBe('a long test passphrase');
      if (path === '/signup') {
        expect(screen.getByLabelText('First name', { exact: true }).value).toBe('Test');
        expect(screen.getByLabelText('Last name', { exact: true }).value).toBe('Reader');
        expect(screen.getByLabelText('Confirm password', { exact: true }).value).toBe(
          'a long test passphrase',
        );
      }
      expect(fetch.mock.calls.map(([url, options]) => [url, options.method])).toEqual([
        ['/api/auth/session', 'GET'],
        ['/api/auth/session', 'GET'],
        ['/api/auth/providers', 'GET'],
        ['/api/auth/session', 'GET'],
      ]);
    },
  );

  it('keeps the latest connection error when a read-only retry also fails', async () => {
    history.replaceState({}, '', '/signin');
    let reads = 0;
    fetch.mockImplementation((path) =>
      path === '/api/auth/providers'
        ? response({ google: { enabled: false } })
        : response(
            { error: ++reads <= 2 ? 'Initial storage error' : 'Storage is still starting' },
            503,
          ),
    );
    const events = userEvent.setup();
    render(<App />);
    await screen.findByText('Initial storage error');
    await events.type(screen.getByRole('textbox', { name: 'Email', exact: true }), user.email);
    await events.click(screen.getByRole('button', { name: 'Retry connection', exact: true }));
    await screen.findByText('Storage is still starting');
    expect(screen.queryByText('Initial storage error')).toBeNull();
    expect(screen.getByRole('button', { name: 'Retry connection', exact: true }).disabled).toBe(
      false,
    );
    expect(screen.getByRole('textbox', { name: 'Email', exact: true }).value).toBe(user.email);
    expect(fetch.mock.calls.map(([url, options]) => [url, options.method])).toEqual([
      ['/api/auth/session', 'GET'],
      ['/api/auth/session', 'GET'],
      ['/api/auth/providers', 'GET'],
      ['/api/auth/session', 'GET'],
      ['/api/auth/session', 'GET'],
    ]);
  });

  it('clears a stale connection error on login and never automatically replays a failed POST', async () => {
    history.replaceState({}, '', '/signin');
    fetch.mockImplementation((path) => {
      if (path === '/api/auth/providers') return response({ google: { enabled: false } });
      if (path === '/api/auth/session') return response({ error: 'Initial storage error' }, 503);
      return response({ error: 'Email or password is incorrect.' }, 401);
    });
    const events = userEvent.setup();
    render(<App />);
    await screen.findByText('Initial storage error');
    await events.type(screen.getByRole('textbox', { name: 'Email', exact: true }), user.email);
    await events.type(screen.getByLabelText('Password', { exact: true }), 'a long test passphrase');
    await events.click(screen.getByRole('button', { name: 'Log in', exact: true }));
    await screen.findByText('Email or password is incorrect.');
    expect(screen.queryByText('Initial storage error')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Retry connection', exact: true })).toBeNull();
    expect(screen.getByLabelText('Password', { exact: true }).value).toBe('a long test passphrase');
    await events.click(screen.getByRole('button', { name: 'Show password', exact: true }));
    expect(fetch.mock.calls.map(([url, options]) => [url, options.method])).toEqual([
      ['/api/auth/session', 'GET'],
      ['/api/auth/session', 'GET'],
      ['/api/auth/providers', 'GET'],
      ['/api/auth/login', 'POST'],
    ]);
  });

  it('rechecks storage after a login connection failure without resubmitting credentials', async () => {
    history.replaceState({}, '', '/signin');
    const message = 'Cloud storage is temporarily unavailable. No request was run.';
    fetch.mockImplementation((path) => {
      if (path === '/api/auth/session') return response({ user: null });
      if (path === '/api/auth/providers') return response({ google: { enabled: false } });
      return response(
        { error: message, code: 'cloud_storage_unavailable', recovery: 'retry' },
        503,
      );
    });
    const events = userEvent.setup();
    render(<App />);
    const email = await screen.findByRole('textbox', { name: 'Email', exact: true });
    await events.type(email, user.email);
    await events.type(screen.getByLabelText('Password', { exact: true }), 'a long test passphrase');
    await events.click(screen.getByRole('button', { name: 'Log in', exact: true }));
    await screen.findByText(message);
    await events.click(screen.getByRole('button', { name: 'Retry connection', exact: true }));
    await waitFor(() => expect(screen.queryByText(message)).toBeNull());
    expect(email.value).toBe(user.email);
    expect(screen.getByLabelText('Password', { exact: true }).value).toBe('a long test passphrase');
    expect(fetch.mock.calls.map(([url, options]) => [url, options.method])).toEqual([
      ['/api/auth/session', 'GET'],
      ['/api/auth/providers', 'GET'],
      ['/api/auth/login', 'POST'],
      ['/api/auth/session', 'GET'],
    ]);
  });

  it('switches to a saved PostgreSQL database from Change and marks the current database', async () => {
    const remote = switchingFixture();
    const events = userEvent.setup();
    render(<App />);
    await events.type(
      await screen.findByRole('textbox', { name: 'Ask in plain English', exact: true }),
      'show customers',
    );
    await events.click(screen.getByRole('button', { name: 'Change', exact: true }));
    expect((await screen.findByRole('button', { name: /shop\.sqlite.*Current/ })).disabled).toBe(
      true,
    );
    expect(screen.getAllByRole('button', { name: /Remote shop/ })).toHaveLength(1);
    await events.click(screen.getByRole('button', { name: /Remote shop/ }));
    expect(
      (await screen.findByRole('textbox', { name: 'Ask in plain English', exact: true })).value,
    ).toBe('');
    expect(screen.getByLabelText('Current database').textContent).toContain(remote.database);
    const [, options] = fetch.mock.calls.find(([path]) => path === '/api/sessions/resume');
    expect(options.headers['X-Session-ID']).toBe(session.session_id);
    expect(JSON.parse(options.body)).toEqual({ session_id: remote.session_id });
  });

  it('keeps the current database on an unavailable PostgreSQL open and can retry successfully', async () => {
    switchingFixture({ failures: 1 });
    const events = userEvent.setup();
    render(<App />);
    await screen.findByRole('textbox', { name: 'Ask in plain English', exact: true });
    await events.click(screen.getByRole('button', { name: 'Change', exact: true }));
    await events.click(await screen.findByRole('button', { name: /Remote shop/ }));
    expect((await screen.findByRole('alert')).textContent).toContain(
      'You’re still using shop.sqlite.',
    );
    expect(screen.getByLabelText('Current database').textContent).toContain(session.database);
    await events.click(screen.getByRole('button', { name: 'Try again', exact: true }));
    await screen.findByRole('textbox', { name: 'Ask in plain English', exact: true });
    expect(screen.getByLabelText('Current database').textContent).toContain('Remote shop');
  });

  it('preserves the request draft when a database switch fails', async () => {
    switchingFixture({ failures: 1 });
    const events = userEvent.setup();
    render(<App />);
    await events.type(
      await screen.findByRole('textbox', { name: 'Ask in plain English', exact: true }),
      'count customers',
    );
    await events.click(screen.getByRole('button', { name: 'Change', exact: true }));
    await events.click(await screen.findByRole('button', { name: /Remote shop/ }));
    await screen.findByRole('alert');
    await events.click(
      within(screen.getByRole('navigation', { name: 'Main navigation' })).getByRole('button', {
        name: /Workspace/,
      }),
    );
    expect(
      (await screen.findByRole('textbox', { name: 'Ask in plain English', exact: true })).value,
    ).toBe('count customers');
  });

  it('offers masked connection entry when saved PostgreSQL details are unavailable', async () => {
    switchingFixture({ failures: 1, recovery: 'reconnect', restore: false });
    const events = userEvent.setup();
    render(<App />);
    await events.click(await screen.findByRole('button', { name: /Remote shop/ }));
    await events.click(
      await screen.findByRole('button', { name: 'Enter connection details', exact: true }),
    );
    expect(screen.getByRole('radio', { name: /PostgreSQL/ }).checked).toBe(true);
    const url = screen.getByLabelText('PostgreSQL connection URL');
    expect(url.type).toBe('password');
    expect(url.value).toBe('');
    expect(document.activeElement).toBe(url);
    expect(screen.getByLabelText('Allow changes after I confirm them').checked).toBe(false);
  });

  it('keeps the homepage demo confirmation local', async () => {
    const events = userEvent.setup();
    render(<App />);
    await events.click(
      screen.getByRole('button', { name: 'add a customer named Ana Lee in Missouri', exact: true }),
    );
    await events.click(await screen.findByRole('button', { name: 'Add customer', exact: true }));
    expect(screen.getByText('1 row added to customers. Sample only.')).toBeTruthy();
    expect(fetch.mock.calls.every(([, options]) => !options || options.method !== 'POST')).toBe(
      true,
    );
  });

  it('keeps main navigation when opening FAQ and searches questions by topic', async () => {
    const events = userEvent.setup();
    render(<App />);
    const homeNav = within(screen.getByRole('navigation', { name: 'Main navigation' }));
    const links = homeNav.getAllByRole('link').map((link) => link.getAttribute('href'));
    await events.click(homeNav.getByRole('link', { name: 'FAQ' }));
    const faqNav = within(screen.getByRole('navigation', { name: 'Main navigation' }));
    expect(faqNav.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual(links);
    expect(faqNav.getByRole('link', { name: 'FAQ' }).getAttribute('aria-current')).toBe('page');
    const search = screen.getByRole('searchbox', { name: 'Search questions and answers' });
    await events.type(search, 'AI receive');
    expect(screen.getByRole('status').textContent).toMatch(/^[1-9]\d* matching questions?$/);
    expect(screen.getByText('What does Data Genie AI receive about my database?')).toBeTruthy();
    expect(screen.queryByText('Which database files can I upload?')).toBeNull();
    await events.clear(search);
    await events.type(search, 'no-matching-words');
    expect(screen.getByText(/No matching questions/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Expand all' }).disabled).toBe(true);
    await events.click(screen.getByRole('button', { name: 'Clear', exact: true }));
    expect(screen.getByRole('heading', { name: 'Getting started', exact: true })).toBeTruthy();
    expect(document.activeElement).toBe(search);
    await events.type(search, 'AI receive');
    const topics = within(screen.getByRole('navigation', { name: 'Jump to a topic' }));
    await events.click(topics.getByRole('link', { name: 'PostgreSQL connections' }));
    expect(location.hash).toBe('#postgresql');
    expect(search.value).toBe('');
    expect(
      screen.getByRole('heading', { name: 'PostgreSQL connections', exact: true }),
    ).toBeTruthy();
  });

  it('answers how to create an account and links to sign-up and the FAQ', async () => {
    const events = userEvent.setup();
    render(<App />);
    await events.click(screen.getByRole('button', { name: 'Open Data Genie help chat' }));
    const chat = within(screen.getByRole('dialog', { name: 'Data Genie help' }));
    await events.type(
      chat.getByRole('textbox', { name: 'Ask about Data Genie' }),
      'how to create an account{Enter}',
    );
    expect(chat.getByRole('heading', { name: 'How do I create an account?' })).toBeTruthy();
    expect(chat.getByRole('link', { name: 'Sign up' }).getAttribute('href')).toBe('/signup');
    expect(chat.getByText(/emails a six-digit code for both sign-up methods/)).toBeTruthy();
    await events.click(chat.getByRole('link', { name: 'Read this in the FAQ' }));
    expect(location.hash).toBe('#faq-answer-how-do-i-create-an-account');
    expect(document.getElementById(location.hash.slice(1)).closest('details').open).toBe(true);
  });

  it('answers help questions from the FAQ and opens the cited answer', async () => {
    const events = userEvent.setup();
    render(<App />);
    await events.click(screen.getByRole('button', { name: 'Open Data Genie help chat' }));
    const chat = within(screen.getByRole('dialog', { name: 'Data Genie help' }));
    const requestCount = fetch.mock.calls.length;
    await events.click(chat.getByRole('button', { name: 'How does Data Genie work?' }));
    expect(chat.getByText(/Ask questions about SQLite or PostgreSQL/)).toBeTruthy();
    const suggestions = within(chat.getByRole('group', { name: 'Suggested follow-up questions' }));
    await events.click(
      suggestions.getByRole('button', { name: 'Which database files can I upload?' }),
    );
    expect(chat.getByRole('heading', { name: 'Which database files can I upload?' })).toBeTruthy();
    const input = chat.getByRole('textbox', { name: 'Ask about Data Genie' });
    await events.type(input, 'What is the weather in Missouri?{Enter}');
    expect(await chat.findByText('I couldn’t find an answer in the Data Genie FAQ.')).toBeTruthy();
    await events.type(input, 'I need to connect to Supabase{Enter}');
    expect(chat.getByRole('heading', { name: 'How do I connect PostgreSQL?' })).toBeTruthy();
    expect(fetch.mock.calls.slice(requestCount)).toEqual([
      [
        '/api/help/faq',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ question: 'What is the weather in Missouri?' }),
        }),
      ],
    ]);
    await events.click(chat.getAllByRole('link', { name: 'Read this in the FAQ' }).at(-1));
    expect(screen.queryByRole('dialog', { name: 'Data Genie help' })).toBeNull();
    expect(location.hash).toBe('#faq-answer-how-do-i-connect-postgresql');
    expect(document.getElementById(location.hash.slice(1)).closest('details').open).toBe(true);
    await events.click(screen.getByRole('button', { name: 'Open Data Genie help chat' }));
    const reopened = within(screen.getByRole('dialog', { name: 'Data Genie help' }));
    await events.click(reopened.getByRole('button', { name: 'Start a new help chat' }));
    expect(reopened.getByRole('button', { name: 'How does Data Genie work?' })).toBeTruthy();
    expect(reopened.queryByRole('link', { name: 'Read this in the FAQ' })).toBeNull();
  });

  it('renders only known FAQ entries from the Gemini fallback', async () => {
    fetch.mockImplementation((path) =>
      response(
        path === '/api/help/faq'
          ? { matches: ['unknown-entry', 'faq-answer-how-do-i-create-an-account'] }
          : { user: null },
      ),
    );
    const events = userEvent.setup();
    render(<App />);
    await events.click(screen.getByRole('button', { name: 'Open Data Genie help chat' }));
    const chat = within(screen.getByRole('dialog', { name: 'Data Genie help' }));
    await events.type(
      chat.getByRole('textbox', { name: 'Ask about Data Genie' }),
      'What’s the way in for a brand-new visitor?{Enter}',
    );
    expect(await chat.findByRole('heading', { name: 'How do I create an account?' })).toBeTruthy();
    expect(chat.getByRole('link', { name: 'Read this in the FAQ' }).getAttribute('href')).toBe(
      '/faq#faq-answer-how-do-i-create-an-account',
    );
  });

  it('verifies a new Google account even when another account has a session', async () => {
    history.replaceState({}, '', '/signup?google_verification=1');
    const newUser = {
      ...user,
      account_id: 2,
      email: 'google@example.test',
      google_linked: true,
      walkthrough_pending: true,
    };
    fetch.mockImplementation((path) => {
      if (path === '/api/auth/session') return response({ user, csrf_token: 'old-csrf' });
      if (path === '/api/auth/google/signup-verification')
        return response({
          verification_required: true,
          email: newUser.email,
          expires_at: Math.floor(Date.now() / 1000) + 300,
        });
      if (path === '/api/auth/verify-email')
        return response({ user: newUser, csrf_token: 'new-csrf' });
      return response({ sessions: [] });
    });
    const events = userEvent.setup();
    render(<App />);
    const code = await screen.findByLabelText('Verification code');
    expect(location.search).toBe('?google_verification=1');
    await events.type(code, '123456');
    await events.click(screen.getByRole('button', { name: 'Verify and create account' }));
    expect(await screen.findByRole('dialog', { name: 'Welcome to Data Genie' })).toBeTruthy();
    expect(location.pathname).toBe('/databases');
    expect(fetch).toHaveBeenCalledWith(
      '/api/auth/verify-email',
      expect.objectContaining({ method: 'POST', body: '{"code":"123456"}' }),
    );
  });

  it.each([
    ['first-time Google email verification', '/signup?google_verification=1', true],
    ['returning Google sign-in', '/signin', false],
  ])('resumes agent consent after %s', async (_, returnPath, needsVerification) => {
    const flow = 'a'.repeat(43);
    const consentPath = '/connect-agent?flow=' + flow;
    const consentApi = '/api/oauth/flow?flow=' + flow;
    const googleUser = { ...user, google_linked: true, walkthrough_pending: needsVerification };
    let signedIn = false;
    history.replaceState({}, '', consentPath);
    fetch.mockImplementation((path) => {
      if (path === '/api/auth/session') return response({ user: signedIn ? googleUser : null });
      if (path === '/api/auth/google/signup-verification')
        return response({
          verification_required: true,
          email: googleUser.email,
          expires_at: Math.floor(Date.now() / 1000) + 300,
        });
      if (path === '/api/auth/verify-email')
        return response({ user: googleUser, csrf_token: 'new-csrf' });
      if (path === consentApi)
        return response({
          client_name: 'Example client',
          callback: 'https://client.example/callback',
          scopes: ['databases:read'],
          scope_labels: { 'databases:read': 'Read databases' },
          workspaces: [{ workspace_id: 'personal', name: 'Personal workspace', role: 'owner' }],
        });
      return response({ sessions: [] });
    });

    const initial = render(<App />);
    await screen.findByRole('heading', { name: 'Welcome back.' });
    expect(location.pathname).toBe('/signin');
    initial.unmount();

    signedIn = !needsVerification;
    history.replaceState({}, '', returnPath);
    render(<App />);
    if (needsVerification) {
      const events = userEvent.setup();
      await events.type(await screen.findByLabelText('Verification code'), '123456');
      await events.click(screen.getByRole('button', { name: 'Verify and create account' }));
    }

    expect(await screen.findByRole('heading', { name: 'Example client' })).toBeTruthy();
    expect(location.pathname + location.search).toBe(consentPath);
    expect(fetch).toHaveBeenCalledWith(consentApi, expect.objectContaining({ method: 'GET' }));
    expect(fetch.mock.calls.some(([path]) => path === '/api/oauth/consent')).toBe(false);
  });

  it('validates registration, opens the sample walkthrough, and remembers completion', async () => {
    history.replaceState({}, '', '/signup');
    let signedIn = false;
    let pending = true;
    fetch.mockImplementation((path) => {
      if (path === '/api/auth/session')
        return response({ user: signedIn ? { ...user, walkthrough_pending: pending } : null });
      if (path === '/api/auth/register') {
        signedIn = true;
        return response({
          user: { ...user, walkthrough_pending: pending },
          csrf_token: 'csrf-test',
        });
      }
      if (path === '/api/auth/walkthrough') {
        pending = false;
        return response({ walkthrough_pending: false });
      }
      return response({ sessions: [] });
    });
    const events = userEvent.setup();
    const app = render(<App />);
    await events.type(
      await screen.findByRole('textbox', { name: 'First name', exact: true }),
      'Test',
    );
    await events.type(screen.getByRole('textbox', { name: 'Last name', exact: true }), 'Reader');
    await events.type(screen.getByRole('textbox', { name: 'Email', exact: true }), user.email);
    await events.click(screen.getByRole('button', { name: 'Continue', exact: true }));
    await events.type(screen.getByLabelText('Password', { exact: true }), 'a long test passphrase');
    await events.type(
      screen.getByLabelText('Confirm password', { exact: true }),
      'a different long password',
    );
    await events.click(screen.getByRole('button', { name: 'Create account', exact: true }));
    expect(screen.getByText('The passwords do not match.')).toBeTruthy();
    await events.clear(screen.getByLabelText('Confirm password', { exact: true }));
    await events.type(
      screen.getByLabelText('Confirm password', { exact: true }),
      'a long test passphrase',
    );
    await events.click(screen.getByRole('button', { name: 'Create account', exact: true }));
    const tour = within(await screen.findByRole('dialog', { name: 'Welcome to Data Genie' }));
    const welcome = tour.getByRole('heading', { name: 'Welcome to Data Genie' });
    expect(document.activeElement).toBe(welcome);
    await events.click(tour.getByRole('button', { name: 'Next' }));
    expect(tour.getByRole('heading', { name: 'Recent databases' })).toBeTruthy();
    await events.click(tour.getByRole('button', { name: 'Previous' }));
    expect(tour.getByRole('heading', { name: 'Welcome to Data Genie' })).toBeTruthy();
    const surface = document.querySelector('.walkthrough-surface');
    expect(surface.hasAttribute('inert')).toBe(true);
    for (const [, selector, title] of walkthroughSteps.slice(1)) {
      await events.click(tour.getByRole('button', { name: 'Next' }));
      expect(tour.getByRole('heading', { name: title })).toBeTruthy();
      await waitFor(() => expect(surface.querySelector(selector)).toBeTruthy());
    }
    expect(
      fetch.mock.calls.filter(([, options]) => options?.method === 'POST').map(([path]) => path),
    ).toEqual(['/api/auth/register']);
    expect(
      fetch.mock.calls.some(([path]) => /walkthrough-example|walkthrough-personal/.test(path)),
    ).toBe(false);
    await events.click(tour.getByRole('button', { name: 'Finish' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(fetch).toHaveBeenCalledWith(
      '/api/auth/walkthrough',
      expect.objectContaining({ method: 'POST' }),
    );
    app.unmount();
    render(<App />);
    expect(
      await screen.findByRole('heading', { name: 'Choose your database.', exact: true }),
    ).toBeTruthy();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(localStorage.getItem('password')).toBeNull();
  });

  it('lets an existing account open and close the walkthrough without saving again', async () => {
    history.replaceState({}, '', '/account');
    fetch.mockImplementation((path) =>
      response(path === '/api/auth/session' ? { user, csrf_token: 'csrf-test' } : { sessions: [] }),
    );
    const events = userEvent.setup();
    render(<App />);
    const replay = await screen.findByRole('button', { name: 'Take the walkthrough' });
    expect(replay.closest('.account-walkthrough-row').previousElementSibling.className).toBe(
      'account-workspace-setting',
    );
    expect(screen.queryByRole('dialog')).toBeNull();
    await events.click(replay);
    const tour = within(screen.getByRole('dialog', { name: 'Welcome to Data Genie' }));
    await events.click(tour.getByRole('button', { name: 'Skip tour' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(location.search).toBe('');
    expect(document.activeElement).toBe(
      screen.getByRole('button', { name: 'Take the walkthrough' }),
    );
    expect(fetch.mock.calls.some(([path]) => path === '/api/auth/walkthrough')).toBe(false);
  });

  it('does not execute a prepared database change until confirmation', async () => {
    history.replaceState({}, '', '/app');
    sessionStorage.setItem(
      'data-genie-session',
      JSON.stringify({ session_id: session.session_id }),
    );
    const command = {
      command_id: 10,
      request_id: 2,
      kind: 'DML',
      sql_operation: 'DELETE',
      operation: 'write',
      sql: 'DELETE FROM customers WHERE customer_id=1',
      status: 'pending',
      requires_confirmation: true,
      confirmation_token: 'command-token',
      preview: { table: 'customers', affected_rows: 1 },
    };
    fetch.mockImplementation((path) =>
      response(
        path === '/api/auth/session'
          ? { user, csrf_token: 'csrf-test' }
          : path === '/api/status'
            ? session
            : path.startsWith('/api/history')
              ? { requests: [] }
              : path === '/api/ask'
                ? { ...command, commands: [command] }
                : path === '/api/commands/confirm'
                  ? {
                      ...command,
                      status: 'executed',
                      requires_confirmation: false,
                      changes: 1,
                      message: '1 row(s) affected.',
                    }
                  : { sessions: [] },
      ),
    );
    const events = userEvent.setup();
    render(<App />);
    const question = await screen.findByRole('textbox', {
      name: 'Ask in plain English',
      exact: true,
    });
    await events.type(question, 'delete customer 1{Enter}');
    const confirm = await screen.findByRole('button', { name: 'Delete 1 row', exact: true });
    expect(question.disabled).toBe(true);
    expect(screen.getByRole('button', { name: 'New conversation', exact: true }).disabled).toBe(
      true,
    );
    expect(fetch.mock.calls.some(([path]) => path === '/api/commands/confirm')).toBe(false);
    expect(
      JSON.parse(fetch.mock.calls.find(([path]) => path === '/api/ask')[1].body).selected_table,
    ).toBe('customers');
    await events.click(confirm);
    expect((await screen.findAllByText('1 row(s) affected.')).length).toBeGreaterThan(0);
    const call = fetch.mock.calls.find(([path]) => path === '/api/commands/confirm');
    expect(call[1].headers['X-CSRF-Token']).toBe('csrf-test');
    await waitFor(() => expect(question.disabled).toBe(false));
  });

  it('starts a new conversation without restoring earlier turns after reload', async () => {
    history.replaceState({}, '', '/app');
    sessionStorage.setItem(
      'data-genie-session',
      JSON.stringify({ session_id: session.session_id }),
    );
    let boundary = 0;
    const previous = {
      request_id: 1,
      text: 'show customers',
      submitted_at: new Date().toISOString(),
      status: 'executed',
      commands: [{ sql: 'SELECT * FROM customers', status: 'executed', rows: [{ name: 'Ana' }] }],
    };
    fetch.mockImplementation((path) => {
      if (path === '/api/conversation/reset') {
        boundary = 1;
        return response({ conversation_after: boundary });
      }
      return response(
        path === '/api/auth/session'
          ? { user, csrf_token: 'csrf-test' }
          : path === '/api/status'
            ? { ...session, conversation_after: boundary }
            : path.startsWith('/api/history')
              ? { requests: [previous] }
              : { sessions: [] },
      );
    });
    const events = userEvent.setup();
    const mounted = render(<App />);
    expect(await screen.findByText('show customers', { exact: true })).toBeTruthy();
    await events.click(screen.getByRole('button', { name: 'New conversation', exact: true }));
    await waitFor(() => expect(screen.queryByText('show customers', { exact: true })).toBeNull());
    const reset = fetch.mock.calls.find(([path]) => path === '/api/conversation/reset');
    expect(reset[1].headers['X-CSRF-Token']).toBe('csrf-test');
    mounted.unmount();
    render(<App />);
    await screen.findByRole('textbox', { name: 'Ask in plain English', exact: true });
    expect(screen.queryByText('show customers', { exact: true })).toBeNull();
    expect(screen.queryByRole('button', { name: 'New conversation', exact: true })).toBeNull();
  });
});

describe('command safety', () => {
  it.each([
    'Data Genie AI could not be reached right now.',
    'Gemini could not be reached right now.',
  ])(
    'does not treat a provider failure as a request for a numeric clarification: %s',
    async (error) => {
      const submit = vi.fn(),
        events = userEvent.setup();
      render(
        <AskPage
          workbench={{
            session,
            submit,
            workingCommands: new Set(),
            feed: [
              {
                request_id: 8,
                text: 'show recent customers',
                submitted_at: new Date().toISOString(),
                status: 'rejected',
                error,
                commands: [],
              },
            ],
          }}
          draft="5"
          setDraft={vi.fn()}
        />,
        { wrapper: Router },
      );
      await events.click(
        within(screen.getByRole('textbox', { name: 'Ask in plain English' }).form).getByRole(
          'button',
          { name: 'Ask', exact: true },
        ),
      );
      expect(submit).not.toHaveBeenCalled();
      expect(screen.getByRole('alert').textContent).toContain(
        'Describe what you want to see or change',
      );
    },
  );
  it('keeps incomplete input in the composer without submitting it', async () => {
    const submit = vi.fn(),
      setDraft = vi.fn(),
      events = userEvent.setup();
    render(<AskPage workbench={{ session, feed: [], submit }} draft="e" setDraft={setDraft} />);
    await events.click(screen.getByRole('button', { name: 'Ask', exact: true }));
    expect(submit).not.toHaveBeenCalled();
    expect(setDraft).not.toHaveBeenCalled();
    expect(screen.getByRole('textbox').value).toBe('e');
    expect(screen.getByRole('alert').textContent).toContain(
      'Describe what you want to see or change',
    );
    expect(screen.getByRole('textbox').getAttribute('aria-invalid')).toBe('true');
  });

  it('accepts a brief contextual reply while still blocking a single letter', async () => {
    const submit = vi.fn(),
      events = userEvent.setup();
    const props = {
      workbench: {
        session,
        feed: [
          {
            request_id: 1,
            text: 'show customers',
            submitted_at: new Date().toISOString(),
            status: 'executed',
            commands: [],
          },
        ],
        submit,
        workingCommands: new Set(),
      },
      selected: 'customers',
      mode: 'gemini',
      setDraft: vi.fn(),
    };
    const view = render(<AskPage {...props} draft="Iowa" />, { wrapper: Router });
    await events.click(screen.getByRole('button', { name: 'Ask', exact: true }));
    expect(submit).toHaveBeenCalledWith('Iowa', false, 'gemini', 'customers');
    view.rerender(<AskPage {...props} draft="e" />);
    await events.click(screen.getByRole('button', { name: 'Ask', exact: true }));
    expect(submit).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('alert').textContent).toContain(
      'Describe what you want to see or change',
    );
  });

  it('distinguishes the request, generated SQL, and actual result', () => {
    render(
      <Translation
        request={{
          text: 'show customers',
          status: 'executed',
          submitted_at: new Date().toISOString(),
          commands: [
            { sql: 'SELECT * FROM customers', status: 'executed', rows: [{ name: 'Ana' }] },
          ],
        }}
        workbench={{ workingCommands: new Set() }}
      />,
    );
    expect(
      within(screen.getByRole('region', { name: 'Your request' })).getByText('show customers'),
    ).toBeTruthy();
    expect(
      within(screen.getByRole('region', { name: 'Generated SQL' })).getByRole('button', {
        name: 'Copy SQL',
      }),
    ).toBeTruthy();
    expect(within(screen.getByRole('region', { name: 'Result' })).getByText('Ana')).toBeTruthy();
  });

  it('mounts an older saved result only when opened, while pending confirmations stay visible', async () => {
    const events = userEvent.setup(),
      workbench = { workingCommands: new Set(), decide: vi.fn() };
    const request = {
      text: 'show customers',
      status: 'executed',
      submitted_at: new Date().toISOString(),
      commands: [
        {
          sql: 'SELECT * FROM customers',
          status: 'executed',
          rows: [{ name: 'Older saved customer' }],
        },
      ],
    };
    const view = render(<Translation request={request} workbench={workbench} compactResult />);
    expect(screen.queryByText('Older saved customer')).toBeNull();
    await events.click(screen.getByText('Show saved result'));
    expect(await screen.findByText('Older saved customer')).toBeTruthy();
    view.rerender(
      <Translation
        request={{
          ...request,
          status: 'pending',
          commands: [
            {
              command_id: 14,
              sql: 'DELETE FROM customers',
              operation: 'DELETE',
              status: 'pending',
              requires_confirmation: true,
              preview: { table: 'customers', affected_rows: 3 },
            },
          ],
        }}
        workbench={workbench}
        compactResult
      />,
    );
    expect(screen.queryByText('Show saved result')).toBeNull();
    expect(screen.getByRole('button', { name: 'Delete 3 rows' })).toBeTruthy();
  });

  it.each([false, true])(
    'labels submitted and restored raw SQL as user SQL (explicit flag: %s)',
    (explicit) => {
      render(
        <Translation
          request={{
            text: 'SELECT * FROM customers;',
            raw_sql: explicit,
            status: 'executed',
            submitted_at: new Date().toISOString(),
            commands: [
              { sql: 'SELECT * FROM customers', status: 'executed', rows: [{ name: 'Ana' }] },
            ],
          }}
          workbench={{ workingCommands: new Set() }}
        />,
      );
      expect(screen.getByRole('region', { name: 'Your SQL' }).textContent).toContain(
        'SELECT * FROM customers;',
      );
      expect(screen.getByRole('region', { name: 'SQL review' })).toBeTruthy();
      expect(screen.queryByRole('region', { name: 'Generated SQL' })).toBeNull();
      expect(within(screen.getByRole('region', { name: 'Result' })).getByText('Ana')).toBeTruthy();
    },
  );

  it('warns that dropping a column deletes its values and still waits for confirmation', async () => {
    const decide = vi.fn(),
      events = userEvent.setup();
    const command = {
      command_id: 27,
      sql: 'ALTER TABLE "customers" DROP COLUMN "email"',
      operation: 'ALTER',
      status: 'pending',
      requires_confirmation: true,
      preview: { table: 'customers' },
    };
    render(<Confirmation command={command} onDecide={decide} />);
    expect(
      screen.getByText('This will delete a column and its values from customers.'),
    ).toBeTruthy();
    expect(screen.getByText(/Deleted data cannot be restored here/)).toBeTruthy();
    expect(decide).not.toHaveBeenCalled();
    await events.click(screen.getByRole('button', { name: 'Delete column from customers' }));
    expect(decide).toHaveBeenCalledWith(command, false);
  });

  it('requires consent for the related deletes shown in the current preview', async () => {
    const events = userEvent.setup();
    const decide = vi.fn();
    const command = {
      command_id: 28,
      sql_operation: 'DELETE',
      preview: {
        table: 'customers',
        affected_rows: 1,
        cascade_deletes: [{ table: 'sales', rows: 2 }],
      },
    };
    const { rerender } = render(<Confirmation command={command} onDecide={decide} />);
    const confirm = screen.getByRole('button', { name: 'Delete 1 row' });
    const approve = screen.getByRole('checkbox', { name: 'I approve the cascading deletes' });
    expect(screen.getByText('2 rows from sales')).toBeTruthy();
    expect(confirm.disabled).toBe(true);
    await events.click(approve);
    expect(confirm.disabled).toBe(false);
    const updated = {
      ...command,
      preview: { ...command.preview, cascade_deletes: [{ table: 'sales', rows: 3 }] },
    };
    rerender(<Confirmation command={updated} onDecide={decide} />);
    expect(approve.checked).toBe(false);
    expect(confirm.disabled).toBe(true);
    await events.click(approve);
    await events.click(confirm);
    expect(decide).toHaveBeenCalledWith(updated, false, false, true);
  });

  it('shows clarification once without a SQL block or empty result', () => {
    render(
      <Translation
        request={{
          text: 'show me the data',
          status: 'rejected',
          submitted_at: new Date().toISOString(),
          error: 'Which table would you like to see?',
          needs_clarification: true,
          commands: [],
        }}
        workbench={{ workingCommands: new Set() }}
      />,
    );
    expect(screen.getAllByText('Which table would you like to see?').length).toBe(1);
    expect(screen.queryByRole('region', { name: 'Generated SQL' })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Result' })).toBeNull();
    expect(screen.getByText('No SQL run. No changes made.')).toBeTruthy();
  });

  it('shows text values in a table instead of inventing numeric chart values', () => {
    render(
      <ResultOutput
        command={{
          visualization: 'bar',
          sql: 'SELECT name AS label, type AS value FROM items',
          rows: [{ label: 'customers', value: 'table' }],
        }}
      />,
    );
    expect(screen.getByRole('table')).toBeTruthy();
    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.getByRole('cell', { name: 'table', exact: true })).toBeTruthy();
  });

  it('lets the user choose a schema-based suggestion before submitting', async () => {
    const choose = vi.fn(),
      events = userEvent.setup();
    render(
      <Translation
        request={{
          text: 'visualize the data',
          status: 'rejected',
          submitted_at: new Date().toISOString(),
          error: 'Choose a grouping.',
          needs_clarification: true,
          commands: [],
          suggestions: ['count "customers" by state'],
        }}
        workbench={{ workingCommands: new Set() }}
        onUseSuggestion={choose}
      />,
    );
    await events.click(
      screen.getByRole('button', { name: 'count "customers" by state', exact: true }),
    );
    expect(choose).toHaveBeenCalledWith('count "customers" by state');
  });

  it('keeps grouped results as charts even when only one group matches', () => {
    render(
      <ResultOutput
        command={{
          visualization: 'bar',
          has_aggregation: true,
          result_type: 'summary',
          rows: [{ label: 'Missouri', value: 3 }],
        }}
      />,
    );
    expect(screen.getByRole('img', { name: 'Values by category' })).toBeTruthy();
  });

  it('requires the exact table name before dropping it and respects earlier steps', async () => {
    const events = userEvent.setup(),
      decide = vi.fn();
    const command = { command_id: 1, sql_operation: 'DROP', preview: { table: 'customers' } };
    const { rerender } = render(<Confirmation command={command} onDecide={decide} />);
    const confirm = screen.getByRole('button', { name: 'Drop table customers', exact: true });
    expect(confirm.disabled).toBe(true);
    await events.type(screen.getByLabelText('Type customers to confirm'), 'Customers');
    expect(confirm.disabled).toBe(true);
    await events.clear(screen.getByLabelText('Type customers to confirm'));
    await events.type(screen.getByLabelText('Type customers to confirm'), 'customers');
    expect(confirm.disabled).toBe(false);
    rerender(
      <Confirmation command={command} onDecide={decide} predecessors={[{ status: 'pending' }]} />,
    );
    expect(confirm.disabled).toBe(true);
  });

  it('renders SQL as text and restores declined commands without confirmation', () => {
    const { container } = render(<SqlBlock sql={"SELECT '<img src=x onerror=alert(1)>'"} />);
    expect(container.querySelector('img')).toBeNull();
    expect(within(container).getByText("'<img src=x onerror=alert(1)>'")).toBeTruthy();
    expect(
      normalizeCommand({
        operation: 'DELETE',
        requires_confirmation: true,
        status: 'declined',
        result: { payload: { changes: 0 } },
      }).requires_confirmation,
    ).toBe(false);
  });
});
