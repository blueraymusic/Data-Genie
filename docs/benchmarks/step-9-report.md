# Local Gunicorn worker benchmark

Each configuration used four threads per worker. Each workload used 4 cycles at client counts 5, 10, 20. The raw archive records every timed HTTP request, process sample, correctness check and Gunicorn log.

macOS-15.7.9-arm64-arm-64bit-Mach-O, 8 logical CPUs reported by Python, Python 3.14.6, Gunicorn 26.2.0, SQLite 3.53.4, pg_ctl (PostgreSQL) 14.19 (Homebrew).

Backend SHA-256 over sorted Python source paths and contents, including local changes during this run, was `6ff57ad4f3281845d57cee4f0350fd4f6aaa29bfa3f3b7e71adb4cf4d5f7d938`.

## Recommendation

**Keep one Gunicorn worker with four threads for the live app.** Four workers delivered the highest aggregate throughput and lowest pooled P95 on this machine. Relative to one worker, they raised throughput by 6.6% and lowered pooled P95 by 9.2%, while P99 rose by 28.4% and peak RSS grew from 92.64 MiB to 266.83 MiB. Two workers captured roughly 73% of the four-worker throughput gain with 153.94 MiB peak RSS. They had the highest throughput at 20 clients, where one worker still had the lowest P95.

The gains concentrated in report reading and polling. Four workers completed 182.01 requests/sec for that workload versus 132.64 with one. Mixed throughput rose from 45.45 to 56.28 requests/sec and mixed P95 rose from 536.70 ms to 617.29 ms. Independent SQLite write throughput rose from 39.97 to 46.53 requests/sec, with longer tail latency and higher database lock time. Simultaneous report editing slowed as worker count increased.

Repository SQLite BEGIN P95 rose from 64.68 ms to 149.11 ms and then 253.09 ms. Scratch lock P95 rose from 112.13 ms to 224.25 ms and then 437.21 ms. The scratch workload completed 80.39, 50.52 and 34.94 requests/sec respectively. The serialized scratch path and SQLite repository writer remain material bottlenecks on this machine. The timed PostgreSQL traffic was read-only. PostgreSQL write and receipt recovery correctness was exercised separately.

All nine runs passed across 15,624 timed requests with zero unexpected HTTP errors. All 108 same-row confirmation races produced exactly one winner. The 1,152 stale responses and 360 scratch failures in the timed workloads were expected. The same-table probe also confirmed that the current table-level guard can reject independent row edits on a shared table.

The 70 focused backend regressions for scratch, concurrent edits, report collaboration and undo passed after the benchmark. Cleanup verification found no benchmark scratch directories or leftover benchmark processes.

See [raw results](step-9-raw.json.gz), the [workload runner](../../scripts/benchmark_workers.py), the [Gunicorn instrumentation](../../scripts/benchmark_worker.py), and the [summary renderer](../../scripts/summarize_worker_benchmark.py).

## Aggregate performance

| Measurement | 1 worker | 2 workers | 4 workers |
| --- | --- | --- | --- |
| Requests | 5208 | 5208 | 5208 |
| Requests/sec | 57.05 | 59.82 | 60.84 |
| P50 latency (ms) | 117.05 | 99.59 | 85.27 |
| P95 latency (ms) | 504.77 | 467.78 | 458.50 |
| P99 latency (ms) | 575.17 | 669.28 | 738.57 |
| HTTP 4xx/5xx rate | 9.68% | 9.68% | 9.68% |
| Unexpected HTTP errors | 0 | 0 | 0 |
| CPU (% of one core) | 118.85 | 117.32 | 104.78 |
| Mean RSS (MiB) | 70.65 | 122.07 | 206.19 |
| Peak RSS (MiB) | 92.64 | 153.94 | 266.83 |
| Correctness | 3/3 runs passed | 3/3 runs passed | 3/3 runs passed |

## Repetition variability

| Workers | Repeat throughput (req/s) | Mean ± sample SD (req/s) | Repeat P95 (ms) | Mean ± sample SD (ms) |
| --- | --- | --- | --- | --- |
| 1 | 53.91, 58.76, 58.77 | 57.15 ± 2.80 | 517.19, 490.96, 505.60 | 504.58 ± 13.15 |
| 2 | 59.78, 58.15, 61.61 | 59.85 ± 1.73 | 484.12, 470.88, 463.86 | 472.96 ± 10.29 |
| 4 | 58.51, 64.17, 60.12 | 60.93 ± 2.92 | 481.85, 407.84, 482.47 | 457.39 ± 42.91 |

## Workload results

| Workload | Workers | Req/s | P50 ms | P95 ms | P99 ms | HTTP errors | Unexpected | CPU % | Mean RSS MiB | Peak RSS MiB | DB lock ms/request | Peak SQLite / PostgreSQL connections |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Report read and poll | 1 | 132.64 | 75.75 | 159.15 | 250.07 | 0.00% | 0 | 154.57 | 73.06 | 92.59 | 7.66 | 0 / 0 |
| Report read and poll | 2 | 163.00 | 51.20 | 159.53 | 221.82 | 0.00% | 0 | 146.52 | 127.28 | 153.94 | 18.85 | 0 / 0 |
| Report read and poll | 4 | 182.01 | 29.71 | 138.91 | 222.80 | 0.00% | 0 | 130.04 | 215.01 | 238.84 | 24.54 | 0 / 0 |
| Independent SQLite writes | 1 | 39.97 | 249.06 | 538.46 | 572.78 | 0.00% | 0 | 128.87 | 71.58 | 92.61 | 15.54 | 2 / 0 |
| Independent SQLite writes | 2 | 42.18 | 235.09 | 626.88 | 829.33 | 0.00% | 0 | 126.78 | 122.48 | 153.94 | 47.14 | 3 / 0 |
| Independent SQLite writes | 4 | 46.53 | 159.21 | 607.46 | 807.57 | 0.00% | 0 | 118.93 | 212.11 | 239.34 | 89.86 | 4 / 0 |
| Conflicting SQLite writes | 1 | 41.22 | 183.62 | 466.41 | 515.87 | 45.71% | 0 | 130.00 | 69.88 | 92.64 | 13.80 | 2 / 0 |
| Conflicting SQLite writes | 2 | 44.26 | 177.16 | 420.57 | 474.65 | 45.71% | 0 | 129.61 | 119.13 | 141.91 | 49.33 | 3 / 0 |
| Conflicting SQLite writes | 4 | 46.23 | 163.24 | 389.80 | 493.90 | 45.71% | 0 | 117.68 | 196.98 | 239.89 | 86.37 | 4 / 0 |
| Concurrent report edits | 1 | 121.49 | 57.04 | 134.93 | 155.01 | 0.00% | 0 | 118.71 | 66.26 | 88.70 | 11.96 | 0 / 0 |
| Concurrent report edits | 2 | 117.26 | 52.61 | 138.14 | 163.41 | 0.00% | 0 | 124.58 | 117.53 | 139.02 | 22.61 | 0 / 0 |
| Concurrent report edits | 4 | 114.05 | 49.49 | 144.76 | 220.20 | 0.00% | 0 | 101.62 | 188.97 | 240.08 | 33.93 | 0 / 0 |
| Scratch recovery fixture | 1 | 80.39 | 29.73 | 135.73 | 172.09 | 28.57% | 0 | 27.56 | 64.04 | 89.30 | 0.03 | 0 / 0 |
| Scratch recovery fixture | 2 | 50.52 | 71.94 | 274.44 | 280.77 | 28.57% | 0 | 19.36 | 117.80 | 139.28 | 0.03 | 0 / 0 |
| Scratch recovery fixture | 4 | 34.94 | 167.20 | 441.89 | 596.40 | 28.57% | 0 | 16.81 | 191.05 | 240.53 | 0.04 | 0 / 0 |
| Mixed with PostgreSQL reads | 1 | 45.45 | 174.12 | 536.70 | 629.86 | 0.00% | 0 | 112.93 | 72.12 | 92.50 | 15.32 | 2 / 1 |
| Mixed with PostgreSQL reads | 2 | 51.84 | 128.57 | 545.90 | 720.33 | 0.00% | 0 | 124.24 | 125.30 | 153.55 | 40.02 | 3 / 2 |
| Mixed with PostgreSQL reads | 4 | 56.28 | 88.96 | 617.29 | 883.74 | 0.00% | 0 | 123.46 | 219.15 | 266.83 | 72.01 | 3 / 2 |

## Client concurrency

| Clients | Workers | Requests/sec | P95 (ms) | Unexpected errors |
| --- | --- | --- | --- | --- |
| 5 | 1 | 48.58 | 177.60 | 0 |
| 5 | 2 | 55.81 | 170.62 | 0 |
| 5 | 4 | 61.15 | 164.76 | 0 |
| 10 | 1 | 57.46 | 286.60 | 0 |
| 10 | 2 | 56.67 | 292.00 | 0 |
| 10 | 4 | 61.24 | 286.55 | 0 |
| 20 | 1 | 59.49 | 530.00 | 0 |
| 20 | 2 | 62.71 | 539.16 | 0 |
| 20 | 4 | 60.56 | 558.69 | 0 |

## Lock measurements

P95 milliseconds per request that took the measured lock path.

| Path | 1 worker | 2 workers | 4 workers |
| --- | --- | --- | --- |
| Authorization gate | 35.90 | 86.80 | 102.26 |
| Database gate | 70.43 | 122.30 | 124.19 |
| Repository SQLite BEGIN | 64.68 | 149.11 | 253.09 |
| Target SQLite BEGIN | 0.02 | 0.02 | 0.02 |
| PostgreSQL table locks | — | — | — |
| Scratch OS lock | 112.13 | 224.25 | 437.21 |
| Fixture SQLite BEGIN | 0.06 | 0.06 | 0.07 |

## Connections and recovery

| Measurement | 1 worker | 2 workers | 4 workers |
| --- | --- | --- | --- |
| repository connections opened / peak | 51621 / 4 | 51630 / 8 | 51647 / 16 |
| sqlite_target connections opened / peak | 5424 / 2 | 5424 / 3 | 5424 / 4 |
| postgres connections opened / peak | 360 / 1 | 360 / 2 | 360 / 2 |
| fixture_store connections opened / peak | 420 / 1 | 420 / 1 | 420 / 1 |
| Expected stale HTTP responses | 384 | 384 | 384 |
| Injected scratch HTTP failures | 120 | 120 | 120 |
| Scratch recovery correctness failures | 0 | 0 | 0 |
| PostgreSQL recovery correctness failures | 0 | 0 | 0 |

The checks confirmed exactly one winner per same-row race, stale rejections for later edits to other rows on the same table, converged report text, and preservation of a collaborator's unreviewed draft during restore. Scratch readers waited for rollback and recovered committed data after a worker exit. PostgreSQL reconciled one receipt without replay and kept the no-receipt case unresolved. SQLite integrity and foreign key checks passed.

## Reproduction and measurement

Run from the repository root on macOS or Linux with Gunicorn, psycopg and PostgreSQL's `initdb` and `pg_ctl` available. Select a new output filename for each run.

```bash
.venv/bin/python -B scripts/benchmark_workers.py --output /tmp/data-genie-benchmark.json.gz
.venv/bin/python -B scripts/summarize_worker_benchmark.py /tmp/data-genie-benchmark.json.gz
```

The harness starts three fresh instances per worker count and rotates the order across repetitions. Each instance gets a freshly seeded repository, 21 SQLite tables with 128 synthetic rows per table, 20 fixture accounts and local PostgreSQL databases. Report polling and editing use distinct browser sessions for the two accounts authorized to edit the shared working drafts. It warms the application before measuring and uses the same 5, 10 and 20 client matrix for every configuration. Clients issue four cycles of fixed work for each workload. This measures completed work under the specified loads.

Confirmed database changes go through the signed-in HTTP API with CSRF and confirmation tokens. Independent SQLite writes target separate tables. The conflict phase prepares all previews before confirming them. Mixed traffic combines report polling and editing, SQLite reads and confirmed writes, and local PostgreSQL reads. The correctness probes run outside the timed workload windows.

The scratch workload uses the actual `cloud_state.transaction`, OS lock, archive, rollback and restore code with a local SQLite implementation of the snapshot row. It verifies a blocked reader during rollback and reopens scratch after a deliberate exit of a disposable Gunicorn worker. The fixture does not measure the Azure SQL driver, remote state-row contention, App Service storage or Azure backup guarantees.

Latency is wall-clock HTTP latency. The aggregate percentiles pool HTTP samples, and the repetition table reports sample standard deviations across three runs. HTTP error rates include expected stale responses and deliberately failed scratch writes. The workload and correctness columns track unexpected failures separately. Lock timings include the execution overhead of their measured lock acquisition calls. The lock table reports the sum per request for each path when present. SQLite and PostgreSQL connection peaks use measured open intervals. CPU and RSS sample the Gunicorn master and workers, excluding the load driver and local PostgreSQL server. Summed RSS can count shared pages in more than one worker.

## Step 8 — Controlled Azure live-environment validation

The existing Azure app and state database serve live traffic. Validation of live backup and recovery behavior is a separate activity from this benchmark. The local harness binds to loopback, ignores the checkout's environment file, creates disposable data and credentials, and removes the local PostgreSQL cluster and benchmark scratch when it finishes. The recorded live deployment configuration is one Gunicorn worker with four threads.
