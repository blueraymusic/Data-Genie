import { Component, lazy, Suspense, useEffect, useLayoutEffect, useState } from 'react';
import { Router, useRouter } from './lib/router';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ThemeProvider } from './context/ThemeContext';
import { AuthShell } from './components/AuthShell';
import { HelpChat } from './components/HelpChat';
import HomePage from './pages/HomePage';
import FaqPage from './pages/FaqPage';
import ContactPage from './pages/ContactPage';
import TermsPage from './pages/TermsPage';
import AuthPage, { isGoogleSignupVerification } from './pages/AuthPage';
import PasswordRecoveryPage from './pages/PasswordRecoveryPage';
import AgentConsentPage from './pages/AgentConsentPage';
import { captureAgentAuthorization, pendingAgentAuthorization } from './lib/agentAuthorization';
import { captureWorkspaceInvitation, readWorkspaceInvitation } from './lib/workspaceInvites';

const WorkspaceApp = lazy(() => import('./pages/WorkspaceApp'));

function ProtectedPages() {
  const { user, loading, error, connectionError, refresh } = useAuth(),
    { pathname, route, navigate } = useRouter();
  const [retrying, setRetrying] = useState(false);
  const authPage = pathname === '/signin' || pathname === '/signup';
  const googleVerification = isGoogleSignupVerification(route);
  const finishingLogin = user && authPage && !googleVerification;
  useLayoutEffect(() => {
    captureAgentAuthorization(route);
    if (captureWorkspaceInvitation(route)) navigate('/workspaces', true);
  }, [route, navigate]);
  useEffect(() => {
    if (!loading && !user && !authPage && !connectionError) navigate('/signin', true);
    if (!loading && finishingLogin)
      navigate(
        pendingAgentAuthorization() || (readWorkspaceInvitation() ? '/workspaces' : '/databases'),
        true,
      );
  }, [loading, user, pathname, authPage, finishingLogin, connectionError, navigate]);
  if (loading || finishingLogin)
    return (
      <AuthShell title="A moment, please." lead="Checking your login.">
        <p role="status">Loading…</p>
      </AuthShell>
    );
  if (!user && !authPage && connectionError)
    return (
      <AuthShell title="Couldn’t check your login." lead="Try again to return to this page.">
        <p className="err" role="alert">
          {error}
        </p>
        <button
          className="btn pri"
          type="button"
          disabled={retrying}
          onClick={async () => {
            setRetrying(true);
            try {
              await refresh();
            } catch {
              // The auth provider displays the latest connection error.
            } finally {
              setRetrying(false);
            }
          }}
        >
          {retrying ? 'Checking connection…' : 'Retry connection'}
        </button>
      </AuthShell>
    );
  return user && !googleVerification ? (
    pathname === '/connect-agent' ? (
      <AgentConsentPage />
    ) : (
      <Suspense
        fallback={
          <AuthShell title="A moment, please." lead="Opening your workspace.">
            <p role="status">Loading…</p>
          </AuthShell>
        }
      >
        <WorkspaceApp key={user.account_id} />
      </Suspense>
    )
  ) : (
    <AuthPage />
  );
}
function Pages() {
  const { pathname } = useRouter();
  if (['/', '/index.html'].includes(pathname)) return <HomePage />;
  if (['/faq', '/faq.html'].includes(pathname)) return <FaqPage />;
  if (['/contact', '/contact.html'].includes(pathname)) return <ContactPage />;
  if (pathname === '/terms') return <TermsPage />;
  if (['/forgot-password', '/reset-password'].includes(pathname))
    return <PasswordRecoveryPage key={pathname} />;
  return <ProtectedPages />;
}
class ErrorBoundary extends Component {
  state = { error: null };
  static getDerivedStateFromError(error) {
    return { error };
  }
  render() {
    if (this.state.error)
      return (
        <div className="workspace-page">
          <section className="gate">
            <h1>The page could not be displayed.</h1>
            <p>Your database changes and saved history remain on the server.</p>
            <a className="btn pri" href="/">
              Reload homepage
            </a>
          </section>
        </div>
      );
    return this.props.children;
  }
}
function SiteContent() {
  const { user } = useAuth();
  return (
    <>
      <Pages />
      <HelpChat key={user?.account_id ?? 'public'} />
    </>
  );
}

export default function App() {
  return (
    <ErrorBoundary>
      <Router>
        <ThemeProvider>
          <AuthProvider>
            <SiteContent />
          </AuthProvider>
        </ThemeProvider>
      </Router>
    </ErrorBoundary>
  );
}
