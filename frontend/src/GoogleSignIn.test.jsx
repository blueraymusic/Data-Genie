import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AuthPage from './pages/AuthPage';
import { Router } from './lib/router';

const auth = vi.hoisted(() => ({}));
vi.mock('./context/AuthContext', () => ({ useAuth: () => auth }));
vi.mock('./context/ThemeContext', () => ({ useTheme: () => ({ theme: 'dark', toggle: vi.fn() }) }));
const localUser = {
  account_id: 1,
  first_name: 'Ana',
  last_name: 'Brooks',
  email: 'ana@example.test',
  password_enabled: true,
  google_linked: false,
};
const response = (data, status = 200) =>
  Promise.resolve({ ok: status < 400, status, json: async () => data });
beforeEach(() => {
  history.replaceState({}, '', '/signin');
  window.scrollTo = vi.fn();
  Element.prototype.scrollIntoView = vi.fn();
  Object.assign(auth, {
    user: { ...localUser },
    authenticate: vi.fn(),
    changePassword: vi.fn(),
    error: '',
    connectionError: false,
  });
  vi.stubGlobal(
    'fetch',
    vi.fn(() => response({ google: { enabled: true } })),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Google sign-in', () => {
  it.each(['/signin', '/signup'])(
    'offers a native provider redirect on %s alongside email authentication',
    async (path) => {
      history.replaceState({}, '', path);
      render(
        <Router>
          <AuthPage />
        </Router>,
      );
      const link = await screen.findByRole('link', {
        name: path === '/signup' ? 'Sign up with Google' : 'Continue with Google',
      });
      expect(link.getAttribute('href')).toBe('/api/auth/google/start');
      expect(screen.getByLabelText('Password', { exact: true })).toBeTruthy();
      expect(
        screen.getByRole('button', {
          name: path === '/signup' ? 'Continue' : 'Log in',
          exact: true,
        }),
      ).toBeTruthy();
    },
  );
  it('explains unavailable Google sign-up on a local preview and keeps email signup usable', async () => {
    history.replaceState({}, '', '/signup');
    fetch.mockImplementation(() => response({ google: { enabled: false } }));
    render(
      <Router>
        <AuthPage />
      </Router>,
    );
    const google = await screen.findByRole('button', { name: 'Sign up with Google' });
    expect(google.disabled).toBe(true);
    expect(document.getElementById(google.getAttribute('aria-describedby')).textContent).toContain(
      'Google sign-up isn’t configured in this preview.',
    );
    expect(screen.getByRole('link', { name: 'Open live sign-up' }).getAttribute('href')).toBe(
      'https://data-genie.space/signup',
    );
    expect(screen.getByRole('button', { name: 'Continue', exact: true }).disabled).toBe(false);
  });

  it.each([false, 'failed'])(
    'keeps local sign-in usable when the provider is %s',
    async (enabled) => {
      fetch.mockImplementation(() =>
        enabled === 'failed'
          ? response({ error: 'Unavailable' }, 503)
          : response({ google: { enabled } }),
      );
      render(
        <Router>
          <AuthPage />
        </Router>,
      );
      await waitFor(() =>
        expect(fetch).toHaveBeenCalledWith('/api/auth/providers', expect.anything()),
      );
      expect(screen.queryByRole('link', { name: 'Continue with Google' })).toBeNull();
      expect(screen.getByLabelText('Password', { exact: true })).toBeTruthy();
      expect(screen.getByRole('button', { name: 'Log in', exact: true }).disabled).toBe(false);
    },
  );
  it('clears the previous workspace selection before an account switch', async () => {
    sessionStorage.setItem(
      'data-genie-session',
      JSON.stringify({ session_id: 'previous-account' }),
    );
    render(
      <Router>
        <AuthPage />
      </Router>,
    );
    const link = await screen.findByRole('link', { name: 'Continue with Google' });
    link.addEventListener('click', (event) => event.preventDefault());
    await userEvent.setup().click(link);
    expect(sessionStorage.getItem('data-genie-session')).toBeNull();
  });
  it('does not offer Microsoft or treat its availability as Google availability', async () => {
    fetch.mockImplementation(() => response({ microsoft: { enabled: true } }));
    render(
      <Router>
        <AuthPage />
      </Router>,
    );
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith('/api/auth/providers', expect.anything()),
    );
    expect(screen.queryByRole('link', { name: /Continue with/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Log in', exact: true }).disabled).toBe(false);
  });
  it('does not redirect or clear the saved workspace while password login is pending', async () => {
    const events = userEvent.setup();
    auth.authenticate.mockReturnValue(new Promise(() => {}));
    sessionStorage.setItem('data-genie-session', JSON.stringify({ session_id: 'current' }));
    render(
      <Router>
        <AuthPage />
      </Router>,
    );
    const link = await screen.findByRole('link', { name: 'Continue with Google' });
    await events.type(screen.getByLabelText('Email', { exact: true }), 'ana@example.test');
    await events.type(screen.getByLabelText('Password', { exact: true }), 'current passphrase');
    await events.click(screen.getByRole('button', { name: 'Log in', exact: true }));
    expect(link.getAttribute('aria-disabled')).toBe('true');
    expect(link.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))).toBe(
      false,
    );
    expect(JSON.parse(sessionStorage.getItem('data-genie-session'))).toEqual({
      session_id: 'current',
    });
  });
  it('shows a safe error without rendering provider response text', async () => {
    history.replaceState({}, '', '/signin?google_error=%3Cscript%3Ebad%3C/script%3E');
    render(
      <Router>
        <AuthPage />
      </Router>,
    );
    expect(screen.getByRole('alert').textContent).toBe(
      'Google sign-in could not be completed. Please try again.',
    );
    expect(screen.queryByText(/<script>/)).toBeNull();
    expect(await screen.findByRole('link', { name: 'Continue with Google' })).toBeTruthy();
  });
  it('offers password sign-in and reset when the email is already registered', () => {
    history.replaceState({}, '', '/signin?google_error=account_exists');
    render(
      <Router>
        <AuthPage />
      </Router>,
    );
    expect(screen.getByRole('alert').textContent).toBe(
      'You already have a Data Genie account with the email you selected in Google. Enter that address in Email and your Data Genie password in Password, then select Log in. To reset your password, select “Forgot password?” next to the Password field.',
    );
    expect(screen.getByRole('link', { name: 'Forgot password?' }).getAttribute('href')).toBe(
      '/forgot-password',
    );
  });
  it('explains sign-in throttling without encouraging immediate retries', () => {
    history.replaceState({}, '', '/signin?google_error=rate_limited');
    render(
      <Router>
        <AuthPage />
      </Router>,
    );
    expect(screen.getByRole('alert').textContent).toBe(
      'Too many sign-in attempts. Wait a few minutes before trying again.',
    );
  });
  it.each(['toString', '__proto__', 'constructor'])(
    'treats inherited object names as unknown error codes: %s',
    (code) => {
      history.replaceState({}, '', '/signin?google_error=' + code);
      render(
        <Router>
          <AuthPage />
        </Router>,
      );
      expect(screen.getByRole('alert').textContent).toBe(
        'Google sign-in could not be completed. Please try again.',
      );
    },
  );
});
