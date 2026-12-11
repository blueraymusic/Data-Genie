"""Opt-in SQLite compensation through the signed-in confirmation endpoints."""

import unittest
from unittest.mock import patch

from backend import workbench
from tests.test_http import HttpHarness


class SQLiteUndoTests(HttpHarness, unittest.TestCase):
    def setUp(self):
        self.settings = patch.dict("os.environ", {"GENIE_LOCAL_SQLITE_UNDO": "1"})
        self.settings.start()
        self.addCleanup(self.settings.stop)
        super().setUp()

    def query(self, sql):
        status, result = self.request("POST", "/api/query", {"sql": sql}, self.session_id)
        self.assertEqual(status, 200, result)
        self.assertTrue(result["matched"], result)
        return result

    def confirm(self, command, expected=200, token=None):
        status, result = self.request("POST", "/api/commands/confirm", {
            "command_id": command["command_id"],
            "confirmation_token": command["confirmation_token"] if token is None else token,
        }, self.session_id)
        self.assertEqual(status, expected, result)
        return result

    def prepare(self, original, expected=200):
        status, result = self.request("POST", "/api/commands/prepare-undo",
                                      {"command_id": original["command_id"]}, self.session_id)
        self.assertEqual(status, expected, result)
        return result

    def test_review_and_repeated_confirmation_return_one_compensating_history_entry(self):
        original = self.query("UPDATE notes SET body='changed' WHERE id=1")
        self.confirm(original)
        with workbench.get_repository()._connection() as connection:
            encrypted = connection.execute("SELECT encrypted FROM database_undo_snapshots").fetchone()[0]
            self.assertNotIn("first", encrypted)
        draft = self.prepare(original)
        self.assertEqual(self.prepare(original)["command_id"], draft["command_id"])
        self.assertTrue(draft["requires_confirmation"])
        self.assertEqual(draft["undo_of"], original["command_id"])
        self.assertEqual(self.query("SELECT body FROM notes WHERE id=1")["rows"], [{"body": "changed"}])
        self.confirm(draft, expected=400, token="bad")
        confirmed = self.confirm(draft)
        self.assertEqual(self.confirm(draft), confirmed)
        self.assertEqual(self.query("SELECT body FROM notes WHERE id=1")["rows"], [{"body": "first"}])
        history = self.request("GET", "/api/history", session_id=self.session_id)[1]["requests"]
        restores = [command for request in history for command in request["commands"] if command.get("undo_of")]
        self.assertEqual([command["status"] for command in restores], ["executed"])
        self.assertNotIn("first", restores[0]["sql"])

    def test_undo_rechecks_for_subsequent_changes_under_write_lock(self):
        original = self.query("UPDATE notes SET body='changed' WHERE id=1")
        self.confirm(original)
        draft = self.prepare(original)
        self.confirm(self.query("UPDATE notes SET body='newer' WHERE id=1"))
        self.assertIn("later work", self.confirm(draft, expected=400)["error"])
        self.assertEqual(self.query("SELECT body FROM notes WHERE id=1")["rows"], [{"body": "newer"}])

    def test_noneligible_writes_and_disabled_instances_decline_undo(self):
        original = self.query("UPDATE notes SET body='changed'")
        self.confirm(original)
        self.prepare(original, expected=400)
        with patch.dict("os.environ", {"GENIE_LOCAL_SQLITE_UNDO": ""}):
            self.prepare(original, expected=403)

    def test_undo_rejects_a_later_write_even_if_the_table_returns_to_the_same_state(self):
        original = self.query("UPDATE notes SET body='changed' WHERE id=1")
        self.confirm(original)
        self.confirm(self.query("UPDATE notes SET body='newer' WHERE id=1"))
        self.confirm(self.query("UPDATE notes SET body='changed' WHERE id=1"))
        self.assertIn("later work", self.prepare(original, expected=400)["error"])

    def test_undo_refuses_to_overwrite_a_write_with_an_unrecorded_outcome(self):
        original = self.query("UPDATE notes SET body='changed' WHERE id=1")
        self.confirm(original)
        draft = self.prepare(original)
        later = self.query("UPDATE notes SET body='newer' WHERE id=1")
        workbench.get_repository().claim_command(self.session_id, later["command_id"], later["confirmation_token"])
        self.assertIn("later work", self.confirm(draft, expected=400)["error"])
        self.assertEqual(self.query("SELECT body FROM notes WHERE id=1")["rows"], [{"body": "changed"}])

    def test_unique_conflict_replacement_is_ineligible(self):
        self.confirm(self.query("CREATE TABLE pairs (id INTEGER PRIMARY KEY, value TEXT UNIQUE ON CONFLICT REPLACE)"))
        self.confirm(self.query("INSERT INTO pairs VALUES (1,'a'),(2,'b')"))
        original = self.query("UPDATE pairs SET value='b' WHERE id=1")
        self.confirm(original)
        self.assertEqual(self.query("SELECT id FROM pairs")["rows"], [{"id": 1}])
        self.prepare(original, expected=400)

    def test_undo_with_unavailable_history_cannot_be_replayed(self):
        original = self.query("UPDATE notes SET body='changed' WHERE id=1")
        self.confirm(original)
        draft = self.prepare(original)
        repository = workbench.get_repository()
        with patch.object(repository, "finish_command", side_effect=OSError("history unavailable")):
            self.assertEqual(self.confirm(draft, expected=409)["code"], "sqlite_undo_unresolved")
        self.assertEqual(self.query("SELECT body FROM notes WHERE id=1")["rows"], [{"body": "first"}])
        self.confirm(self.query("UPDATE notes SET body='later' WHERE id=1"))
        self.assertEqual(self.confirm(draft, expected=409)["code"], "sqlite_undo_unresolved")
        self.assertEqual(self.query("SELECT body FROM notes WHERE id=1")["rows"], [{"body": "later"}])
