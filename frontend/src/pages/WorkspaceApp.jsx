import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { useWorkbench } from '../hooks/useWorkbench';
import { useEnterMotion } from '../hooks/useMotion';
import { useAuth } from '../context/AuthContext';
import { useRouter } from '../lib/router';
import { schemaStatement } from '../lib/schemaSql';
import { AuthShell } from '../components/AuthShell';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import { TableRail } from '../components/TableRail';
import { Modal } from '../components/Modal';
import { PersonalWorkspace } from '../components/PersonalWorkspace';
import { WorkspaceTabs } from '../components/WorkspaceTabs';
import { WorkspaceWalkthrough, useWorkspaceWalkthrough } from '../components/WorkspaceWalkthrough';
import {
  walkthroughSQL,
  walkthroughTeam,
  walkthroughWorkbench,
} from '../data/workspaceWalkthrough';
import DatabaseChooser from './DatabaseChooser';
import AskPage from './AskPage';
import StructurePage from './StructurePage';
import HistoryPage from './HistoryPage';
import AccountPage from './AccountPage';
import DatabasesPage from './DatabasesPage';
import SqlPage from './SqlPage';
const WorkspacesPage = lazy(() => import('./WorkspacesPage'));
const ObservabilityDashboard = lazy(() => import('../observability/WorkspaceObservability'));
import { databaseAccess } from '../lib/access';
import { DatabaseAccess } from '../components/DatabaseAccess';
export const viewRoutes = {
  ask: '/app?view=ask',
  schema: '/app?view=structure',
  history: '/history',
  account: '/account',
  connect: '/databases',
  sql: '/app?view=sql',
  workspaces: '/workspaces',
  observability: '/developer/observability',
};
export function viewFromRoute(route) {
  if (route.split(/[?#]/)[0] === viewRoutes.observability) return 'observability';
  if (route.startsWith('/workspaces')) return 'workspaces';
  if (route.startsWith('/history')) return 'history';
  if (route.startsWith('/account')) return 'account';
  if (route.startsWith('/databases')) return 'connect';
  const value = new URLSearchParams((route.split('?')[1] || '').split('#')[0]).get('view');
  return value === 'structure' ? 'schema' : value === 'sql' ? 'sql' : 'ask';
}
const titles = {
  ask: 'Workspace',
  schema: 'Structure',
  history: 'History',
  account: 'Account',
  connect: 'Databases',
  sql: 'SQL',
  workspaces: 'Workspaces',
  observability: 'Developer observability',
};

export default function WorkspaceApp() {
  const { user, logout } = useAuth();
  const workbench = useWorkbench(user);
  const surface = useRef(null);
  const tour = useWorkspaceWalkthrough(surface, !workbench.loading && !workbench.restoreError);
  return (
    <>
      <div className="walkthrough-surface" ref={surface} inert={tour.step ? true : undefined}>
        <WorkspaceContent
          user={user}
          logout={logout}
          liveWorkbench={workbench}
          tourStep={tour.step}
        />
      </div>
      {tour.step && <WorkspaceWalkthrough surface={surface} {...tour} />}
    </>
  );
}

function WorkspaceContent({ user, logout, liveWorkbench, tourStep }) {
  const { route, navigate } = useRouter();
  const [tourView, , , , example] = tourStep || [];
  const workbench = tourView ? walkthroughWorkbench(tourView, example) : liveWorkbench;
  const [selected, setSelected] = useState(''),
    [railOpen, setRailOpen] = useState(false),
    [draft, setDraft] = useState(''),
    [sqlDraft, setSqlDraft] = useState(''),
    [modal, setModal] = useState(null),
    [tableName, setTableName] = useState(''),
    [dialogError, setDialogError] = useState('');
  const [savedMode, setSavedMode] = useState(() => {
    try {
      const key = 'dg-request-mode:' + user.account_id;
      const saved = localStorage.getItem(key);
      if (saved === 'keywords') {
        try {
          localStorage.setItem(key, 'sql');
        } catch {}
        return 'sql';
      }
      return saved === 'sql' ? 'sql' : 'gemini';
    } catch {
      return 'gemini';
    }
  });
  const railTrigger = useRef(null),
    wasRailOpen = useRef(false);
  const content = useRef(null),
    liveView = viewFromRoute(route),
    view = tourView || liveView,
    session = workbench.session;
  const activeTable = tourView ? session?.tables[0] || '' : selected;
  const inWorkspace = ['ask', 'schema', 'sql'].includes(view);
  useEffect(() => {
    if (railOpen) {
      const rail = document.getElementById('tableRail');
      rail?.scrollIntoView({ block: 'start', behavior: 'auto' });
      rail?.querySelector('input')?.focus({ preventScroll: true });
    } else if (wasRailOpen.current) {
      railTrigger.current?.focus({ preventScroll: true });
      railTrigger.current?.scrollIntoView({ block: 'nearest', behavior: 'auto' });
    }
    wasRailOpen.current = railOpen;
  }, [railOpen]);
  const access = databaseAccess(session);
  useEnterMotion(
    content,
    `${liveView}:${liveWorkbench.session?.session_id || ''}:${liveWorkbench.loading}`,
    !tourView,
  );
  const mode = session && !session.ai?.enabled ? 'sql' : savedMode;
  const disabled = workbench.busy || workbench.pending || workbench.workingCommands.size > 0;
  useEffect(() => {
    if (liveWorkbench.session && !liveWorkbench.session.tables.includes(selected))
      setSelected(liveWorkbench.session.tables[0] || '');
  }, [liveWorkbench.session, selected]);
  useEffect(() => {
    setDraft('');
    setSqlDraft('');
  }, [liveWorkbench.session?.session_id]);
  useEffect(() => {
    const current = liveWorkbench.session;
    const tables = current?.conversation_context?.tables || [];
    if (tables.length === 1 && current.tables.includes(tables[0])) setSelected(tables[0]);
  }, [liveWorkbench.session?.conversation_context?.request, liveWorkbench.session?.session_id]);
  useEffect(() => {
    document.title = titles[liveView] + ' | Data Genie';
    content.current?.scrollTo(0, 0);
    setRailOpen(false);
  }, [liveView]);
  function go(next) {
    navigate(viewRoutes[next]);
  }
  function setMode(value) {
    if (!['gemini', 'sql'].includes(value)) return;
    setSavedMode(value);
    try {
      localStorage.setItem('dg-request-mode:' + user.account_id, value);
    } catch {}
  }
  function opened(data, replace = false) {
    navigate(viewRoutes[savedMode === 'sql' || !data.ai?.enabled ? 'sql' : 'ask'], replace);
  }
  function newTable() {
    if (!access.permissions.structure) {
      workbench.setMessage('Your current database access does not allow changes to tables.');
      return;
    }
    setDialogError('');
    setTableName('');
    setModal('table');
  }
  async function prepareTable(event) {
    event.preventDefault();
    if (!access.permissions.structure || disabled) return;
    let sql;
    try {
      sql = schemaStatement({
        action: 'create-table',
        name: tableName,
        tables: session.tables.map((name) => ({ name })),
        session,
      });
    } catch (error) {
      setDialogError(error.message);
      return;
    }
    setModal(null);
    go('sql');
    await workbench.submit(sql, true);
  }
  async function finish() {
    setDialogError('');
    try {
      await workbench.end();
      if (modal === 'signout') await logout();
      setModal(null);
      navigate(modal === 'signout' ? '/' : '/databases', true);
    } catch (error) {
      setDialogError(error.message);
    }
  }
  function reuse(request) {
    const raw =
      request.raw_sql ||
      (request.commands?.length === 1 &&
        typeof request.commands[0].sql === 'string' &&
        request.text.trim().replace(/;$/, '') === request.commands[0].sql.trim().replace(/;$/, ''));
    if (raw) {
      setSqlDraft(request.text);
      go('sql');
    } else {
      setDraft(request.text);
      go('ask');
    }
  }
  if (view === 'observability')
    return (
      <PersonalWorkspace user={user} view={view} onNavigate={go} logout={logout}>
        {import.meta.env.DEV || user.developer_observability ? (
          <Suspense fallback={<p role="status">Loading observability…</p>}>
            <ObservabilityDashboard />
          </Suspense>
        ) : (
          <p>Developer observability is disabled on this installation.</p>
        )}
      </PersonalWorkspace>
    );
  if (workbench.loading)
    return (
      <AuthShell title="Opening your workspace." lead="Restoring your database and saved requests.">
        <p role="status">Loading…</p>
      </AuthShell>
    );
  if (workbench.restoreError)
    return (
      <AuthShell
        title="Couldn’t open your saved database."
        lead="Retry to return to your workspace."
      >
        <p className="err" role="alert">
          {workbench.restoreError}
        </p>
        <div className="gate-recovery-actions">
          <button className="btn pri" type="button" onClick={workbench.retryRestore}>
            Retry connection
          </button>
          <button
            className="btn"
            type="button"
            onClick={() => {
              workbench.skipRestore();
              go('connect');
            }}
          >
            Choose another database
          </button>
        </div>
      </AuthShell>
    );
  if (
    view === 'workspaces' ||
    (session && !access.canRead && !['connect', 'account'].includes(view))
  )
    return (
      <PersonalWorkspace
        user={user}
        view="workspaces"
        onNavigate={go}
        logout={logout}
        preview={workbench.preview}
      >
        <Suspense
          fallback={
            <p className="workspace-loading" role="status">
              Loading workspaces…
            </p>
          }
        >
          <WorkspacesPage
            workbench={workbench}
            onOpened={opened}
            preview={tourView ? walkthroughTeam : undefined}
            initialWorkspaceId={
              tourView
                ? walkthroughTeam.details.workspace.workspace_id
                : new URLSearchParams((route.split('?')[1] || '').split('#')[0]).get('workspace')
            }
          />
        </Suspense>
      </PersonalWorkspace>
    );
  if (session && !access.canRead && view === 'account')
    return (
      <PersonalWorkspace user={user} view={view} onNavigate={go} logout={logout}>
        <AccountPage {...{ workbench, mode, setMode }} />
      </PersonalWorkspace>
    );
  if (session && !access.canRead && view === 'connect')
    return <DatabaseChooser workbench={workbench} onOpened={opened} />;
  if (!session) {
    if (['history', 'account'].includes(view))
      return (
        <PersonalWorkspace user={user} view={view} onNavigate={go} logout={logout}>
          {view === 'account' ? (
            <AccountPage {...{ workbench, mode, setMode }} />
          ) : (
            <HistoryPage workbench={workbench} onReuse={reuse} />
          )}
        </PersonalWorkspace>
      );
    return (
      <DatabaseChooser
        workbench={workbench}
        previewMode={tourView === 'entry' ? example || 'create' : undefined}
        onOpened={(data) => {
          const explicitView = new URLSearchParams((route.split('?')[1] || '').split('#')[0]).get(
            'view',
          );
          if (
            route.split(/[?#]/)[0] !== '/app' ||
            !['ask', 'sql', 'structure'].includes(explicitView)
          )
            opened(data, true);
        }}
      />
    );
  }
  return (
    <div className="workspace-page">
      <a className="skip-link" href="#workspaceContent">
        Skip to main content
      </a>
      <div id="app" className={['ask', 'sql'].includes(view) ? 'query-workspace' : undefined}>
        <WorkspaceHeader
          identity={user}
          session={session}
          view={view}
          onNavigate={go}
          onEnd={(signout) => {
            setDialogError('');
            setModal(signout ? 'signout' : 'end');
          }}
          disabled={disabled}
          preview={workbench.preview}
        />
        <div className="dashboard-body">
          <TableRail
            key={session.session_id}
            {...{ session, setSelected }}
            selected={activeTable}
            open={railOpen}
            onClose={() => setRailOpen(false)}
            onNewTable={newTable}
            onNavigate={go}
            disabled={disabled || !access.permissions.structure}
          />
          <div className="main">
            {inWorkspace && (
              <div className="workspace-toolbar">
                <nav className="view-tabs" aria-label="Workspace views">
                  <button
                    className={view === 'ask' ? 'on' : undefined}
                    aria-current={view === 'ask' ? 'page' : undefined}
                    onClick={() => go('ask')}
                  >
                    Ask
                  </button>
                  <button
                    className={view === 'sql' ? 'on' : undefined}
                    aria-current={view === 'sql' ? 'page' : undefined}
                    onClick={() => go('sql')}
                  >
                    SQL
                  </button>
                  <button
                    className={view === 'schema' ? 'on' : undefined}
                    aria-current={view === 'schema' ? 'page' : undefined}
                    onClick={() => go('schema')}
                  >
                    Structure
                  </button>
                </nav>
                <button
                  className="text-button rail-toggle"
                  ref={railTrigger}
                  aria-expanded={railOpen}
                  aria-controls="tableRail"
                  onClick={() => setRailOpen(!railOpen)}
                >
                  Tables & database
                </button>
              </div>
            )}
            <main
              className={'content' + (['ask', 'sql'].includes(view) ? ' ask-content' : '')}
              id="workspaceContent"
              tabIndex="-1"
              ref={content}
            >
              {inWorkspace && (
                <div className="connection-summary" aria-label="Current database">
                  <div className="connection-title">
                    <span className="db-source">
                      {{
                        created: 'New database',
                        demo: 'Demo sample data',
                        uploaded: 'Attached SQLite file',
                        postgresql: 'Connected PostgreSQL',
                      }[session.source] || 'Connected database'}
                    </span>
                    <strong>{session.database}</strong>
                    <span className="small muted">
                      {session.tables.length} {session.tables.length === 1 ? 'table' : 'tables'}
                    </span>
                  </div>
                  {session.tables.length > 0 && (
                    <div className="mobile-context mobile-db-controls">
                      <label className="table-selector">
                        Table
                        <select
                          value={activeTable}
                          onChange={(event) => setSelected(event.target.value)}
                          aria-label="Table for suggested requests"
                        >
                          {session.tables.map((table) => (
                            <option key={table}>{table}</option>
                          ))}
                        </select>
                      </label>
                      <button
                        className="btn add-table"
                        type="button"
                        aria-label="Create a new table"
                        aria-haspopup="dialog"
                        disabled={disabled || !access.permissions.structure}
                        onClick={newTable}
                      >
                        +
                      </button>
                    </div>
                  )}
                  {session.source === 'demo' && (
                    <p className="demo-notice">Sample data. Your own files stay separate.</p>
                  )}
                  <DatabaseAccess session={session} />
                </div>
              )}
              {workbench.message && (
                <p className="status-note" role="status">
                  {workbench.message}
                </p>
              )}
              {view === 'ask' && (
                <AskPage
                  {...{ workbench, setDraft }}
                  selected={activeTable}
                  draft={tourView ? '' : draft}
                  onNewTable={newTable}
                />
              )}
              {view === 'schema' && <StructurePage workbench={workbench} />}
              {view === 'history' && <HistoryPage workbench={workbench} onReuse={reuse} />}
              {view === 'account' && <AccountPage {...{ workbench, mode, setMode }} />}
              {view === 'connect' && <DatabasesPage workbench={workbench} onOpened={opened} />}
              {view === 'sql' && (
                <SqlPage
                  workbench={workbench}
                  selected={activeTable}
                  draft={tourView ? walkthroughSQL : sqlDraft}
                  setDraft={setSqlDraft}
                  onNewTable={newTable}
                />
              )}
            </main>
          </div>
        </div>
      </div>
      <WorkspaceTabs view={view} onNavigate={go} session={session} preview={workbench.preview} />
      {modal === 'table' && (
        <Modal titleId="newTableTitle" onClose={() => setModal(null)}>
          <form onSubmit={prepareTable}>
            <h2 id="newTableTitle">New table</h2>
            <p className="muted">
              Choose a name. The table starts with an id primary key; add other columns through a
              request.
            </p>
            <label htmlFor="newTableName">Table name</label>
            <input
              id="newTableName"
              autoFocus
              value={tableName}
              onChange={(event) => setTableName(event.target.value)}
              maxLength={100}
              placeholder="e.g. books"
              required
            />
            {dialogError && (
              <p className="err" role="status">
                {dialogError}
              </p>
            )}
            <p className="dialog-actions">
              <button className="btn" type="button" onClick={() => setModal(null)}>
                Cancel
              </button>
              <button className="btn pri">Review table</button>
            </p>
          </form>
        </Modal>
      )}
      {['end', 'signout'].includes(modal) && (
        <Modal titleId="endTitle" onClose={() => setModal(null)}>
          <h2 id="endTitle">
            {modal === 'signout' ? 'Sign out and end this session?' : 'End this session?'}
          </h2>
          <p>Your requests, SQL, and results for {session.database} stay in History.</p>
          {dialogError && (
            <p className="err" role="status">
              {dialogError}
            </p>
          )}
          <div className="dialog-actions">
            <button
              className="btn"
              autoFocus
              disabled={workbench.busy}
              onClick={() => setModal(null)}
            >
              Keep working
            </button>
            <button className="btn pri" disabled={workbench.busy} onClick={finish}>
              {workbench.busy ? 'Ending…' : modal === 'signout' ? 'Sign out' : 'End session'}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
