"""Entry point: ``python -m dionysus``."""

import argparse
import html
import logging
import os
import secrets
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import envvar, howto, routes, safewrites, secureheaders, version_label
from .app import App
from .i18n import M
from .server import serve

log = logging.getLogger("dionysus")
RETRY_SECONDS = 30


def config_problem(config_dir: str) -> str | None:
    """Why settings can't be saved in ``config_dir``, or None if they can."""
    test = os.path.join(config_dir, ".write-test")
    try:
        os.makedirs(config_dir, exist_ok=True)
        with open(test, "w") as fh:
            fh.write("ok")
        os.remove(test)
        return None
    except OSError as e:
        uid = os.getuid() if hasattr(os, "getuid") else "?"
        return (f"Can't save settings in {config_dir} ({e.strerror or e}). This app runs as user {uid} "
                "(on TrueNAS, the \"apps\" user, 568), and it needs to write there. "
                f"{howto.say('truenas.config_folder')} "
                f"The app checks again every {RETRY_SECONDS} seconds, so there's no need to restart it.")


def _problem_server(host: str, port: int, message: str) -> ThreadingHTTPServer:
    """A one-page server that explains what's wrong, until it's fixed."""
    # (its own look and its reload, each let in by this response's nonce alone: the shared standard's headers
    # (secureheaders) take no style="…" and no script of anyone else's, here as on the app's pages)
    page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            "<title>Dionysus – setup needed</title>"
            "<style nonce='{nonce}'>body{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:48px auto;padding:0 16px}"
            ".note{color:#666}</style>"
            "<body><h1>Dionysus can’t start yet</h1><p>" + html.escape(message) + "</p>"
            "<p class=note>This page reloads itself.</p>"
            "<script nonce='{nonce}'>setTimeout(function(){location.reload()}," + str(RETRY_SECONDS * 1000) + ")</script>")

    @secureheaders.quiet("Dionysus")
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonce = secrets.token_urlsafe(18)
            body = page.replace("{nonce}", nonce).encode()
            self.send_response(503)  # /healthz too: the container is up, the app isn't
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            for k, v in secureheaders.headers(nonce, page=True):   # (a page: never sandboxed)
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            # (the one thing sent to this page: its browser's report of something its security policy stopped)
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            took = self.path.split("?", 1)[0] == "/csp-report" and 0 <= n <= secureheaders.REPORT_MAX
            if took:
                line = reports.take(self.rfile.read(n) if n else b"")
                if line:
                    log.warning("The setup page's security policy stopped something, and the browser reported it: %s", line)
            self.routes_refused(204 if took else 404, "")

        def routes_refused(self, status: int, message: str):
            """An answer with nothing in it, with the shared standard's headers: this page's own, and the door's refusal
            (routes) answered the same way (what it was refused for is in the log, not sent)."""
            self.send_response(status)
            self.send_header("Content-Length", "0")
            for k, v in secureheaders.headers():
                self.send_header(k, v)
            self.end_headers()

        def log_message(self, format, *args):  # noqa: A002 — (http.server's name for it)
            pass

    reports = secureheaders.Reports()
    # (each request said: safewrites; held to the page’s own table first: routes, which refuses what it doesn’t declare)
    with open(os.path.join(os.path.dirname(__file__), "routes_setup.json"), encoding="utf-8") as fh:
        table = routes.load(fh.read())
    httpd = secureheaders.bounded(ThreadingHTTPServer)((host, port), routes.handler(table)(safewrites.handler(Handler)))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def wait_for_config(config_dir: str, host: str, port: int, stop: threading.Event) -> bool:
    """Wait (serving an explanation) until the config folder is writable. False if stopped first."""
    problem = config_problem(config_dir)
    if not problem:
        return True
    log.error(problem)
    httpd = _problem_server(host, port, problem)
    try:
        while not stop.wait(RETRY_SECONDS):
            problem = config_problem(config_dir)
            if not problem:
                log.info("The config folder is writable now; starting.")
                return True
        return False
    finally:
        httpd.shutdown()
        httpd.server_close()


def main() -> int:
    """The app run: its settings from the environment, its server started."""
    config_dir = envvar("CONFIG", "/config")
    port = int(envvar("PORT", "8642"))
    host = envvar("HOST", "0.0.0.0")
    level = logging.DEBUG if envvar("DEBUG") else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    # Without a writable config folder the app can't run; crashing would only make Docker
    # restart it over and over, so explain the problem (in the log and on the web page) and wait.
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *a: stopping.set())
    if not wait_for_config(config_dir, host, port, stopping):
        return 0
    app = App(config_dir)
    if not app.auth.enabled:
        log.warning("web UI login is off (no password chosen, and no DIONYSUS_TEMPORARY_PASSWORD to choose one with): anyone on the network can use it")
    elif app.auth.default_password:
        log.warning("DIONYSUS_TEMPORARY_PASSWORD is still the example; sign-in is refused until it's changed")
    elif app.auth.damaged:
        log.warning("account.json can't be read: nobody can sign in until a new DIONYSUS_TEMPORARY_PASSWORD is used to choose a password")
    if envvar("URL") and not envvar("TRUSTED_PROXY"):
        # (F-1-2026-051: without it, X-Forwarded-For is anyone's, so every client behind the proxy counts as the proxy)
        log.warning("DIONYSUS_URL is set but DIONYSUS_TRUSTED_PROXY isn't: every client behind the proxy counts as the proxy's address")
        app.activity.event("settings", M("DIONYSUS_URL is set without DIONYSUS_TRUSTED_PROXY: every browser behind the proxy counts as one, "
                                          "so a few wrong passwords from one of them lock out all of them. Set DIONYSUS_TRUSTED_PROXY to the proxy’s address in the app’s YAML."), "warn")
    app.start()
    httpd = serve(app, host, port)

    def shutdown(*_):
        app.stopping.set()
        app.warmup_stop.set()
        app.monitor.stop.set()
        app.ha.close()
        httpd.shutdown()

    signal.signal(signal.SIGTERM, lambda *a: threading.Thread(target=shutdown).start())
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cli(argv: list[str] | None = None) -> int:
    """The command line, ``python -m dionysus``: --help and --version answered, anything else refused (exit 2: the
    app's settings are the environment's, none is an option), and with nothing asked, the app run."""
    ap = argparse.ArgumentParser(prog="python -m dionysus", description=(
        "Run Dionysus. Its settings are the environment's (DIONYSUS_CONFIG, DIONYSUS_HOST, DIONYSUS_PORT and the rest: "
        "the README lists them), so it takes no options but these."))
    ap.add_argument("--version", action="version", version=f"dionysus {version_label()}")
    ap.parse_args(argv)
    return main()


if __name__ == "__main__":
    sys.exit(cli())
