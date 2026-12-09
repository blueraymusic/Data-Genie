import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AgentAccess } from './components/AgentAccess';
import HistoryPage from './pages/HistoryPage';
import { Router } from './lib/router';

const response = (data) => Promise.resolve({ ok: true, status: 200, json: async () => data });
const workspace = { workspace_id: 'team', name: 'Studio', role: 'owner' };
const token = {
  token_id: 'key',
  name: 'Research',
  workspace_id: 'team',
  scopes: ['reports:read'],
  expires_at: 2100000000,
};
beforeEach(() => {
  vi.stubGlobal('scrollTo', vi.fn());
  vi.stubGlobal(
    'fetch',
    vi.fn((path) =>
      response(path === '/api/workspaces' ? { workspaces: [workspace] } : { tokens: [token] }),
    ),
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  history.replaceState({}, '', '/');
});

it('creates an expiring workspace key, shows it once, and clears it on Done', async () => {
  const user = userEvent.setup();
  render(<AgentAccess passwordEnabled />);
  await user.click(await screen.findByRole('button', { name: 'New agent key' }));
  await user.type(screen.getByLabelText('Key name'), 'Design agent');
  await user.type(screen.getByLabelText('Confirm your password'), 'fixture-only password');
  fetch.mockResolvedValue(
    response({ ...token, token_id: 'new-key', name: 'Design agent', token: 'dg_fixture_secret' }),
  );
  await user.click(screen.getByRole('button', { name: 'Create key' }));
  expect(await screen.findByLabelText('Agent key')).toHaveProperty('value', 'dg_fixture_secret');
  const request = fetch.mock.calls.find(
    ([path, options]) => path === '/api/agent-tokens' && options?.method === 'POST',
  );
  expect(JSON.parse(request[1].body)).toMatchObject({
    workspace_id: 'team',
    days: 7,
    scopes: ['databases:read'],
    password: 'fixture-only password',
  });
  await user.click(screen.getByRole('button', { name: 'Done' }));
  expect(screen.queryByDisplayValue('dg_fixture_secret')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'New agent key' }));
  expect(screen.queryByLabelText('Agent key')).toBeNull();
});

it('creates the same workspace key through a recent Google sign-in', async () => {
  fetch.mockImplementation((path, options) => {
    if (path === '/api/workspaces') return response({ workspaces: [workspace] });
    if (options?.method === 'POST')
      return response({ ...token, name: 'Google agent', token: 'dg_fixture_google' });
    return response({
      tokens: [],
      google_key_approval_expires_at: Math.floor(Date.now() / 1000) + 300,
    });
  });
  const user = userEvent.setup();
  render(<AgentAccess passwordEnabled={false} googleLinked />);
  await screen.findByText('No agent keys yet.');
  await user.click(screen.getByRole('button', { name: 'New agent key' }));
  expect(screen.queryByLabelText('Confirm your password')).toBeNull();
  await user.type(screen.getByLabelText('Key name'), 'Google agent');
  await user.click(screen.getByRole('button', { name: 'Create key' }));
  expect(await screen.findByLabelText('Agent key')).toHaveProperty('value', 'dg_fixture_google');
  const request = fetch.mock.calls.find(
    ([path, options]) => path === '/api/agent-tokens' && options?.method === 'POST',
  );
  expect(JSON.parse(request[1].body)).toEqual({
    name: 'Google agent',
    workspace_id: 'team',
    days: 7,
    scopes: ['databases:read'],
  });
});

it('waits for a fresh Google sign-in when approval expires with the panel open', async () => {
  vi.useFakeTimers();
  const expiresAt = Math.floor(Date.now() / 1000) + 2;
  fetch.mockImplementation((path) =>
    response(
      path === '/api/workspaces'
        ? { workspaces: [workspace] }
        : { tokens: [], google_key_approval_expires_at: expiresAt },
    ),
  );
  await act(async () => {
    render(<AgentAccess passwordEnabled={false} googleLinked />);
  });
  expect(screen.getByRole('button', { name: 'New agent key' }).disabled).toBe(false);
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(screen.getByRole('button', { name: 'New agent key' }).disabled).toBe(true);
  expect(screen.getByRole('link', { name: 'Sign in with Google again' }).getAttribute('href')).toBe(
    '/api/auth/google/start',
  );
});

it('shows Google sign-in guidance when the server rejects stale approval during creation', async () => {
  fetch.mockImplementation((path, options) => {
    if (path === '/api/workspaces') return response({ workspaces: [workspace] });
    if (options?.method === 'POST')
      return Promise.resolve({
        ok: false,
        status: 403,
        json: async () => ({
          error: 'Sign in with Google again to create a key.',
          code: 'google_reauthentication_required',
        }),
      });
    return response({
      tokens: [],
      google_key_approval_expires_at: Math.floor(Date.now() / 1000) + 300,
    });
  });
  const user = userEvent.setup();
  render(<AgentAccess passwordEnabled={false} googleLinked />);
  await screen.findByText('No agent keys yet.');
  await user.click(screen.getByRole('button', { name: 'New agent key' }));
  await user.type(screen.getByLabelText('Key name'), 'Expired agent');
  await user.click(screen.getByRole('button', { name: 'Create key' }));
  const dialog = within(screen.getByRole('dialog'));
  expect(await dialog.findByRole('alert')).toHaveProperty(
    'textContent',
    'Sign in with Google again to create a key.',
  );
  expect(dialog.getByRole('link', { name: 'Sign in with Google again' }).getAttribute('href')).toBe(
    '/api/auth/google/start',
  );
  expect(dialog.getByRole('button', { name: 'Create key' }).disabled).toBe(true);
});

it('keeps key creation disabled for other passwordless accounts', async () => {
  render(<AgentAccess passwordEnabled={false} />);
  await screen.findByText(
    'Creating agent keys requires a Data Genie password or a Google sign-in.',
  );
  expect(screen.getByRole('button', { name: 'New agent key' }).disabled).toBe(true);
  expect(screen.queryByRole('link', { name: 'Sign in with Google again' })).toBeNull();
});

it('limits viewer creation to report reading and revokes without touching other keys', async () => {
  fetch.mockImplementation((path) =>
    response(
      path === '/api/workspaces'
        ? { workspaces: [{ ...workspace, role: 'viewer' }] }
        : { tokens: [token] },
    ),
  );
  const user = userEvent.setup();
  render(<AgentAccess passwordEnabled />);
  await user.click(await screen.findByRole('button', { name: 'New agent key' }));
  const dialog = screen.getByRole('dialog');
  expect(within(dialog).getAllByRole('checkbox')).toHaveLength(1);
  expect(within(dialog).getByLabelText('Read reports')).toBeTruthy();
  await user.click(within(dialog).getByLabelText('Read reports'));
  expect(within(dialog).getByRole('button', { name: 'Create key' }).disabled).toBe(false);
  await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
  await user.click(screen.getByRole('button', { name: 'Revoke Research' }));
  await screen.findByText('Research revoked. It can no longer make requests.');
  expect(screen.queryByRole('button', { name: 'Revoke Research' })).toBeNull();
  expect(fetch.mock.calls.find(([path]) => path === '/api/agent-tokens/revoke')).toBeTruthy();
});

it('can retry loading agent connections after a temporary error', async () => {
  fetch.mockRejectedValue(new Error('Temporary connection problem'));
  const user = userEvent.setup();
  render(<AgentAccess passwordEnabled />);
  await screen.findByRole('alert');
  fetch.mockImplementation((path) =>
    response(path === '/api/workspaces' ? { workspaces: [workspace] } : { tokens: [] }),
  );
  await user.click(screen.getByRole('button', { name: 'Try again' }));
  await screen.findByText('No agent keys yet.');
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.getByRole('button', { name: 'New agent key' }).disabled).toBe(false);
});

it('opens an agent review link as saved history, then explicitly resumes the right session', async () => {
  history.replaceState({}, '', '/history?agent_session=agent-session');
  fetch.mockImplementation((path) =>
    response(
      path === '/api/sessions'
        ? {
            sessions: [
              {
                session_id: 'agent-session',
                database: 'Studio.sqlite3',
                started_at: '2026-11-11T12:00:00Z',
              },
            ],
          }
        : { requests: [], total: 0, has_more: false },
    ),
  );
  const open = vi.fn().mockResolvedValue({});
  render(
    <Router>
      <HistoryPage workbench={{ session: null, open, workingCommands: new Set() }} />
    </Router>,
  );
  await userEvent.setup().click(await screen.findByRole('button', { name: 'Review in workspace' }));
  await waitFor(() => expect(open).toHaveBeenCalledWith({}, 'agent-session'));
  expect(location.pathname).toBe('/app');
});
