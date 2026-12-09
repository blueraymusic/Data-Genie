import { useEffect, useId, useRef, useState } from 'react';
import { Icon } from './Icon';
import { useEnterMotion } from '../hooks/useMotion';
import { useAutosizeTextarea } from '../hooks/useAutosizeTextarea';
import { ReportChartEditor, REPORT_CHART_LIMIT } from './ReportChartEditor';
import { ReportCharts } from './ReportCharts';

const template = 'Summary\n\nKey findings\n• \n\nEvidence\n\nNext steps\n\nLimitations\n';

export function ReportEditor({
  draft,
  setDraft,
  owner,
  disabled,
  busy,
  activity,
  ai,
  setAi,
  goal,
  setGoal,
  source,
  setSource,
  generate,
  save,
  onClose,
  live,
  chartEditIndex,
  setChartEditIndex,
}) {
  const bodyInput = useRef(null);
  const sourceInput = useRef(null);
  const titleInput = useRef(null),
    sheet = useRef(null);
  const assistantId = useId();
  const [preview, setPreview] = useState(false);
  const chartTrigger = useRef(null),
    chartsHeading = useRef(null);
  const charts = draft.charts;
  const editingChart = chartEditIndex !== null;
  useAutosizeTextarea(bodyInput, draft.body, preview);
  useAutosizeTextarea(sourceInput, source, ai);
  const words = draft.body.trim() ? draft.body.trim().split(/\s+/u).length : 0;
  useEnterMotion(sheet, preview ? 'preview' : 'write');
  useEffect(() => {
    if (!preview) titleInput.current?.focus();
  }, [preview]);
  useEffect(() => {
    if (editingChart || !chartTrigger.current) return;
    const target = chartTrigger.current;
    chartTrigger.current = null;
    (target.disabled ? chartsHeading.current : target)?.focus();
  }, [editingChart]);
  function changeChart(index, trigger) {
    chartTrigger.current = trigger;
    setChartEditIndex(index);
  }
  function applyChart(chart) {
    setDraft((current) => ({
      ...current,
      charts:
        chartEditIndex === -1
          ? [...current.charts, chart]
          : current.charts.map((item, index) => (index === chartEditIndex ? chart : item)),
    }));
    setChartEditIndex(null);
  }
  return (
    <form
      className="report-editor"
      onSubmit={(event) => (editingChart ? event.preventDefault() : save(event))}
    >
      <div className="report-editor-layout">
        <aside className="report-writing-tools" aria-label="Writing tools">
          <div className="report-tools-heading">
            <p className="eyebrow">Writing tools</p>
            <h3>Make sense of your findings.</h3>
            <p>Start with your words. Add the evidence that matters.</p>
          </div>
          <div className="report-tools">
            <button
              type="button"
              className="report-tool"
              aria-label="Use a template"
              disabled={disabled || Boolean(draft.body.trim())}
              onClick={() => setDraft((value) => ({ ...value, body: template }))}
            >
              <Icon name="layers" />
              <span>
                <strong>Use a template</strong>
                <small>Summary, findings, next steps</small>
              </span>
            </button>
            <button
              type="button"
              className="report-tool"
              aria-label="Draft with Data Genie AI"
              disabled={disabled}
              aria-expanded={ai}
              aria-controls={assistantId}
              onClick={() => setAi((value) => !value)}
            >
              <Icon name="report" />
              <span>
                <strong>Draft with Data Genie AI</strong>
                <small>Turn your notes into a first draft</small>
              </span>
            </button>
          </div>
          {ai && (
            <section
              id={assistantId}
              className="report-ai-context"
              aria-label="Draft with Data Genie"
            >
              <label>
                What should the report cover?
                <input
                  maxLength={1000}
                  value={goal}
                  disabled={disabled}
                  placeholder="e.g. This month’s sales"
                  onChange={(event) => setGoal(event.target.value)}
                />
              </label>
              <label>
                Source notes or query results
                <textarea
                  ref={sourceInput}
                  rows={5}
                  maxLength={12000}
                  value={source}
                  disabled={disabled}
                  placeholder="Paste the evidence for your report…"
                  onChange={(event) => setSource(event.target.value)}
                />
              </label>
              <p className="small muted">
                Only these notes are used. No database queries run. Generating replaces the report
                text.
              </p>
              <button
                type="button"
                className="btn pri"
                disabled={disabled || !goal.trim() || !source.trim()}
                onClick={generate}
              >
                {activity === 'generate' ? 'Preparing draft…' : 'Generate draft'}
              </button>
            </section>
          )}
          <p className="report-writing-note">
            <Icon name="check" />
            {live?.active
              ? 'Typing syncs with your coauthor. Save report to update the reviewed version.'
              : 'Review, then share. Nothing is saved or shared automatically.'}
          </p>
        </aside>
        <div className="report-editor-main">
          {live?.active ? (
            <div className="report-live-status" aria-label="Live report editing">
              <span
                className={'report-live-dot' + (live.error ? ' is-error' : '')}
                aria-hidden="true"
              />
              <span>
                {!live.ready
                  ? 'Connecting live draft…'
                  : live.error
                    ? 'Sync interrupted · Unsynced typing stays in this tab'
                    : live.pending
                      ? 'Live draft · Syncing typing…'
                      : 'Live draft · All typing synced'}
              </span>
              {live.collaborators.length > 0 && (
                <strong>
                  Editing with{' '}
                  {live.collaborators
                    .map((person) =>
                      [person.first_name, person.last_name].filter(Boolean).join(' '),
                    )
                    .join(', ')}
                </strong>
              )}
              <small>
                Typing updates this working draft for its author and owner. Save report to update
                the reviewed version.
              </small>
              {live.error && <p role="alert">{live.error}</p>}
              {(live.lifecycleNotice === 'delete' || live.lifecycleNotice === 'move') && (
                <p role="status">
                  Someone tried to {live.lifecycleNotice} this report while you were editing. Your
                  draft is still open.
                </p>
              )}
            </div>
          ) : (
            !draft.report_id && (
              <p className="report-live-intro">
                Save this draft to edit it live with its author and workspace owner.
              </p>
            )
          )}
          <div className="report-document-toolbar">
            <div className="report-view-switch" role="group" aria-label="Report view">
              <button type="button" aria-pressed={!preview} onClick={() => setPreview(false)}>
                Write
              </button>
              <button
                type="button"
                aria-pressed={preview}
                disabled={editingChart}
                onClick={() => setPreview(true)}
              >
                Preview
              </button>
            </div>
            <span className="report-word-count">
              {words.toLocaleString()} {words === 1 ? 'word' : 'words'}
            </span>
          </div>
          <div ref={sheet} className="report-editor-sheet">
            <div className="report-paper-kicker">
              <span className="report-status-badge">
                {draft.published ? 'Ready to share' : 'Private draft'}
              </span>
              <Icon name="report" />
            </div>
            {preview ? (
              <article className="report-preview" aria-label="Report preview">
                <h3>{draft.title.trim() || 'Untitled report'}</h3>
                <p className={'report-text' + (!draft.body.trim() ? ' muted' : '')}>
                  {draft.body || 'Your report will appear here as you write.'}
                </p>
                <ReportCharts charts={charts} />
              </article>
            ) : (
              <>
                <label className="report-title-label">
                  <span>Report title</span>
                  <input
                    required
                    data-live-field="title"
                    ref={titleInput}
                    maxLength={120}
                    value={draft.title}
                    disabled={disabled}
                    placeholder="Give your report a title"
                    onChange={(event) =>
                      setDraft((value) => ({
                        ...value,
                        title: event.target.value,
                      }))
                    }
                  />
                </label>
                <label className="report-body-label">
                  <span>Report</span>
                  <textarea
                    ref={bodyInput}
                    data-live-field="body"
                    required
                    maxLength={20000}
                    value={draft.body}
                    disabled={disabled}
                    placeholder="What did you find? Start writing here…"
                    onChange={(event) =>
                      setDraft((value) => ({
                        ...value,
                        body: event.target.value,
                      }))
                    }
                  />
                </label>
                <section className="report-chart-manager" aria-label="Report charts">
                  <div className="report-chart-manager-heading">
                    <h3 ref={chartsHeading} tabIndex={-1}>
                      Charts
                    </h3>
                    <button
                      className="btn"
                      type="button"
                      disabled={disabled || editingChart || charts.length >= REPORT_CHART_LIMIT}
                      onClick={(event) => changeChart(-1, event.currentTarget)}
                    >
                      <Icon name="plus" />
                      Add chart
                    </button>
                  </div>
                  {charts.length > 0 && (
                    <ul className="report-chart-list">
                      {charts.map((chart, index) => (
                        <li key={index}>
                          <div>
                            <strong>{chart.title}</strong>
                            <small className="muted">
                              {chart.type === 'bar' ? 'Bar chart' : 'Line graph'} ·{' '}
                              {chart.points.length} {chart.points.length === 1 ? 'point' : 'points'}
                            </small>
                          </div>
                          <div className="report-chart-actions">
                            <button
                              type="button"
                              className="text-button"
                              disabled={disabled || editingChart}
                              aria-label={'Edit chart: ' + chart.title}
                              onClick={(event) => changeChart(index, event.currentTarget)}
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              className="text-button"
                              disabled={disabled || editingChart}
                              aria-label={'Remove chart: ' + chart.title}
                              onClick={() =>
                                setDraft((current) => ({
                                  ...current,
                                  charts: current.charts.filter(
                                    (_, itemIndex) => itemIndex !== index,
                                  ),
                                }))
                              }
                            >
                              Remove
                            </button>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                  {charts.length >= REPORT_CHART_LIMIT && (
                    <p className="small muted">
                      This report has the maximum of {REPORT_CHART_LIMIT} charts.
                    </p>
                  )}
                  {editingChart && (
                    <ReportChartEditor
                      chart={charts[chartEditIndex]}
                      disabled={disabled}
                      onApply={applyChart}
                      onCancel={() => setChartEditIndex(null)}
                    />
                  )}
                </section>
              </>
            )}
          </div>
        </div>
      </div>
      <footer className="report-actions">
        {owner ? (
          <label className="report-share-choice">
            <input
              type="checkbox"
              checked={draft.published}
              disabled={disabled}
              onChange={(event) =>
                setDraft((value) => ({
                  ...value,
                  published: event.target.checked,
                }))
              }
            />
            <span>
              Share with all workspace members and viewers
              <small>
                {draft.published
                  ? 'Everyone in this workspace can read it after you save.'
                  : 'Keep unchecked to save a private draft.'}
              </small>
            </span>
          </label>
        ) : (
          <span className="report-save-note">
            <Icon name="check" />
            Private draft · The owner reviews before sharing.
          </span>
        )}
        <div className="report-save-actions">
          <button type="button" className="btn quiet" disabled={disabled} onClick={onClose}>
            {live?.active ? 'Close draft' : 'Cancel'}
          </button>
          <button
            className="btn pri"
            disabled={disabled || editingChart || !draft.title.trim() || !draft.body.trim()}
          >
            {activity === 'save' ? 'Saving…' : 'Save report'}
            {!busy && <Icon name="arrow" />}
          </button>
        </div>
      </footer>
    </form>
  );
}
