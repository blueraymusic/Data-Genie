"""Compare local Gunicorn workers using disposable SQLite and PostgreSQL data."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import gzip
import http.client
import json
import math
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time


ROOT = Path(__file__).resolve().parents[1]
THREADS = 4
CLIENT_LEVELS = (5, 10, 20)
WORKLOADS = ("report_read", "independent_writes", "conflicting_writes", "report_edit",
             "scratch_recovery", "mixed")
TABLES = max(CLIENT_LEVELS)
ROWS_PER_TABLE = 128


def child_env():
    names = ("PATH", "LANG", "LC_ALL", "TZ", "SYSTEMROOT", "TMPDIR", "TMP", "TEMP")
    return {**{name: os.environ[name] for name in names if name in os.environ},
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(ROOT)}


@contextmanager
def postgres_cluster(root):
    import psycopg

    for command in ("initdb", "pg_ctl"):
        if not shutil.which(command):
            raise RuntimeError(f"Add local PostgreSQL {command} to PATH.")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    def control(*args):
        subprocess.run(["pg_ctl", "-D", str(root / "pg"), *args],
                       env=child_env(), check=True, capture_output=True, text=True)
    password = secrets.token_urlsafe(24)
    password_file = root / "pg-password"
    password_file.touch(mode=0o600)
    password_file.write_text(password)
    subprocess.run(["initdb", "-D", str(root / "pg"), "--auth-local=trust", "--auth-host=scram-sha-256",
                    "--pwfile", str(password_file),
                    "--no-locale", "--encoding=UTF8", "-U", "benchmark"],
                   env=child_env(), check=True, capture_output=True, text=True)
    password_file.unlink()
    control("-l", str(root / "postgres.log"), "-o",
            f"-h 127.0.0.1 -p {port} -k {root} -c fsync=on -c synchronous_commit=on",
            "-w", "start")
    base = f"postgresql://benchmark:{password}@127.0.0.1:{port}"
    try:
        with psycopg.connect(base + "/postgres", autocommit=True) as connection:
            for name in ("benchmark_receipts", "benchmark_uncertain"):
                connection.execute("CREATE DATABASE " + name)
        yield base
    finally:
        control("-m", "fast", "-w", "stop")


def initialize_postgres(base):
    import psycopg

    for name in ("benchmark_receipts", "benchmark_uncertain"):
        with psycopg.connect(f"{base}/{name}") as connection:
            connection.execute("DROP SCHEMA IF EXISTS benchmark CASCADE")
            connection.execute("CREATE SCHEMA benchmark")
            connection.execute("CREATE TABLE benchmark.counters(id INTEGER PRIMARY KEY, value INTEGER)")
            connection.execute("INSERT INTO benchmark.counters VALUES(1,0)")
            if name == "benchmark_receipts":
                connection.execute("CREATE SCHEMA IF NOT EXISTS _data_genie_recovery")
                connection.execute("""CREATE TABLE IF NOT EXISTS _data_genie_recovery.execution_receipts (
                    operation_id uuid PRIMARY KEY, changes bigint NOT NULL CHECK(changes>=0))""")
                connection.execute("TRUNCATE _data_genie_recovery.execution_receipts")


def seed(directory, base):
    from backend import authentication, settings, workbench
    from backend.reports import ReportStore
    from backend.workspaces import WorkspaceStore
    import sqlite3

    initialize_postgres(base)
    settings.ENV_PATH = directory / "no-config.env"
    directory.mkdir()
    (directory / ".local-benchmark").touch()
    workbench.REPOSITORY_PATH = directory / "data_genie_repository.sqlite3"
    workbench.DATABASE_DIRECTORY = directory / "databases"
    workbench.UPLOAD_DIRECTORY = directory / "uploads"
    workbench.DATABASE_DIRECTORY.mkdir()
    database = workbench.DATABASE_DIRECTORY / "fixture.sqlite3"
    with closing(sqlite3.connect(database)) as connection, connection:
        for table in ("conflict", *(f"lane_{index}" for index in range(TABLES))):
            connection.execute(f"CREATE TABLE {table}(id INTEGER PRIMARY KEY, value INTEGER, label TEXT)")
            connection.executemany(f"INSERT INTO {table}(id,value,label) VALUES(?,0,?)",
                                   [(index, f"Synthetic row {index}") for index in range(1, ROWS_PER_TABLE + 1)])

    repository = workbench.get_repository()
    accounts = authentication.Accounts(repository)
    service = WorkspaceStore(repository)
    reports = ReportStore(repository)
    emails = [f"worker{index}@example.test" for index in range(TABLES)]
    with repository._connection(write=True) as connection:
        users = [accounts._create_account(connection, "Benchmark", f"User {index}", email, "!local")
                 for index, email in enumerate(emails)]
    owner, author = users[:2]
    workspace = service.create_workspace(owner, "Multi-worker fixture")["workspace_id"]
    session = workbench.start_session("Benchmark", "Owner", emails[0], path=database, account_id=owner)
    database_id = session["database_id"]
    service.attach_database(owner, workspace, database_id)
    for user, email in zip(users[1:], emails[1:]):
        invitation = service.invite(owner, workspace, email)
        service.accept_invitation(user, invitation["invitation_id"], invitation["token"])
        service.set_grant(owner, workspace, user, database_id, {"read": True, "write": True})

    prefix = f"/api/workspaces/{workspace}/reports"
    reports.save_report(owner, workspace, {"title": "Shared benchmark report", "body": "Reviewed synthetic text.",
                                          "published": True})
    edit_reports = {}
    for level in CLIENT_LEVELS:
        edit_reports[level] = {}
        for name in ("poll", "edit", "mixed", "restore"):
            title = f"Benchmark {name} {level}"
            body = "Initial draft."
            report = reports.save_report(author, workspace, {"title": title, "body": body})
            path = f"{prefix}/{report['report_id']}"
            edit_reports[level][name] = path
            if name == "restore":
                reports.save_report(author, workspace, {**report, "title": title, "body": "Second checkpoint.",
                                                       "version": 1})

    pg_sessions = [
        workbench.start_postgres_session(owner, {"connection_url": f"{base}/{name}", "schema_name": "benchmark",
                                                 "database_name": name, "allow_changes": True})["session_id"]
        for name in ("benchmark_receipts", "benchmark_uncertain")
    ]
    clients = []
    for index, account in enumerate(users):
        edit_account = owner if index % 2 == 0 else author
        login = accounts.issue_login(account)
        editor_login = accounts.issue_login(edit_account)
        clients.append({
            "login": login, "csrf": authentication.csrf_token(login),
            "session": service.open_database(account, workspace, database_id)["session_id"],
            "editor_login": editor_login, "editor_csrf": authentication.csrf_token(editor_login),
        })
    return database, prefix, edit_reports, pg_sessions, clients


def gunicorn_config(directory):
    config = directory / "gunicorn-local.py"
    config.write_text(
        "def post_worker_init(worker):\n"
        "    worker.log.info('benchmark ready pid=%s workers=%s threads=%s', "
        "worker.pid, worker.cfg.workers, worker.cfg.threads)\n"
    )
    return config


@contextmanager
def gunicorn(directory, workers):
    config = gunicorn_config(directory)
    log_path = directory / "gunicorn.log"
    with socket.socket() as listener, log_path.open("w+") as log:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen(128)
        descriptor = listener.fileno()
        environment = {**child_env(), "GENIE_DATA_DIR": str(directory), "GENIE_BENCHMARK_ROOT": str(directory),
                       "GENIE_CONNECTION_KEY": (directory / "data_genie_repository.sqlite3.key").read_text()}
        args = [sys.executable, "-m", "gunicorn", "-c", str(config), "--bind", f"fd://{descriptor}",
                "--worker-class", "gthread", "--workers", str(workers), "--threads", str(THREADS),
                "--timeout", "35", "--graceful-timeout", "3", "--keep-alive", "5",
                "scripts.benchmark_worker:application"]
        process = subprocess.Popen(args, cwd=ROOT, env=environment, pass_fds=(descriptor,),
                                   stdout=log, stderr=log)
        try:
            listener.close()
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                records = re.findall(r"benchmark ready pid=(\d+) workers=(\d+) threads=(\d+)", log_path.read_text())
                if len(records) == workers and all(int(w) == workers and int(t) == THREADS for _, w, t in records):
                    break
                if process.poll() is not None:
                    raise RuntimeError(log_path.read_text())
                time.sleep(0.05)
            else:
                raise RuntimeError("Gunicorn did not start the requested workers.\n" + log_path.read_text())
            yield port, process.pid, tuple(int(pid) for pid, _, _ in records), log_path
        finally:
            process.terminate()
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


class Client:
    def __init__(self, port, identity, index):
        self.transport = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        self.identity = identity
        self.index = index
        self.samples = None

    def close(self):
        self.transport.close()

    def request(self, method, path, payload=None, *, editor=False, session=None, fault=None):
        account = "editor_" if editor else ""
        headers = {"Cookie": "data_genie_login=" + self.identity[account + "login"],
                   "X-CSRF-Token": self.identity[account + "csrf"],
                   "X-Session-ID": session or self.identity["session"]}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        if fault:
            headers["X-Benchmark-Fault"] = fault
        started = time.perf_counter_ns()
        self.transport.request(method, path, json.dumps(payload) if payload is not None else None, headers)
        response = self.transport.getresponse()
        data = response.read()
        ended = time.perf_counter_ns()
        if self.samples is not None:
            metrics = json.loads(response.getheader("X-Benchmark-Metrics", "{}"))
            self.samples.append({"method": method, "route": path.split("?")[0], "status": response.status,
                                 "started_ns": started, "ended_ns": ended, **metrics})
        return response.status, json.loads(data)

    def get(self, path, *, editor=False):
        return self.expected(self.request("GET", path, editor=editor), 200)

    def prepare(self, statement, *, session=None):
        result = self.expected(self.request("POST", "/api/query", {"sql": statement}, session=session), 200)
        if not result.get("requires_confirmation"):
            raise AssertionError(f"A write did not require confirmation: {result!r}")
        return {key: result[key] for key in ("command_id", "confirmation_token")}

    def confirm(self, command, *, session=None, fault=None, reconcile=False):
        action = "reconcile" if reconcile else "confirm"
        return self.request("POST", f"/api/commands/{action}", command, session=session, fault=fault)

    def poll(self, path):
        return self.get(f"{path}/live?after=0&client_id=editor-{self.index}", editor=True)["document"]

    def edit(self, path, base, fragment, label):
        return self.expected(self.request("POST", path + "/live", {
            "client_id": f"editor-{self.index}", "operation_id": label,
            "field": "body", "base_revision": base["revision"], "operation": [len(base["body"]), fragment],
        }, editor=True), 200)

    @staticmethod
    def expected(result, status):
        actual, data = result
        if actual != status:
            raise AssertionError(f"Expected HTTP {status}, received {actual}: {data!r}")
        return data


def ps_snapshot(master):
    command = ["ps", "-A", "-o", "pid=,ppid=,time=,rss="]
    rows = [line.split() for line in subprocess.check_output(command, text=True).splitlines()]
    def seconds(value):
        total = 0
        for field in value.split(":"):
            total = total * 60 + float(field)
        return total
    return {"time_ns": time.perf_counter_ns(),
            "processes": {int(pid): {"cpu_seconds": seconds(cpu), "rss_kib": int(rss)}
                          for pid, parent, cpu, rss in rows
                          if (int(pid) == master or int(parent) == master) and rss.isdigit()}}


class Monitor:
    def __init__(self, master):
        self.master = master
        self.samples = []
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.poll, daemon=True)

    def poll(self):
        while not self.done.wait(0.10):
            self.samples.append(ps_snapshot(self.master))

    def __enter__(self):
        self.samples.append(ps_snapshot(self.master))
        self.thread.start()
        return self.samples

    def __exit__(self, *exc):
        self.done.set()
        self.thread.join()
        self.samples.append(ps_snapshot(self.master))


def percentile(values, fraction):
    return sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)] if values else None


def peak_connections(samples):
    events = {}
    for sample in samples:
        for kind, start, end in sample.get("connections", ()):
            events.setdefault(kind, []).extend(((start, 1), (end or sample["ended_ns"], -1)))
    counts = {}
    for kind, points in events.items():
        active = peak = 0
        for _, delta in sorted(points):
            active += delta
            peak = max(peak, active)
        counts[kind] = peak
    return counts


def summarize(samples, resources, elapsed, expected_errors):
    latencies = [(sample["ended_ns"] - sample["started_ns"]) / 1e6 for sample in samples]
    waits = {}
    for sample in samples:
        for kind, duration in sample.get("wait_ns", {}).items():
            waits.setdefault(kind, []).append(duration / 1e6)
    totals = [sum(process["rss_kib"] for process in entry["processes"].values()) / 1024 for entry in resources]
    first, last = (sample["processes"] for sample in (resources[0], resources[-1]))
    cpu = sum(last[pid]["cpu_seconds"] - first[pid]["cpu_seconds"] for pid in first.keys() & last.keys())
    errors = sum(sample["status"] >= 400 for sample in samples)
    return {
        "requests": len(samples), "requests_per_second": len(samples) / elapsed,
        **{f"p{quantile}_ms": percentile(latencies, quantile / 100) for quantile in (50, 95, 99)},
        "http_errors": errors, "expected_errors": expected_errors, "unexpected_errors": errors - expected_errors,
        "wait_ms": {kind: {"samples": len(values), "total": sum(values), "p95": percentile(values, .95)}
                    for kind, values in sorted(waits.items())},
        "cpu_percent_one_core": cpu / ((resources[-1]["time_ns"] - resources[0]["time_ns"]) / 1e9) * 100,
        "mean_rss_mib": statistics.mean(totals), "peak_rss_mib": max(totals),
        "connections_opened": dict(Counter(item[0] for sample in samples for item in sample.get("connections", ()))),
        "peak_active_connections": peak_connections(samples),
        "worker_pids": sorted({sample["pid"] for sample in samples if "pid" in sample}),
    }


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def sqlite_values(path, query, parameters=()):
    import sqlite3
    with closing(sqlite3.connect(path, timeout=10)) as connection:
        return connection.execute(query, parameters).fetchall()


def scalar(path, query, parameters=()):
    return sqlite_values(path, query, parameters)[0][0]


def confirm_race(results, contenders):
    from backend.preview_guard import STALE_MESSAGE
    winners = [payload for status, payload in results if status == 200]
    stale = [payload for status, payload in results if status == 400 and payload.get("error") == STALE_MESSAGE]
    check(len(winners) == 1 and winners[0]["changes"] == 1 and len(stale) == contenders - 1,
          f"Expected one winner, got {len(winners)} winners and {len(stale)} stale previews.")
    return len(stale)


def scratch_data(directory):
    path = directory / "data-genie" / "committed.json"
    return json.loads(path.read_text()) if path.is_file() else []


class Workloads:
    def __init__(self, clients, pool, level, prefix, database, reports, pg_sessions, directory):
        self.clients = clients
        self.pool = pool
        self.level = level
        self.prefix = prefix
        self.database = database
        self.reports = reports
        self.pg_sessions = pg_sessions
        self.directory = directory
        self.expected_scratch = set(scratch_data(directory))
        self.stale = 0
        self.report_fragments = {"edit": [], "mixed": []}

    def parallel(self, fn):
        return list(self.pool.map(fn, self.clients))

    def report_read(self, cycle):
        def read(client):
            client.get(self.prefix)
            client.poll(self.reports["poll"])
        self.parallel(read)
        return 0

    def independent_writes(self, cycle):
        def write(client):
            pending = client.prepare(f"UPDATE lane_{client.index} SET value=value+1 WHERE id=1")
            result = client.expected(client.confirm(pending), 200)
            check(result["changes"] == 1, "Independent write did not change exactly one row.")
        self.parallel(write)
        return 0

    def conflicting_writes(self, cycle):
        prepared = self.parallel(lambda client: client.prepare("UPDATE conflict SET value=value+1 WHERE id=1"))
        results = self.parallel(lambda client: client.confirm(prepared[client.index]))
        rejected = confirm_race(results, len(self.clients))
        self.stale += rejected
        return rejected

    def report_edit(self, cycle):
        path = self.reports["edit"]
        states = self.parallel(lambda client: client.poll(path))
        fragments = [f" [edit-{cycle}-{client.index}]" for client in self.clients]
        self.parallel(lambda client: client.edit(path, states[client.index], fragments[client.index],
                                                f"edit-{cycle}-{client.index}"))
        self.report_fragments["edit"].extend(fragments)
        return 0

    def scratch_recovery(self, cycle):
        def request(client):
            mode = ("fail", "write", "read", "read")[client.index % 4]
            key = f"scratch-{self.level}-{cycle}-{client.index}"
            path = f"/__benchmark/scratch/{mode}/{key}"
            body = client.expected(client.request("GET", path), 503 if mode == "fail" else 200)
            if mode == "fail":
                check(body.get("fixture_rollback"), "Failed scratch commit lost its rollback status.")
            else:
                check(all(int(value.rsplit("-", 1)[1]) % 4 == 1 for value in body["committed"]),
                      "A scratch reader observed a rolled-back write.")
            return mode, key
        results = self.parallel(request)
        self.expected_scratch.update(key for mode, key in results if mode == "write")
        return sum(mode == "fail" for mode, _ in results)

    def mixed(self, cycle):
        path = self.reports["mixed"]
        def request(client):
            index = client.index
            state = client.poll(path)
            fragment = None
            if index % 3 == 0:
                fragment = f" [mixed-{cycle}-{index}]"
                client.edit(path, state, fragment, f"mixed-{cycle}-{index}")
            if index % 4 == 0:
                read = client.request("POST", "/api/query", {"sql": "SELECT value FROM counters"}, editor=True,
                                      session=self.pg_sessions[0])
            else:
                read = client.request("POST", "/api/query", {"sql": f"SELECT value FROM lane_{index} WHERE id=2"})
            check(len(client.expected(read, 200)["rows"]) == 1, "Mixed read returned the wrong number of rows.")
            if index % 2 == 0:
                pending = client.prepare(f"UPDATE lane_{index} SET value=value+1 WHERE id=2")
                check(client.expected(client.confirm(pending), 200)["changes"] == 1, "Mixed write did not commit.")
            return fragment
        self.report_fragments["mixed"].extend(fragment for fragment in self.parallel(request) if fragment)
        return 0

    def check_fragments(self, path, fragments):
        repository = self.directory / "data_genie_repository.sqlite3"
        body = scalar(repository, "SELECT body FROM report_collaboration WHERE report_id=?", (path.split("/")[-1],))
        check(body.startswith("Initial draft."), "Concurrent editing lost the original text.")
        check(all(body.count(fragment) == 1 for fragment in fragments), "An edit was lost or duplicated.")
        check(len(body) == len("Initial draft.") + sum(map(len, fragments)), "Unexpected text in a converged draft.")
        check(all(draft["body"] == body for draft in self.parallel(lambda client: client.poll(path))),
              "Clients did not converge to the same draft.")

    def check_restore(self):
        path = self.reports["restore"]
        client, other = self.clients[:2]
        state = other.poll(path)
        other.edit(path, state, " Unreviewed collaborator work.", "restore-collaboration-check")
        preview = client.get(path + "/versions/1", editor=True)
        client.expected(client.request("POST", path + "/versions/1/restore", {
            "current_version": preview["current"]["version"], "live_revision": preview["live_revision"],
        }, editor=True), 409)
        check(other.poll(path)["body"] == "Second checkpoint. Unreviewed collaborator work.",
              "Restore overwrote unreviewed collaborator work.")

    def verify(self, name, cycles, starting_values):
        if name == "independent_writes":
            for client, initial in zip(self.clients, starting_values):
                current = scalar(self.database, f"SELECT value FROM lane_{client.index} WHERE id=1")
                check(current - initial == cycles, "Independent SQLite writes were lost.")
        if name == "conflicting_writes":
            current = scalar(self.database, "SELECT value FROM conflict WHERE id=1")
            check(current - starting_values == cycles, "A conflicting confirmation was applied twice or lost.")
        if name == "mixed":
            for client, initial in zip(self.clients, starting_values):
                current = scalar(self.database, f"SELECT value FROM lane_{client.index} WHERE id=2")
                check(current - initial == (cycles if client.index % 2 == 0 else 0), "Mixed writes were lost.")
        if name in {"report_edit", "mixed"}:
            key = "edit" if name == "report_edit" else "mixed"
            self.check_fragments(self.reports[key], self.report_fragments[key])
        if name == "scratch_recovery":
            actual = scratch_data(self.directory)
            check(set(actual) == self.expected_scratch and len(actual) == len(self.expected_scratch),
                  "Scratch recovery lost a commit or retained a failed write.")

    def baseline(self, name):
        if name == "conflicting_writes":
            return scalar(self.database, "SELECT value FROM conflict WHERE id=1")
        if name in {"independent_writes", "mixed"}:
            key = 1 if name == "independent_writes" else 2
            return [scalar(self.database, f"SELECT value FROM lane_{client.index} WHERE id=?", (key,))
                    for client in self.clients]


def benchmark_workload(workloads, workload, cycles, master):
    collected = [[] for _ in workloads.clients]
    for client, samples in zip(workloads.clients, collected):
        client.samples = samples
    initial = workloads.baseline(workload)
    expected_errors = 0
    failure = None
    with Monitor(master) as resources:
        started = time.perf_counter()
        try:
            for cycle in range(cycles):
                expected_errors += getattr(workloads, workload)(cycle)
        except (AssertionError, OSError, http.client.HTTPException) as error:
            failure = str(error)
        elapsed = time.perf_counter() - started
    for client in workloads.clients:
        client.samples = None
    if failure is None:
        try:
            workloads.verify(workload, cycles, initial)
        except (AssertionError, OSError, http.client.HTTPException) as error:
            failure = str(error)
    samples = sorted((sample for lane in collected for sample in lane), key=lambda sample: sample["started_ns"])
    return {"workload": workload, "clients": workloads.level, "elapsed_seconds": elapsed, "failure": failure,
            "metrics": summarize(samples, resources, elapsed, expected_errors),
            "requests": samples, "resources": resources}


def wait_for(path):
    deadline = time.monotonic() + 8
    while not path.exists():
        if time.monotonic() >= deadline:
            raise AssertionError("The benchmark did not reach its fault-injection boundary.")
        time.sleep(0.005)


def scratch_correctness(directory, clients):
    before = scratch_data(directory)
    failing, reading = clients[:2]
    with ThreadPoolExecutor(max_workers=2) as pool:
        fault = pool.submit(failing.request, "GET", "/__benchmark/scratch/hold/rollback-check")
        try:
            wait_for(directory / "rollback-started")
            reader = pool.submit(reading.request, "GET", "/__benchmark/scratch/observe/read-check")
            wait_for(directory / "reader-started")
            time.sleep(0.04)
            check(not reader.done(), "A second request finished before rollback released the scratch lock.")
        finally:
            (directory / "release-rollback").touch()
        failing.expected(fault.result(), 503)
        check(reading.expected(reader.result(), 200)["committed"] == before,
              "A reader did not get the authoritative snapshot after rollback.")
    try:
        failing.request("GET", "/__benchmark/scratch/crash/uncertain-crash")
    except (OSError, http.client.HTTPException):
        for client in clients:
            client.close()
    else:
        raise AssertionError("The scratch crash fixture did not exit its Gunicorn worker.")
    check(reading.get("/__benchmark/scratch/read/after-crash")["committed"] == before,
          "Dirty scratch survived a Gunicorn worker exit.")
    check(scratch_data(directory) == before, "The recovered scratch snapshot is inconsistent.")


def postgres_correctness(base, clients, sessions):
    import psycopg

    owner, other_owner = clients[0], clients[2]
    statement = "UPDATE counters SET value=value+1 WHERE id=1"
    for session, name in zip(sessions, ("benchmark_receipts", "benchmark_uncertain")):
        pending = owner.prepare(statement, session=session)
        status, result = owner.confirm(pending, session=session, fault="lost-ack")
        check(status == 409 and result.get("code") == "postgres_recovery_required",
              "The interrupted PostgreSQL commit did not surface an unknown outcome.")
        with ThreadPoolExecutor(max_workers=2) as contenders:
            replies = list(contenders.map(
                lambda client: client.request("POST", "/api/commands/reconcile", pending,
                                              session=session, editor=True),
                (owner, other_owner),
            ))
        if name == "benchmark_receipts":
            check(all(status == 200 and response.get("recovered") and response["changes"] == 1
                      for status, response in replies), "Concurrent receipt reconciliation lost History.")
        else:
            check(all(status == 409 and response.get("code") == "postgres_recovery_required"
                      for status, response in replies), "Recovery guessed the outcome without a receipt.")
            status, result = owner.confirm(pending, session=session)
            check(status == 409 and result.get("code") == "postgres_recovery_required",
                  "Confirmation retried a previously dispatched PostgreSQL change.")
        with psycopg.connect(f"{base}/{name}") as connection:
            check(connection.execute("SELECT value FROM benchmark.counters").fetchone() == (1,),
                  "PostgreSQL replayed or lost the original committed write.")
            if name == "benchmark_receipts":
                count = connection.execute("SELECT COUNT(*) FROM _data_genie_recovery.execution_receipts").fetchone()
                check(count == (1,), "Expected one durable receipt for one committed write.")


def check_integrity(directory, database):
    for path in (database, directory / "data_genie_repository.sqlite3", directory / "state.sqlite3"):
        check(sqlite_values(path, "PRAGMA integrity_check") == [("ok",)], f"Integrity check failed for {path.name}.")
        check(not sqlite_values(path, "PRAGMA foreign_key_check"), f"Foreign key check failed for {path.name}.")
    check(scalar(directory / "data_genie_repository.sqlite3",
                 "SELECT COUNT(*) FROM sql_commands WHERE status='running'") == 1,
          "Unexpected running commands beyond the intentional unresolved PostgreSQL fixture.")


def same_table_other_row(clients, database):
    first, second = clients[:2]
    old = scalar(database, "SELECT value FROM conflict WHERE id=2")
    pending = first.prepare("UPDATE conflict SET value=value+1 WHERE id=2")
    later = second.prepare("UPDATE conflict SET value=value+1 WHERE id=3")
    winner = second.confirm(later)
    stale = first.confirm(pending)
    confirm_race((winner, stale), 2)
    check(scalar(database, "SELECT value FROM conflict WHERE id=2") == old,
          "A stale same-table preview overwrote another commit.")


def instance(root, base, workers, repetition, levels, cycles):
    with tempfile.TemporaryDirectory(prefix=f"gunicorn-{workers}-{repetition}-", dir=root) as instance_root:
        directory = Path(instance_root) / "fixture"
        database, prefix, reports, pg_sessions, identities = seed(directory, base)
        with gunicorn(directory, workers) as (port, master, worker_pids, log_path):
            clients = [Client(port, identity, index) for index, identity in enumerate(identities)]
            results = []
            checks = {}
            try:
                with ThreadPoolExecutor(max_workers=TABLES) as pool:
                    for _ in range(2):
                        list(pool.map(lambda client: (client.get(prefix), client.poll(reports[levels[0]]["poll"])), clients))
                        for client in clients:
                            client.close()
                for level in levels:
                    with ThreadPoolExecutor(max_workers=level) as pool:
                        workloads = Workloads(clients[:level], pool, level, prefix, database, reports[level],
                                              pg_sessions, directory)
                        for workload in WORKLOADS:
                            result = benchmark_workload(workloads, workload, cycles, master)
                            results.append(result)
                            if result["failure"]:
                                print(f"  {level} clients {workload}: {result['failure']}", flush=True)
                        try:
                            workloads.check_restore()
                            checks[f"restore_{level}"] = "passed"
                        except AssertionError as error:
                            checks[f"restore_{level}"] = str(error)
                for name, fixture in (
                    ("same_table_guard", lambda: same_table_other_row(clients, database)),
                    ("scratch_overlap_and_worker_exit", lambda: scratch_correctness(directory, clients)),
                    ("postgres_receipts_and_no_replay", lambda: postgres_correctness(base, clients, pg_sessions)),
                    ("database_integrity", lambda: check_integrity(directory, database)),
                ):
                    try:
                        fixture()
                        checks[name] = "passed"
                    except (AssertionError, OSError, http.client.HTTPException) as error:
                        checks[name] = str(error)
            finally:
                for client in clients:
                    client.close()
        log = log_path.read_text().replace(str(root), "<scratch>")
        unexpected = [line for line in log.splitlines() if "[ERROR]" in line and
                      "Cloud state failure stage=commit" not in line and
                      "exited with code 75" not in line]
        checks["gunicorn_log"] = "passed" if not unexpected else unexpected
        return {"workers": workers, "threads": THREADS, "repetition": repetition, "worker_pids": worker_pids,
                "workloads": results, "correctness": checks, "gunicorn_log": log}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Destination for the gzip-compressed raw JSON.")
    parser.add_argument("--smoke", action="store_true", help="One short repetition per worker count.")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    from backend import settings
    import gunicorn
    import psycopg
    import sqlite3

    for name in tuple(os.environ):
        if name.startswith(("GENIE_", "AZURE_", "ARM_", "PG", "GEMINI_")):
            del os.environ[name]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        parser.error("Choose a new output file to avoid overwriting earlier benchmark results.")
    info = {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(),
            "gunicorn": gunicorn.__version__, "psycopg": psycopg.__version__, "sqlite": sqlite3.sqlite_version,
            "postgres": subprocess.check_output(["pg_ctl", "--version"], text=True).strip(),
            "logical_cpus": os.cpu_count(), "rows_per_table": ROWS_PER_TABLE, "independent_tables": TABLES,
            "threads": THREADS, "cycles_per_workload": 1 if args.smoke else 4,
            "clients": list(CLIENT_LEVELS[:1] if args.smoke else CLIENT_LEVELS)}
    runs = []
    with tempfile.TemporaryDirectory(prefix="genie-worker-bench-", dir="/tmp") as temporary:
        root = Path(temporary)
        settings.ENV_PATH = root / "no-config.env"
        os.environ["GENIE_DATA_DIR"] = str(root / "seed-defaults")
        with postgres_cluster(root) as base:
            sequence = ((1, 2, 4),) if args.smoke else ((1, 2, 4), (2, 4, 1), (4, 1, 2))
            for repetition, order in enumerate(sequence, 1):
                for workers in order:
                    print(f"Repetition {repetition}, {workers} worker(s), {THREADS} threads per worker", flush=True)
                    result = instance(root, base, workers, repetition, info["clients"], info["cycles_per_workload"])
                    runs.append(result)
                    print(f"  Correctness: {result['correctness']}", flush=True)
                    write_results(args.output, info, runs, complete=False)
    check(not root.exists(), "Disposable scratch root still exists.")
    write_results(args.output, info, runs, complete=True)
    print(f"Raw results saved to {args.output}. Scratch and PostgreSQL cluster removed.", flush=True)
    failed = any(
        any(status != "passed" for status in run["correctness"].values())
        or any(workload["failure"] or workload["metrics"]["unexpected_errors"] for workload in run["workloads"])
        for run in runs
    )
    return int(failed)


def write_results(output, info, runs, complete):
    pending = output.with_suffix(output.suffix + ".pending")
    with gzip.open(pending, "wt", encoding="utf-8") as stream:
        json.dump({"metadata": info, "runs": runs, "scratch_cleaned": complete}, stream, separators=(",", ":"))
    pending.replace(output)


if __name__ == "__main__":
    raise SystemExit(main())
