import { afterEach, expect, it } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ReportReader } from './components/ReportReader';

afterEach(cleanup);

const report = {
  report_id: 'quarterly-review',
  title: 'Quarterly review',
  body: 'Sales increased over the quarter.',
  published: true,
  updated_at: 1760000000,
  version: 2,
};

it('renders both chart types in a saved report with the full values available as a table', async () => {
  const events = userEvent.setup();
  const monthlySales = {
    type: 'line',
    title: 'Monthly sales',
    x_label: 'Month',
    y_label: 'Net sales',
    points: [
      { label: 'January after adjustments', value: -12.5 },
      { label: 'February', value: 36 },
    ],
  };
  const regionalSales = {
    type: 'bar',
    title: 'Regional sales',
    x_label: 'Region',
    y_label: 'Net sales',
    points: [{ label: 'North', value: 25 }],
  };
  render(<ReportReader report={{ ...report, charts: [monthlySales, regionalSales] }} />);

  const line = screen.getByRole('img', { name: 'Monthly sales' });
  expect(line.tagName.toLowerCase()).toBe('svg');
  expect(screen.getByRole('img', { name: 'Regional sales' }).classList.contains('bars')).toBe(true);
  const figure = within(line.closest('figure'));
  expect(figure.getByText('Monthly sales')).toBeTruthy();
  expect(figure.getByText('Net sales by Month')).toBeTruthy();
  await events.click(figure.getByText('View chart data'));

  const table = within(figure.getByRole('table', { name: 'Monthly sales data' }));
  expect(table.getByRole('columnheader', { name: 'Month' })).toBeTruthy();
  expect(table.getByRole('columnheader', { name: 'Net sales' })).toBeTruthy();
  expect(table.getByRole('cell', { name: 'January after adjustments' })).toBeTruthy();
  expect(table.getByRole('cell', { name: '-12.5' })).toBeTruthy();
});

it('reads an older report without requiring any charts', () => {
  render(<ReportReader report={report} />);
  expect(screen.getByText(report.body)).toBeTruthy();
  expect(screen.queryByRole('figure')).toBeNull();
});
