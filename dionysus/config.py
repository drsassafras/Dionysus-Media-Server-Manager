"""Settings storage.

Settings live in one JSON file in the config folder (``/config`` in the
container), so they survive restarts and app updates no matter how the
process is started.  Secrets are never sent back to the browser; the UI gets
a placeholder instead and sending the placeholder back keeps the stored value.
"""

import copy
import json
import math
import os
import re
import threading
import urllib.parse
import uuid
from collections.abc import Callable

from . import tlspin
from .i18n import CODES, M
from .settingslib import settingslib

TOOL_NAMES = ("merge", "versions", "folders", "unlink", "convert", "agents", "declared", "split", "sync", "audiobooks")  # the tools (tools/), as the "tools" section keys them

SECRET_MASK = "__unchanged__"  # noqa: S105 — (what the page shows for a secret, not one)
SECRET_PATHS = (("plex", "token"), ("truenas", "api_key"), ("syncthing", "api_key"), ("mqtt", "password"))

# Every setting the pages offer is said in settings.toml, beside this (the shared settings format, MyStandards'
# SETTINGS.md, read with the library's copy in dionysus/settingslib): its field, its default, its limits or choices,
# where it's saved and its info. DEFAULTS, LIMITS and CHOICES below take each one's from there (CATALOGUED in DEFAULTS:
# settings.toml's default), and Settings.value_of reads a value by the setting's id. What's here alone is what the app
# keeps that isn't a setting (pins, ids, what it measured) and the per-library tables.
SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.toml")
CATALOG = settingslib.load(SETTINGS_FILE)
CATALOGUED: object = object()   # (a default settings.toml says: filled in from there, below)


DEFAULTS: dict = {
    "plex": {"url": "", "token": "", "verify_tls": CATALOGUED, "pin_tls": True},
    # The media servers added beside the Plex above (mediaserver.py, servers.py), each under an id the app gives it
    # ("s1", "s2"…): its id -> {"kind": "plex" | "jellyfin" | "emby" | "audiobookshelf", "name": yours for it ("": the
    # server's own), "url", "api_key" (Plex's: its token), "verify_tls"}. Added and removed from the System page
    # (Settings.add_server, remove_server); its fields are settings.toml's servers set.
    "servers": {},
    # The mirrors (plex2.py): the other Plex servers with the same files (another site's, kept in step by syncing the
    # folders), one or several, chosen per library. "account_token": from signing in (lists the account's servers; "" uses
    # this server's own sign-in); "servers": the account's servers as reached — its machine id -> {"name", "url": the
    # address that answers from here, "token": its own}; "libraries": each library's state — this server's library key (or
    # "*", every library not listed) -> {"state": "unset" (not decided) | "none" | "mirror", "server": the mirror's machine
    # id, "key": its library there, "" for the one of the same name and kind}. A library with no entry isn't decided:
    # nothing is assumed of it.
    "plex2": {"account_token": "", "servers": {}, "libraries": {}},
    # The mirror (sync.py, the Mirror page): looking for mirrors among the account's servers, and what Plex's own sync
    # carries between the two. What Sync Libraries brings in line, and whose edits win, are that tool's options (the
    # "tools" section).
    # Library Health (libhealth.py): which checks run, by id ({id: true/false}; the ids are libhealth.CHECKS)
    "library_health": {"checks": {}, "subtitle_language": CATALOGUED, "audio_quality": CATALOGUED},  # (checks: each check's switch, where it differs from how it ships)
    "sync": {
        "discover": CATALOGUED,        # look for mirrors among the account's servers, weekly
        "watched": CATALOGUED,       # watched state and ratings: "plex" (Plex's own sync carries them) | "off" | "both"
        "users": CATALOGUED,         # whose: "me" | "home" (every user of the Plex Home)
    },
    # verify_tls: full certificate verification (a real certificate); pin_tls: the certificate pinned on first use
    # (tlspin.py) — the default for every keyed service, and only off while verify_tls is on (a key is never sent
    # unverified; the pins themselves are in the "tls" section below, written by the app, never by the page)
    # keep_atime: "Keep access times" — no Health warning about atime=on on a media dataset (checks.atime_cell)
    "truenas": {"url": "", "api_key": "", "verify_tls": CATALOGUED, "pin_tls": True, "keep_atime": CATALOGUED},
    # The folder sync on this server, read through its API (syncthing.py: System → Syncthing). "throttle": while something plays and
    # the media pool's disks are busier than "throttle_busy" %, the devices the mirrored folders are shared with are held to
    # "throttle_kbps" (Syncthing's per-device rate limits), until the disks are calmer than "throttle_calm" % or nobody plays.
    # "folders": per library (its key) -> {"folder": the Syncthing folder id chosen by hand}, where the folder over a library
    # isn't found by itself (syncthing.covering); "" or none: found by itself.
    # "giveway": while a stream plays to a player Plex calls remote (off the LAN: it leaves over your internet connection), the
    # devices Syncthing reaches over the internet are held to what's left of your upload ("giveway_up_mbps", 0: not known, a
    # fixed "giveway_floor_kbps" then) less the streams' bandwidth, never under the floor; "giveway_both": receiving held too
    # (an ISP that pools up and down).
    "syncthing": {"url": "", "api_key": "", "verify_tls": CATALOGUED, "pin_tls": True, "throttle": CATALOGUED, "throttle_kbps": CATALOGUED, "throttle_busy": CATALOGUED, "throttle_calm": CATALOGUED, "folders": {},
                  "giveway": CATALOGUED, "giveway_up_mbps": CATALOGUED, "giveway_floor_kbps": CATALOGUED, "giveway_both": CATALOGUED},
    # The certificates pinned on first use (tlspin.py), by service — "truenas", "syncthing", "plex", an added media server's "server:<its id>", or a mirrored Plex's
    # "plex2:<machine id>" — each the SHA-256 of the certificate the service answered with. Written by the app (the first
    # successful connection, or Trust New Certificate on the System page), never from the settings form.
    "tls": {"pins": {}},
    # The other Dionysus, at the mirror's site (peerlink.py: System → Mirror Dionysus). "enabled": looked for (off: there's
    # none there); "auto_pair": paired by itself when it's safe; "port": the port the other side reaches this one on (0: worked
    # out); "remote_update": a paired Dionysus that's newer may start this one's update (the one its own check finds);
    # "servers": per mirrored server (its machine id) -> {"url": the Dionysus's address at its site ("": found by itself)}.
    "peer": {"enabled": CATALOGUED, "auto_pair": CATALOGUED, "remote_update": CATALOGUED, "port": CATALOGUED, "servers": {}},  # (remote_update off unless turned on: F-1-2026-021)
    "general": {
        "poll_seconds": CATALOGUED,
        "update_check": CATALOGUED,  # ask GitHub every few hours whether there's a newer version
        "page_size": CATALOGUED,      # entries on a page of a long list (the Library views, a job's files)
        "tool_page_size": CATALOGUED,  # cards on a page of a tool's page (the Tools pages, the Optimizer's, the check pages)
        # Before anything changes files (safety.py): what stands in for a backup when there's no recent snapshot —
        # "snapshot": one taken through TrueNAS before the action (kept backup_days, then deleted by the app);
        # "manual": a backup you make yourself and say so; "copies": the copies the action keeps of its own, where it does.
        "backup": CATALOGUED,
        "backup_days": CATALOGUED,  # how long a backup — a snapshot, files set aside or copied — is kept, then deleted by the app
        "hdd_mb_per_sec": CATALOGUED,
        "hdd_measured_at": None,
        # Measured uncached read speed per dataset (or mount, when it isn't ZFS):
        # {"tank/media": {"mb_s": 210, "measured_at": "2026-10-13T12:47:29"}}.
        # hdd_mb_per_sec is used for anything not measured yet.
        "disk_speeds": {},
        # RAM kept out of reach of Now Playing Cache and Prefetch, for TrueNAS,
        # other apps and ZFS itself. Their limits are shares of what's left.
        "ram_reserve_gb": CATALOGUED,
        # Cache log (cachelog.py): hours before a lead-in or a whole file is cached again. RAM-only
        # mode uses the RAM pair (Caching page); with an L2ARC, everything read is taken to be on
        # the SSD and the L2ARC pair applies (SSD Cache page).
        "ram_cooldown_lead_in_minutes": CATALOGUED,
        "ram_cooldown_whole_minutes": CATALOGUED,
        "l2arc_cooldown_lead_in_minutes": CATALOGUED,
        "l2arc_cooldown_whole_minutes": CATALOGUED,
        # "I won't use an L2ARC" (SSD Cache page): RAM-only mode, and no Health warning about a missing L2ARC.
        "no_l2arc": CATALOGUED,
        # Only answer devices on the local network (and VPNs into it): nothing from the internet, signed
        # in or not (server.py, local_address()). Behind a reverse proxy, the proxy's address is what counts.
        "lan_only": CATALOGUED,
        "excluded_libraries": [],
        # Optional rewrites when Plex sees media at a different path than
        # this app does: [{"plex": "/data", "local": "/media"}]
        "path_map": [],
        "client_id": "",
    },
    "warmup": {
        "time": CATALOGUED,   # when timed warm-ups start
        "weekday": CATALOGUED,      # weekly: 0 = Monday (twice weekly adds 3 days later); twice monthly is the 1st and 15th
        # L2ARC pacing: automatic reads from the disks just under how fast ZFS copies to the SSD
        # (l2arc_write_max), so nothing is read only to leave RAM before reaching it; otherwise
        # pacing_percent, a share of disk time.
        "pacing_auto": CATALOGUED,
        "pacing_percent": CATALOGUED,
        # Per library (Plex library key -> choices; anything not set is its default):
        # {"schedule": "default" | "none" | "boot" | "twice_monthly" | "weekly" | "twice_weekly" | "daily",
        #  "seconds": n} — every schedule but "none" also runs at boot
        # "seconds" is each lead-in's length (warm-up, and Prefetch's lead-ins); without it the
        # library's kind decides (warmup.KIND_SECONDS: 60 s for movies, 30 for TV, 10 for audio).
        "libraries": {},
        "reserve_gb": CATALOGUED,
        "padding_video": CATALOGUED,
        "padding_audio": CATALOGUED,
        # "pacing_percent" above and these are the L2ARC Cache Settings (SSD Cache page): they
        # apply to all caching that needs an L2ARC — warm-up, and Prefetch's L2ARC-only steps.
        # When to pause (it carries on from where it was afterwards).
        "pause_buffering": CATALOGUED,   # a player reports buffering (and for a few minutes after)
        "pause_preload": CATALOGUED,     # Now Playing Cache or Prefetch's other steps are reading
        "pause_scrub": CATALOGUED,       # a scrub or resilver is running on a media pool
        "pause_disk_busy": CATALOGUED,     # pool disks this % busy with other work (0 = off)
    },
    "nowplaying": {
        "enabled": CATALOGUED,
        # Reads the whole file if it fits in the limit, otherwise as much as fits,
        # from the play position forward.
        "ram_percent": CATALOGUED,  # share of the usable RAM cache (all streams together)
        "delay_sec": CATALOGUED,  # 0 = automatic: after Plex's start-up buffer
        "buffer_direct_sec": CATALOGUED,  # playback Plex buffers before we start (direct play)
        "buffer_transcode_sec": CATALOGUED,  # ... and when transcoding
        "min_delay_sec": CATALOGUED,
        "max_streams": CATALOGUED,
        "pacing_percent": CATALOGUED,
    },
    "nextepisode": {  # Prefetch (see prefetch.py); no switch: each library's choices say what it does
        "ram_percent": CATALOGUED,  # share of the usable RAM cache
        "pacing_percent": CATALOGUED,
        # Per library (Plex library key -> choices); anything not set is "default" (see prefetch.py):
        # {"start": after Now Playing Cache, the start of files; "end": near the end, whole files;
        #  "end_at": "80" | "90"}
        "libraries": {},
    },
    # The optimizer (the second container): rewrites files so they're laid out for caching
    # (attachments, index and tags after the video), with the dataset's record size and compression.
    # Per library (Plex library key -> choices; see optimizing.py): {"sync": true — write files again
    # so they take the dataset's record size and compression, "mkv": false — lay MKV files out for
    # caching, "images": "unmatched" | "remove" | "compress" | "plex" — what an optimized MKV's cover
    # art becomes; "unmatched": Plex's poster only for items Plex hasn't matched, "tags": "keep" |
    # "excessive" | "strip"}.
    "optimizer": {
        "libraries": {},
    },
    # The tools' options (tools/: each tool's ``options``), per library: {tool: {library key, or "*" for every library:
    # {option id: true/false for a switch, or a choice's value}}}. What isn't set is the option's default.
    "tools": {name: {} for name in TOOL_NAMES},
    # MQTT (off until switched on): status on <base_topic>/state, commands on <base_topic>/set/<name>.
    # With "discovery", Home Assistant (and openHAB, Domoticz...) create the entities themselves.
    # How the web UI looks (themes.py): "theme", the theme's id (Classic, Dionysus or one uploaded); "mode", "auto" (light
    # or dark by the device's own setting), "light" or "dark"; "custom": the themes people uploaded, by id (each checked by
    # themes.validate). A browser can keep its own theme and mode instead (System → Themes → This device).
    "themes": {"theme": CATALOGUED, "mode": CATALOGUED, "custom": {}},
    "mqtt": {
        "enabled": CATALOGUED,
        "host": "",
        "port": CATALOGUED,
        "username": "",
        "password": "",
        "tls": CATALOGUED,
        "verify_tls": CATALOGUED,  # off: the broker's certificate pinned on first use instead (tlspin.py)
        "allow_plain": CATALOGUED,  # the login sent without TLS all the same, by the user's own choice (F-1-2026-033: off, it's refused)
        "discovery": CATALOGUED,  # Home Assistant MQTT discovery messages
        "discovery_prefix": CATALOGUED,
        "base_topic": CATALOGUED,
        "interval": CATALOGUED,  # seconds between status updates
        "report_period": CATALOGUED,  # what the "last N days" sensors cover: today | week | month
        "allow_control": CATALOGUED,  # accept commands (switches, buttons, numbers and selects in Home Assistant): off until turned on, since anyone who can publish to the broker could send them (F-1-2026-044)
        "language": CATALOGUED,  # names and text sent to Home Assistant (it doesn't say which language it uses)
    },
}

WARMUP_SCHEDULES = ("default", "none", "boot", "twice_monthly", "weekly", "twice_weekly", "daily")
SECONDS_LIMITS = {"movie": (0, 180), "tv": (0, 180), "audio": (0, 60)}  # per library, by its kind; 0: one record
PREFETCH_FIELDS = {"start": ("default", "off", "next", "rest", "whole", "next_group", "all_groups", "library"),
                   "end": ("default", "none", "next", "rest"),
                   "end_at": ("80", "90")}

# What each setting accepts. Every change — from the web UI, the API or MQTT — goes
# through _coerce(), so these are the only rules. Numbers are whole numbers in the same
# ranges the web UI offers; dropdowns accept only their own choices.
LIMITS: dict[tuple[str, str], tuple] = {}   # (a number setting's min and max: settings.toml's, filled in below)
AUTO = -1  # a cooldown worked out from what's been measured (cachelog.CacheLog.auto_cooldown)
COOLDOWN_RAM = (AUTO, 0, 10, 30, 60, 120, 180, 240, 360, 720)                    # minutes
COOLDOWN_L2ARC = (AUTO, 0, 10, 60, 180, 360, 720, 1440, 2880, 4320, 10080)
CHOICES: dict[tuple[str, str], tuple] = {   # (a choice setting's values: settings.toml's, filled in below, and these)
    ("mqtt", "language"): tuple(CODES),   # (choices_from "languages": the languages the app is translated into)
}
# Each setting settings.toml says, by its section and key in settings.json: its id there, and its default, limits and
# choices put where the rest of this module looks for them. settings.toml names only keys the app keeps.
SETTING_IDS: dict[tuple[str, str], str] = {}
for _id, _setting in CATALOG.settings.items():
    if _setting.get("each"):  # (one for each member of a set — an added media server's: kept under the member, held by _server())
        continue
    _section, _key = CATALOG.where_saved(_id)[1]
    if _key not in DEFAULTS.get(_section, {}):
        raise settingslib.SettingsError(f"settings.toml: [settings.{_id}] is saved at {_section}.{_key}, which isn't a setting in DEFAULTS")
    SETTING_IDS[(_section, _key)] = _id
    if "default" in _setting:
        DEFAULTS[_section][_key] = _setting["default"]
    if "min" in _setting:
        LIMITS[(_section, _key)] = (_setting["min"], _setting["max"])
    if "choices" in _setting:
        CHOICES[(_section, _key)] = tuple(c[0] for c in _setting["choices"])
_left = [f"{sec}.{k}" for sec, values in DEFAULTS.items() if isinstance(values, dict) for k, v in values.items() if v is CATALOGUED]
if _left:
    raise settingslib.SettingsError(f"settings.toml says no default for {', '.join(_left)}, which DEFAULTS takes from it")


def public_defaults() -> dict:
    """Every setting's default that's a plain value (no lists or maps), but secrets: for the
    page's ↺ "back to default" buttons."""
    return {sec: {k: v for k, v in vals.items() if isinstance(v, (str, int, float)) and not SECRET_KEY(k)}
            for sec, vals in DEFAULTS.items() if isinstance(vals, dict)}


def SECRET_KEY(key: str) -> bool:  # noqa: N802 (a predicate used like a constant)
    """Whether a setting's key is a secret."""
    return any(w in key for w in ("token", "password", "api_key", "secret"))


MAX_ITEMS = 500  # entries in a list/map setting (libraries, mappings, datasets)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_ISO_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?")
_LIB_KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
_HOST = re.compile(r"[A-Za-z0-9._:\[\]-]{1,253}")


class SettingsError(ValueError):
    """A setting that isn't valid."""


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


PLEX_DEFAULT_PORT = 32400


def normalize_url(section: str, value: str) -> str:
    """Fill in what people usually leave out.

    Plex: ``192.168.1.10`` -> ``https://192.168.1.10:32400`` (its token needs https; port added unless https was typed).
    TrueNAS: ``192.168.1.10`` -> ``https://192.168.1.10`` (API keys need https). An added media server (servers):
    ``192.168.1.10:8096`` -> ``https://192.168.1.10:8096`` (its key needs https; the port is yours to give, each kind has its own).
    The other Dionysus (peer): ``192.168.1.20`` -> ``http://192.168.1.20:8642``. Syncthing: ``192.168.1.10`` -> ``http://192.168.1.10:8384``.
    """
    value = value.strip().rstrip("/")
    if not value:
        return ""
    bare = not re.match(r"^https?://", value, re.I)
    if bare:
        value = ("https://" if section in ("truenas", "plex", "plex2", "servers") else "http://") + value
    if (bare and section in ("plex", "plex2")) or (section in ("plex", "plex2", "peer", "syncthing") and value.lower().startswith("http://")):
        # (an https:// address is usually a reverse proxy on 443, so leave it alone)
        scheme, rest = value.split("://", 1)
        hostport = rest.split("/", 1)[0]
        has_port = re.search(r":\d+$", hostport) and not hostport.endswith("]")
        if not has_port:
            value = f"{scheme}://{hostport}:{8642 if section == 'peer' else 8384 if section == 'syncthing' else PLEX_DEFAULT_PORT}" + (rest[len(hostport):] if "/" in rest else "")
    return value


def _text(section: str, key: str, value, max_len: int = 255, spaces: bool = True) -> str:
    """A string: no control characters, a sensible length, optionally no spaces."""
    if not isinstance(value, str):
        raise SettingsError(M("{setting} must be text", setting=f"{section}.{key}"))
    if len(value) > max_len or _CONTROL.search(value) or (not spaces and any(c.isspace() for c in value)):
        raise SettingsError(M("{setting} isn’t valid", setting=f"{section}.{key}"))
    return value


def _path(section: str, key: str, value) -> str:
    """A folder path: absolute, no '..' parts."""
    value = _text(section, key, value, 1024).rstrip("/") or "/"
    if not value.startswith("/") or ".." in value.split("/"):
        raise SettingsError(M("{setting}: folder paths must start with / (and can’t use ..)", setting=f"{section}.{key}"))
    return value


def _url(section: str, value) -> str:
    value = normalize_url(section, _text(section, "url", value, 255, spaces=False))
    if not value:
        return ""
    try:
        u = urllib.parse.urlsplit(value)  # (Python 3.16's checks the port itself)
        _ = u.port  # raises on a bad port
    except ValueError:
        raise SettingsError(M("{setting} has a bad port", setting=f"{section}.url")) from None
    if u.scheme not in ("http", "https") or not u.hostname or "@" in u.netloc or u.query or u.fragment:
        raise SettingsError(M("{setting} must be an address like 192.168.1.10 or http://nas.local:32400", setting=f"{section}.url"))
    return value


def _coerce(section: str, key: str, value, current):
    """Check an incoming value strictly against what the setting accepts, and return it."""
    if section == "themes":
        from .themes import ThemeError, coerce
        try:
            return coerce(key, value, current)
        except ThemeError as e:
            raise SettingsError(e.args[0]) from None
    if section == "tools":
        return _tools(key, value)
    where = f"{section}.{key}"
    if (section, key) in CHOICES:
        choices = CHOICES[(section, key)]
        if isinstance(choices[0], int):
            # Numbers may arrive as 10 or "10" (a form field); nothing else
            if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).removeprefix("-").isdigit():
                raise SettingsError(M("{setting} must be one of {choices}", setting=where, choices=", ".join(map(str, choices))))
            value = int(value)
        if value not in choices:
            raise SettingsError(M("{setting} must be one of {choices}", setting=where, choices=", ".join(map(str, choices))))
        return value
    if isinstance(current, bool):
        if not isinstance(value, bool):
            raise SettingsError(M("{setting} must be true or false", setting=where))
        return value
    if isinstance(current, int):
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                or value != int(value)):
            raise SettingsError(M("{setting} must be a whole number", setting=where))
        lo, hi = LIMITS[(section, key)]
        if not lo <= value <= hi:
            raise SettingsError(M("{setting} must be between {min} and {max}", setting=where, min=str(lo), max=str(hi)))
        return int(value)
    if key == "time":
        if not isinstance(value, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
            raise SettingsError(M("time must look like 03:00"))
        return value
    if key == "url":
        return _url(section, value)
    if (section, key) in (("plex", "token"), ("truenas", "api_key"), ("syncthing", "api_key"), ("plex2", "account_token")):
        return _text(section, key, value, 255, spaces=False)
    if (section, key) == ("tls", "pins"):  # each service's pinned certificate (tlspin.py): a SHA-256, or "" to forget it
        return _pins(value)
    if (section, key) == ("syncthing", "folders"):  # per library: the Syncthing folder chosen for it by hand
        if not isinstance(value, dict) or len(value) > MAX_ITEMS or any(not isinstance(v, dict) or not _LIB_KEY.fullmatch(str(k)) for k, v in value.items()):
            raise SettingsError(M("{setting} must map each library to its Syncthing folder", setting="syncthing.folders"))
        return {str(k): {"folder": _text(section, "folder", str(v.get("folder") or ""), 200, spaces=False)} for k, v in value.items() if v.get("folder")}
    if (section, key) in (("plex2", "servers"), ("peer", "servers")):
        return _servers(section, value, current)
    if (section, key) == ("library_health", "subtitle_language"):
        if not isinstance(value, str) or not re.fullmatch(r"[a-z]{2,3}", value.strip().lower()):
            raise SettingsError(M("library_health.subtitle_language must be a two- or three-letter language code"))
        return value.strip().lower()
    if (section, key) == ("library_health", "checks"):
        return _health_checks(value)
    if (section, key) == ("plex2", "libraries"):
        return _mirror_libraries(value)
    if (section, key) == ("mqtt", "host"):
        value = _text(section, key, value, 253).strip()
        if value and not _HOST.fullmatch(value):
            raise SettingsError(M("mqtt.host must be an IP address or host name"))
        return value
    if (section, key) == ("mqtt", "username"):
        return _text(section, key, value, 128)
    if (section, key) == ("mqtt", "password"):
        return _text(section, key, value, 256)
    if key == "hdd_measured_at":
        if value is not None and not (isinstance(value, str) and _ISO_TIME.fullmatch(value)):
            raise SettingsError(M("general.hdd_measured_at must be a date and time"))
        return value
    if key == "excluded_libraries":
        if not isinstance(value, list) or len(value) > MAX_ITEMS:
            raise SettingsError(M("excluded_libraries must be a list"))
        return [_text(section, key, x, 200) for x in value]
    if key in ("base_topic", "discovery_prefix"):
        value = _text(section, key, value, 100).strip().strip("/")
        if not re.fullmatch(r"[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-]+)*", value):
            raise SettingsError(M("{setting} may only use letters, numbers, - _ and /", setting=key))
        return value
    if (section, key) == ("warmup", "libraries"):
        return _warmup_libraries(value)
    if (section, key) == ("optimizer", "libraries"):
        return _optimizer_libraries(value)
    if key == "libraries":
        return _prefetch_libraries(value)
    if key == "disk_speeds":
        return _disk_speeds(section, key, value)
    if key == "path_map":
        return _path_map(section, key, value)
    raise SettingsError(M("{setting} can’t be changed", setting=where))  # anything not covered above


def _health_checks(value):
    """Library health's switches: each check's id, a tool's chip (tool_<name>) or a check page's (page_<page>), on or
    off. An id of a check that was renamed or retired is dropped, not refused — else every later save of the switches
    would fail on it."""
    from .libhealth import CHECKS
    ids = {c["id"] for cat in CHECKS.values() for c in cat}
    if not isinstance(value, dict) or any(not isinstance(v, bool) for v in value.values()):
        raise SettingsError(M("library_health.checks must set each check’s id to true or false"))
    return {str(k): v for k, v in value.items() if k in ids or re.fullmatch(r"(tool|page)_[a-z_]+", str(k))}


def _tools(key: str, value):
    """A tool's options for each library (or “*”): true, false or a choice."""
    if not isinstance(value, dict) or any(not isinstance(k, str) or not isinstance(v, dict) for k, v in value.items()):
        raise SettingsError(M("tools.{tool} must map each library (or “*”) to its options", tool=key))
    out = {}
    for lib, opts in value.items():
        if any(not isinstance(o, str) or not isinstance(v, (bool, str)) or (isinstance(v, str) and len(v) > 40) for o, v in opts.items()):
            raise SettingsError(M("tools.{tool}: each option is true, false or a choice", tool=key))
        if opts:
            out[str(lib)] = dict(opts)
    return out


def _pins(value):
    """Each service's pinned certificate (tlspin.py): a SHA-256, or "" to forget it."""
    if not isinstance(value, dict) or len(value) > MAX_ITEMS:
        raise SettingsError(M("tls.pins must map each service to its certificate’s SHA-256"))
    out = {}
    for k, v in value.items():
        if not re.fullmatch(r"[a-z0-9_.-]{1,80}(:[A-Za-z0-9_-]{1,64})?", str(k)) or not (v == "" or (isinstance(v, str) and re.fullmatch(r"[0-9a-fA-F]{64}", v))):
            raise SettingsError(M("tls.pins must map each service to its certificate’s SHA-256"))
        if v:
            out[str(k)] = v.lower()
    return out


def _servers(section: str, value, current):
    """The mirrored servers by machine id: as reached (name, url, token, relay: through Plex's relay only), or the
    Dionysus's address at each one's site."""
    if not isinstance(value, dict) or len(value) > MAX_ITEMS or any(not isinstance(v, dict) or not _LIB_KEY.fullmatch(str(k)) for k, v in value.items()):
        raise SettingsError(M("{setting} must map each server’s id to its settings", setting=f"{section}.servers"))
    out = {}
    for k, v in value.items():
        url = _url(section, str(v.get("url") or "")) if v.get("url") else ""
        token = str(v.get("token") or "")
        if token == SECRET_MASK:  # (the page sends the mask back: the token kept)
            token = str(((current or {}).get(str(k)) or {}).get("token") or "")
        direct = str(v.get("direct") or "").strip().lower()  # the server's own *.plex.direct name (plex2.remember): what its certificate is verified against
        if direct and not (len(direct) <= 253 and direct.endswith(".plex.direct") and re.fullmatch(r"[a-z0-9.-]+", direct)):
            direct = ""
        out[str(k)] = {"url": url} if section == "peer" else {"name": _text(section, "name", str(v.get("name") or ""), 200), "url": url,
                                                             "token": _text(section, "token", token, 255, spaces=False), "relay": bool(v.get("relay")),
                                                             "direct": direct}
    return out


def _mirror_libraries(value):
    """This server's library keys (or “*”), each one's state: unset, none, or mirrored to a library of a server there."""
    if not isinstance(value, dict) or len(value) > MAX_ITEMS:
        raise SettingsError(M("plex2.libraries must map this server’s library keys (or “*”) to each one’s state"))
    out = {}
    for k, v in value.items():
        if not (k == "*" or _LIB_KEY.fullmatch(str(k))):
            raise SettingsError(M("plex2.libraries must map this server’s library keys (or “*”) to each one’s state"))
        if v is None:
            continue
        if (not isinstance(v, dict) or v.get("state") not in ("unset", "none", "mirror")
                or not (v.get("key", "") == "" or (isinstance(v.get("key"), str) and _LIB_KEY.fullmatch(v["key"])))
                or not (v.get("server", "") == "" or (isinstance(v.get("server"), str) and _LIB_KEY.fullmatch(v["server"])))):
            raise SettingsError(M("plex2.libraries: each library’s state is “unset”, “none” or “mirror”, with the mirror’s server and the key of its library there (or none)"))
        mirror = v["state"] == "mirror"
        out[str(k)] = {"state": v["state"], "server": str(v.get("server") or "") if mirror else "", "key": str(v.get("key") or "") if mirror else ""}
    return out


def _warmup_libraries(value):
    """Each library's warm-up choices (or “*”'s): its schedule and seconds."""
    if not isinstance(value, dict) or len(value) > MAX_ITEMS:
        raise SettingsError(M("warmup.libraries must be an object"))
    out = {}
    for lib, choice in value.items():
        if not (_LIB_KEY.fullmatch(str(lib)) or lib == "*"):
            raise SettingsError(M("unknown library: {key}", key=str(lib)))
        if choice is None:
            continue
        if not isinstance(choice, dict) or any(k not in ("schedule", "seconds") for k in choice):
            raise SettingsError(M("each library’s warm-up choices must be an object"))
        if "schedule" in choice and choice["schedule"] not in WARMUP_SCHEDULES:
            raise SettingsError(M("unknown warm-up schedule: {mode}", mode=str(choice["schedule"])))
        secs = choice.get("seconds")
        if secs is not None and (isinstance(secs, bool) or not isinstance(secs, (int, float)) or not math.isfinite(secs)
                                 or secs != int(secs) or not 0 <= secs <= 180):
            raise SettingsError(M("{setting} must be between {min} and {max}", setting="seconds", min="0", max="180"))
        row = {k: v for k, v in choice.items() if not (k == "schedule" and v == "default") and v is not None}
        if "seconds" in row:
            row["seconds"] = int(row["seconds"])
        if row:
            out[str(lib)] = row
    return out


def _optimizer_libraries(value):
    """Each library's optimizer choices: sync, mkv, images and tags."""
    if not isinstance(value, dict) or len(value) > MAX_ITEMS:
        raise SettingsError(M("optimizer.libraries must be an object"))
    out = {}
    for lib, choice in value.items():
        if not _LIB_KEY.fullmatch(str(lib)):
            raise SettingsError(M("unknown library: {key}", key=str(lib)))
        if choice is None:
            continue
        if (not isinstance(choice, dict) or any(k not in ("sync", "mkv", "images", "tags") for k in choice)
                or choice.get("images", "unmatched") not in ("unmatched", "compress", "remove", "plex")
                or choice.get("tags", "keep") not in ("keep", "excessive", "strip")
                or any(not isinstance(choice[k], bool) for k in ("sync", "mkv") if k in choice)):
            raise SettingsError(M("each library’s optimizer choices must be {\"sync\": true/false, \"mkv\": true/false, "
                                  "\"images\": \"unmatched\", \"remove\", \"compress\" or \"plex\", \"tags\": \"keep\", \"excessive\" or \"strip\"}"))
        if choice:
            out[str(lib)] = dict(choice)
    return out


def _prefetch_libraries(value):
    """Each library's prefetch choices (or “*”'s); null puts a library back to its defaults."""
    if not isinstance(value, dict) or len(value) > MAX_ITEMS:
        raise SettingsError(M("nextepisode.libraries must be an object"))
    out = {}
    for lib, choice in value.items():
        if not (_LIB_KEY.fullmatch(str(lib)) or lib == "*"):
            raise SettingsError(M("unknown library: {key}", key=str(lib)))
        if choice is None:
            continue  # null puts a library back to its defaults
        if not isinstance(choice, dict) or any(k not in PREFETCH_FIELDS for k in choice):
            raise SettingsError(M("each library’s prefetch choices must be an object"))
        for k, v in choice.items():
            if v not in PREFETCH_FIELDS[k]:
                raise SettingsError(M("unknown prefetch choice: {mode}", mode=str(v)))
        out[str(lib)] = {k: v for k, v in choice.items() if not (k != "end_at" and v == "default")}
    return out


def _disk_speeds(section: str, key: str, value):
    """Each dataset's measured speed (MB/s) and when; null removes a measurement."""
    if not isinstance(value, dict) or len(value) > MAX_ITEMS:
        raise SettingsError(M("disk_speeds must be an object"))
    out = {}
    for name, row in value.items():
        _text(section, key, name, 255)
        if row is None:
            continue  # null removes a dataset's measurement
        if not isinstance(row, dict):
            raise SettingsError(M("disk speed must be an object"))
        mb, at = row.get("mb_s"), row.get("measured_at")
        if isinstance(mb, bool) or not isinstance(mb, (int, float)) or not (math.isfinite(mb) and 10 <= mb <= 20000):
            raise SettingsError(M("disk speed must be between 10 and 20000 MB/s"))
        if at is not None and not (isinstance(at, str) and _ISO_TIME.fullmatch(at)):
            raise SettingsError(M("disk speed measured_at must be a date and time"))
        out[name] = {"mb_s": int(mb), "measured_at": at}
    return out


_SERVER_ID = re.compile(r"plex|s[1-9][0-9]{0,3}")   # (servers.MAIN, or an added server's id: servers._KEY)


def _path_map(section: str, key: str, value):
    """The media mappings: a media server's path to each folder and the path to it here (a row without both is being
    removed), and the server the row is for (its id: "plex", "s1"…; a row without one, from before, counts for every
    server until it's moved to one: App.move_folder_rows)."""
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise SettingsError(M("path_map must be a list"))
    rows = []
    for row in value:
        if not isinstance(row, dict):
            raise SettingsError(M("each media mapping must be an object"))
        plex, local = row.get("plex") or "", row.get("local") or ""
        if plex and local:  # a row without both is a mapping being removed
            # Plex's side is only matched as text (Plex may even run on Windows); ours must be a real path here
            out = {"plex": _text(section, key, plex, 1024).rstrip("/") or "/", "local": _path(section, key, local)}
            server = row.get("server")
            if server is not None:
                if not (isinstance(server, str) and _SERVER_ID.fullmatch(server)):
                    raise SettingsError(M("a media mapping’s server must be a server’s id"))
                out["server"] = server
            rows.append(out)
    return rows


# A saved secret goes only to the host it was saved for. Each keyed service: its address setting, its secret, and its
# pin's name in tls.pins (a mirror's: plex2.servers[id] and "plex2:<id>", handled apart).
SECRET_HOMES = (("plex", "url", "token"), ("truenas", "url", "api_key"), ("syncthing", "url", "api_key"), ("mqtt", "host", "password"))


def _host_of(section: str, key: str, value: str) -> str:
    """The host a service's address names, lowercased (an mqtt host as it is; a URL's hostname): "" for none."""
    if not value:
        return ""
    if key == "host":
        return value.strip("[]").lower()
    return (urllib.parse.urlsplit(value).hostname or "").lower()


def _keep_secrets_home(old: dict, new: dict, patch: dict) -> list[str]:
    """A service moved to another host (its address's host changed, from blank too) loses its saved secret and its pin,
    unless the patch gives the secret itself (a sign-in, a key typed with the address, Plex's listing of a mirror: not
    the page's mask): nothing saved is sent to a host the user hasn't given a secret for (F-1-2026-035, 036). The same
    host with another scheme or port keeps them. ``new`` is changed in place; the services moved are returned."""
    def given(sec: str, key: str, sid: str = "") -> bool:
        values = (patch.get(sec) or {})
        if sid:
            values = ((values.get("servers") or {}).get(sid) or {}) if isinstance(values.get("servers"), dict) else {}
        v = values.get(key) if isinstance(values, dict) else None
        return bool(v) and v != SECRET_MASK
    moved = []
    for sec, addr, secret in SECRET_HOMES:
        if _host_of(sec, addr, new[sec][addr]) == _host_of(sec, addr, old[sec][addr]) or not old[sec][secret]:
            continue
        if given(sec, secret):
            continue
        new[sec][secret] = ""
        new["tls"]["pins"].pop(sec, None)
        moved.append(sec)
    svs, before = new["plex2"]["servers"], old["plex2"]["servers"]
    for sid, sv in svs.items():
        was = before.get(sid) or {}
        if not was.get("token") or _host_of("plex2", "url", sv.get("url") or "") == _host_of("plex2", "url", was.get("url") or ""):
            continue
        if given("plex2", "token", sid):
            continue
        sv["token"] = ""
        new["tls"]["pins"].pop(f"plex2:{sid}", None)
        moved.append(f"plex2:{sid}")
    for sid, sv in new["servers"].items():  # (an added media server: the same rule, its pin "server:<id>")
        was = old["servers"].get(sid) or {}
        v = (patch.get("servers") or {}).get(sid)
        if sv.get("plain_http") and _host_of("servers", "url", sv.get("url") or "") != _host_of("servers", "url", was.get("url") or "") \
                and not (isinstance(v, dict) and v.get("plain_http") is True):
            sv["plain_http"] = False   # (its key over plain http was said for the host it had: asked again for another)
        if not was.get("api_key") or _host_of("servers", "url", sv.get("url") or "") == _host_of("servers", "url", was.get("url") or ""):
            continue
        v = (patch.get("servers") or {}).get(sid)
        if isinstance(v, dict) and v.get("api_key") and v["api_key"] != SECRET_MASK:
            continue
        sv["api_key"] = ""
        new["tls"]["pins"].pop(f"server:{sid}", None)
        moved.append(f"server:{sid}")
    return moved


SERVER_KINDS = ("plex", "jellyfin", "emby", "audiobookshelf")   # (mediaserver.KINDS: the kinds of media server there are)
MAX_SERVERS = 12
SERVER_ID = re.compile(r"s[1-9][0-9]{0,3}")
SERVER_FIELDS = {"kind": "", "name": "", "url": "", "api_key": "", "verify_tls": False, "plain_http": False}
BACKUP_FIELDS = {"backup_before_apply": False, "backups_keep": 50, "backups_days": 30}  # (a kind with backups of its own, BACKUPS: Sync Audiobooks' backup before Apply, serverbackups.py)
PROVIDER_FIELDS = {"match_provider": False}  # (a kind whose Match tab can be given Dionysus's providers, metadata_search: bookmatch.py)


def _server(sid: str, value, current: dict | None) -> dict:
    """An added media server's settings held to the rules: ``value`` (all of them, or only those changed) over what it
    has now (``current``; None for a new one, which says its kind). Its kind is said once, when it's added."""
    if not SERVER_ID.fullmatch(str(sid)) or not isinstance(value, dict) or any(k not in SERVER_FIELDS and k not in BACKUP_FIELDS and k not in PROVIDER_FIELDS and not k.endswith("_set") for k in value):
        raise SettingsError(M("{setting} must map each server’s id to its settings", setting="servers"))
    out = dict(SERVER_FIELDS, **(current or {}))
    kind = value.get("kind", out["kind"])
    if kind not in SERVER_KINDS or (current and kind != current.get("kind")):
        raise SettingsError(M("{setting} isn’t valid", setting=f"servers.{sid}.kind"))
    out["kind"] = kind
    if "name" in value:
        out["name"] = _text("servers", "name", value["name"] or "", 60).strip()
    if "url" in value:
        out["url"] = _url("servers", value["url"] or "")
    if "api_key" in value and value["api_key"] != SECRET_MASK:
        out["api_key"] = _text("servers", "api_key", value["api_key"] or "", 255, spaces=False)
    if "verify_tls" in value:
        if not isinstance(value["verify_tls"], bool):
            raise SettingsError(M("{setting} must be on or off", setting=f"servers.{sid}.verify_tls"))
        out["verify_tls"] = value["verify_tls"]
    if "plain_http" in value:   # (its key over plain http on the home network: only a kind with no https of its own, restserver.py)
        from . import mediaserver
        if not isinstance(value["plain_http"], bool) or (value["plain_http"] and not getattr(mediaserver.kind(kind), "plain_http_ok", False)):
            raise SettingsError(M("{setting} isn’t valid", setting=f"servers.{sid}.plain_http"))
        out["plain_http"] = value["plain_http"]
    extra: dict[str, bool | int] = {}
    if "backup_before_apply" in value:
        if not isinstance(value["backup_before_apply"], bool):
            raise SettingsError(M("{setting} must be true or false", setting=f"servers.{sid}.backup_before_apply"))
        extra["backup_before_apply"] = value["backup_before_apply"]
    for k, lo, hi in (("backups_keep", 1, 500), ("backups_days", 1, 365)):
        if k not in value:
            continue
        n = value[k]
        if isinstance(n, bool) or not isinstance(n, int):
            raise SettingsError(M("{setting} must be a whole number", setting=f"servers.{sid}.{k}"))
        if not lo <= n <= hi:
            raise SettingsError(M("{setting} must be between {min} and {max}", setting=f"servers.{sid}.{k}", min=str(lo), max=str(hi)))
        extra[k] = n
    if "match_provider" in value:
        if not isinstance(value["match_provider"], bool):
            raise SettingsError(M("{setting} must be true or false", setting=f"servers.{sid}.match_provider"))
        extra["match_provider"] = value["match_provider"]
    from . import mediaserver
    whole: dict = dict(out)
    if mediaserver.BACKUPS in getattr(mediaserver.kind(kind), "capabilities", ()):  # (a kind with backups of its own alone: their settings)
        whole = {**BACKUP_FIELDS, **whole, **extra}
    else:
        for k in BACKUP_FIELDS:
            whole.pop(k, None)
    if getattr(mediaserver.kind(kind), "metadata_search", False):  # (a kind with a Match tab to give providers to alone: its switch)
        whole = {**PROVIDER_FIELDS, **whole, **{k: v for k, v in extra.items() if k in PROVIDER_FIELDS}}
    else:
        for k in PROVIDER_FIELDS:
            whole.pop(k, None)
    return whole


class _Saved:
    """settings.json's values, as the settings library reads them: the Settings' own, as they stand. Read only: a change
    is made through Settings.update(), which holds it to the rules."""

    name = "settings.json"

    def __init__(self, settings: Settings):
        self._settings = settings

    def read(self) -> dict:
        """The values as they're kept."""
        return self._settings._data

    def write(self, parts: list[str], value) -> None:
        """Refused: a setting is changed with Settings.update()."""
        raise settingslib.SettingsError(f"{'.'.join(parts)}: changed with Settings.update(), never written here")


class Settings:
    """Thread-safe settings store backed by ``<config_dir>/settings.json``."""

    def __init__(self, config_dir: str):
        """The settings in ``config_dir``, read from settings.json."""
        self.dir = config_dir
        self.path = os.path.join(config_dir, "settings.json")
        self._lock = threading.RLock()
        # bumped by every change: what's worked out from the settings (Library Health's checks and
        # estimates, kept a little while) is worked out again, never kept past a change
        self.rev = 0
        self.moved: list[str] = []  # (the last update's: the services whose secret it cleared, moved to another host)
        # whether an address is this machine, where a key may go over plain http (the App's: loopback, or the TrueNAS host
        # its container runs on — App.on_this_machine; read from what's kept, never asked of anything while a lock is held)
        self.this_machine: Callable[[str], bool] = tlspin.on_this_machine
        # settings.toml's settings, each read by its id from what's saved here (value_of): its "settings" file is this
        # one's values as they stand, which only update() changes
        self._catalog = settingslib.load(SETTINGS_FILE)
        self._catalog.store("settings", _Saved(self))
        self._answer()
        os.makedirs(config_dir, exist_ok=True)
        self._data = self._load()
        changed = False
        for sec, values in DEFAULTS.items():
            if sec == "servers":  # (its keys are the servers added, not settings: each held to _server() instead)
                kept = {}
                for sid, sv in (self._data.get(sec) or {}).items():
                    try:
                        kept[sid] = _server(sid, {k: v for k, v in sv.items() if k in SERVER_FIELDS or k in BACKUP_FIELDS or k in PROVIDER_FIELDS} if isinstance(sv, dict) else sv, None)
                    except SettingsError:
                        pass
                changed = changed or kept != self._data.get(sec)
                self._data[sec] = kept
                continue
            for key in [k for k in self._data.get(sec, {}) if k not in values]:
                del self._data[sec][key]  # settings retired in a later version
                changed = True
        # Retired choices from earlier versions fall back to the default.
        for (sec, key), allowed in CHOICES.items():
            if self._data[sec][key] not in allowed:
                self._data[sec][key] = DEFAULTS[sec][key]
                changed = True
        if not self._data["general"]["client_id"]:
            self._data["general"]["client_id"] = str(uuid.uuid4())
            changed = True
        # First-run seeding from environment variables (handy for compose files).
        for env, (sec, key) in {
            "PLEX_URL": ("plex", "url"),
            "PLEX_TOKEN": ("plex", "token"),
            "TRUENAS_URL": ("truenas", "url"),
            "TRUENAS_API_KEY": ("truenas", "api_key"),
            "SYNCTHING_URL": ("syncthing", "url"),
            "SYNCTHING_API_KEY": ("syncthing", "api_key"),
        }.items():
            if os.environ.get(env) and not self._data[sec][key]:
                self._data[sec][key] = _coerce(sec, key, os.environ[env], "")
                changed = True
        if changed or not os.path.exists(self.path):
            self._save()

    def _load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as fh:
                saved = json.load(fh)
            return _merge(DEFAULTS, saved)
        except FileNotFoundError:
            return copy.deepcopy(DEFAULTS)
        except (OSError, ValueError):
            # Keep the broken file for the user and start from defaults.
            try:
                os.replace(self.path, self.path + ".broken")
            except OSError:
                pass
            return copy.deepcopy(DEFAULTS)

    def _save(self) -> None:
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self._data, fh, indent=2, sort_keys=True)
        os.replace(tmp, self.path)

    def get(self) -> dict:
        """A copy of every setting."""
        with self._lock:
            return copy.deepcopy(self._data)

    def _answer(self) -> None:
        """What settings.toml asks the app for, answered from these settings as they stand: a value that's none until
        it's given (unset), the themes there are and the languages the app speaks (choices_from), and whether Plex's and
        Syncthing's addresses are https:// (shown_when: only then is verifying their certificate offered), and whether L2ARC
        pacing is a share of disk time (pacing_by_share: automatic pacing off)."""
        from .i18n import LANGUAGES
        from .themes import everything

        def https(section: str):
            return lambda member: str(self._data[section].get("url") or "").lower().startswith("https://")
        self._catalog.answer("unset", lambda member: None)
        self._catalog.answer("themes", lambda member: [[t["id"], t.get("name") or t["id"]] for t in everything(self._data["themes"].get("custom"))])
        self._catalog.answer("languages", lambda member: [[code, name] for code, name in LANGUAGES])
        self._catalog.answer("plex_https", https("plex"))
        self._catalog.answer("server_https", lambda member: str((self._data["servers"].get(str(member[-1] if isinstance(member, (list, tuple)) and member else member)) or {}).get("url") or "").lower().startswith("https://"))
        self._catalog.answer("server_plain_http", self._plain_http_offered)
        self._catalog.answer("server_backups", self._backups_offered)
        self._catalog.answer("server_match_provider", self._providers_offered)
        self._catalog.answer("servers", lambda member: [{"id": sid, "name": sv.get("name") or sid} for sid, sv in self._data["servers"].items()])
        self._catalog.answer("syncthing_https", https("syncthing"))
        # (automatic pacing off; the page also falls back to it while it can't read how fast ZFS fills the L2ARC)
        self._catalog.answer("pacing_by_share", lambda member: not self._data["warmup"].get("pacing_auto"))

    def _backups_offered(self, member) -> bool:
        """Whether a server's backup before Sync Audiobooks' Apply is offered: its kind makes backups of its own (BACKUPS)."""
        from . import mediaserver
        sv = self._data["servers"].get(str(member[-1] if isinstance(member, (list, tuple)) and member else member)) or {}
        return mediaserver.BACKUPS in getattr(mediaserver.kind(sv.get("kind") or ""), "capabilities", ())

    def _providers_offered(self, member) -> bool:
        """Whether a server's "Better matches" is offered: its kind's Match tab can be given Dionysus's providers
        (metadata_search: bookmatch.py)."""
        from . import mediaserver
        sv = self._data["servers"].get(str(member[-1] if isinstance(member, (list, tuple)) and member else member)) or {}
        return bool(getattr(mediaserver.kind(sv.get("kind") or ""), "metadata_search", False))

    def _plain_http_offered(self, member) -> bool:
        """Whether a server's "Send the key over plain http" is offered: its kind has no https of its own (plain_http_ok)
        and its address is a plain http one on the home network (restserver.home_network), not this machine's."""
        from . import mediaserver
        from .restserver import home_network
        sv = self._data["servers"].get(str(member[-1] if isinstance(member, (list, tuple)) and member else member)) or {}
        url = str(sv.get("url") or "")
        return bool(getattr(mediaserver.kind(sv.get("kind") or ""), "plain_http_ok", False) and url.lower().startswith("http://")
                    and home_network(url) and not self.this_machine(url))

    def page(self) -> dict:
        """Every setting settings.toml says, as the page's drawer draws it (the library's page()): each definition with
        its info and where it's saved, and each setting as it stands now (of a secret, only whether one is set)."""
        with self._lock:
            return copy.deepcopy(self._catalog.page())

    def value_of(self, id_: str):
        """A setting's value by its id in settings.toml, read by the library from what's saved (its default where
        nothing is). settingslib.SettingsError for an id the file doesn't define."""
        with self._lock:
            return copy.deepcopy(self._catalog.value_of(id_))

    def section(self, name: str) -> dict:
        """A copy of one section's settings."""
        with self._lock:
            return copy.deepcopy(self._data[name])

    def public(self) -> dict:
        """Settings safe to send to the browser (secrets masked)."""
        data = self.get()
        for sec, key in SECRET_PATHS:
            data[sec][key + "_set"] = bool(data[sec][key])
            data[sec][key] = SECRET_MASK if data[sec][key] else ""
        data["plex2"]["account_token"] = SECRET_MASK if data["plex2"]["account_token"] else ""
        for sv in data["plex2"]["servers"].values():  # (each mirror's own token: never shown)
            sv["token"] = SECRET_MASK if sv.get("token") else ""
        for sv in data["servers"].values():  # (each added media server's key: never shown)
            sv["api_key_set"] = bool(sv.get("api_key"))
            sv["api_key"] = SECRET_MASK if sv.get("api_key") else ""
        return data

    def update(self, patch: object, *, api: bool = False) -> dict:
        """Apply a partial update like ``{"warmup": {"pacing_percent": 20}}``. ``api``: the request came from the web
        API (the page, or anyone who can reach it with the login off): the pins can't be set that way (F-1-2026-035), and
        a service moved to another host loses its saved secret and pin (``moved``: see ``_keep_secrets_home``)."""
        if not isinstance(patch, dict):
            raise SettingsError(M("settings update must be an object"))
        with self._lock:
            new = copy.deepcopy(self._data)
            for sec, values in patch.items():
                if sec not in DEFAULTS or not isinstance(values, dict):
                    raise SettingsError(M("unknown settings section: {section}", section=str(sec)))
                if sec == "servers":  # (the added media servers, by id: one that's there changed; added and removed by add_server, remove_server)
                    for sid, value in values.items():
                        if sid not in new[sec]:
                            raise SettingsError(M("unknown setting: {setting}", setting=f"servers.{sid}"))
                        new[sec][sid] = _server(sid, value, new[sec][sid])
                    continue
                if sec == "tls" and api:  # (app-written: Trust New Certificate is the one way to change a pin, F-1-2026-035)
                    raise SettingsError(M("tls.pins can’t be set here: trust a service’s new certificate from its card"))
                for key, value in values.items():
                    if key.endswith("_set") or key == "client_id":
                        continue
                    if key not in DEFAULTS[sec]:
                        raise SettingsError(M("unknown setting: {setting}", setting=f"{sec}.{key}"))
                    if ((sec, key) in SECRET_PATHS or (sec, key) == ("plex2", "account_token")) and value == SECRET_MASK:
                        continue
                    new[sec][key] = _coerce(sec, key, value, DEFAULTS[sec][key])
            if new["nowplaying"]["ram_percent"] + new["nextepisode"]["ram_percent"] > 100:
                raise SettingsError(M("Now Playing Cache and Prefetch limits together can’t be more than 100%"))
            for sec in ("plex", "truenas", "syncthing"):  # a key is never sent unverified: the pin stands until full verification does
                if not new[sec]["pin_tls"] and not new[sec]["verify_tls"]:
                    raise SettingsError(M("{section}: certificate pinning can only be turned off while full certificate verification is on", section=sec))
            self.moved = _keep_secrets_home(self._data, new, patch)
            if new != self._data:
                self.rev += 1
            self._data = new
            self._save()
            return copy.deepcopy(self._data)

    def export(self) -> dict:
        """The settings to export, their secrets blanked."""
        data = self.get()
        for sec, key in SECRET_PATHS:
            data[sec][key] = ""
        data["general"]["client_id"] = ""
        data["plex2"]["account_token"] = ""
        for sv in data["plex2"]["servers"].values():
            sv["token"] = ""
        for sv in data["servers"].values():
            sv["api_key"] = ""
        return data

    def add_server(self, kind: str) -> str:
        """A media server of ``kind`` added beside the others, nothing known of it yet: its id ("s1", "s2"… — the first
        number no server here has), which its libraries' keys carry from then on."""
        with self._lock:
            if len(self._data["servers"]) >= MAX_SERVERS:
                raise SettingsError(M("No more than {n} media servers can be added.", n=MAX_SERVERS))
            n = 1
            while f"s{n}" in self._data["servers"]:
                n += 1
            sid = f"s{n}"
            new = copy.deepcopy(self._data)
            new["servers"][sid] = _server(sid, {"kind": kind}, None)
            new["tls"]["pins"].pop(f"server:{sid}", None)  # (a pin left by a server that had this id: never the new one's)
            self._data = new
            self.rev += 1
            self._save()
            return sid

    def remove_server(self, sid: str) -> dict:
        """A media server taken away, its key and its pin with it — one added, or the first Plex ("plex"): what it was
        (its settings)."""
        with self._lock:
            if sid == "plex":  # (the first Plex: its address, its token and its pin gone, its section as a new install has it)
                new = copy.deepcopy(self._data)
                was = dict(new["plex"], kind="plex")
                new["plex"].update(url="", token="")
                new["tls"]["pins"].pop("plex", None)
                self._data = new
                self.rev += 1
                self._save()
                return was
            if sid not in self._data["servers"]:
                raise SettingsError(M("unknown setting: {setting}", setting=f"servers.{sid}"))
            new = copy.deepcopy(self._data)
            was = new["servers"].pop(sid)
            new["tls"]["pins"].pop(f"server:{sid}", None)
            self._data = new
            self.rev += 1
            self._save()
            return was
