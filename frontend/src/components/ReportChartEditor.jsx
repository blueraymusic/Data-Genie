import { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  parseReportChartData,
  reportChartPoints,
  REPORT_CHART_MAX_ROWS,
} from '../lib/reportChartData';

export const REPORT_CHART_LIMIT = 6;

function editableData(chart) {
  if (!chart) return '';
  return [[chart.x_label, chart.y_label], ...chart.points.map(({ label, value }) => [label, value])]
    .map((row) => row.map((value) => '"' + String(value).replaceAll('"', '""') + '"').join(','))
    .join('\n');
}

export function ReportChartEditor({ chart, disabled, onApply, onCancel }) {
  const [type, setType] = useState(chart?.type || 'bar');
  const [title, setTitle] = useState(chart?.title || '');
  const [input, setInput] = useState(() => editableData(chart));
  const [labelColumn, setLabelColumn] = useState(0);
  const [valueColumn, setValueColumn] = useState(1);
  const [error, setError] = useState('');
  const titleInput = useRef(null);
  const dataHelp = useId();
  useEffect(() => titleInput.current?.focus(), []);

  const parsed = useMemo(() => {
    try {
      return { data: parseReportChartData(input) };
    } catch (failure) {
      return { error: failure.message };
    }
  }, [input]);
  const columns = parsed.data?.columns;
  const labelIndex = columns?.[labelColumn] === undefined ? 0 : labelColumn;
  const valueIndex = columns?.[valueColumn] === undefined ? 1 : valueColumn;

  function apply() {
    try {
      if (!title.trim()) throw new Error('Give your chart a title.');
      if (!parsed.data) throw new Error(parsed.error);
      const points = reportChartPoints(parsed.data, labelIndex, valueIndex);
      const x_label = columns[labelIndex];
      const y_label = columns[valueIndex];
      if (Array.from(x_label).length > 80 || Array.from(y_label).length > 80)
        throw new Error('Use column names of 80 characters or fewer for the labels and values.');
      onApply({ type, title: title.trim(), x_label, y_label, points });
    } catch (failure) {
      setError(failure.message);
    }
  }

  return (
    <div
      className="report-chart-editor"
      role="group"
      aria-label={chart ? 'Edit chart' : 'New chart'}
      onChange={() => error && setError('')}
    >
      <div className="report-chart-fields">
        <label>
          Chart title
          <input
            ref={titleInput}
            value={title}
            maxLength={120}
            placeholder="e.g. Monthly sales"
            disabled={disabled}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        <label>
          Chart type
          <select
            value={type}
            disabled={disabled}
            onChange={(event) => setType(event.target.value)}
          >
            <option value="bar">Bar chart</option>
            <option value="line">Line graph</option>
          </select>
        </label>
      </div>
      <label>
        Chart data
        <textarea
          rows={5}
          value={input}
          aria-describedby={dataHelp}
          disabled={disabled}
          placeholder={'Month,Sales\nJan,18\nFeb,27'}
          onChange={(event) => setInput(event.target.value)}
        />
      </label>
      <p id={dataHelp} className="small muted">
        Paste spreadsheet or query results, or type comma-separated values. Use column names on the
        first row and up to {REPORT_CHART_MAX_ROWS} data rows.
      </p>
      {columns && (
        <div className="report-chart-fields">
          <label>
            Label column
            <select
              value={labelIndex}
              disabled={disabled}
              onChange={(event) => setLabelColumn(Number(event.target.value))}
            >
              {columns.map((column, index) => (
                <option key={index} value={index}>
                  {column}
                </option>
              ))}
            </select>
          </label>
          <label>
            Value column
            <select
              value={valueIndex}
              disabled={disabled}
              onChange={(event) => setValueColumn(Number(event.target.value))}
            >
              {columns.map((column, index) => (
                <option key={index} value={index}>
                  {column}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {error && (
        <p className="err" role="alert">
          {error}
        </p>
      )}
      <div className="report-chart-actions">
        <button type="button" className="btn quiet" disabled={disabled} onClick={onCancel}>
          Cancel chart edit
        </button>
        <button type="button" className="btn pri" disabled={disabled} onClick={apply}>
          {chart ? 'Apply chart changes' : 'Add to report'}
        </button>
      </div>
    </div>
  );
}
