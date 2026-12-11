import { useId } from 'react';
import { chartNumber } from '../lib/resultData';
import { Cell } from './ResultTable';

export function DataChart({ points, type, title, compactLabels = false }) {
  const fillId = useId();
  const values = points.map((point) => chartNumber(point.value)),
    min = Math.min(...values, 0),
    max = Math.max(...values, 0),
    range = max - min || 1;
  if (type === 'bar') {
    const zero = (-min / range) * 100;
    return (
      <div className="bars" role="img" aria-label={title || 'Values by category'}>
        {points.map((point, index) => (
          <div className="bar" key={index}>
            <span title={String(point.label)}>{String(point.label ?? 'NULL')}</span>
            <div className="bar-track">
              <span className="bar-zero" style={{ left: zero + '%' }} />
              <i
                className={values[index] < 0 ? 'negative' : undefined}
                style={{
                  left: (values[index] < 0 ? ((values[index] - min) / range) * 100 : zero) + '%',
                  width: (Math.abs(values[index]) / range) * 100 + '%',
                }}
              />
            </div>
            <span>
              <Cell value={point.value} />
            </span>
          </div>
        ))}
      </div>
    );
  }

  const x = (index) => 72 + (index * 536) / Math.max(values.length - 1, 1),
    y = (value) => 188 - ((value - min) / range) * 156;
  const tickCount = Math.min(points.length, 4);
  const compactTicks = compactLabels
    ? Array.from({ length: tickCount }, (_, tick) =>
        Math.round((tick * (points.length - 1)) / Math.max(tickCount - 1, 1)),
      )
    : null;
  const showTick = (index) =>
    compactTicks?.includes(index) ??
    (index % Math.max(1, Math.ceil(points.length / 8)) === 0 || index === points.length - 1);
  const axisLabel = (label) => {
    if (!compactLabels) return label;
    const characters = Array.from(String(label ?? ''));
    return characters.length > 12 ? characters.slice(0, 11).join('') + '…' : characters.join('');
  };
  return (
    <svg
      viewBox="0 0 640 220"
      className="line-chart"
      role="img"
      aria-label={title || 'Trend over time'}
    >
      <defs>
        <linearGradient id={fillId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="var(--lapis)" stopOpacity="0.24" />
          <stop offset="100%" stopColor="var(--lapis)" stopOpacity="0.02" />
        </linearGradient>
      </defs>
      {[
        ...new Set([
          min,
          min + (max - min) / 4,
          min + (max - min) / 2,
          min + (3 * (max - min)) / 4,
          max,
        ]),
      ].map((value, index) => (
        <g key={index}>
          <line x1="72" x2="608" y1={y(value)} y2={y(value)} stroke="var(--rule)" />
          <text x="64" y={y(value) + 4} fontSize="10" textAnchor="end" fill="var(--ink-soft)">
            {value.toLocaleString(undefined, { maximumFractionDigits: 2, notation: 'compact' })}
          </text>
        </g>
      ))}
      <polygon
        fill={`url(#${fillId})`}
        points={`${x(0)},${y(0)} ${values.map((value, index) => x(index) + ',' + y(value)).join(' ')} ${x(values.length - 1)},${y(0)}`}
      />
      <polyline
        fill="none"
        stroke="var(--lapis)"
        strokeWidth="3"
        strokeLinejoin="round"
        strokeLinecap="round"
        points={values.map((value, index) => x(index) + ',' + y(value)).join(' ')}
      />
      {points.map((point, index) => (
        <g key={index}>
          <circle
            tabIndex="0"
            aria-label={`${point.label}: ${point.value}`}
            cx={x(index)}
            cy={y(values[index])}
            r="4.5"
            fill="var(--lapis)"
            stroke="var(--paper)"
            strokeWidth="2"
          >
            <title>
              {point.label}: {point.value}
            </title>
          </circle>
          {showTick(index) && (
            <text
              x={x(index)}
              y="212"
              fontSize="10"
              textAnchor={
                compactLabels && index === points.length - 1 && index > 0 ? 'end' : 'middle'
              }
              fill="var(--ink-soft)"
            >
              {axisLabel(point.label)}
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}
