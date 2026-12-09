"""Render a comparison from the local benchmark's raw JSON archive."""

import argparse
from collections import Counter
import gzip
from pathlib import Path
import statistics

from benchmark_workers import percentile


WORKLOAD_LABELS = {
    "report_read": "Report read and poll",
    "independent_writes": "Independent SQLite writes",
    "conflicting_writes": "Conflicting SQLite writes",
    "report_edit": "Concurrent report edits",
    "scratch_recovery": "Scratch recovery fixture",
    "mixed": "Mixed with PostgreSQL reads",
}
WAIT_LABELS = {
    "authorization_gate": "Authorization gate",
    "database_gate": "Database gate",
    "repository_begin": "Repository SQLite BEGIN",
    "sqlite_target_begin": "Target SQLite BEGIN",
    "postgres_table_lock": "PostgreSQL table locks",
    "scratch_os_lock": "Scratch OS lock",
    "fixture_store_begin": "Fixture SQLite BEGIN",
}


def aggregate(workloads):
    requests = [request for task in workloads for request in task["requests"]]
    elapsed = sum(task["elapsed_seconds"] for task in workloads)
    latencies = [(item["ended_ns"] - item["started_ns"]) / 1e6 for item in requests]
    result = {
        "requests": len(requests),
        "elapsed": elapsed,
        "rps": len(requests) / elapsed,
        "p50": percentile(latencies, .50),
        "p95": percentile(latencies, .95),
        "p99": percentile(latencies, .99),
        "http_errors": sum(task["metrics"]["http_errors"] for task in workloads),
        "expected_errors": sum(task["metrics"]["expected_errors"] for task in workloads),
        "unexpected": sum(task["metrics"]["unexpected_errors"] for task in workloads),
    }
    for key in ("cpu_percent_one_core", "mean_rss_mib"):
        result[key] = sum(task["elapsed_seconds"] * task["metrics"][key] for task in workloads) / elapsed
    result["peak_rss_mib"] = max(task["metrics"]["peak_rss_mib"] for task in workloads)
    result["opens"] = Counter()
    result["peak_connections"] = {}
    for task in workloads:
        result["opens"].update(task["metrics"]["connections_opened"])
        for kind, peak in task["metrics"]["peak_active_connections"].items():
            result["peak_connections"][kind] = max(peak, result["peak_connections"].get(kind, 0))
    result["waits"] = {}
    for key in WAIT_LABELS:
        values = [item["wait_ns"][key] / 1e6 for item in requests if key in item.get("wait_ns", {})]
        result["waits"][key] = {"n": len(values), "p95": percentile(values, .95),
                                "per_request": sum(values) / len(requests)}
    return result


def table(headings, rows):
    yield "| " + " | ".join(headings) + " |"
    yield "| " + " | ".join("---" for _ in headings) + " |"
    for row in rows:
        yield "| " + " | ".join(map(str, row)) + " |"


def worker_groups(runs):
    return {workers: [run for run in runs if run["workers"] == workers] for workers in (1, 2, 4)}


def all_tasks(runs):
    return [task for run in runs for task in run["workloads"]]


def passed(run):
    return (all(value == "passed" for value in run["correctness"].values())
            and not any(task["failure"] or task["metrics"]["unexpected_errors"] for task in run["workloads"]))


def number(value):
    return "—" if value is None else f"{value:.2f}"


def generate(data):
    metadata = data["metadata"]
    groups = worker_groups(data["runs"])
    if not data["scratch_cleaned"] or any(not runs for runs in groups.values()):
        raise ValueError("The archive does not contain a finished benchmark for all worker counts.")
    totals = {workers: aggregate(all_tasks(runs)) for workers, runs in groups.items()}
    yield "# Local Gunicorn worker benchmark"
    yield ""
    yield (f"Each configuration used four threads per worker. Each workload used "
           f"{metadata['cycles_per_workload']} cycles at client counts "
           f"{', '.join(map(str, metadata['clients']))}. The raw archive records every timed HTTP request, "
           f"process sample, correctness check and Gunicorn log.")
    yield ""
    yield (f"{metadata['platform']}, {metadata['logical_cpus']} logical CPUs reported by Python, "
           f"Python {metadata['python']}, Gunicorn {metadata['gunicorn']}, "
           f"SQLite {metadata['sqlite']}, {metadata['postgres']}.")
    yield ""
    yield "## Aggregate performance"
    yield ""
    yield from table(["Measurement", "1 worker", "2 workers", "4 workers"], [
        ("Requests", *(total["requests"] for total in totals.values())),
        ("Requests/sec", *(number(total["rps"]) for total in totals.values())),
        ("P50 latency (ms)", *(number(total["p50"]) for total in totals.values())),
        ("P95 latency (ms)", *(number(total["p95"]) for total in totals.values())),
        ("P99 latency (ms)", *(number(total["p99"]) for total in totals.values())),
        ("HTTP 4xx/5xx rate", *(f"{total['http_errors'] / total['requests']:.2%}" for total in totals.values())),
        ("Unexpected HTTP errors", *(total["unexpected"] for total in totals.values())),
        ("CPU (% of one core)", *(number(total["cpu_percent_one_core"]) for total in totals.values())),
        ("Mean RSS (MiB)", *(number(total["mean_rss_mib"]) for total in totals.values())),
        ("Peak RSS (MiB)", *(number(total["peak_rss_mib"]) for total in totals.values())),
        ("Correctness", *(f"{sum(map(passed, runs))}/{len(runs)} runs passed" for runs in groups.values())),
    ])
    yield ""
    yield "## Repetition variability"
    yield ""
    yield from table(["Workers", "Repeat throughput (req/s)", "Mean ± sample SD (req/s)",
                      "Repeat P95 (ms)", "Mean ± sample SD (ms)"], [
        (workers,
         ", ".join(number(item["rps"]) for item in values),
         f"{statistics.mean(item['rps'] for item in values):.2f} ± "
         f"{statistics.stdev(item['rps'] for item in values) if len(values) > 1 else 0:.2f}",
         ", ".join(number(item["p95"]) for item in values),
         f"{statistics.mean(item['p95'] for item in values):.2f} ± "
         f"{statistics.stdev(item['p95'] for item in values) if len(values) > 1 else 0:.2f}")
        for workers, group in groups.items()
        for values in [[aggregate(run["workloads"]) for run in group]]
    ])
    yield ""
    yield "## Workload results"
    yield ""
    yield from table(["Workload", "Workers", "Req/s", "P50 ms", "P95 ms", "P99 ms", "HTTP errors",
                      "Unexpected", "CPU %", "Mean RSS MiB", "Peak RSS MiB", "DB lock ms/request",
                      "Peak SQLite / PostgreSQL connections"], [
        (label, workers, number(total["rps"]), number(total["p50"]), number(total["p95"]), number(total["p99"]),
         f"{total['http_errors'] / total['requests']:.2%}", total["unexpected"],
         number(total["cpu_percent_one_core"]), number(total["mean_rss_mib"]), number(total["peak_rss_mib"]),
         number(sum(total["waits"][key]["per_request"] for key in (
             "repository_begin", "sqlite_target_begin", "postgres_table_lock", "fixture_store_begin"))),
         " / ".join(str(total["peak_connections"].get(key, 0)) for key in
                    ("sqlite_target", "postgres")))
        for name, label in WORKLOAD_LABELS.items()
        for workers, group in groups.items()
        for total in [aggregate([task for task in all_tasks(group) if task["workload"] == name])]
    ])
    yield ""
    yield "## Client concurrency"
    yield ""
    yield from table(["Clients", "Workers", "Requests/sec", "P95 (ms)", "Unexpected errors"], [
        (level, workers, number(total["rps"]), number(total["p95"]), total["unexpected"])
        for level in metadata["clients"]
        for workers, group in groups.items()
        for total in [aggregate([task for task in all_tasks(group) if task["clients"] == level])]
    ])
    yield ""
    yield "## Lock measurements"
    yield ""
    yield "P95 milliseconds per request that took the measured lock path."
    yield ""
    yield from table(["Path", "1 worker", "2 workers", "4 workers"], [
        (label, *(number(total["waits"][key]["p95"]) for total in totals.values()))
        for key, label in WAIT_LABELS.items()
    ])
    yield ""
    yield "## Connections and recovery"
    yield ""
    yield from table(["Measurement", "1 worker", "2 workers", "4 workers"], [
        *((f"{kind} connections opened / peak", *
           (f"{total['opens'][kind]} / {total['peak_connections'].get(kind, 0)}" for total in totals.values()))
          for kind in ("repository", "sqlite_target", "postgres", "fixture_store")),
        ("Expected stale HTTP responses", *(sum(task["metrics"]["expected_errors"] for task in all_tasks(group)
                                              if task["workload"] == "conflicting_writes")
                                          for group in groups.values())),
        ("Injected scratch HTTP failures", *(sum(task["metrics"]["expected_errors"] for task in all_tasks(group)
                                               if task["workload"] == "scratch_recovery")
                                           for group in groups.values())),
        ("Scratch recovery correctness failures",
         *(sum(run["correctness"]["scratch_overlap_and_worker_exit"] != "passed" for run in group)
           + sum(bool(task["failure"]) for task in all_tasks(group) if task["workload"] == "scratch_recovery")
           for group in groups.values())),
        ("PostgreSQL recovery correctness failures",
         *(sum(run["correctness"]["postgres_receipts_and_no_replay"] != "passed" for run in group)
           for group in groups.values())),
    ])
    yield ""
    failures = [(run["workers"], run["repetition"], key, result)
                for run in data["runs"] for key, result in run["correctness"].items() if result != "passed"]
    failures.extend((run["workers"], run["repetition"], task["workload"], task["failure"])
                    for run in data["runs"] for task in run["workloads"] if task["failure"])
    if failures:
        yield "Correctness failures"
        yield ""
        yield from table(["Workers", "Repeat", "Check", "Detail"], failures)
    else:
        yield ("The checks confirmed exactly one winner per same-row race, stale rejections for later edits to "
               "other rows on the same table, converged report text, and preservation of a collaborator's "
               "unreviewed draft during restore. Scratch readers waited for rollback and recovered committed "
               "data after a worker exit. PostgreSQL reconciled one receipt without replay and kept the "
               "no-receipt case unresolved. SQLite integrity and foreign key checks passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    args = parser.parse_args()
    with gzip.open(args.raw, "rt", encoding="utf-8") as raw:
        import json
        data = json.load(raw)
    print("\n".join(generate(data)))


if __name__ == "__main__":
    main()
