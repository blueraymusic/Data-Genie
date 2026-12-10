"""Check HTTPS, frontend assets, and the durable backend after deployment."""
import argparse
import json
import re
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen


class FrontendAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = {}

    def handle_starttag(self, tag, attributes):
        values = dict(attributes)
        if tag == "script" and values.get("src"):
            self.paths[values["src"]] = "script"
        if tag == "link" and set(values.get("rel", "").split()) & {"stylesheet", "modulepreload"} and values.get("href"):
            self.paths[values["href"]] = "stylesheet" if "stylesheet" in values["rel"].split() else "modulepreload"


def read_response(url, timeout, content_types, *, require_csp=False):
    with urlopen(url, timeout=timeout) as response:
        final = urlsplit(response.geturl())
        expected = urlsplit(url)
        if final.scheme != "https" or final.netloc != expected.netloc or response.status != 200:
            raise ValueError("The deployed response did not use this application's HTTPS origin.")
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type not in content_types:
            raise ValueError("The deployed response has an unexpected content type.")
        if require_csp:
            policy = response.headers.get("Content-Security-Policy", "")
            directives = {" ".join(part.split()) for part in policy.split(";")}
            required = {"default-src 'none'", "script-src 'self'", "base-uri 'none'",
                        "object-src 'none'", "frame-ancestors 'none'"}
            if not required <= directives or any(value in policy for value in ("'unsafe-inline'", "'unsafe-eval'")):
                raise ValueError("The deployed page is missing the enforced browser policy.")
        body = response.read()
        if not body:
            raise ValueError("The deployed response is empty.")
        return body


def check_deployment(origin):
    html = read_response(origin + "/", 60, {"text/html"}, require_csp=True).decode("utf-8")
    parser = FrontendAssets()
    parser.feed(html)
    assets = {(urljoin(origin + "/", path), kind) for path, kind in parser.paths.items()}
    kinds = set()
    for asset, kind in sorted(assets):
        parsed = urlsplit(asset)
        if parsed.scheme != "https" or parsed.netloc != urlsplit(origin).netloc or not parsed.path.startswith("/assets/"):
            raise ValueError("Frontend build assets must use this application's HTTPS origin.")
        if parsed.path.endswith(".js"):
            read_response(asset, 60, {"text/javascript", "application/javascript"})
            kinds.add("js")
        elif parsed.path.endswith(".css"):
            read_response(asset, 60, {"text/css"})
            kinds.add("css")
        else:
            raise ValueError("The frontend references an unexpected build asset.")
    if kinds != {"js", "css"}:
        raise ValueError("The frontend must include its JavaScript and stylesheet build assets.")
    health = json.loads(read_response(origin + "/healthz", 60, {"application/json"}))
    if not isinstance(health, dict) or health.get("status") != "ok":
        raise ValueError("The application's liveness check failed.")
    providers = json.loads(read_response(origin + "/api/auth/providers", 60, {"application/json"}))
    google = providers.get("google") if isinstance(providers, dict) else None
    if not isinstance(google, dict) or type(google.get("enabled")) is not bool:
        raise ValueError("The application's public sign-in provider check failed.")
    session = json.loads(read_response(origin + "/api/auth/session", 120, {"application/json"}))
    if not isinstance(session, dict) or session.get("user", "missing") is not None:
        raise ValueError("Unexpected anonymous session response.")


def check_release(origin, release_id):
    marker = read_response(f"{origin}/assets/release-{release_id}.js", 15,
                           {"text/javascript", "application/javascript"})
    if marker != f"/* Data Genie release {release_id} */\n".encode():
        raise ValueError("The live site is serving a different release.")


def main(origin, release_id=None):
    url = urlsplit(origin)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path not in {"", "/"} or url.query or url.fragment):
        raise SystemExit("Use the application's HTTPS origin.")
    origin = origin.rstrip("/")
    if release_id is not None and not re.fullmatch(r"[0-9a-f]{32}", release_id):
        raise SystemExit("Use a 32-character hexadecimal release ID.")
    deadline = time.monotonic() + (600 if release_id else 120)
    while True:
        try:
            if release_id:
                check_release(origin, release_id)
            check_deployment(origin)
            print("HTTPS frontend assets, liveness and cloud-backed session endpoint verified with CSP:", origin)
            if release_id:
                print("Live release ID verified:", release_id)
            return
        except (ValueError, OSError) as error:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                detail = f"HTTP {error.code}" if hasattr(error, "code") else type(error).__name__
                raise SystemExit(f"Deployment verification failed ({detail}). Check App Service deployment and startup logs.") from None
            time.sleep(min(10, remaining))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--release-id")
    args = parser.parse_args()
    main(args.origin, args.release_id)
