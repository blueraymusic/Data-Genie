"""Check real deployment resources, including HTML references that can be stale."""
from io import BytesIO, StringIO
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from scripts import verify_cloud


ORIGIN = "https://genie.example.test"
RELEASE_ID = "abcdef0123456789" * 2
RELEASE_PATH = f"/assets/release-{RELEASE_ID}.js"
CSP = "default-src 'none'; script-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'"


class Response(BytesIO):
    def __init__(self, url, body, content_type):
        super().__init__(body)
        self.url = url
        self.headers = {"Content-Type": content_type}
        self.status = 200

    def geturl(self):
        return self.url


class DeploymentVerificationTests(unittest.TestCase):
    def resources(self):
        return {
            "/": (b'<html><script type="module" src="/assets/app.js"></script>'
                   b'<link rel="stylesheet" href="/assets/app.css"></html>', "text/html; charset=utf-8"),
            "/assets/app.js": (b"console.log('ready');", "text/javascript"),
            "/assets/app.css": (b"body { color: navy; }", "text/css"),
            "/healthz": (b'{"status":"ok"}', "application/json"),
            "/api/auth/providers": (b'{"google":{"enabled":false}}', "application/json"),
            "/api/auth/session": (b'{"user":null}', "application/json; charset=utf-8"),
        }

    def fetch(self, resources, policy=CSP):
        def open_response(url, **kwargs):
            if not url.startswith(ORIGIN + "/"):
                self.fail("The verifier must not fetch third-party resources.")
            path = url[len(ORIGIN):]
            if path not in resources:
                raise HTTPError(url, 404, "Not found", {}, None)
            body, content_type = resources[path]
            response = Response(url, body, content_type)
            if path == "/" and policy:
                response.headers["Content-Security-Policy"] = policy
            return response
        return open_response

    def test_success_fetches_javascript_stylesheet_liveness_and_durable_session(self):
        with patch.object(verify_cloud, "urlopen", side_effect=self.fetch(self.resources())) as request, \
                patch("sys.stdout", new_callable=StringIO) as output:
            verify_cloud.main(ORIGIN + "/")
        self.assertEqual({call.args[0] for call in request.call_args_list},
                         {ORIGIN + path for path in self.resources()})
        self.assertIn("frontend assets, liveness and cloud-backed session", output.getvalue())

    def test_waits_for_the_expected_release_before_checking_the_live_session(self):
        resources = self.resources()
        fetch = self.fetch(resources)

        def after_publication(url, **kwargs):
            if url == ORIGIN + RELEASE_PATH and RELEASE_PATH not in resources:
                resources[RELEASE_PATH] = (f"/* Data Genie release {RELEASE_ID} */\n".encode(), "text/javascript")
                raise HTTPError(url, 404, "Previous build still active", {}, None)
            return fetch(url, **kwargs)

        with patch.object(verify_cloud, "urlopen", side_effect=after_publication) as request, \
                patch.object(verify_cloud.time, "sleep") as sleep, patch("sys.stdout", new_callable=StringIO):
            verify_cloud.main(ORIGIN, RELEASE_ID)
        self.assertEqual([call.args[0] for call in request.call_args_list[:2]], [ORIGIN + RELEASE_PATH] * 2)
        sleep.assert_called_once_with(10)
        self.assertIn(ORIGIN + "/api/auth/session", [call.args[0] for call in request.call_args_list])

    def test_rejects_the_wrong_marker_even_when_the_older_site_is_healthy(self):
        resources = self.resources()
        resources[RELEASE_PATH] = (b"/* old release */\n", "application/javascript")
        with patch.object(verify_cloud, "urlopen", side_effect=self.fetch(resources)) as request, \
                patch.object(verify_cloud.time, "monotonic", side_effect=[0, 601]), \
                self.assertRaisesRegex(SystemExit, "Deployment verification failed"):
            verify_cloud.main(ORIGIN, RELEASE_ID)
        self.assertEqual([call.args[0] for call in request.call_args_list], [ORIGIN + RELEASE_PATH])

    def test_missing_script_fails_before_waking_sql(self):
        resources = self.resources()
        del resources["/assets/app.js"]
        with patch.object(verify_cloud, "urlopen", side_effect=self.fetch(resources)) as request, \
                self.assertRaises(HTTPError):
            verify_cloud.check_deployment(ORIGIN)
        self.assertNotIn(ORIGIN + "/api/auth/session", [call.args[0] for call in request.call_args_list])

    def test_missing_or_weakened_csp_fails_before_contacting_storage(self):
        for policy in ("", CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-inline'")):
            with self.subTest(policy=policy), \
                    patch.object(verify_cloud, "urlopen", side_effect=self.fetch(self.resources(), policy)) as request, \
                    self.assertRaisesRegex(ValueError, "enforced browser policy"):
                verify_cloud.check_deployment(ORIGIN)
            self.assertEqual([call.args[0] for call in request.call_args_list], [ORIGIN + "/"])

    def test_html_fallback_for_missing_javascript_is_rejected(self):
        resources = self.resources()
        resources["/assets/app.js"] = (b"<html>Not found</html>", "text/html")
        with patch.object(verify_cloud, "urlopen", side_effect=self.fetch(resources)), self.assertRaises(ValueError):
            verify_cloud.check_deployment(ORIGIN)

    def test_external_and_absent_assets_are_rejected(self):
        for html in (b'<script src="https://other.example.test/app.js"></script>',
                     b'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Newsreader">',
                     b'<p>The text /assets/ alone is not a frontend build.</p>'):
            resources = self.resources()
            resources["/"] = (html, "text/html")
            with self.subTest(html=html), \
                    patch.object(verify_cloud, "urlopen", side_effect=self.fetch(resources)), \
                    self.assertRaises(ValueError):
                verify_cloud.check_deployment(ORIGIN)

    def test_failed_liveness_and_invalid_session_are_rejected(self):
        for path, value in (("/healthz", {"status": "unavailable"}),
                            ("/api/auth/session", {"user": {"account_id": 1}}),
                            ("/api/auth/session", {})):
            resources = self.resources()
            resources[path] = (json.dumps(value).encode(), "application/json")
            with self.subTest(path=path, value=value), \
                    patch.object(verify_cloud, "urlopen", side_effect=self.fetch(resources)), \
                    self.assertRaises(ValueError):
                verify_cloud.check_deployment(ORIGIN)

    def test_public_provider_discovery_accepts_enabled_and_disabled_without_authentication(self):
        for enabled in (False, True):
            resources = self.resources()
            resources["/api/auth/providers"] = (json.dumps({"google": {"enabled": enabled}}).encode(),
                                                 "application/json")
            with self.subTest(enabled=enabled), \
                    patch.object(verify_cloud, "urlopen", side_effect=self.fetch(resources)) as request:
                verify_cloud.check_deployment(ORIGIN)
            self.assertIn(ORIGIN + "/api/auth/providers", [call.args[0] for call in request.call_args_list])

    def test_missing_or_nonboolean_provider_discovery_is_rejected_before_session_check(self):
        for value in (None, [], {}, {"google": None}, {"google": {}},
                      {"google": {"enabled": "false"}}, {"google": {"enabled": 0}}):
            resources = self.resources()
            resources["/api/auth/providers"] = (json.dumps(value).encode(), "application/json")
            with self.subTest(value=value), \
                    patch.object(verify_cloud, "urlopen", side_effect=self.fetch(resources)) as request, \
                    self.assertRaisesRegex(ValueError, "public sign-in provider check failed"):
                verify_cloud.check_deployment(ORIGIN)
            self.assertNotIn(ORIGIN + "/api/auth/session", [call.args[0] for call in request.call_args_list])

    def test_provider_discovery_requiring_login_fails_deployment_check(self):
        resources = self.resources()
        fetch = self.fetch(resources)

        def require_provider_login(url, **kwargs):
            if url == ORIGIN + "/api/auth/providers":
                raise HTTPError(url, 401, "Log in to continue.", {}, None)
            return fetch(url, **kwargs)

        with patch.object(verify_cloud, "urlopen", side_effect=require_provider_login) as request, \
                self.assertRaises(HTTPError) as caught:
            verify_cloud.check_deployment(ORIGIN)
        self.assertEqual(caught.exception.code, 401)
        self.assertNotIn(ORIGIN + "/api/auth/session", [call.args[0] for call in request.call_args_list])

    def test_invalid_origin_is_rejected_before_any_request(self):
        with patch.object(verify_cloud, "urlopen") as request:
            for origin in ("http://genie.example.test", ORIGIN + "/app", ORIGIN + "?x=1",
                           "https://fixture:password@genie.example.test"):
                with self.subTest(origin=origin), self.assertRaises(SystemExit):
                    verify_cloud.main(origin)
        request.assert_not_called()
