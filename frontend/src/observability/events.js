export const HOUR = 60 * 60 * 1000;
export const SAMPLE_END = Date.UTC(2026, 11, 9, 18);
export const SOURCES = ['SQLite', 'PostgreSQL', 'Reports'];
export const RECOVERY_OUTCOMES = ['Committed', 'Not committed', 'Unresolved'];
export const OUTCOMES = ['Completed', 'Stale preview', 'Conflict', ...RECOVERY_OUTCOMES, 'Failed'];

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
