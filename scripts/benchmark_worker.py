"""Gunicorn fixture for benchmark_workers. Never load this module in production."""

from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

from backend import settings


ROOT = Path(os.environ["GENIE_BENCHMARK_ROOT"]).resolve()
if not (ROOT / ".local-benchmark").is_file() or ROOT.name != "fixture":
    raise RuntimeError("The worker requires a disposable benchmark fixture.")
settings.ENV_PATH = ROOT / "no-config.env"

from backend import cloud_state, postgres_execution, workbench, workspaces, wsgi  # noqa: E402
from backend.connections.postgres import PostgresConnector  # noqa: E402


request_metrics = ContextVar("request_metrics", default=None)
scratch_request = ContextVar("scratch_request", default=None)
lost_ack = ContextVar("lost_ack", default=False)
sqlite_connect = sqlite3.connect
postgres_connect = PostgresConnector.connection
postgres_lock = PostgresConnector._lock_preview_tables
record_outcome = postgres_execution.Execution.record
public_url = settings.public_url
data_directory = settings.data_directory
scratch_lock = cloud_state.scratch_lock
database_lock = workbench._lock


def measure(name, started):
    metrics = request_metrics.get()
    if metrics is not None:
        metrics["wait_ns"][name] = metrics["wait_ns"].get(name, 0) + time.perf_counter_ns() - started


def connection_interval(kind):
    metrics = request_metrics.get()
    if metrics is not None:
        interval = [kind, time.perf_counter_ns(), None]
        metrics["connections"].append(interval)
        return interval


class SQLiteMetrics:
    def execute(self, statement, *args, **kwargs):
        if statement == "BEGIN IMMEDIATE":
            started = time.perf_counter_ns()
            try:
                return super().execute(statement, *args, **kwargs)
            finally:
                measure(self.benchmark_lock, started)
        return super().execute(statement, *args, **kwargs)

    def close(self):
        try:
            super().close()
        finally:
            self.end_interval()

    def end_interval(self):
        interval = getattr(self, "benchmark_interval", None)
        if interval is not None and interval[2] is None:
            interval[2] = time.perf_counter_ns()

    def __del__(self):
        self.end_interval()


class SQLiteConnection(SQLiteMetrics, sqlite3.Connection):
    pass


class WorkbenchConnection(SQLiteMetrics, workbench.Conn):
    pass


def tracked_sqlite(path, *args, **kwargs):
    factory = WorkbenchConnection if kwargs.get("factory") is workbench.Conn else SQLiteConnection
    connection = sqlite_connect(path, *args, **{**kwargs, "factory": factory})
    kind = ("fixture_store" if path == ROOT / "state.sqlite3" else
            "repository" if str(path) == str(workbench.REPOSITORY_PATH) else "sqlite_target")
    connection.benchmark_lock = kind + "_begin"
    connection.benchmark_interval = connection_interval(kind)
    return connection


@contextmanager
def tracked_postgres(connector, *args, **kwargs):
    interval = None
    try:
        with postgres_connect(connector, *args, **kwargs) as connection:
            interval = connection_interval("postgres")
            yield connection
    finally:
        if interval is not None:
            interval[2] = time.perf_counter_ns()


def tracked_postgres_lock(connector, *args, **kwargs):
    started = time.perf_counter_ns()
    try:
        return postgres_lock(connector, *args, **kwargs)
    finally:
        measure("postgres_table_lock", started)


def interrupted_outcome(execution, changes):
    if lost_ack.get():
        raise OSError("benchmark lost the acknowledgement after PostgreSQL committed")
    return record_outcome(execution, changes)


class TimedLock:
    def __init__(self, lock, name):
        self.lock = lock
        self.name = name

    def __enter__(self):
        started = time.perf_counter_ns()
        self.lock.acquire()
        measure(self.name, started)
        return self

    def __exit__(self, *exc):
        self.lock.release()


@contextmanager
def tracked_scratch_lock(root):
    started = time.perf_counter_ns()
    with scratch_lock(root):
        measure("scratch_os_lock", started)
        yield


class SnapshotStore:
    """Support the snapshot row contract using one local SQLite transaction."""

    def __init__(self):
        self.database = sqlite3.connect(ROOT / "state.sqlite3", isolation_level=None, timeout=10)
        try:
            self.database.execute("BEGIN IMMEDIATE")
        except BaseException:
            self.database.close()
            raise

    def cursor(self):
        return self

    def execute(self, query, parameters=()):
        if query.startswith("IF OBJECT_ID"):
            self.database.execute("CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY, revision INTEGER, payload BLOB)")
        elif query.startswith("SELECT"):
            self.row = self.database.execute("SELECT revision,payload FROM state WHERE id=1").fetchone()
        elif query.startswith("INSERT"):
            self.database.execute("INSERT INTO state VALUES(1,0,NULL)")
        elif query.startswith("UPDATE"):
            self.database.execute("UPDATE state SET revision=revision+1,payload=? WHERE id=1", parameters)
        else:
            raise AssertionError("Unexpected snapshot store statement.")

    def fetchone(self):
        return self.row

    def commit(self):
        if scratch_request.get()[0] in {"fail", "hold"}:
            raise OSError("benchmark snapshot commit interruption")
        self.database.commit()

    def rollback(self):
        self.database.rollback()
        if scratch_request.get()[0] == "hold":
            (ROOT / "rollback-started").touch()
            deadline = time.monotonic() + 8
            while not (ROOT / "release-rollback").exists():
                if time.monotonic() >= deadline:
                    raise TimeoutError("Benchmark did not release rollback.")
                time.sleep(0.005)

    def close(self):
        self.database.close()


def scratch_response(mode, identifier):
    scratch_request.set((mode, identifier))
    if mode == "observe":
        (ROOT / "reader-started").touch()
    path = ROOT / "data-genie" / "committed.json"
    try:
        with cloud_state.transaction():
            values = json.loads(path.read_text()) if path.exists() else []
            if mode not in {"read", "observe"}:
                values.append(identifier)
                path.write_text(json.dumps(values))
            if mode == "crash":
                os._exit(75)
        return "200 OK", {"committed": values}
    except cloud_state.StateUnavailable as error:
        return "503 Service Unavailable", {"fixture_rollback": not error.retry_safe}


sqlite3.connect = tracked_sqlite
PostgresConnector.connection = tracked_postgres
PostgresConnector._lock_preview_tables = tracked_postgres_lock
postgres_execution.Execution.record = interrupted_outcome
workbench._lock = lambda path: TimedLock(database_lock(path), "database_gate")
cloud_state.scratch_lock = tracked_scratch_lock
cloud_state.connect = SnapshotStore
cloud_state.binary_payload = bytes
settings.public_url = lambda: "https://benchmark.invalid" if scratch_request.get() else public_url()
settings.data_directory = lambda: ROOT / "data-genie" if scratch_request.get() else data_directory()
original_auth_lock = workspaces.AUTHORIZATION_LOCK
timed_auth_lock = TimedLock(original_auth_lock, "authorization_gate")
for name, module in tuple(sys.modules.items()):
    if name.startswith("backend.") and getattr(module, "AUTHORIZATION_LOCK", None) is original_auth_lock:
        module.AUTHORIZATION_LOCK = timed_auth_lock


def application(environ, start_response):
    if environ.get("REMOTE_ADDR") != "127.0.0.1":
        start_response("403 Forbidden", [])
        return [b""]
    path = environ.get("PATH_INFO", "")
    if path == "/__benchmark/ready":
        start_response("200 OK", [("X-Benchmark-Run", ROOT.parent.name)])
        return [b"{}"]
    metrics = {"pid": os.getpid(), "wait_ns": {}, "connections": []}
    request = request_metrics.set(metrics)
    scratch = scratch_request.set(None)
    fault = lost_ack.set(environ.get("HTTP_X_BENCHMARK_FAULT") == "lost-ack")

    def add_metrics(status, headers, exc_info=None):
        headers = [*headers, ("X-Benchmark-Metrics", json.dumps(metrics, separators=(",", ":")))]
        return start_response(status, headers, exc_info)

    try:
        if path.startswith("/__benchmark/scratch/"):
            mode, identifier = path.removeprefix("/__benchmark/scratch/").split("/", 1)
            status, body = scratch_response(mode, identifier)
            add_metrics(status, [("Content-Type", "application/json")])
            return [json.dumps(body).encode()]
        return wsgi.application(environ, add_metrics)
    finally:
        lost_ack.reset(fault)
        scratch_request.reset(scratch)
        request_metrics.reset(request)
