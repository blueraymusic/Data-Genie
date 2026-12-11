import { useState } from 'react';
import { SqlBlock } from './SqlBlock';
import { ResultTable, Cell } from './ResultTable';
import { DataChart } from './DataChart';
import { formatTime } from '../lib/api';
import { api } from '../lib/api';
import { resultHeadline, chartNumber, isNumeric } from '../lib/resultData';
import '../styles/sql-review.css';
import { canConfirmCommand, databaseAccess } from '../lib/access';
export const operationOf = (command) =>
  command.sql_operation ||
  (!['read', 'write'].includes(command.operation) && command.operation) ||
  (command.kind === 'SELECT' ? 'SELECT' : command.sql?.trim().split(/\s/)[0]) ||
  'SQL';

export function ResultOutput({ command, sessionId, onUseSuggestion, canExport = true }) {
  const data = command.result?.payload || command,
    initialRows = data.rows || [],
    spec =
      data.chart &&
      ['bar', 'line'].includes(data.chart.type) &&
      ['x', 'y', 'title'].every(
        (key) => typeof data.chart[key] === 'string' && data.chart[key].length > 0,
      )
        ? data.chart
        : null,
    type =
      spec?.type ||
      data.visualization ||
      (command.sql?.includes(' AS period')
        ? 'line'
        : command.sql?.includes(' AS label')
          ? 'bar'
          : 'table');
  const [extra, setExtra] = useState([]),
    [hasMore, setHasMore] = useState(Boolean(data.has_more ?? data.truncated)),
    [loadingMore, setLoadingMore] = useState(false),
    [pageMessage, setPageMessage] = useState(''),
    [view, setView] = useState('chart');
  const rows = [...initialRows, ...extra];
  async function loadMore() {
    if (loadingMore || !sessionId || !command.command_id) return;
    setLoadingMore(true);
    setPageMessage('');
    try {
      const query = new URLSearchParams({ command_id: command.command_id, offset: rows.length });
      const next = await api('/api/results/page?' + query, { sessionId });
      setExtra((previous) => [...previous, ...next.rows]);
      setHasMore(next.has_more);
      setPageMessage(next.message);
    } catch (error) {
      setPageMessage(error.message);
    } finally {
      setLoadingMore(false);
    }
  }
  const tableProps = {
    canExport,
    rows,
    truncated: hasMore,
    loadingMore,
    onLoadMore: sessionId && command.command_id ? loadMore : undefined,
    onUseSuggestion,
    recovery: data.recovery || [],
    filename: (data.query_context?.tables || []).join('-') || 'data-genie-results',
  };
  const summary =
    type === 'table' &&
    (data.result_type === 'summary' || command.has_aggregation) &&
    rows.length === 1 &&
    Object.values(rows[0]).some(isNumeric);
  const chartKeys = spec
    ? [spec.x, spec.y]
    : type === 'bar'
      ? ['label', 'value']
      : ['period', 'total'];
  const canChart =
    ['bar', 'line'].includes(type) &&
    rows.length > 0 &&
    rows.every(
      (row) => chartKeys.every((key) => key in row) && chartNumber(row[chartKeys[1]]) !== null,
    );
  return (
    <>
      {!summary && (rows.length > 0 || operationOf(command) === 'SELECT' || data.inventory) && (
        <div className="result-heading">
          <h3>{spec?.title || resultHeadline(command, rows, hasMore)}</h3>
          {data.query_context?.filters?.length > 0 && (
            <p className="result-scope">{data.query_context.filters.join(' · ')}</p>
          )}
        </div>
      )}
      {command.metadata && !rows.length ? (
        <p className="muted">
          This database has no tables yet. Create a table to start adding data.
        </p>
      ) : summary ? (
        <>
          <div className="summary-values">
            {Object.entries(rows[0]).map(([key, value]) => (
              <div className="summary-value" key={key}>
                <Cell value={typeof value === 'number' ? value.toLocaleString() : value} />
                <small>{key.replaceAll('_', ' ')}</small>
              </div>
            ))}
          </div>
          <details className="chart-data">
            <summary>View result data</summary>
            <ResultTable {...tableProps} />
          </details>
        </>
      ) : canChart ? (
        <>
          <div className="result-view" role="group" aria-label="Result display">
            {['chart', 'table'].map((value) => (
              <button
                type="button"
                key={value}
                aria-pressed={view === value}
                onClick={() => setView(value)}
              >
                {value === 'chart' ? 'Chart' : 'Table'}
              </button>
            ))}
          </div>
          {view === 'chart' ? (
            <>
              <DataChart
                points={rows.map((row) => ({ label: row[chartKeys[0]], value: row[chartKeys[1]] }))}
                type={type}
                title={spec?.title}
              />
              {hasMore && (
                <p className="result-meta">
                  Chart shows the loaded rows. Load more in the data table to include them.
                </p>
              )}
              <details className="chart-data">
                <summary>View chart data</summary>
                <ResultTable {...tableProps} />
              </details>
            </>
          ) : (
            <ResultTable {...tableProps} />
          )}
        </>
      ) : rows.length || operationOf(command) === 'SELECT' || data.changes === undefined ? (
        <ResultTable {...tableProps} compactTools />
      ) : (
        <p className="result-message">{data.message || `${data.changes} row(s) affected.`}</p>
      )}
      {command.result?.created_at && (
        <p
          className="result-meta saved-result"
          title={
            'Saved ' + formatTime(command.result.created_at) + '. The data may have changed since.'
          }
        >
          <span aria-hidden="true">Saved result</span>
          <span className="sr-only">
            Saved {formatTime(command.result.created_at)}. The data may have changed since.
          </span>
        </p>
      )}
      {pageMessage && (
        <p className="result-meta" role="status">
          {pageMessage}
        </p>
      )}
      {data.schema_warning && (
        <p className="result-meta" role="status">
          {data.schema_warning}
        </p>
      )}
    </>
  );
}

export function Confirmation({
  command,
  predecessors = [],
  onDecide,
  busy = false,
  permitted = true,
  recoveryAction,
}) {
  const [typed, setTyped] = useState('');
  const [approvedCascade, setApprovedCascade] = useState(null);
  const operation = operationOf(command),
    target =
      command.preview?.table ||
      command.targets?.find((target) => target.access_type !== 'read')?.table_name ||
      command.targets?.[0]?.table_name ||
      'this table',
    count = command.preview?.affected_rows;
  const blocked = predecessors.some((previous) => previous.status !== 'executed');
  const cascadeDeletes = command.preview?.cascade_deletes || [];
  const cascadePreview = JSON.stringify([command.command_id, cascadeDeletes]);
  const cascadeApproved = approvedCascade === cascadePreview;
  const drop = operation === 'DROP';
  const dropsColumn = operation === 'ALTER' && /\bDROP\s+COLUMN\b/i.test(command.sql || '');
  const destructive = drop || dropsColumn || operation === 'DELETE' || cascadeDeletes.length > 0;
  const action =
    {
      DELETE: 'Delete',
      DROP: 'Drop',
      INSERT: 'Add',
      REPLACE: 'Replace',
      UPDATE: 'Update',
      CREATE: 'Create',
      ALTER: 'Change',
      SELECT: 'Run',
    }[operation] || 'Run';
  const label = dropsColumn
    ? `Delete column from ${target}`
    : drop || ['CREATE', 'ALTER'].includes(operation)
      ? `${action} table ${target}`
      : ['DELETE', 'UPDATE', 'INSERT', 'REPLACE'].includes(operation) && Number.isInteger(count)
        ? `${action} ${count} ${count === 1 ? 'row' : 'rows'}`
        : `${action} ${operation === 'SELECT' ? 'step' : 'records'}`;
  return (
    <div
      className={'confirm' + (destructive ? ' destructive' : ' constructive')}
      role="alert"
      tabIndex="-1"
    >
      <b>
        {command.undo_of
          ? `Restore the previous value from command ${command.undo_of}.`
          : dropsColumn
            ? `This will delete a column and its values from ${target}.`
            : drop
              ? `This will drop table ${target}.`
              : ['DELETE', 'UPDATE', 'INSERT', 'REPLACE'].includes(operation) &&
                  Number.isInteger(count)
                ? `This will ${action.toLowerCase()} ${count} ${count === 1 ? 'row' : 'rows'} ${operation === 'DELETE' ? 'from' : operation === 'INSERT' ? 'to' : 'in'} ${target}.`
                : `This will ${operation === 'SELECT' ? 'read' : 'change'} ${target}.`}
      </b>
      <p>
        Review this change before you continue.
        {destructive ? ' Deleted data cannot be restored here.' : ''}
      </p>
      {command.preview_error && <p className="err">{command.preview_error}</p>}
      {cascadeDeletes.length > 0 && (
        <div>
          <b>This change will also delete related rows.</b>
          <ul>
            {cascadeDeletes.map(({ table, rows }) => (
              <li key={table}>
                {rows} {rows === 1 ? 'row' : 'rows'} from {table}
              </li>
            ))}
          </ul>
          <label>
            <input
              type="checkbox"
              checked={cascadeApproved}
              onChange={(event) => setApprovedCascade(event.target.checked ? cascadePreview : null)}
            />{' '}
            I approve the cascading deletes
          </label>
        </div>
      )}
      {drop && (
        <label className="drop-label">
          Type {target} to confirm
          <input
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            autoComplete="off"
          />
        </label>
      )}
      {blocked && (
        <p className="dependency-note muted">
          Run the earlier steps in this request first. A declined or failed step blocks later
          changes.
        </p>
      )}
      {!permitted && (
        <p className="muted">Your current database permissions do not allow this change.</p>
      )}
      <div className="row">
        <button
          className={'btn ' + (destructive ? 'warn' : 'pri')}
          disabled={
            !permitted ||
            busy ||
            blocked ||
            Boolean(command.preview_error) ||
            (cascadeDeletes.length > 0 && !cascadeApproved) ||
            (drop && typed !== target)
          }
          onClick={() =>
            cascadeDeletes.length
              ? onDecide(command, false, false, cascadeApproved)
              : onDecide(command, false)
          }
        >
          {busy ? 'Working…' : command.undo_of ? 'Confirm undo' : label}
        </button>
        <button className="btn" disabled={busy} onClick={() => onDecide(command, true)}>
          Don’t run
        </button>
        {recoveryAction}
      </div>
    </div>
  );
}

export function CommandOutput({
  command,
  predecessors,
  onDecide,
  busy = false,
  actionable = true,
  sessionId,
  onUseSuggestion,
  canExport = true,
  permitted = true,
}) {
  if (command.error || command.status === 'failed')
    return <p className="err">{command.error || 'This command failed.'}</p>;
  if (command.status === 'declined') return <p className="notrun">Not run. You declined this.</p>;
  const checkStatus = actionable && permitted && command.can_reconcile && onDecide && (
    <button
      className={command.status === 'pending' ? 'btn quiet' : 'btn'}
      disabled={busy}
      onClick={() => onDecide(command, false, true)}
    >
      Check execution status
    </button>
  );
  if (command.requires_confirmation && command.status === 'pending')
    return actionable ? (
      <Confirmation
        {...{ command, predecessors, onDecide, busy, permitted }}
        recoveryAction={checkStatus}
      />
    ) : (
      <p className="muted">
        This command was not executed. Prepare the request in your current session to review it.
      </p>
    );
  if (['pending', 'running'].includes(command.status))
    return (
      <>
        <p className="muted">Waiting for the command to finish. Check History before retrying.</p>
        {checkStatus}
      </>
    );
  return (
    <ResultOutput
      command={command}
      sessionId={sessionId}
      onUseSuggestion={onUseSuggestion}
      canExport={canExport}
    />
  );
}

function SavedResultDetails({ children }) {
  const [open, setOpen] = useState(false);
  return (
    <details
      className="saved-result-details"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>Show saved result</summary>
      {open && children}
    </details>
  );
}

export function Translation({ request, workbench, onUseSuggestion, compactResult = false }) {
  // Stored command outcomes are authoritative if a stale request summary disagrees.
  const completed =
    request.commands.length > 0 &&
    request.commands.every((command) => command.status === 'executed' && !command.error);
  const status = completed ? 'executed' : request.status;
  const error = completed ? null : request.error;
  const hasSql = request.commands.some((command) => command.sql);
  const stripTerminator = (text) => text?.trim().replace(/;\s*$/, '');
  const rawSql = Boolean(
    request.raw_sql ||
    (request.commands.length === 1 &&
      request.commands[0].sql &&
      stripTerminator(request.text) === stripTerminator(request.commands[0].sql)),
  );
  const hasOutput = !request.sending && (request.commands.length > 0 || error);
  const waiting = request.commands.some(
    (command) => command.requires_confirmation && command.status === 'pending',
  );
  const errorWithoutSql =
    error && !hasSql && !request.commands.some((command) => command.status === 'executed');
  const output = (
    <>
      {error && !request.commands.some((command) => command.error) && (
        <p className="err">{error}</p>
      )}
      {request.commands.map((command, index) => (
        <div className="command-result" key={command.command_id || index}>
          <CommandOutput
            command={command}
            predecessors={request.commands.slice(0, index)}
            onDecide={workbench.decide}
            busy={workbench.workingCommands.has(command.command_id)}
            sessionId={workbench.session?.session_id}
            onUseSuggestion={onUseSuggestion}
            canExport={databaseAccess(workbench.session).permissions.export}
            permitted={canConfirmCommand(workbench.session, command)}
          />
        </div>
      ))}
    </>
  );
  return (
    <article
      className={'exchange' + (request.sending ? '' : ' ready')}
      data-status={request.needs_clarification ? 'clarification' : status}
    >
      <div className="exchange-margin">
        <time>
          {new Date(request.submitted_at).toLocaleTimeString([], {
            hour: 'numeric',
            minute: '2-digit',
          })}
        </time>
        <span className="exchange-status">
          {request.needs_clarification
            ? 'needs details'
            : request.outcome_unknown
              ? 'check outcome'
              : status === 'rejected'
                ? request.commands.some((command) => command.status === 'executed')
                  ? 'partly executed'
                  : hasSql
                    ? 'failed'
                    : 'not run'
                : status}
        </span>
      </div>
      <div className="exchange-content">
        <div className={'translation' + (errorWithoutSql ? ' without-sql' : '')}>
          <section className="request-panel" aria-label={rawSql ? 'Your SQL' : 'Your request'}>
            <h2 className="exchange-label">{rawSql ? 'Your SQL' : 'Your request'}</h2>
            <p className={'request-text' + (rawSql ? ' sql-request' : '')}>{request.text}</p>
          </section>
          {(hasSql || request.sending) && (
            <svg
              className="translation-thread"
              viewBox="0 0 100 64"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <path d="M0 16C55 16 45 47 100 47" />
            </svg>
          )}
          <section
            className="translation-commands"
            aria-label={
              errorWithoutSql
                ? 'Data Genie response'
                : hasSql || request.sending
                  ? rawSql
                    ? 'SQL review'
                    : 'Generated SQL'
                  : 'Database inspection'
            }
          >
            <h2 className="exchange-label">
              {errorWithoutSql
                ? 'Data Genie response'
                : hasSql || request.sending
                  ? rawSql
                    ? 'SQL review'
                    : 'Generated SQL'
                  : 'Database inspection'}
            </h2>
            {request.sending ? (
              <div
                className="skeleton"
                aria-label={rawSql ? 'Checking the SQL' : 'Writing the SQL'}
              >
                <i />
                <i />
                <i />
              </div>
            ) : errorWithoutSql ? (
              <div className="clarification">
                <p className="clarification-title">
                  {request.needs_clarification
                    ? 'A little more detail, please.'
                    : request.outcome_unknown
                      ? 'Check the saved outcome.'
                      : 'This request wasn’t run.'}
                </p>
                <p>{error}</p>
                {(request.choices?.length > 0 || request.suggestions?.length > 0) &&
                  onUseSuggestion && (
                    <div className="clarification-suggestions">
                      {(request.choices?.length
                        ? request.choices
                        : request.suggestions.map((suggestion) => ({
                            label: suggestion,
                            request: suggestion,
                          }))
                      ).map((choice) => (
                        <button
                          key={choice.request}
                          type="button"
                          disabled={workbench.busy || workbench.pending}
                          onClick={() => onUseSuggestion(choice.request)}
                        >
                          {choice.label}
                        </button>
                      ))}
                    </div>
                  )}
                <small>
                  {request.outcome_unknown
                    ? 'The outcome could not be verified. Check History before retrying a change.'
                    : 'No SQL run. No changes made.'}
                </small>
              </div>
            ) : (
              request.commands.map((command, index) => (
                <div className="command" key={command.command_id || index}>
                  {command.sql && (
                    <SqlBlock
                      sql={command.sql}
                      operation={operationOf(command)}
                      declined={command.status === 'declined'}
                    />
                  )}
                  {(command.metadata || command.status === 'executed') &&
                    (command.answer || command.summary) && (
                      <p className="command-explanation">{command.answer || command.summary}</p>
                    )}
                </div>
              ))
            )}
          </section>
        </div>
        {hasOutput && !errorWithoutSql && (
          <section className="exchange-results" aria-label={waiting ? 'Review change' : 'Result'}>
            <h2 className="exchange-label">
              {waiting ? 'Review change' : 'Result'} {waiting && <span>Confirmation required</span>}
            </h2>
            {compactResult && !waiting && status !== 'rejected' ? (
              <SavedResultDetails>{output}</SavedResultDetails>
            ) : (
              output
            )}
          </section>
        )}
      </div>
    </article>
  );
}
