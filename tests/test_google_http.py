"""OAuth browser boundaries using real route parsing and isolated accounts."""
from contextlib import contextmanager
from http.cookies import SimpleCookie
import json
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

from backend import authentication, cloud_state, google_auth, server, signup_verification, workbench, wsgi
from tests.test_http import HttpHarness, QuietHandler, Socket


CONFIG = {
    "client_id": "123-fixture.apps.googleusercontent.com", "secret": "fixture-only",
    "redirect_uri": "http://127.0.0.1:8000/api/auth/google/callback",
}
IDENTITY = {"issuer": "https://accounts.google.com",
            "subject": "google-subject", "email": "google@example.com",
            "first_name": "Google", "last_name": "Reader", "email_verified": True, "email_authoritative": True}
SIGNUP_COOKIE = "data_genie_google_signup"
SIGNUP_STATUS = "/api/auth/google/signup-verification"
VERIFY_EMAIL = "/api/auth/verify-email"
RESEND = "/api/auth/verification/resend"


class GoogleHttpTests(HttpHarness, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.jar = SimpleCookie()
        self.jar.load(self.cookie)
        self.config_patch = patch.object(google_auth, "configuration", return_value=CONFIG)
        self.config_patch.start()
        self.flow = {"state": "a-valid-state", "nonce": "a-valid-nonce", "code_verifier": "pkce-secret",
                     "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth?state=a-valid-state",
                     "genie_config": [CONFIG["client_id"], CONFIG["redirect_uri"]]}
        self.begin = patch.object(google_auth, "begin", return_value=self.flow).start()
        self.finish = patch.object(google_auth, "finish", return_value=IDENTITY).start()
        self.delivery = patch.object(signup_verification, "send_code").start()
        self.addCleanup(patch.stopall)

    def oauth(self, method, path, payload=None, *, cookie=None, headers=None):
        data = json.dumps(payload).encode() if payload is not None else b""
        combined = {"Host": "127.0.0.1:8000", "Content-Type": "application/json",
                    "Content-Length": str(len(data)), "X-CSRF-Token": self.csrf,
                    "Cookie": cookie if cookie is not None else "; ".join(
                        key + "=" + value.value for key, value in self.jar.items())}
        combined.update(headers or {})
        wire = (f"{method} {path} HTTP/1.0\r\n" + "".join(
            f"{key}: {value}\r\n" for key, value in combined.items()) + "\r\n").encode() + data
        sock = Socket(wire)
        QuietHandler(sock, ("127.0.0.1", 9000), None)
        head, body = bytes(sock.outgoing).split(b"\r\n\r\n", 1)
        headers_out = {}
        self.cookies_out = []
        for line in head.decode().split("\r\n")[1:]:
            name, sep, value = line.partition(":")
            if not sep:
                continue
            headers_out[name.lower()] = value.strip()
            if name.lower() == "set-cookie":
                self.jar.load(value.strip())
                self.cookies_out.append(value.strip())
        return int(head.split(b" ")[1]), headers_out, json.loads(body) if body else None

    def start(self, *, request_headers=None):
        status, headers, _ = self.oauth("GET", "/api/auth/google/start", headers=request_headers)
        self.assertEqual(status, 303)
        self.assertTrue(headers["location"].startswith("https://accounts.google.com/"))
        self.assertIn("SameSite=Lax", self.cookies_out[0])
        self.assertIn("HttpOnly", self.cookies_out[0])
        return google_auth.COOKIE_NAME + "=" + self.jar[google_auth.COOKIE_NAME].value

    def callback(self, cookie, state="a-valid-state", *, request_headers=None, **query):
        return self.oauth("GET", google_auth.CALLBACK_PATH + "?" + urlencode(
            {"code": "authorization-code", "state": state, **query}), cookie=cookie, headers=request_headers)

    def start_google_signup_verification(self):
        self.jar.clear()
        status, headers, _ = self.callback(self.start())
        self.assertEqual((status, headers["location"]), (303, "/signup?google_verification=1"))
        return f"{SIGNUP_COOKIE}={self.jar[SIGNUP_COOKIE].value}"

    def test_discovery_is_public_disabled_config_preserves_local_login(self):
        self.assertEqual(self.oauth("GET", "/api/auth/providers", cookie="")[2], {"google": {"enabled": True}})
        with patch.object(google_auth, "configuration", return_value=None):
            self.assertEqual(self.oauth("GET", "/api/auth/providers", cookie="")[2], {"google": {"enabled": False}})
            self.assertEqual(self.oauth("GET", "/api/auth/google/start")[1]["location"], "/signin?google_error=unavailable")
        self.assertEqual(self.request("POST", "/api/auth/login", {"email": self.account["email"], "password": self.password})[0], 200)

    def test_start_callback_creates_normal_app_login_and_consumes_flow(self):
        browser = self.start()
        self.assertEqual(self.callback(browser)[1]["location"], "/signin")
        self.delivery.assert_not_called()
        self.assertEqual(len(self.cookies_out), 2)
        self.assertIn("SameSite=Strict", self.cookies_out[0])
        self.assertIn("Max-Age=0", self.cookies_out[1])
        status, _, data = self.oauth("GET", "/api/auth/session")
        self.assertTrue(data["user"]["google_linked"])
        self.assertFalse(data["user"]["password_enabled"])
        self.assertNotEqual(data["user"]["account_id"], self.account["account_id"])
        self.assertEqual(self.oauth("GET", "/api/auth/session", cookie=self.cookie)[2], {"user": None})
        self.assertEqual(self.callback(browser)[1]["location"], "/signin?google_error=invalid")
        self.assertEqual(self.finish.call_count, 1)
        with workbench.get_repository()._connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM google_auth_flows").fetchone()[0], 0)

    def test_first_google_signup_waits_for_email_code_in_the_same_browser(self):
        self.assertEqual(self.oauth("GET", SIGNUP_STATUS, cookie="")[0], 404)
        with patch.object(signup_verification, "required", return_value=True):
            pending_cookie = self.start_google_signup_verification()
            cookie = self.jar[SIGNUP_COOKIE]
            self.assertTrue(cookie["httponly"])
            self.assertEqual((cookie["path"], cookie["samesite"]), ("/api/auth", "Strict"))
            self.assertNotIn(authentication.COOKIE_NAME, self.jar)
            self.delivery.assert_called_once()
            email, code = self.delivery.call_args.args
            self.assertEqual(email, IDENTITY["email"])
            self.assertRegex(code, r"^\d{6}$")

            with workbench.get_repository()._connection() as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 1)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM google_identities").fetchone()[0], 0)
            self.assertEqual(self.oauth("GET", "/api/auth/session")[2], {"user": None})

            status, headers, pending = self.oauth("GET", SIGNUP_STATUS)
            self.assertEqual((status, headers["cache-control"]), (200, "no-store"))
            self.assertEqual(set(pending), {"verification_required", "email", "expires_at"})
            self.assertTrue(pending["verification_required"])
            self.assertEqual(pending["email"], email)
            self.assertGreater(pending["expires_at"], time.time())

            self.assertEqual(self.request("POST", VERIFY_EMAIL, {"code": code}, extra_headers={"Cookie": ""})[0], 400)
            self.assertEqual(self.request("POST", VERIFY_EMAIL, {
                "code": code, "challenge": cookie.value,
            }, extra_headers={"Cookie": ""})[0], 400)
            wrong_code = "000000" if code != "000000" else "111111"
            self.assertEqual(self.oauth("POST", VERIFY_EMAIL, {"code": wrong_code})[0], 400)
            self.assertNotIn(authentication.COOKIE_NAME, self.jar)
            status, _, verified = self.oauth("POST", VERIFY_EMAIL, {"code": code})
            self.assertEqual(status, 200)
            self.assertTrue(verified["user"]["google_linked"])
            self.assertTrue(verified["user"]["walkthrough_pending"])
            self.assertFalse(verified["user"]["password_enabled"])
            self.assertEqual(verified["user"]["email"], email)
            self.assertEqual(self.oauth("GET", "/api/auth/session")[2]["user"], verified["user"])
            self.assertEqual(self.oauth("GET", SIGNUP_STATUS, cookie=pending_cookie)[0], 404)
            self.assertEqual(self.oauth("POST", VERIFY_EMAIL, {"code": code}, cookie=pending_cookie)[0], 400)

    def test_google_signup_resend_rotates_the_browser_cookie_and_code(self):
        with patch.object(signup_verification, "required", return_value=True), \
                patch.object(signup_verification.secrets, "randbelow", side_effect=[123456, 654321]):
            initial_cookie = self.start_google_signup_verification()
            self.assertEqual(self.oauth("POST", RESEND, {})[0], 429)
            self.delivery.assert_called_once_with(IDENTITY["email"], "123456")
            with workbench.get_repository()._connection(write=True) as connection:
                connection.execute("UPDATE signup_verifications SET expires_at=expires_at-61")

            status, _, replacement = self.oauth("POST", RESEND, {})
            self.assertEqual(status, 202)
            self.assertEqual(set(replacement), {"verification_required", "email", "expires_at"})
            self.assertEqual(replacement["email"], IDENTITY["email"])
            self.assertNotEqual(f"{SIGNUP_COOKIE}={self.jar[SIGNUP_COOKIE].value}", initial_cookie)
            self.assertEqual(self.delivery.call_count, 2)
            self.delivery.assert_called_with(IDENTITY["email"], "654321")
            self.assertEqual(self.oauth("GET", SIGNUP_STATUS, cookie=initial_cookie)[0], 404)
            self.assertEqual(self.oauth("POST", VERIFY_EMAIL, {"code": "123456"})[0], 400)
            self.assertEqual(self.oauth("POST", VERIFY_EMAIL, {"code": "654321"})[0], 200)

    def test_google_signup_expired_code_cannot_create_a_login(self):
        with patch.object(signup_verification, "required", return_value=True):
            pending_cookie = self.start_google_signup_verification()
            with workbench.get_repository()._connection(write=True) as connection:
                connection.execute("UPDATE signup_verifications SET expires_at=0")
            self.assertEqual(self.oauth("GET", SIGNUP_STATUS, cookie=pending_cookie)[0], 404)
            code = self.delivery.call_args.args[1]
            self.assertEqual(self.oauth("POST", VERIFY_EMAIL, {"code": code}, cookie=pending_cookie)[0], 400)
            self.assertNotIn(authentication.COOKIE_NAME, self.jar)
            with workbench.get_repository()._connection() as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM google_identities").fetchone()[0], 0)

    def test_google_signup_delivery_failure_leaves_no_account_or_pending_code(self):
        self.jar.clear()
        self.delivery.side_effect = ValueError("fixture delivery failure")
        with patch.object(signup_verification, "required", return_value=True):
            status, headers, _ = self.callback(self.start())
            self.assertEqual(status, 303)
            self.assertTrue(headers["location"].endswith("?google_error=verification_unavailable"))
            self.assertNotIn("fixture", headers["location"])
            self.delivery.assert_called_once()
        self.assertNotIn(authentication.COOKIE_NAME, self.jar)
        self.assertEqual(self.oauth("GET", SIGNUP_STATUS)[0], 404)
        with workbench.get_repository()._connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM signup_verifications").fetchone()[0], 0)

    def test_returning_google_user_signs_in_without_a_new_email_code(self):
        existing = authentication.Accounts(workbench.get_repository()).google_login(IDENTITY)
        self.jar.clear()
        with patch.object(signup_verification, "required", return_value=True):
            self.assertEqual(self.callback(self.start())[1]["location"], "/signin")
            self.delivery.assert_not_called()
            self.assertEqual(self.oauth("GET", "/api/auth/session")[2]["user"], existing)

    def test_forged_state_missing_cookie_and_duplicate_query_cannot_log_in(self):
        browser = self.start()
        self.assertIn("invalid", self.callback(browser, state="wrong")[1]["location"])
        self.assertIn("invalid", self.callback("")[1]["location"])
        self.assertIn("invalid", self.oauth("GET", google_auth.CALLBACK_PATH + "?state=a-valid-state&state=duplicate&code=x", cookie=browser)[1]["location"])
        self.finish.assert_not_called()
        # The wrong-state request did not consume the real flow.
        self.assertEqual(self.callback(browser)[1]["location"], "/signin")

    def test_expired_and_cancelled_flows_do_not_create_a_login(self):
        browser = self.start()
        with workbench.get_repository()._connection(write=True) as connection:
            connection.execute("UPDATE google_auth_flows SET expires_at=0")
        self.assertIn("invalid", self.callback(browser)[1]["location"])
        browser = self.start()
        self.finish.side_effect = google_auth.GoogleError("cancelled")
        self.assertEqual(self.callback(browser, error="access_denied")[1]["location"], "/signin?google_error=cancelled")
        with workbench.get_repository()._connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 1)

    def test_existing_email_cannot_claim_local_account(self):
        self.finish.return_value = {**IDENTITY, "email": self.account["email"]}
        browser = self.start()
        self.assertEqual(self.callback(browser)[1]["location"], "/signin?google_error=account_exists")
        with workbench.get_repository()._connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM google_identities").fetchone()[0], 0)

    def test_explicit_link_requires_csrf_password_same_login_then_works_without_strict_callback_cookie(self):
        path = "/api/auth/google/link"
        self.assertEqual(self.oauth("POST", path, {"password": self.password}, headers={"X-CSRF-Token": ""})[0], 403)
        self.assertEqual(self.oauth("POST", path, {"password": "wrong"})[0], 400)
        self.assertEqual(self.oauth("GET", "/api/auth/google/start?intent=link")[1]["location"], "/signin?google_error=link_expired")
        status, _, data = self.oauth("POST", path, {"password": self.password})
        self.assertEqual(data["url"], "/api/auth/google/start?intent=link")
        self.assertEqual(self.oauth("GET", data["url"])[0], 303)
        browser = google_auth.COOKIE_NAME + "=" + self.jar[google_auth.COOKIE_NAME].value
        self.assertEqual(self.callback(browser)[1]["location"], "/account?google=linked")
        user = self.oauth("GET", "/api/auth/session")[2]["user"]
        self.assertEqual(user["account_id"], self.account["account_id"])
        self.assertTrue(user["password_enabled"])
        self.assertTrue(user["google_linked"])
        self.assertEqual(self.oauth("GET", "/api/auth/session", cookie=self.cookie)[2], {"user": None})

    def test_logout_after_grant_revokes_link_without_changing_account(self):
        self.oauth("POST", "/api/auth/google/link", {"password": self.password})
        self.oauth("GET", "/api/auth/google/start?intent=link")
        browser = google_auth.COOKIE_NAME + "=" + self.jar[google_auth.COOKIE_NAME].value
        self.oauth("POST", "/api/auth/logout", {})
        self.assertIn("link_expired", self.callback(browser)[1]["location"])
        with workbench.get_repository()._connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM google_identities").fetchone()[0], 0)

    def test_flow_start_is_throttled_and_cross_origin_link_remains_blocked(self):
        with patch.object(authentication.Accounts, "_reserve_attempt", side_effect=authentication.TooManyAttempts(60)):
            self.assertIn("rate_limited", self.oauth("GET", "/api/auth/google/start")[1]["location"])
        self.assertEqual(self.oauth("POST", "/api/auth/google/link", {"password": self.password},
                                    headers={"Origin": "https://other.test"})[0], 403)

    def test_cookie_secure_and_local_request_logging_never_records_codes(self):
        self.jar.clear()
        with patch.object(server.settings, "public_url", return_value="https://genie.test"), \
                patch.object(google_auth, "configuration", return_value={**CONFIG, "redirect_uri": "https://genie.test" + google_auth.CALLBACK_PATH}):
            request_headers = {"Host": "genie.test"}
            browser = self.start(request_headers=request_headers)
            self.assertIn("Secure", self.cookies_out[0])
            self.assertEqual(self.callback(browser, request_headers=request_headers)[1]["location"],
                             "/signup?google_verification=1")
            self.assertTrue(self.jar[SIGNUP_COOKIE]["secure"])
            self.assertNotIn(authentication.COOKIE_NAME, self.jar)
        handler = server.Handler.__new__(server.Handler)
        handler.path, handler.command, handler.request_version = google_auth.CALLBACK_PATH + "?code=private&state=private", "GET", "HTTP/1.1"
        with patch.object(handler, "log_message") as log:
            handler.log_request(303)
        self.assertNotIn("private", str(log.call_args))


class GoogleCloudBoundaries(unittest.TestCase):
    def test_wsgI_does_not_wrap_google_network_flow_in_global_transaction(self):
        inside = []
        @contextmanager
        def transaction():
            inside.append(True)
            try:
                yield
            finally:
                inside.pop()
        checks = []
        def run(request):
            checks.append(bool(inside))
            request.json({"ok": True})
        from io import BytesIO
        with patch.object(wsgi.settings, "public_url", return_value="https://genie.test"), \
                patch.object(wsgi.cloud_state, "transaction", side_effect=transaction), \
                patch.object(wsgi.Request, "run", run):
            for path in ("/api/auth/google/start", google_auth.CALLBACK_PATH, "/api/auth/session"):
                wsgi.application({"PATH_INFO": path, "HTTP_HOST": "genie.test", "REQUEST_METHOD": "GET", "wsgi.input": BytesIO()}, lambda *args: None)
        self.assertEqual(checks, [False, False, True])

    def test_expected_rejection_is_raised_after_durable_commit(self):
        events = []
        @contextmanager
        def transaction():
            events.append("begin")
            yield
            events.append("commit")
        with patch.object(google_auth.settings, "value", return_value="azure_sql"), \
                patch.object(cloud_state, "transaction", side_effect=transaction):
            with self.assertRaises(google_auth.GoogleError):
                with google_auth.durable():
                    raise google_auth.GoogleError()
        self.assertEqual(events, ["begin", "commit"])
