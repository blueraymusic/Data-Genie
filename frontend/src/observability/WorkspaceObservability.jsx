import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { ObservabilityDashboard } from './ObservabilityDashboard';

export default function WorkspaceObservability() {
  const [workspaces, setWorkspaces] = useState(null);
  const [workspaceId, setWorkspaceId] = useState('');
  const [feed, setFeed] = useState(null);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    api('/api/workspaces', { signal: controller.signal })
      .then(({ workspaces = [] }) => {
        if (controller.signal.aborted) return;
        const owned = workspaces.filter((item) => item.role === 'owner' && !item.archived_at);
        setWorkspaces(owned);
        setWorkspaceId(owned[0]?.workspace_id || '');
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    if (!workspaceId) return;
    const controller = new AbortController();
    api('/api/workspaces/' + encodeURIComponent(workspaceId) + '/observability', {
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) setFeed({ workspaceId, data });
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [workspaceId, refresh]);
  const current = feed?.workspaceId === workspaceId ? feed.data : null;
  const controls = (
    <div className="event-controls">
      {Boolean(workspaces?.length) && (
        <label className="source-select">
          Workspace
          <select
            value={workspaceId}
            onChange={(event) => {
              setWorkspaceId(event.target.value);
              setError('');
            }}
          >
            {workspaces.map((item) => (
              <option key={item.workspace_id} value={item.workspace_id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
      )}
      <button
        type="button"
        className="btn quiet"
        disabled={!workspaceId}
        onClick={() => {
          setError('');
          setRefresh((value) => value + 1);
        }}
      >
        Refresh
      </button>
      {import.meta.env.DEV && (
        <a className="btn quiet" href="/developer-observability.html">
          View demonstration
        </a>
      )}
    </div>
  );
  if (!current || error) {
    return (
      <section className="observability">
        <h1>Developer observability</h1>
        {controls}
        {error ? (
          <p className="err" role="alert">
            {error}
          </p>
        ) : (
          <p role="status">
            {workspaces?.length === 0
              ? 'Workspace owners can view observability.'
              : 'Loading workspace events…'}
          </p>
        )}
      </section>
    );
  }
  return (
    <ObservabilityDashboard
      key={workspaceId}
      events={current.events}
      end={current.end}
      active={current.active}
      controls={controls}
    />
  );
}
