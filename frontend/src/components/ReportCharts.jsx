import { DataChart } from './DataChart';
import '../styles/report-charts.css';

export function ReportCharts({ charts = [] }) {
  if (!charts?.length) return null;
  return (
    <div className="report-charts">
      {charts.map(({ type, title, x_label, y_label, points }, index) => (
        <figure className="report-chart" key={index}>
          <figcaption>
            <strong>{title}</strong>
            <span>
              {y_label} by {x_label}
            </span>
          </figcaption>
          <DataChart points={points} type={type} title={title} compactLabels />
          <details className="report-chart-values">
            <summary>View chart data</summary>
            <table aria-label={title + ' data'}>
              <thead>
                <tr>
                  <th scope="col">{x_label}</th>
                  <th scope="col">{y_label}</th>
                </tr>
              </thead>
              <tbody>
                {points.map(({ label, value }, index) => (
                  <tr key={index}>
                    <td>{label}</td>
                    <td>{value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </figure>
      ))}
    </div>
  );
}
