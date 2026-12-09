// A deterministic, entirely synthetic sample. This page never requests app data.
export const HOUR = 60 * 60 * 1000;
export const SAMPLE_END = Date.UTC(2026, 11, 9, 18);
export const SOURCES = ['SQLite', 'PostgreSQL', 'Reports'];
export const RECOVERY_OUTCOMES = ['Committed', 'Not committed', 'Unresolved'];
export const OUTCOMES = ['Completed', 'Stale preview', 'Conflict', ...RECOVERY_OUTCOMES, 'Failed'];

const serviceEvents = {
  SQLite: [
    ['Read rows', 'orders'],
    ['Prepare change', 'inventory'],
    ['Confirm change', 'customers'],
  ],
  PostgreSQL: [
    ['Read rows', 'accounts'],
    ['Confirm change', 'invoices'],
    ['Prepare change', 'shipments'],
  ],
  Reports: [
    ['Sync draft', 'Weekly operations'],
    ['List reports', 'Sales workspace'],
    ['Save report', 'Order review'],
  ],
};

export const sampleEvents = Array.from({ length: 168 }, (_, hour) => {
  const day = Math.floor(hour / 24);
  const hourlyVolume = [2, 1, 2, 4, 7, 9, 6, 8, 4, 5, 3, 2];
  const dailyOffset = [-2, 0, 2, -1, 1, 3, 0];
  const count = Math.min(9, Math.max(1, hourlyVolume[(hour + day) % 12] + dailyOffset[day]));
  return Array.from({ length: count }, (_, index) => {
    const id = hour * 10 + index;
    const time = SAMPLE_END - (168 - hour) * HOUR + (index + 1) * 6 * 60 * 1000;
    let source = SOURCES[(hour + index) % SOURCES.length];
    let [event, resource] = serviceEvents[source][Math.floor(id / 3) % 3];
    let outcome = 'Completed';
    if (id % 19 === 0) {
      source = 'PostgreSQL';
      event = 'Check execution status';
      resource = 'invoices';
      outcome = ['Committed', 'Committed', 'Not committed', 'Unresolved'][Math.floor(id / 19) % 4];
    } else if (source !== 'Reports' && id % 13 === 0) {
      event = 'Confirm change';
      outcome = 'Stale preview';
    } else if (id % 47 === 0) {
      outcome = 'Failed';
    }
    const latency =
      22 + ((id * 53) % 128) + (outcome === 'Unresolved' ? 220 : id % 9 === 0 ? 94 : 0);
    return { id, time, source, event, resource, outcome, latency };
  });
})
  .flat()
  .reverse();

export function summarize(events) {
  const latencies = events
    .map((event) => event.latency)
    .filter(Number.isFinite)
    .sort((left, right) => left - right);
  const outcomes = Object.fromEntries(OUTCOMES.map((outcome) => [outcome, 0]));
  for (const event of events) outcomes[event.outcome] += 1;
  return {
    outcomes,
    count: events.length,
    p95: latencies[Math.ceil(latencies.length * 0.95) - 1] ?? null,
  };
}

export function requestBuckets(events, hours, end = SAMPLE_END) {
  const step = (hours === 24 ? 1 : 24) * HOUR;
  const start = end - hours * HOUR;
  const buckets = Array.from({ length: (end - start) / step }, (_, index) => ({
    start: start + step * index,
    count: 0,
    failed: 0,
  }));
  for (const { time, outcome } of events) {
    const index = Math.floor((time - start) / step);
    if (index < 0 || index >= buckets.length) continue;
    buckets[index].count += 1;
    if (outcome === 'Failed') buckets[index].failed += 1;
  }
  return buckets;
}
