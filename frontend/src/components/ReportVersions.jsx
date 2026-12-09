import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { ReportCharts } from './ReportCharts';

export function ReportVersions({ path, onBack, onRestored, onRestoring }) {
  const [history, setHistory] = useState(null);
  const [selected, setSelected] = useState('');
  const [comparison, setComparison] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api(path, { signal: controller.signal })
      .then((result) => {
        if (!controller.signal.aborted) setHistory(result);
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [path]);

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    api(path + '/' + selected, { signal: controller.signal })
      .then((result) => {
        if (!controller.signal.aborted) setComparison(result);
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [path, selected]);

  async function restore() {
    if (busy || !confirmed || String(comparison?.version.version) !== selected) return;
    setBusy(true);
    onRestoring(true);
    setError('');
    try {
      const result = await api(path + '/' + selected + '/restore', {
        method: 'POST',
        body: {
          current_version: comparison.current.version,
          live_revision: comparison.live_revision,
        },
      });
      onRestored(result.version);
    } catch (failure) {
      setError(failure.message);
      setConfirmed(false);
    } finally {
      setBusy(false);
      onRestoring(false);
    }
  }

  return (
    <section className="report-reader report-versions" aria-labelledby="reportVersions">
      <header>
        <h2 id="reportVersions">Version history</h2>
        <button type="button" className="btn quiet" disabled={busy} onClick={onBack}>
          Back to report
        </button>
      </header>
      {error && (
        <p role="alert" className="err">
          {error}
        </p>
      )}
      {history ? (
        <label>
          Saved version
          <select
            disabled={busy}
            value={selected}
            onChange={(event) => {
              setSelected(event.target.value);
              setConfirmed(false);
              setComparison(null);
              setError('');
            }}
          >
            <option value="">Choose a version</option>
            {history.versions.map((version) => (
              <option key={version.version} value={version.version}>
                {[
                  version.version === history.current_version
                    ? `Version ${version.version} (current)`
                    : `Version ${version.version}`,
                  [version.first_name, version.last_name].filter(Boolean).join(' ') ||
                    'Author unavailable',
                  new Date(version.saved_at * 1000).toLocaleString(),
                  version.restored_from && `Restored from version ${version.restored_from}`,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </option>
            ))}
          </select>
        </label>
      ) : (
        !error && <p role="status">Loading versions…</p>
      )}
      {selected && !comparison && !error && <p role="status">Loading comparison…</p>}
      {comparison && (
        <>
          <div className="report-version-comparison">
            {[
              ['Current report', comparison.current],
              ['Selected version', comparison.version],
            ].map(([label, item]) => (
              <article key={label} className="report-version-panel">
                <h3>
                  {label} · Version {item.version}
                </h3>
                <strong>{item.title}</strong>
                <p className="report-version-text">{item.body}</p>
                <ReportCharts charts={item.charts} />
              </article>
            ))}
          </div>
          {comparison.version.version !== comparison.current.version &&
            (confirmed ? (
              <div className="report-delete-confirm">
                <p>Restore this content as a new version?</p>
                <div className="report-delete-actions">
                  <button
                    type="button"
                    className="btn"
                    disabled={busy}
                    onClick={() => setConfirmed(false)}
                  >
                    Cancel
                  </button>
                  <button type="button" className="btn pri" disabled={busy} onClick={restore}>
                    {busy ? 'Restoring…' : 'Confirm restore'}
                  </button>
                </div>
              </div>
            ) : (
              <button type="button" className="btn pri" onClick={() => setConfirmed(true)}>
                Restore as a new version
              </button>
            ))}
        </>
      )}
    </section>
  );
}
