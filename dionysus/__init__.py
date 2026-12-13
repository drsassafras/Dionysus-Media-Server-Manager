"""Dionysus: keeps Plex media warm in ZFS ARC/L2ARC on TrueNAS."""

import os

__version__ = "0.16.23"
REPO_URL = "https://github.com/drsassafras/Dionysus-Media-Server-Manager"


def envvar(name: str, default: str = "") -> str:
    """A setting from the environment (the app's YAML): DIONYSUS_<name>, or PLEXCACHE_<name>, the name it had before
    the app was renamed, which a YAML written then still uses. The new name wins where both are set, even set empty."""
    for prefix in ("DIONYSUS_", "PLEXCACHE_"):
        value = os.environ.get(prefix + name)
        if value is not None:
            return value
    return default


# Which build this is: "stable" (the main branch, released and tagged) or "dev" (the dev branch, the
# same version number until the next release). Set when the image is built (Dockerfile ARG); the
# commit it was built from too, so a dev build knows whether dev has moved on.
CHANNEL = (envvar("CHANNEL") or "stable").strip().lower()
COMMIT = (envvar("COMMIT") or "").strip()


def version_label(channel: str | None = None) -> str:
    """The version as shown: "0.16.0", or "0.16.0-dev" for a dev build."""
    return __version__ + ("-dev" if (channel or CHANNEL) == "dev" else "")
