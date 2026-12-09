"""The app's own HTTPS (PLEXCACHE_HTTPS=on in the app's YAML; off unless asked): the web UI answered over TLS with a
certificate of the app's own making, for when there's no reverse proxy to do it.

The certificate and the authority that signs it are the shared library's (secureheaders.certificate: made with the
``openssl`` command, kept in the config folder's ``https``, the keys the owner's to read only). The authority signs for
the local network's names and addresses and nothing else, and its certificate (never its key) is what a browser's
computer is given to trust, once: ``/authority.crt``. The certificate is for every name the app knows it's reached by:
PLEXCACHE_HTTPS_NAMES (comma-separated), PLEXCACHE_URL's, and each address a signed-in browser has used (the app runs
in a container, so the NAS's own address is only known once a browser has come by it). It's made again when a new one
is learnt and a month before it ends, and served from then on without a restart.

Where it can't be made (no ``openssl``, a config folder that can't be written), the app answers plain HTTP as it did, and
says so: in the log, under Recent Events, and on System → Access."""

from __future__ import annotations

import logging
import os
import threading
import urllib.parse

from . import secureheaders
from .i18n import M

log = logging.getLogger("plexcache")
RENEW_EVERY = 12 * 3600   # seconds between looks at whether the certificate nears its end
MOST_NAMES = 12           # the addresses kept that browsers have used (the newest): a certificate isn't a list without end


def asked() -> bool:
    """Whether the YAML asks for the app's own HTTPS (PLEXCACHE_HTTPS: on, true, yes or 1)."""
    return (os.environ.get("PLEXCACHE_HTTPS") or "").strip().lower() in ("1", "on", "true", "yes")


def folder(config_dir: str) -> str:
    """Where the certificate, the authority and their keys are kept."""
    return os.path.join(config_dir, "https")


def said_names() -> list[str]:
    """The names the YAML gives: PLEXCACHE_HTTPS_NAMES', and PLEXCACHE_URL's host."""
    out = [n.strip() for n in (os.environ.get("PLEXCACHE_HTTPS_NAMES") or "").split(",") if n.strip()]
    proxied = urllib.parse.urlsplit(os.environ.get("PLEXCACHE_URL", "")).hostname
    return out + ([proxied] if proxied else [])


class Own:
    """The app's own HTTPS, for one config folder: what the server answers with now (current), made and kept fresh."""

    def __init__(self, config_dir: str, note=None):
        """For ``config_dir``; ``note(message, level)``: where what happens is said besides the log (Recent Events)."""
        self.folder = folder(config_dir)
        self.problem = ""          # why it's off, where it was asked for and couldn't be made
        self.names: list[str] = []  # what the certificate is for
        self._note = note or (lambda said, level="info": None)
        self._lock = threading.Lock()
        self._context = None
        self._hosts: list[str] = []

    def current(self):
        """What the server answers a new connection with: the TLS context, or None (plain HTTP) where there's none."""
        return self._context

    def renew(self, hosts: list[str] | None = None) -> bool:
        """The certificate made, where it must be (``hosts``: the addresses browsers have used, when they've changed),
        and served from now on. Whether HTTPS is on after it."""
        with self._lock:
            if hosts is not None:
                self._hosts = list(hosts)[-MOST_NAMES:]
            try:
                made = secureheaders.certificate(self.folder, [*said_names(), *self._hosts], app="Dionysus")
                if made["made"] or self._context is None:
                    self._context = secureheaders.context(made["cert"], made["key"])
            except (secureheaders.HttpsError, OSError, ValueError) as e:
                if str(e) != self.problem:
                    self.problem = str(e)
                    log.error("HTTPS (PLEXCACHE_HTTPS) couldn't be set up: %s. The app answers plain HTTP.", e)
                    self._note(M("HTTPS (PLEXCACHE_HTTPS) couldn’t be set up: {why}. The app answers plain HTTP.", why=str(e)), "warn")
                return self._context is not None
            self.problem, self.names = "", made["names"]
            if "authority" in made["made"]:
                log.info("HTTPS: a new authority was made (%s): each device trusts it once, from /authority.crt", made["authority"])
                self._note(M("HTTPS: a new certificate authority was made. Each device needs to trust it once: download it from [System → Access](/system#access)."), "info")
            if made["made"]:
                log.info("HTTPS: the certificate was made for %s", ", ".join(made["names"]))
            for left in made["left"]:
                log.warning("HTTPS: %s isn't a local address, so the certificate isn't for it (use a reverse proxy for a public one)", left)
            return True

    def authority(self) -> bytes | None:
        """The authority's certificate, as a browser's computer is given it (never a key); None where there's none."""
        try:
            with open(os.path.join(self.folder, "authority.crt"), "rb") as fh:
                body = fh.read()
        except OSError:
            return None
        return body if b"PRIVATE KEY" not in body and b"BEGIN CERTIFICATE" in body else None

    def keep_fresh(self, stop: threading.Event) -> None:
        """Until ``stop``: the certificate looked at twice a day, and made again a month before it ends."""
        while not stop.wait(RENEW_EVERY):
            self.renew()
