import { useEffect, useState } from 'react';
import { AuthShell } from '../components/AuthShell';
import { DatabaseForm } from '../components/DatabaseForm';
import { SavedDatabases } from '../components/SavedDatabases';
import { InvitationNotice } from '../components/InvitationNotice';
import { TeamWorkspaceEntry } from '../components/TeamWorkspaceEntry';
import { useAuth } from '../context/AuthContext';
import { useRouter, Link } from '../lib/router';
export default function DatabaseChooser({ workbench, onOpened, previewMode }) {
  const { user, logout } = useAuth(),
    { navigate } = useRouter();
  const [formVersion, setFormVersion] = useState(0),
    [error, setError] = useState('');
  useEffect(() => {
    if (!previewMode) document.title = 'Databases | Data Genie';
  }, [previewMode]);
  async function open(payload, id) {
    const data = await workbench.open(payload, id);
    if (onOpened) onOpened(data);
    else navigate('/app', true);
  }
  return (
    <AuthShell
      variant="databases"
      title="Choose your database."
      lead="Pick up where you left off, or open something new."
    >
      <p className="identity-note account-gate">
        <span>
          {user.first_name} {user.last_name} · {user.email}
        </span>
        <span className="gate-account-actions">
          <Link href="/workspaces">Teams & invitations</Link>
          <Link href="/history">History</Link>
          <Link href="/account">Account</Link>
          {(import.meta.env.DEV || user.developer_observability) && !previewMode && (
            <Link href="/developer/observability">Developer observability</Link>
          )}
          <button
            className="text-button"
            type="button"
            onClick={() => logout().catch((error) => setError(error.message))}
          >
            Log out
          </button>
        </span>
      </p>
      {!previewMode && <InvitationNotice />}
      <div className="database-entry-layout">
        <div className="database-start-options">
          <SavedDatabases
            workbench={workbench}
            onOpened={(data) => (onOpened ? onOpened(data) : navigate('/app', true))}
            onReconnect={() => setFormVersion((value) => value + 1)}
          />
          <TeamWorkspaceEntry
            disabled={Boolean(
              workbench.busy || workbench.pending || workbench.workingCommands?.size,
            )}
          />
        </div>
        <DatabaseForm
          key={previewMode || formVersion}
          initialMode={previewMode || (formVersion ? 'postgresql' : 'create')}
          preview={Boolean(previewMode)}
          onOpen={open}
          busy={workbench.busy}
        />
      </div>
      <p className="err" role="status">
        {error || workbench.message}
      </p>
    </AuthShell>
  );
}
