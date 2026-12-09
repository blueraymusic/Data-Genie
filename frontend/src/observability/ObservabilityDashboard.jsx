import { useState } from 'react';
import './observability.css';
import {
  HOUR,
  OUTCOMES,
  RECOVERY_OUTCOMES,
  SAMPLE_END,
  SOURCES,
  requestBuckets,
  sampleEvents,
  summarize,
} from './events';

const PAGE_SIZE = 8;
const number = new Intl.NumberFormat('en');
const clock = new Intl.DateTimeFormat('en-GB', { timeStyle: 'short', timeZone: 'UTC' });
const date = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', timeZone: 'UTC' });
const tone = {
  Completed: 'success',
  'Stale preview': 'warning',
  Conflict: 'warning',
  Committed: 'success',
  'Not committed': 'neutral',
  Unresolved: 'warning',
  Failed: 'failure',
};

function RequestChart({ buckets, hours, unit }) {
  const ceiling = Math.max(
    4,
    Math.ceil(Math.max(...buckets.map((bucket) => bucket.count)) / 4) * 4,
  );
  const format = hours === 24 ? clock : date;
  return (
    <figure className="volume-chart">
      <figcaption className="sr-only">
        Recorded volume in UTC with failures shown separately in each bar.
      </figcaption>
      <div className="chart-scale" aria-hidden="true">
        {[1, 0.75, 0.5, 0.25, 0].map((value) => (
          <span key={value}>{ceiling * value}</span>
        ))}
      </div>
      <div className="chart-body">
        <div className="chart-bars" role="list" aria-label="Volume by time">
          {buckets.map(({ start, count, failed }) => (
            <div
              key={start}
              className="chart-column"
              role="listitem"
              aria-label={`${format.format(start)}, ${count} ${unit}, ${failed} failures`}
              title={`${format.format(start)} UTC · ${count} ${unit} · ${failed} failures`}
            >
              <div
                className="chart-bar"
                style={{
                  '--volume': `${(count / ceiling) * 100}%`,
                  '--failed': `${count ? (failed / count) * 100 : 0}%`,
                }}
              >
                <span />
              </div>
            </div>
          ))}
        </div>
        <div className="chart-times" aria-hidden="true" style={{ '--columns': buckets.length }}>
          {buckets.map(({ start }, index) =>
            hours !== 24 || index % 4 === 0 ? (
              <span key={start} style={{ gridColumn: index + 1 }}>
                {format.format(start)}
              </span>
            ) : null,
          )}
        </div>
      </div>
    </figure>
  );
}

export function ObservabilityDashboard({
  events = sampleEvents,
  end = SAMPLE_END,
  active,
  controls,
}) {
  const [hours, setHours] = useState(24);
  const [source, setSource] = useState('');
  const [outcome, setOutcome] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const scoped = events.filter(
    (event) =>
      event.time >= end - hours * HOUR && event.time < end && (!source || source === event.source),
  );
  const { count, outcomes, p95 } = summarize(scoped);
  const unit = active ? 'events' : 'requests';
  const matches = scoped.filter((event) => event.event === 'Matching subsequent command').length;
  const term = search.trim().toLowerCase();
  const filtered = scoped
    .filter(
      (event) =>
        (!outcome || event.outcome === outcome) &&
        `${event.event} ${event.resource}`.toLowerCase().includes(term),
    )
    .sort((left, right) => right.time - left.time || right.id - left.id);
  const recovered = RECOVERY_OUTCOMES.reduce((total, status) => total + outcomes[status], 0);
  const pages = Math.ceil(filtered.length / PAGE_SIZE);
  const currentPage = Math.min(page, Math.max(0, pages - 1));
  const start = currentPage * PAGE_SIZE;
  const metrics = [
    [
      active ? 'Recorded events' : 'Requests',
      number.format(count),
      `${outcomes.Failed} failed`,
      'requests',
    ],
    [
      active ? 'P95 execution latency' : 'P95 latency',
      p95 === null ? '—' : `${p95} ms`,
      '',
      'latency',
    ],
    [
      'Stale previews',
      number.format(outcomes['Stale preview']),
      active
        ? `${matches} later ${matches === 1 ? 'command' : 'commands'} with identical SQL`
        : 'Rejected confirmations',
      'stale',
    ],
    [
      active ? 'Unresolved checks' : 'Unresolved executions',
      number.format(outcomes.Unresolved),
      active ? 'Unresolved when checked' : 'Awaiting commit evidence',
      'unresolved',
    ],
  ];
  const filterByOutcome = (value) => {
    setOutcome(value);
    setPage(0);
  };

  return (
    <section className="observability" aria-labelledby="observability-title">
      <header className="dashboard-header">
        <div>
          <h1 id="observability-title">Developer observability</h1>
          <p className="lead">
            {active
              ? 'Database execution, stale previews, and report collaboration.'
              : 'Request latency, stale previews, and database recovery.'}
          </p>
        </div>
        <span className="sample-badge">
          <i aria-hidden="true" /> {active ? 'Local workspace events' : 'Synthetic test events'}
        </span>
      </header>
      {controls}
      {active && (
        <p className="small muted" aria-label="Current activity">
          Current activity · {active.editors} active report editors · {active.reports} reports being
          edited · {active.sessions} open database sessions
        </p>
      )}
      <div className="dashboard-controls">
        <div className="view-tabs" role="group" aria-label="Time range">
          {[24, 168].map((value) => (
            <button
              key={value}
              type="button"
              className={hours === value ? 'on' : undefined}
              aria-pressed={hours === value}
              onClick={() => {
                setHours(value);
                setPage(0);
              }}
            >
              {value === 24 ? 'Last 24 hours' : 'Last 7 days'}
            </button>
          ))}
        </div>
        <label className="source-select">
          <span>Source</span>
          <select
            value={source}
            onChange={(event) => {
              setSource(event.target.value);
              setPage(0);
            }}
          >
            <option value="">All sources</option>
            {SOURCES.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
      </div>

      <dl className="overview-metrics" aria-label="Request summary">
        {metrics.map(([label, value, note, kind]) => (
          <div className={`metric-card metric-${kind}`} key={kind}>
            <dt>{label}</dt>
            <dd>{value}</dd>
            {note && <small>{note}</small>}
          </div>
        ))}
      </dl>

      <div className="dashboard-charts">
        <section className="dashboard-panel traffic-panel" aria-labelledby="traffic-title">
          <header className="panel-heading">
            <div>
              <h2 id="traffic-title">{active ? 'Event volume' : 'Request volume'}</h2>
              <p>
                {hours === 24 ? 'Hourly' : 'Daily'} {unit} · UTC
              </p>
            </div>
            <div className="chart-legend">
              <span>{active ? 'Events' : 'Requests'}</span>
              <span>Failed</span>
            </div>
          </header>
          <RequestChart buckets={requestBuckets(scoped, hours, end)} hours={hours} unit={unit} />
        </section>
        <section
          className="dashboard-panel recovery-panel"
          id="recovery"
          aria-labelledby="recovery-title"
        >
          <header className="panel-heading">
            <div>
              <h2 id="recovery-title">Recovery outcomes</h2>
              <p>{number.format(recovered)} execution checks</p>
            </div>
          </header>
          <div className="recovery-list">
            {RECOVERY_OUTCOMES.map((status) => (
              <button
                type="button"
                key={status}
                className={`recovery-row ${tone[status]}`}
                aria-pressed={outcome === status}
                onClick={() => filterByOutcome(outcome === status ? '' : status)}
              >
                <span>
                  {status}
                  <strong>{outcomes[status]}</strong>
                </span>
                <span className="recovery-track" aria-hidden="true">
                  <i
                    style={{ width: `${recovered ? (outcomes[status] / recovered) * 100 : 0}%` }}
                  />
                </span>
              </button>
            ))}
          </div>
        </section>
      </div>

      <section className="dashboard-panel events-panel" id="events" aria-labelledby="events-title">
        <header className="panel-heading">
          <div>
            <h2 id="events-title">Recent events</h2>
            <p>Newest first · Times in UTC</p>
          </div>
          <div className="event-controls">
            <input
              type="search"
              aria-label="Search events"
              placeholder="Search events"
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setPage(0);
              }}
            />
            <select
              aria-label="Event outcome"
              value={outcome}
              onChange={(event) => filterByOutcome(event.target.value)}
            >
              <option value="">All outcomes</option>
              {OUTCOMES.map((status) => (
                <option key={status}>{status}</option>
              ))}
            </select>
          </div>
        </header>
        <div
          className="event-table-wrap"
          tabIndex={0}
          role="region"
          aria-label="Scrollable events table"
        >
          <table>
            <thead>
              <tr>
                {['Time', 'Source', 'Event', 'Resource', 'Outcome', 'Latency'].map((name) => (
                  <th scope="col" key={name}>
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filtered.slice(start, start + PAGE_SIZE).map((event) => (
                <tr key={event.id}>
                  <td>
                    <time dateTime={new Date(event.time).toISOString()}>
                      {date.format(event.time)}, {clock.format(event.time)}
                    </time>
                  </td>
                  <td>{event.source}</td>
                  <td>{event.event}</td>
                  <td>{event.resource}</td>
                  <td>
                    <span className={`outcome ${tone[event.outcome]}`}>{event.outcome}</span>
                  </td>
                  <td>{Number.isFinite(event.latency) ? `${event.latency} ms` : '—'}</td>
                </tr>
              ))}
              {!filtered.length && (
                <tr>
                  <td colSpan={6} className="empty-events">
                    {active && !events.length
                      ? 'No events have been recorded for this workspace.'
                      : 'No events match these filters.'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <footer className="event-pagination">
          <span role="status">
            {filtered.length
              ? `${start + 1}–${Math.min(start + PAGE_SIZE, filtered.length)} of ${number.format(filtered.length)} events`
              : '0 events'}
          </span>
          <div>
            <button
              className="btn quiet"
              type="button"
              disabled={currentPage === 0}
              onClick={() => setPage(currentPage - 1)}
            >
              Previous
            </button>
            <button
              className="btn quiet"
              type="button"
              disabled={currentPage + 1 >= pages}
              onClick={() => setPage(currentPage + 1)}
            >
              Next
            </button>
          </div>
        </footer>
      </section>
    </section>
  );
}
