import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it } from 'vitest';
import { ObservabilityDashboard } from './ObservabilityDashboard';
import { HOUR, SAMPLE_END, summarize } from './events';

afterEach(cleanup);

const event = (id, age, source, resource, outcome, latency) => ({
  id,
  time: SAMPLE_END - age * HOUR,
  source,
  event: 'Fixture request',
  resource,
  outcome,
  latency,
});

const events = [
  event(1, 1, 'PostgreSQL', 'invoices', 'Unresolved', 250),
  event(2, 2, 'PostgreSQL', 'invoices', 'Committed', 30),
  event(3, 3, 'SQLite', 'inventory', 'Stale preview', 40),
  event(4, 25, 'Reports', 'Weekly review', 'Completed', 55),
];

it('scopes metrics and the chart to the selected interval and filters events without changing those metrics', async () => {
  const user = userEvent.setup();
  render(<ObservabilityDashboard events={events} />);
  expect(screen.getByText('Synthetic test events')).toBeTruthy();
  const table = () => within(screen.getByRole('table'));
  expect(table().getAllByRole('row')).toHaveLength(4);
  expect(screen.getByText('250 ms', { selector: 'dd' })).toBeTruthy();
  expect(screen.getAllByRole('listitem')).toHaveLength(24);

  await user.click(screen.getByRole('button', { name: /Unresolved/ }));
  expect(table().getAllByRole('row')).toHaveLength(2);
  expect(table().getByText('Unresolved')).toBeTruthy();
  expect(screen.getAllByRole('listitem')).toHaveLength(24);

  await user.selectOptions(screen.getByLabelText('Event outcome'), '');
  await user.click(screen.getByRole('button', { name: 'Last 7 days' }));
  expect(screen.getAllByRole('listitem')).toHaveLength(7);
  expect(table().getByText('Weekly review')).toBeTruthy();
  await user.selectOptions(screen.getByLabelText('Source'), 'Reports');
  expect(table().getAllByRole('row')).toHaveLength(2);
  expect(screen.getByText('55 ms', { selector: 'dd' })).toBeTruthy();
  await user.type(screen.getByRole('searchbox', { name: 'Search events' }), 'missing');
  expect(table().getByText('No events match these filters.')).toBeTruthy();
});

it('paginates the event log and resets to the first page on search', async () => {
  const user = userEvent.setup();
  const many = Array.from({ length: 12 }, (_, index) =>
    event(index, index + 1, 'SQLite', `Resource ${index}`, 'Completed', 15 + index),
  );
  render(<ObservabilityDashboard events={many} />);
  expect(screen.getByRole('status').textContent).toBe('1–8 of 12 events');
  await user.click(screen.getByRole('button', { name: 'Next' }));
  expect(screen.getByRole('status').textContent).toBe('9–12 of 12 events');
  await user.type(screen.getByRole('searchbox', { name: 'Search events' }), 'resource 0');
  expect(screen.getByRole('status').textContent).toBe('1–1 of 1 events');
});

it('counts stale rejections independently of later identical commands', () => {
  const rejected = { ...events[2], event: 'Confirmation rejected' };
  const match = {
    ...rejected,
    id: 5,
    time: rejected.time + 1000,
    event: 'Matching subsequent command',
    outcome: 'Completed',
  };
  render(
    <ObservabilityDashboard
      events={[rejected, match]}
      active={{ editors: 0, reports: 0, sessions: 0 }}
    />,
  );
  const detail = screen.getByText('1 later command with identical SQL');
  expect(within(detail.parentElement).getByText('Stale previews')).toBeTruthy();
  expect(within(detail.parentElement).getByText('1', { selector: 'dd' })).toBeTruthy();
  expect(within(screen.getByRole('table')).getByText('Stale preview')).toBeTruthy();
});

it('calculates the nearest-rank percentile and represents an empty sample', () => {
  const requests = Array.from({ length: 100 }, (_, index) =>
    event(index, index, 'SQLite', 'orders', 'Completed', 100 - index),
  );
  expect(summarize(requests).p95).toBe(95);
  expect(summarize([]).p95).toBeNull();
});
