"""Cloud boundaries: durable recovery, HTTPS, private-network blocking and packaging."""
from contextlib import closing
from http.cookies import SimpleCookie
from io import BytesIO
from multiprocessing import get_context
from pathlib import Path
import tempfile
import json
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch
import zipfile

from backend import cloud_state, postgres_execution
from backend import settings
from backend import wsgi
from backend.connections.network import public_address
from scripts.package_cloud import package
from scripts.configure_cloud_firewall import configured_sql_server, main as configure_firewall


def hosted_request(path="/healthz", host="genie.example.test", method="GET", origin=None,
                   payload=None, headers=None):
    body = json.dumps(payload).encode() if payload is not None else b""
    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": "",
               "HTTP_HOST": host, "REMOTE_ADDR": "192.0.2.1", "wsgi.input": BytesIO(body),
               "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(body)),
               **(headers or {})}
    if origin:
        environ["HTTP_ORIGIN"] = origin
    response = {}
    def start(status, response_headers): response.update(status=status, headers=dict(response_headers))
    response["body"] = b"".join(wsgi.application(environ, start))
    return response


class FakeStore:
    revision = 0
    payload = None
    pending = None
    fail_commit = False

    def cursor(self): return self
    def execute(self, sql, params=()):
        if sql.startswith("UPDATE"):
            self.pending = params[0]
    def fetchone(self): return self.revision, self.payload
    def commit(self):
        if self.fail_commit:
            raise OSError("private connection detail must not be exposed")
        if self.pending is not None:
            self.payload = self.pending
            self.pending = None
            self.revision += 1
    def rollback(self): self.pending = None
    def close(self): pass


def cloud_worker(root, revision, payload, control, action):
    store = FakeStore()
    store.revision, store.payload = revision, payload
    rollback = store.rollback

    def pause_after_rollback():
        rollback()
        control.send("rolled back")
        if not control.poll(10):
            raise TimeoutError("waited for cleanup")
        control.recv()

    if action == "fail":
        store.rollback = pause_after_rollback
    with patch.dict("os.environ", {"GENIE_DATA_DIR": str(root)}), \
            patch.object(cloud_state, "connect", return_value=store), \
            patch.object(cloud_state, "binary_payload", side_effect=lambda value: value):
        control.send("starting")
        try:
            with cloud_state.transaction():
                if action == "read":
                    control.send((root / "account.sqlite3").read_bytes())
                else:
                    (root / "account.sqlite3").write_bytes(b"uncommitted")
                    if action == "crash":
                        control.send("dirty")
                        control.recv()
                    raise cloud_state.StateLimit("fixture failure")
        except cloud_state.StateLimit:
            control.send("cleaned")


class CloudStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="genie-cloud-test-")
        self.root = Path(self.temp.name) / "data-genie"
        self.environment = patch.dict("os.environ", {
            "GENIE_DATA_DIR": str(self.root), "GENIE_PUBLIC_URL": "https://genie.example.test",
            "GENIE_CONNECTION_KEY": "fixture-key-not-used-to-encrypt",
        })
        self.environment.start()
        self.store = FakeStore()
        cloud_state._version = None
        self.connection = patch.object(cloud_state, "connect", return_value=self.store)
        self.connection.start()
        # Keep storage/rollback tests runnable without optional Azure packages.
        self.binary = patch.object(cloud_state, "binary_payload", side_effect=lambda payload: payload)
        self.binary.start()

    def tearDown(self):
        self.binary.stop()
        self.connection.stop()
        self.environment.stop()
        cloud_state._version = None
        self.temp.cleanup()

    def test_committed_data_recovers_after_scratch_disk_is_lost(self):
        with cloud_state.transaction():
            (self.root / "account.sqlite3").write_bytes(b"saved account and history")
        (self.root / "account.sqlite3").unlink()
        cloud_state._version = None  # A replacement worker has no local cache.
        with cloud_state.transaction():
            self.assertEqual((self.root / "account.sqlite3").read_bytes(), b"saved account and history")

    def test_interrupted_restore_preserves_scratch_marker_and_can_retry(self):
        database = self.root / "databases" / "account.sqlite3"
        with cloud_state.transaction():
            database.parent.mkdir()
            database.write_bytes(b"committed state")
        database.write_bytes(b"stale scratch state")
        entries = sorted(self.root.iterdir())
        with patch.object(Path, "iterdir", side_effect=lambda: iter(entries)), \
                patch.object(cloud_state.shutil, "rmtree", side_effect=OSError("interrupted cleanup")):
            with self.assertRaisesRegex(OSError, "interrupted cleanup"):
                cloud_state.restore(self.root, self.store.payload)
        self.assertTrue((self.root / ".cloud-scratch").is_file())
        cloud_state._version = None
        with cloud_state.transaction():
            self.assertEqual(database.read_bytes(), b"committed state")

    def test_unacknowledged_write_is_rolled_back_and_error_is_sanitized(self):
        with cloud_state.transaction():
            (self.root / "account.sqlite3").write_bytes(b"before")
        self.store.fail_commit = True
        with self.assertLogs("backend.cloud_state", level="ERROR") as logged, \
                self.assertRaises(cloud_state.StateUnavailable) as failure:
            with cloud_state.transaction():
                (self.root / "account.sqlite3").write_bytes(b"after")
        self.assertNotIn("private connection", str(failure.exception))
        self.assertFalse(failure.exception.retry_safe)
        self.assertIn("Check History", str(failure.exception))
        self.assertIn("stage=commit", logged.output[0])
        self.assertNotIn("private connection", logged.output[0])
        self.assertEqual((self.root / "account.sqlite3").read_bytes(), b"before")

    def start_worker(self, action):
        context = get_context("spawn")
        control, worker = context.Pipe()
        process = context.Process(target=cloud_worker, args=(
            self.root, self.store.revision, self.store.payload, worker, action))
        process.start()
        worker.close()
        self.addCleanup(control.close)
        def stop():
            if process.is_alive():
                process.kill()
            process.join(10)
            process.close()
        self.addCleanup(stop)
        self.assertEqual(self.worker_message(control), "starting")
        return process, control

    def worker_message(self, control):
        self.assertTrue(control.poll(10), "Worker timed out")
        return control.recv()

    def test_rollback_cleanup_holds_the_scratch_lock_across_processes(self):
        with cloud_state.transaction():
            (self.root / "account.sqlite3").write_bytes(b"committed")
        failing, first = self.start_worker("fail")
        self.assertEqual(self.worker_message(first), "rolled back")
        also_failing, second = self.start_worker("fail")
        self.assertFalse(second.poll(0.25))
        first.send("continue")
        self.assertEqual(self.worker_message(first), "cleaned")
        self.assertEqual(self.worker_message(second), "rolled back")
        reader, third = self.start_worker("read")
        self.assertFalse(third.poll(0.25))
        second.send("continue")
        self.assertEqual(self.worker_message(second), "cleaned")
        self.assertEqual(self.worker_message(third), b"committed")
        for process in (failing, also_failing, reader):
            process.join(10)
            self.assertEqual(process.exitcode, 0)

    def test_worker_death_invalidates_a_survivors_cached_revision(self):
        path = self.root / "account.sqlite3"
        with cloud_state.transaction():
            path.write_bytes(b"committed")
        process, control = self.start_worker("crash")
        self.assertEqual(self.worker_message(control), "dirty")
        process.kill()
        process.join(10)
        self.assertEqual(path.read_bytes(), b"uncommitted")
        with cloud_state.transaction():
            self.assertEqual(path.read_bytes(), b"committed")

    def test_scratch_lock_has_a_retry_safe_timeout(self):
        with cloud_state.scratch_lock(self.root), patch.object(cloud_state, "SCRATCH_LOCK_SECONDS", 0.01), \
                self.assertRaises(cloud_state.StateUnavailable) as failure:
            with cloud_state.transaction():
                self.fail("A request entered while scratch storage was locked.")
        self.assertTrue(failure.exception.retry_safe)
        with cloud_state.transaction():
            (self.root / "state").write_text("usable")

    def test_hosted_execution_intent_commits_independently_of_workspace_rollback(self):
        journal = Mock()
        journal.cursor.return_value.fetchone.return_value = None
        execution = postgres_execution.Execution(
            None, {"session_id": "fixture", "connection_id": "fixture-connection"},
            {"command_id": 1, "confirmation_token": "fixture-token"},
            {"host": "example.test", "port": 5432, "dbname": "fixture", "schema_name": "public", "user": "fixture"})
        with patch.object(cloud_state, "connect", side_effect=[self.store, journal]), \
                self.assertRaises(cloud_state.StateLimit):
            with cloud_state.transaction():
                self.assertTrue(execution.reserve())
                journal.commit.assert_called_once_with()
                (self.root / "uncommitted").write_text("discard this")
                raise cloud_state.StateLimit("rollback fixture")
        journal.commit.assert_called_once_with()
        journal.rollback.assert_not_called()
        self.assertIsNone(self.store.payload)
        self.assertFalse((self.root / "uncommitted").exists())

    def test_corrupt_snapshot_is_rejected_before_replacing_cached_files(self):
        cloud_state.scratch_root(self.root)
        scratch = self.root / "keep"
        scratch.write_text("safe")
        payload = BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr("replacement", b"example-archive-content")
        corrupt = payload.getvalue().replace(b"example-archive-content", b"damaged-archive-content")
        with self.assertRaises(zipfile.BadZipFile):
            cloud_state.restore(self.root, corrupt)
        self.assertEqual(scratch.read_text(), "safe")
        self.assertFalse((self.root / "replacement").exists())

    def test_committed_wal_survives_worker_exit_and_snapshot_restore(self):
        cloud_state.scratch_root(self.root)
        database = self.root / "managed.sqlite3"
        worker = """
import os
import sqlite3
import sys
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA journal_mode=WAL')
db.execute('PRAGMA wal_autocheckpoint=0')
db.execute('CREATE TABLE example(id INTEGER)')
db.execute('INSERT INTO example VALUES(7)')
db.commit()
db.execute('INSERT INTO example VALUES(9)')
os._exit(75)
"""
        result = subprocess.run([sys.executable, "-B", "-c", worker, str(database)], timeout=10)
        self.assertEqual(result.returncode, 75)
        self.assertTrue(database.with_suffix(".sqlite3-wal").is_file())
        payload = cloud_state.snapshot(self.root)
        recovered = self.root.parent / "recovered" / "data-genie"
        cloud_state.restore(recovered, payload)
        with closing(sqlite3.connect(recovered / database.name)) as restored:
            self.assertEqual(restored.execute("SELECT id FROM example").fetchall(), [(7,)])
            self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(restored.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone(), (0, 0, 0))

    def test_wal_reader_backup_checkpoint_and_quiescent_cloud_restore(self):
        cloud_state.scratch_root(self.root)
        database = self.root / "managed.sqlite3"
        downloaded = self.root.parent / "backup.sqlite3"
        with closing(sqlite3.connect(database)) as writer, closing(sqlite3.connect(database)) as reader:
            writer.execute("CREATE TABLE records(id INTEGER PRIMARY KEY)")
            writer.execute("INSERT INTO records VALUES(1)")
            writer.commit()
            self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            reader.execute("BEGIN")
            self.assertEqual(reader.execute("SELECT id FROM records").fetchall(), [(1,)])
            writer.execute("INSERT INTO records VALUES(2)")
            writer.commit()
            self.assertEqual(reader.execute("SELECT id FROM records").fetchall(), [(1,)])
            with closing(sqlite3.connect(downloaded)) as backup:
                writer.backup(backup)
                self.assertEqual(backup.execute("SELECT id FROM records").fetchall(), [(1,), (2,)])
            payload = cloud_state.snapshot(self.root)
            with zipfile.ZipFile(BytesIO(payload)) as archive:
                self.assertIn("managed.sqlite3-wal", archive.namelist())
            self.assertEqual(writer.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone(), (0, 1, 0))
            reader.rollback()
            self.assertEqual(writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone(), (0, 0, 0))
        cloud_state.restore(self.root, payload)
        with closing(sqlite3.connect(database)) as restored:
            self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(restored.execute("SELECT id FROM records").fetchall(), [(1,), (2,)])
            self.assertEqual(restored.execute("PRAGMA journal_mode=DELETE").fetchone()[0], "delete")

    def test_connection_failure_does_not_run_user_work_and_can_be_retried(self):
        with patch.object(cloud_state, "connect", side_effect=OSError("private password detail")), \
                self.assertLogs("backend.cloud_state", level="ERROR") as logged, \
                self.assertRaises(cloud_state.StateUnavailable) as failure:
            with cloud_state.transaction():
                self.fail("A failed connection must not run user work.")
        self.assertTrue(failure.exception.retry_safe)
        self.assertIn("No request was run", str(failure.exception))
        self.assertNotIn("paused", str(failure.exception))
        self.assertIn("stage=connect", logged.output[0])
        self.assertIn("error_types=OSError", logged.output[0])
        self.assertNotIn("private password", logged.output[0])

    def test_load_failure_logs_numeric_sql_code_without_erasing_cached_state(self):
        class FixtureSqlError(Exception):
            msg_no = 40613
            number = "private non-numeric value"
        cloud_state.scratch_root(self.root)
        cached = self.root / "account.sqlite3"
        cached.write_bytes(b"previous cached workspace")
        with patch.object(self.store, "fetchone", side_effect=FixtureSqlError("private SQL text")), \
                self.assertLogs("backend.cloud_state", level="ERROR") as logged, \
                self.assertRaises(cloud_state.StateUnavailable) as failure:
            with cloud_state.transaction():
                self.fail("An unavailable saved workspace must not run user work.")
        self.assertTrue(failure.exception.retry_safe)
        self.assertEqual(cached.read_bytes(), b"previous cached workspace")
        self.assertIn("stage=load", logged.output[0])
        self.assertIn("sql_codes=40613", logged.output[0])
        self.assertNotIn("private", logged.output[0])

    def test_monthly_allowance_failure_explains_pause_and_preserves_cached_state(self):
        class FixtureSqlError(Exception):
            msg_no = 42119
        sql_error = FixtureSqlError("private database name and connection details")
        # python-tds wraps the last failed connection attempt in TimeoutError.
        timeout = TimeoutError()
        timeout.__cause__ = sql_error
        cloud_state.scratch_root(self.root)
        cached = self.root / "account.sqlite3"
        cached.write_bytes(b"previous cached workspace")
        with patch.object(cloud_state, "connect", side_effect=timeout), \
                self.assertLogs("backend.cloud_state", level="ERROR") as logged, \
                self.assertRaises(cloud_state.StateUnavailable) as failure:
            with cloud_state.transaction():
                self.fail("A quota-paused database must not run user work.")
        self.assertTrue(failure.exception.retry_safe)
        self.assertIn("monthly allowance", str(failure.exception))
        self.assertIn("site owner", str(failure.exception))
        self.assertNotIn("Try again in a moment", str(failure.exception))
        self.assertNotIn("private", str(failure.exception))
        self.assertIn("sql_codes=42119", logged.output[0])
        self.assertNotIn("private", logged.output[0])
        self.assertEqual(cached.read_bytes(), b"previous cached workspace")

    def test_untrusted_error_text_does_not_claim_the_allowance_is_exhausted(self):
        class FixtureSqlError(Exception):
            number = "42119"
        with patch.object(cloud_state, "connect", side_effect=FixtureSqlError("42119 monthly allowance")), \
                self.assertLogs("backend.cloud_state", level="ERROR"), \
                self.assertRaises(cloud_state.StateUnavailable) as failure:
            with cloud_state.transaction():
                self.fail("A failed connection must not run user work.")
        self.assertIn("temporarily unavailable", str(failure.exception))
        self.assertNotIn("monthly allowance", str(failure.exception))

    def test_allowance_failure_after_work_preserves_uncertainty_and_rolls_back(self):
        class FixtureSqlError(Exception):
            number = 42119
        with cloud_state.transaction():
            (self.root / "account.sqlite3").write_bytes(b"before")
        with patch.object(self.store, "commit", side_effect=FixtureSqlError("private database")), \
                self.assertLogs("backend.cloud_state", level="ERROR"), \
                self.assertRaises(cloud_state.StateUnavailable) as failure:
            with cloud_state.transaction():
                (self.root / "account.sqlite3").write_bytes(b"unconfirmed")
        self.assertFalse(failure.exception.retry_safe)
        self.assertIn("Check History", str(failure.exception))
        self.assertNotIn("No request was run", str(failure.exception))
        self.assertNotIn("monthly allowance", str(failure.exception))
        self.assertEqual((self.root / "account.sqlite3").read_bytes(), b"before")

    def test_request_failure_is_not_replayed_and_remains_uncertain(self):
        attempts = []
        with self.assertLogs("backend.cloud_state", level="ERROR") as logged, \
                self.assertRaises(cloud_state.StateUnavailable) as failure:
            with cloud_state.transaction():
                attempts.append("external database edit")
                raise OSError("private remote database details")
        self.assertEqual(attempts, ["external database edit"])
        self.assertFalse(failure.exception.retry_safe)
        self.assertIn("could not confirm", str(failure.exception))
        self.assertIn("Check History", str(failure.exception))
        self.assertIn("stage=request", logged.output[0])
        self.assertNotIn("private", logged.output[0])

    def test_quota_failure_preserves_committed_data(self):
        with cloud_state.transaction():
            (self.root / "account.sqlite3").write_bytes(b"before")
        with patch.object(cloud_state, "MAX_STATE_BYTES", 1024), self.assertRaises(cloud_state.StateLimit):
            with cloud_state.transaction():
                (self.root / "large.sqlite3").write_bytes(b"x" * 2048)
        self.assertFalse((self.root / "large.sqlite3").exists())
        self.assertEqual((self.root / "account.sqlite3").read_bytes(), b"before")

    def test_read_without_changes_does_not_rewrite_cloud_snapshot(self):
        with cloud_state.transaction():
            (self.root / "account.sqlite3").write_bytes(b"before")
        revision = self.store.revision
        with patch.object(cloud_state, "snapshot", wraps=cloud_state.snapshot) as snapshot, cloud_state.transaction():
            self.assertEqual((self.root / "account.sqlite3").read_bytes(), b"before")
        snapshot.assert_not_called()
        self.assertEqual(self.store.revision, revision)

    def test_cleanup_failure_preserves_storage_error_and_reloads_committed_state(self):
        scratch = self.root / "account.sqlite3"
        with cloud_state.transaction():
            scratch.write_bytes(b"committed")
        with patch.object(self.store, "rollback", side_effect=OSError("private rollback detail")), \
                patch.object(cloud_state, "restore", side_effect=OSError("private restore detail")), \
                self.assertLogs("backend.cloud_state", level="ERROR") as logged:
            with self.assertRaisesRegex(cloud_state.StateLimit, "Fixture storage limit"):
                with cloud_state.transaction():
                    scratch.write_bytes(b"uncommitted")
                    raise cloud_state.StateLimit("Fixture storage limit")
        self.assertIn("stage=rollback", logged.output[0])
        self.assertIn("stage=restore_after_failure", logged.output[1])
        self.assertNotIn("private", " ".join(logged.output))
        self.assertIsNone(cloud_state._version)
        with cloud_state.transaction():
            self.assertEqual(scratch.read_bytes(), b"committed")

    def test_connection_close_failure_preserves_the_committed_result(self):
        with patch.object(self.store, "close", side_effect=OSError("private connection detail")), \
                self.assertLogs("backend.cloud_state", level="ERROR") as logged:
            with cloud_state.transaction():
                (self.root / "account.sqlite3").write_bytes(b"saved")
        self.assertEqual(self.store.revision, 1)
        self.assertIn("stage=close", logged.output[0])
        self.assertNotIn("private connection detail", logged.output[0])
        with zipfile.ZipFile(BytesIO(self.store.payload)) as archive:
            self.assertEqual(archive.read("account.sqlite3"), b"saved")

    def test_invalid_archive_cannot_escape_or_remove_existing_state(self):
        cloud_state.scratch_root(self.root)
        (self.root / "keep").write_bytes(b"safe")
        malicious = BytesIO()
        with zipfile.ZipFile(malicious, "w") as archive:
            archive.writestr("../escape", "bad")
        with self.assertRaises(cloud_state.StateUnavailable):
            cloud_state.restore(self.root, malicious.getvalue())
        self.assertEqual((self.root / "keep").read_bytes(), b"safe")
        self.assertFalse((self.root.parent / "escape").exists())

    def test_unmarked_directory_is_never_overwritten(self):
        self.root.mkdir()
        (self.root / "private.txt").write_text("user data")
        with self.assertRaises(cloud_state.StateUnavailable):
            cloud_state.restore(self.root, None)
        self.assertEqual((self.root / "private.txt").read_text(), "user data")

    def test_rejects_symlink_in_snapshot(self):
        cloud_state.scratch_root(self.root)
        (self.root / "escape").symlink_to(self.root.parent)
        with self.assertRaises(cloud_state.StateLimit):
            cloud_state.snapshot(self.root)

    def test_hosted_account_and_confirmed_table_survive_a_worker_restart(self):
        from backend import workbench
        with patch.multiple(workbench, REPOSITORY_PATH=self.root/"repository.sqlite3",
                            DEFAULT_DB_PATH=self.root/"demo.sqlite3", SHOP_DB_PATH=self.root/"shop.sqlite3",
                            DATABASE_DIRECTORY=self.root/"databases", UPLOAD_DIRECTORY=self.root/"uploads"):
            cookie = csrf = ""
            def request(method, path, payload=None, session=None):
                nonlocal cookie, csrf
                body = json.dumps(payload).encode() if payload is not None else b""
                environ = {"REQUEST_METHOD":method,"PATH_INFO":path,"HTTP_HOST":"genie.example.test",
                           "HTTP_ORIGIN":"https://genie.example.test","CONTENT_TYPE":"application/json",
                           "CONTENT_LENGTH":str(len(body)),"wsgi.input":BytesIO(body),"HTTP_COOKIE":cookie,
                           "HTTP_X_CSRF_TOKEN":csrf,"REMOTE_ADDR":"192.0.2.1"}
                if session: environ["HTTP_X_SESSION_ID"] = session
                response = {}
                def start(status, headers): response.update(status=status,headers=dict(headers))
                result = json.loads(b"".join(wsgi.application(environ,start)))
                self.assertTrue(response["status"].startswith(("200","201","202")),(response["status"],result))
                if "Set-Cookie" in response["headers"]:
                    self.assertIn("Secure",response["headers"]["Set-Cookie"])
                    cookie = response["headers"]["Set-Cookie"].split(";",1)[0]
                csrf = result.get("csrf_token",csrf)
                return result
            with patch('backend.signup_verification.send_code') as mail:
                challenge = request("POST","/api/auth/register",{"first_name":"Cloud","last_name":"Fixture","email":"cloud@example.test","password":"a long cloud fixture password"})
                code = mail.call_args.args[1]
            cloud_state.restore(self.root, None)
            cloud_state._version = None
            request('POST', '/api/auth/verify-email', {'challenge': challenge['challenge'], 'code': code})
            session = request("POST","/api/sessions",{"database_mode":"create","database_name":"cloud","starter":False})["session_id"]
            pending = request("POST","/api/query",{"sql":"CREATE TABLE tasks(id INTEGER PRIMARY KEY,title TEXT)"},session)
            request("POST","/api/commands/confirm",{"command_id":pending["command_id"],"confirmation_token":pending["confirmation_token"]},session)
            cloud_state.restore(self.root,None)
            cloud_state._version = None
            restored = request("GET","/api/schema",session=session)
            self.assertEqual([table["name"] for table in restored["tables"]],["tasks"])

    def test_hosted_undo_and_observability_round_trip_in_the_same_snapshot(self):
        from cryptography.fernet import Fernet
        from backend import authentication, workbench

        flags = {"GENIE_CLOUD_STATE": "azure_sql", "GENIE_HOSTED_OBSERVABILITY": "1",
                 "GENIE_HOSTED_SQLITE_UNDO": "1", "GENIE_CONNECTION_KEY": Fernet.generate_key().decode()}
        with patch.dict("os.environ", flags), patch.multiple(
                workbench, REPOSITORY_PATH=self.root / "repository.sqlite3",
                DATABASE_DIRECTORY=self.root / "databases", UPLOAD_DIRECTORY=self.root / "uploads"):
            with cloud_state.transaction():
                accounts = authentication.Accounts(workbench.get_repository())
                owner = accounts.register("Cloud", "Fixture", "cloud@example.test", "a long cloud fixture password")
                token = accounts.issue_login(owner["account_id"])
            headers = {"HTTP_COOKIE": f"{authentication.COOKIE_NAME}={token}",
                       "HTTP_X_CSRF_TOKEN": authentication.csrf_token(token)}

            def request(path, payload=None, status=200):
                response = hosted_request(path, method="POST" if payload is not None else "GET",
                                          payload=payload, headers=headers, origin="https://genie.example.test")
                result = json.loads(response["body"])
                self.assertEqual(int(response["status"].split()[0]), status, result)
                return result

            self.assertTrue(request("/api/auth/session")["user"]["developer_observability"])
            opened = request("/api/sessions", {"database_mode": "create", "database_name": "cloud"}, status=201)
            headers["HTTP_X_SESSION_ID"] = opened["session_id"]

            def query(statement):
                return request("/api/query", {"sql": statement})

            def confirm(command, status=200):
                return request("/api/commands/confirm", {key: command[key] for key in
                               ("command_id", "confirmation_token")}, status)

            confirm(query("CREATE TABLE tasks(id INTEGER PRIMARY KEY,title TEXT)"))
            confirm(query("INSERT INTO tasks VALUES (1,'initial')"))
            source = query("UPDATE tasks SET title='updated' WHERE id=1")
            confirm(source)

            # Reset the worker cache. The live route must load both SQLite files
            # from the same authoritative archive, including the encrypted value.
            cloud_state.restore(self.root, None)
            cloud_state._version = None
            workspaces = request("/api/workspaces")["workspaces"]
            workspace = next(item["workspace_id"] for item in workspaces if item["kind"] == "personal")
            feed = request(f"/api/workspaces/{workspace}/observability")
            self.assertEqual(len(feed["events"]), 3)
            self.assertNotIn("updated", repr(feed))
            pending = request("/api/commands/prepare-undo", {"command_id": source["command_id"]})
            self.store.fail_commit = True
            try:
                self.assertFalse(confirm(pending, 503)["retry_safe"])
            finally:
                self.store.fail_commit = False
            self.assertEqual(query("SELECT title FROM tasks")["rows"], [{"title": "updated"}])
            self.assertEqual(confirm(pending)["changes"], 1)
            cloud_state.restore(self.root, None)
            cloud_state._version = None
            self.assertEqual(confirm(pending)["changes"], 1)
            self.assertEqual(query("SELECT title FROM tasks")["rows"], [{"title": "initial"}])
            with patch.object(cloud_state, "OPTIONAL_STATE_RESERVE", cloud_state.MAX_STATE_BYTES):
                no_snapshot = query("UPDATE tasks SET title='at capacity' WHERE id=1")
                self.assertEqual(confirm(no_snapshot)["changes"], 1)
            request("/api/commands/prepare-undo", {"command_id": no_snapshot["command_id"]}, status=400)

    def test_authenticated_errors_and_cookie_lifecycle(self):
        from backend import authentication, workbench

        def login(email):
            response = hosted_request("/api/auth/login", method="POST",
                                      payload={"email": email, "password": password})
            self.assertEqual(response["status"], "200 OK")
            payload = json.loads(response["body"])
            cookie = SimpleCookie(response["headers"]["Set-Cookie"])[authentication.COOKIE_NAME]
            self.assertNotIn(cookie.value.encode(), response["body"])
            headers = {"HTTP_COOKIE": f"{cookie.key}={cookie.value}",
                       "HTTP_X_CSRF_TOKEN": payload["csrf_token"]}
            return cookie, headers

        def check_error(response, status, message):
            self.assertEqual(response["status"], status)
            self.assertEqual(json.loads(response["body"])["error"], message)
            self.assertEqual(response["headers"]["Cache-Control"], "no-store")
            self.assertIn("script-src 'self'", response["headers"]["Content-Security-Policy"])
            self.assertNotIn("Set-Cookie", response["headers"])

        password = "a long hosted fixture password"
        owner = "owner@example.test"
        guest = "guest@example.test"
        with patch.multiple(workbench, REPOSITORY_PATH=self.root / "repository.sqlite3",
                            DATABASE_DIRECTORY=self.root / "databases"):
            with cloud_state.transaction():
                accounts = authentication.Accounts(workbench.get_repository())
                accounts.register("Cloud", "Owner", owner, password)
                accounts.register("Cloud", "Guest", guest, password)

            cookie, owner_headers = login(owner)
            self.assertTrue(cookie["secure"])
            self.assertTrue(cookie["httponly"])
            self.assertEqual(cookie["samesite"], "Strict")
            self.assertEqual(cookie["path"], "/")
            self.assertEqual(cookie["domain"], "")
            self.assertEqual(int(cookie["max-age"]), authentication.LOGIN_LIFETIME)
            session = hosted_request("/api/auth/session", headers=owner_headers)
            self.assertEqual(json.loads(session["body"])["user"]["email"], owner)

            opened = hosted_request("/api/sessions", method="POST", headers=owner_headers,
                                    payload={"database_mode": "create", "database_name": "fixture"})
            self.assertEqual(opened["status"], "201 Created")
            session_header = {"HTTP_X_SESSION_ID": json.loads(opened["body"])["session_id"]}
            _, guest_headers = login(guest)

            check_error(hosted_request("/api/history", headers=owner_headers), "400 Bad Request",
                        "Choose a saved session to view its history.")
            check_error(hosted_request("/api/schema", headers={**guest_headers, **session_header}),
                        "403 Forbidden", "This session is not available for your account.")
            check_error(hosted_request("/api/auth/logout", method="POST",
                                       headers={"HTTP_COOKIE": owner_headers["HTTP_COOKIE"]}),
                        "403 Forbidden", "Reload the page before sending this request.")

            owned = {**owner_headers, **session_header}
            for path, method, handler, payload in (
                ("/api/schema", "GET", "schema_for_session", None),
                ("/api/query", "POST", "submit_request", {"sql": "SELECT 1"}),
            ):
                with self.subTest(path=path), patch.object(
                    workbench, handler, side_effect=sqlite3.OperationalError("private fixture path")
                ):
                    check_error(hosted_request(path, method=method, headers=owned, payload=payload),
                                "400 Bad Request",
                                "The request could not be completed. Check History before retrying a change.")

            logout = hosted_request("/api/auth/logout", method="POST", headers=owner_headers)
            self.assertEqual(logout["status"], "200 OK")
            expired = SimpleCookie(logout["headers"]["Set-Cookie"])[authentication.COOKIE_NAME]
            self.assertEqual(expired.value, "")
            self.assertEqual(expired["max-age"], "0")
            for attribute in ("secure", "httponly", "samesite", "path", "domain"):
                self.assertEqual(expired[attribute], cookie[attribute])
            response = hosted_request("/api/schema", headers=owned)
            self.assertEqual(response["status"], "401 Unauthorized")
            self.assertTrue(json.loads(response["body"])["auth_required"])


class HostingTests(unittest.TestCase):
    request = staticmethod(hosted_request)

    def test_https_liveness_does_not_wake_or_require_sql(self):
        with patch.dict("os.environ", {"GENIE_PUBLIC_URL": "https://genie.example.test"}), \
                patch.object(cloud_state, "connect", side_effect=AssertionError("warm-up probes must not connect")), \
                patch.object(wsgi.Request, "accounts", side_effect=AssertionError("warm-up probes must not access accounts")), \
                patch.object(Path, "read_bytes", return_value=b"<!doctype html><html>Data Genie</html>"):
            for path in ("/healthz", "/", "/api/v1/openapi.json"):
                with self.subTest(path=path):
                    response = self.request(path)
                    self.assertEqual(response["status"], "200 OK")
                    self.assertIn("max-age", response["headers"]["Strict-Transport-Security"])
                    policy = response["headers"]["Content-Security-Policy"]
                    for directive in ("default-src 'none'", "script-src 'self'", "form-action 'self'",
                                      "frame-ancestors 'none'", "img-src 'self' data: blob:"):
                        self.assertIn(directive, policy.split("; "))

    def test_unknown_non_api_paths_are_not_found_without_account_or_sql_access(self):
        with patch.dict("os.environ", {"GENIE_PUBLIC_URL": "https://genie.example.test"}), \
                patch.object(wsgi.Request, "accounts", side_effect=AssertionError("unknown routes must not access accounts")), \
                patch.object(cloud_state, "connect", side_effect=AssertionError("unknown routes must not connect")):
            for path in ("/does-not-exist", "/.env", "/.git/config", "/backend/settings.py"):
                with self.subTest(path=path):
                    response = self.request(path)
                    self.assertEqual(response["status"], "404 Not Found")
                    self.assertEqual(json.loads(response["body"]), {"error": "Not found."})

    def test_foreign_host_and_cross_origin_requests_do_not_touch_cloud_sql(self):
        with patch.dict("os.environ", {"GENIE_PUBLIC_URL": "https://genie.example.test"}), patch.object(cloud_state, "connect", side_effect=AssertionError("rejected requests must not connect")):
            self.assertEqual(self.request("/api/status", host="evil.example.test")["status"], "403 Forbidden")
            self.assertEqual(self.request("/api/auth/login", method="POST", origin="http://genie.example.test")["status"], "403 Forbidden")

    def test_cloud_cookies_are_secure_and_default_host_is_discovered(self):
        with patch.dict("os.environ", {"GENIE_PUBLIC_URL":"", "GENIE_CLOUD_STATE":"azure_sql", "WEBSITE_HOSTNAME":"genie.azurewebsites.net"}):
            self.assertEqual(settings.public_url(), "https://genie.azurewebsites.net")
            request = wsgi.Request({"wsgi.input": BytesIO()})
            request.set_login_cookie("fixture-token")
            self.assertIn("; Secure", request.response_cookie)
            self.assertIn("HttpOnly", request.response_cookie)

    def test_old_azure_hostname_redirects_gets_but_never_accepts_writes(self):
        with patch.dict("os.environ", {"GENIE_PUBLIC_URL": "https://genie.example.test",
                                       "WEBSITE_HOSTNAME": "genie.azurewebsites.net"}), \
                patch.object(cloud_state, "connect", side_effect=AssertionError("aliases must not connect")):
            response = self.request("/app", host="genie.azurewebsites.net")
            self.assertEqual(response["status"], "308 Permanent Redirect")
            self.assertEqual(response["headers"]["Location"], "https://genie.example.test/app")
            self.assertEqual(self.request("/api/auth/login", host="genie.azurewebsites.net",
                                          method="POST")["status"], "403 Forbidden")
            self.assertEqual(self.request("/app", host="other.azurewebsites.net")["status"], "403 Forbidden")
            response = self.request("//evil.example/path", host="genie.azurewebsites.net")
            self.assertEqual(response["headers"]["Location"], "https://genie.example.test/evil.example/path")

    def test_invalid_cloud_origin_fails_closed(self):
        with patch.dict("os.environ", {"GENIE_PUBLIC_URL":"http://genie.example.test"}):
            self.assertEqual(self.request()["status"], "500 Internal Server Error")

    def test_cloud_runtime_never_falls_back_to_local_data(self):
        with patch.dict("os.environ", {"GENIE_PUBLIC_URL":"", "GENIE_CLOUD_STATE":"azure_sql", "WEBSITE_HOSTNAME":""}):
            self.assertEqual(self.request("/api/auth/session")["status"], "503 Service Unavailable")

    def test_unavailable_cloud_storage_returns_retry_safe_error(self):
        for retry_safe in (True, False):
            with self.subTest(retry_safe=retry_safe), \
                    patch.dict("os.environ", {"GENIE_PUBLIC_URL":"https://genie.example.test"}), \
                    patch.object(cloud_state, "transaction", side_effect=cloud_state.StateUnavailable("Storage unavailable.", retry_safe=retry_safe)):
                response = self.request("/api/auth/session")
            self.assertEqual(response["status"], "503 Service Unavailable")
            payload = json.loads(response["body"])
            self.assertEqual(payload["code"], "cloud_storage_unavailable")
            self.assertEqual(payload["retry_safe"], retry_safe)
            self.assertEqual(payload["recovery"], "retry" if retry_safe else "check_history")

    def test_public_connector_blocks_metadata_and_dns_rebinding(self):
        for address in ("localhost", "127.0.0.1", "169.254.169.254", "10.0.0.1", "::1", "fd00::1"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                public_address(address, 5432)
        with patch("socket.getaddrinfo", return_value=[(2,1,6,"",("8.8.8.8",5432)),(2,1,6,"",("10.0.0.1",5432))]), self.assertRaises(ValueError):
            public_address("mixed.example.test",5432)

    def test_public_connector_pins_the_checked_address(self):
        with patch("socket.getaddrinfo", return_value=[(2,1,6,"",("8.8.8.8",5432))]):
            self.assertEqual(public_address("public.example.test",5432), "8.8.8.8")

    def test_deployment_bundle_excludes_local_credentials_and_databases(self):
        with tempfile.TemporaryDirectory(prefix="genie-package-test-") as temporary:
            release_id = "f2" * 16
            archive = package(Path(temporary)/"app.zip", release_id=release_id)
            with zipfile.ZipFile(archive) as bundle:
                names = bundle.namelist()
                self.assertIn("backend/wsgi.py", names)
                self.assertEqual(bundle.read(f"frontend/dist/assets/release-{release_id}.js"),
                                 f"/* Data Genie release {release_id} */\n".encode())
                self.assertIn("backend/requirements-reports.txt", names)
                self.assertIn("backend/assets/certificates/supabase-prod-ca-2021.crt", names)
                for font in ('NotoSans-Regular.ttf', 'NotoSans-Bold.ttf', 'NotoSansSymbols2-Regular.ttf',
                             'NotoSansCJK-Regular.ttf', 'OFL.txt', 'NotoSansCJK-OFL.txt', 'SOURCES.txt'):
                    self.assertIn('backend/assets/fonts/' + font, names)
                self.assertIn(b'../backend/requirements-reports.txt', bundle.read('azure/requirements.txt'))
                self.assertTrue(any(name.startswith("frontend/dist/assets/") for name in names))
                self.assertFalse(any(name.startswith(("db/", ".git/", ".env")) or name.endswith((".sqlite3", ".key")) for name in names))
                self.assertEqual(bundle.read("requirements.txt"), b"-r azure/requirements.txt\n-r backend/requirements-postgres.txt\n")


class DeploymentFirewallTests(unittest.TestCase):
    def test_raw_arm_web_app_and_sql_properties_preserve_budget_and_network_checks(self):
        replies = [
            json.dumps({'properties': {'serverFarmId': '/plans/fixture', 'outboundIpAddresses': '192.0.2.5'}}),
            json.dumps({'sku': {'name': 'B1', 'capacity': 1}, 'properties': {'reserved': True}}),
            json.dumps('genie-custom-sql.database.windows.net'),
            json.dumps({'properties': {'useFreeLimit': True, 'freeLimitExhaustionBehavior': 'AutoPause'}}),
            json.dumps([{'startIpAddress': '192.0.2.5', 'endIpAddress': '192.0.2.5'}]),
        ]
        with patch.dict('os.environ', {'GENIE_RESOURCE_GROUP': 'fixture', 'GENIE_APP_NAME': 'genie', 'GENIE_APP_SERVICE_SKU': 'B1'}), patch('scripts.configure_cloud_firewall.azure', side_effect=replies) as command:
            configure_firewall(check_only=True)
        self.assertFalse(any('create' in call.args or 'delete' in call.args for call in command.call_args_list))


    def test_only_the_reviewed_linux_tier_and_instance_count_are_accepted(self):
        for expected, actual, linux, count in (("F1", "B1", True, 1), ("B1", "B1", False, 1),
                                                ("B1", "B1", True, 2), ("B1", "B1", True, True),
                                                ("B1", "B1", True, "1"), ("P1v3", "P1v3", True, 1)):
            replies = [json.dumps({"serverFarmId": "/plans/fixture"}),
                       json.dumps({"sku": {"name": actual, "capacity": count}, "reserved": linux})]
            with self.subTest(expected=expected, actual=actual, linux=linux, count=count), \
                    patch.dict("os.environ", {"GENIE_RESOURCE_GROUP": "fixture", "GENIE_APP_NAME": "genie", "GENIE_APP_SERVICE_SKU": expected}), \
                    patch("scripts.configure_cloud_firewall.azure", side_effect=replies), \
                    self.assertRaises(SystemExit):
                configure_firewall(check_only=True)

    def test_raw_arm_linux_f1_and_b1_plans_accept_existing_network_rules(self):
        for tier, flattened in (("F1", {}), ("B1", {}), ("B1", {"reserved": None})):
            replies = [
                json.dumps({"serverFarmId": "/plans/fixture", "outboundIpAddresses": "192.0.2.5"}),
                json.dumps({"id": "/plans/fixture", "kind": "linux", "properties": {"reserved": True}, **flattened,
                            "sku": {"name": tier, "capacity": 1}}),
                json.dumps("genie-custom-sql.database.windows.net"),
                json.dumps({"useFreeLimit": True, "freeLimitExhaustionBehavior": "AutoPause"}),
                json.dumps([{"startIpAddress": "192.0.2.5", "endIpAddress": "192.0.2.5"}]),
            ]
            with self.subTest(tier=tier, flattened=flattened), \
                    patch.dict("os.environ", {"GENIE_RESOURCE_GROUP": "fixture", "GENIE_APP_NAME": "genie", "GENIE_APP_SERVICE_SKU": tier}), \
                    patch("scripts.configure_cloud_firewall.azure", side_effect=replies) as command:
                configure_firewall(check_only=True)
            self.assertFalse(any("create" in call.args or "delete" in call.args for call in command.call_args_list))

    def test_missing_malformed_and_windows_os_flags_fail_before_sql_access(self):
        invalid_plans = [
            {"properties": {}},
            {"kind": "windows", "properties": {"reserved": False}},
            {"properties": {"reserved": None}},
            {"properties": {"reserved": "true"}},
            {"properties": {"reserved": 1}},
            {"properties": {"reserved": True}, "reserved": False},
            {"properties": {"reserved": False}, "reserved": True},
            {"properties": None, "reserved": True},
            {"properties": [], "reserved": True},
            {"reserved": "true"},
            {"properties": {"reserved": True}, "sku": None},
            [],
        ]
        for invalid in invalid_plans:
            plan = {"sku": {"name": "B1", "capacity": 1}, **invalid} if isinstance(invalid, dict) else invalid
            replies = [json.dumps({"serverFarmId": "/plans/fixture"}), json.dumps(plan)]
            with self.subTest(plan=plan), \
                    patch.dict("os.environ", {"GENIE_RESOURCE_GROUP": "fixture", "GENIE_APP_NAME": "genie", "GENIE_APP_SERVICE_SKU": "B1"}), \
                    patch("scripts.configure_cloud_firewall.azure", side_effect=replies) as command, \
                    self.assertRaises(SystemExit):
                configure_firewall(check_only=True)
            self.assertEqual(command.call_count, 2)

    def test_budgeted_b1_accepts_free_sql_and_existing_network_rules(self):
        replies = [
            json.dumps({"serverFarmId": "/plans/fixture", "outboundIpAddresses": "192.0.2.5"}),
            json.dumps({"sku": {"name": "B1", "capacity": 1}, "reserved": True}),
            json.dumps("genie-custom-sql.database.windows.net"),
            json.dumps({"useFreeLimit": True, "freeLimitExhaustionBehavior": "AutoPause"}),
            json.dumps([{"startIpAddress": "192.0.2.5", "endIpAddress": "192.0.2.5"}]),
        ]
        with patch.dict("os.environ", {"GENIE_RESOURCE_GROUP": "fixture", "GENIE_APP_NAME": "genie", "GENIE_APP_SERVICE_SKU": "B1"}), \
                patch("scripts.configure_cloud_firewall.azure", side_effect=replies):
            configure_firewall(check_only=True)

    def test_custom_sql_server_is_used_for_validation_and_firewall_rules(self):
        replies = [
            json.dumps({"serverFarmId": "/plans/fixture", "outboundIpAddresses": "192.0.2.5",
                        "possibleOutboundIpAddresses": "192.0.2.5,192.0.2.99"}),
            json.dumps({"sku": {"name": "F1", "capacity": 1}, "reserved": True}),
            json.dumps("genie-custom-sql.database.windows.net"),
            json.dumps({"useFreeLimit": True, "freeLimitExhaustionBehavior": "AutoPause"}),
            "{}",
        ]
        with patch.dict("os.environ", {"GENIE_RESOURCE_GROUP": "fixture", "GENIE_APP_NAME": "genie"}), \
                patch("scripts.configure_cloud_firewall.azure", side_effect=replies) as command:
            configure_firewall()
        sql_calls = [call.args for call in command.call_args_list if call.args[0] == "sql"]
        self.assertEqual(len(sql_calls), 2)
        for arguments in sql_calls:
            self.assertEqual(arguments[arguments.index("--server") + 1], "genie-custom-sql")
        self.assertNotIn("192.0.2.99", str(command.call_args_list))
        settings_arguments = command.call_args_list[2].args
        self.assertEqual(settings_arguments[settings_arguments.index("--query") + 1],
                         "[?name=='GENIE_SQL_HOST'].value | [0]")

    def test_missing_or_invalid_configured_host_fails_without_guessing_a_server(self):
        for host in (None, "", "not-azure.example.test", "bad/name.database.windows.net"):
            with self.subTest(host=host), \
                    patch("scripts.configure_cloud_firewall.azure", return_value=json.dumps(host)), \
                    self.assertRaises(SystemExit):
                configured_sql_server("fixture", "genie")

    def test_ci_checks_rules_without_permission_to_modify_them(self):
        replies = [
            json.dumps({"serverFarmId": "/plans/fixture", "outboundIpAddresses": "192.0.2.5"}),
            json.dumps({"sku": {"name": "F1", "capacity": 1}, "reserved": True}),
            json.dumps("genie-custom-sql.database.windows.net"),
            json.dumps({"useFreeLimit": True, "freeLimitExhaustionBehavior": "AutoPause"}),
            json.dumps([{"startIpAddress": "192.0.2.5", "endIpAddress": "192.0.2.5"}]),
        ]
        with patch.dict("os.environ", {"GENIE_RESOURCE_GROUP": "fixture", "GENIE_APP_NAME": "genie"}), \
                patch("scripts.configure_cloud_firewall.azure", side_effect=replies) as command:
            configure_firewall(check_only=True)
        self.assertFalse(any("create" in call.args or "delete" in call.args for call in command.call_args_list))

    def test_ci_refuses_missing_rules_and_broad_azure_service_access(self):
        for rules in ([], [{"startIpAddress": "0.0.0.0", "endIpAddress": "0.0.0.0"}],
                      [{"startIpAddress": "192.0.2.1", "endIpAddress": "192.0.2.255"}]):
            replies = [
                json.dumps({"serverFarmId": "/plans/fixture", "outboundIpAddresses": "192.0.2.5"}),
                json.dumps({"sku": {"name": "F1", "capacity": 1}, "reserved": True}),
                json.dumps("genie-custom-sql.database.windows.net"),
                json.dumps({"useFreeLimit": True, "freeLimitExhaustionBehavior": "AutoPause"}),
                json.dumps(rules),
            ]
            with self.subTest(rules=rules), \
                    patch.dict("os.environ", {"GENIE_RESOURCE_GROUP": "fixture", "GENIE_APP_NAME": "genie"}), \
                    patch("scripts.configure_cloud_firewall.azure", side_effect=replies), \
                    self.assertRaises(SystemExit):
                configure_firewall(check_only=True)


class FixedSqlDeploymentTests(unittest.TestCase):
    def test_only_fixed_basic_within_approved_capacity_and_size_is_accepted(self):
        basic = {'sku': {'name': 'Basic', 'tier': 'Basic', 'capacity': 5},
                 'properties': {'useFreeLimit': False, 'maxSizeBytes': 2147483648}}
        variants = [basic,
                    {**basic, 'sku': {'name': 'S0', 'tier': 'Standard', 'capacity': 10}},
                    {**basic, 'sku': {'name': 'Basic', 'tier': 'Basic', 'capacity': True}},
                    {**basic, 'properties': {'maxSizeBytes': 2147483649}},
                    {**basic, 'properties': {'maxSizeBytes': '2147483648'}},
                    {**basic, 'properties': {'maxSizeBytes': 2147483648, 'useFreeLimit': 0}},
                    {'useFreeLimit': True, 'freeLimitExhaustionBehavior': 'BillOverUsage'}]
        for index, database in enumerate(variants):
            replies = [json.dumps({'serverFarmId': '/plans/test', 'outboundIpAddresses': '192.0.2.5'}),
                       json.dumps({'sku': {'name': 'B1', 'capacity': 1}, 'reserved': True}),
                       json.dumps('genie-custom-sql.database.windows.net'), json.dumps(database),
                       json.dumps([{'startIpAddress': '192.0.2.5', 'endIpAddress': '192.0.2.5'}])]
            with self.subTest(index=index), patch.dict('os.environ', {'GENIE_RESOURCE_GROUP': 'fixture', 'GENIE_APP_NAME': 'genie', 'GENIE_APP_SERVICE_SKU': 'B1'}), patch('scripts.configure_cloud_firewall.azure', side_effect=replies) as command:
                if index:
                    with self.assertRaises(SystemExit):
                        configure_firewall(check_only=True)
                else:
                    configure_firewall(check_only=True)
                self.assertFalse(any('create' in call.args or 'delete' in call.args for call in command.call_args_list))
