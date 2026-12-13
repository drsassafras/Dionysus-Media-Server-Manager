"""A live Syncthing for LiveSyncthingTests: Syncthing's newest pre-release when it's ahead of its newest release, else
that release, downloaded from GitHub and started with a home of its own on free ports — no discovery, no relays, no
default folder — so every call the app makes is tried on the Syncthing that's coming. Started by the tests themselves
(their class's set-up) when they're told to (SYNCTHING_LIVE=prerelease: callboard's Previews tells them, callboard.toml's
[future] image_env, and runs them on this machine, host_tests); its download and home are one temporary folder, gone
with it. A Syncthing that can't be downloaded is a skip (nothing is known of it); one that won't set up for the tests
is a failure, with what it said: the live run no longer fits the Syncthing that's coming.

    SYNCTHING_LIVE=prerelease callboard tool unittests --only LiveSyncthingTests
"""

import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import dev as dev  # noqa: E402 — (puts the callboard install on the path: dev/__init__.py)

from callboard import previewsimage  # noqa: E402 — the choice of a pre-release every GitHub project the Previews take has (pick_github)

SYNCTHING_RELEASES = "https://api.github.com/repos/syncthing/syncthing/releases?per_page=12"


def free_port() -> int:
    """A free port on localhost."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# what the live run asks of Syncthing's commands, each by its names over the versions, newest first: no port probing
# (v2.1 renamed --skip-port-probing), no default folder (gone in v2.1, which makes none), and no upgrade (a candidate
# release upgrades itself to a newer release at once and exits: the version under test is the one downloaded)
SYNCTHING_FLAGS = {"generate": (("--no-port-probing", "--skip-port-probing"), ("--no-default-folder",)),
                   "serve": (("--no-port-probing", "--skip-port-probing"), ("--no-upgrade",))}


def syncthing_flags(binary: str, command: str) -> list[str]:
    """The flags of SYNCTHING_FLAGS[command] that this Syncthing's ``command`` takes, by the names its --help lists: the
    newest it has of each, none of one it no longer has (a pre-release drops or renames them)."""
    try:
        got = subprocess.run([binary, command, "--help"], capture_output=True, text=True, errors="replace", timeout=30)
        listed = got.stdout + got.stderr
    except (OSError, subprocess.SubprocessError):
        listed = ""
    return [name for names in SYNCTHING_FLAGS[command]
            for name in [next((n for n in names if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", listed)), "")] if name]



@dataclass
class Live:
    """A Syncthing started for the tests: where its API answers, its key, its sync port, what it is, and how it's stopped."""
    url: str
    key: str
    sync_port: int
    version: str
    proc: subprocess.Popen
    scratch: str

    def stop(self) -> None:
        """Syncthing stopped (gone before its home is removed), its download and home gone."""
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        shutil.rmtree(self.scratch, ignore_errors=True)


def start() -> Live:
    """The Syncthing that's coming, downloaded and up (``Live``). unittest.SkipTest where it couldn't be downloaded or
    didn't come up (the network, GitHub: not the code's doing); AssertionError where it wouldn't set up for the tests."""
    scratch = tempfile.mkdtemp(prefix="syncthing-future-")
    try:
        return _start(scratch)
    except BaseException:
        shutil.rmtree(scratch, ignore_errors=True)
        raise


def _start(scratch: str) -> Live:
    system = "macos" if sys.platform == "darwin" else "linux"
    arch = {"x86_64": "amd64", "AMD64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
    try:
        with urllib.request.urlopen(SYNCTHING_RELEASES, timeout=30) as r:
            rels = json.load(r)
        listed = {x["tag_name"].lstrip("v"): x for x in rels if not x.get("draft")}

        def build(version: str) -> dict | None:   # (that release's archive for this machine)
            return next((a for a in listed[version]["assets"] if a["name"].startswith(f"syncthing-{system}-{arch}-") and a["name"].endswith((".tar.gz", ".zip"))), None)
        # (the channels' choice, as for every GitHub project the Previews take: its pre-release only when it's ahead of its release)
        pick = previewsimage.pick_github("Syncthing", rels, lambda v: v, lambda v: build(v) is not None)
        rel, asset = listed[pick.version], build(pick.version)
        if asset is None:
            raise ValueError(f"{listed[pick.version]['tag_name']} has no {system}-{arch} build")
        print(f"Syncthing {rel['tag_name']} ({pick.channel}: {pick.why}): {asset['name']}")
        d = tempfile.mkdtemp(prefix="download-", dir=scratch)  # (a download: a folder of its own, nothing else in it)
        archive = os.path.join(d, asset["name"])
        with urllib.request.urlopen(asset["browser_download_url"], timeout=120) as r, open(archive, "wb") as fh:
            shutil.copyfileobj(r, fh)
        if archive.endswith(".zip"):
            with zipfile.ZipFile(archive) as z:
                z.extractall(d)  # (zipfile keeps every member inside d)
        else:
            with tarfile.open(archive) as t:
                t.extractall(d, filter="data")
    except Exception as e:  # noqa: BLE001 — GitHub, the network: not the code's doing
        raise unittest.SkipTest(f"Syncthing couldn't be downloaded ({e}): run it again") from None
    binary = next((os.path.join(dp, f) for dp, _ds, fs in os.walk(d) for f in fs if f in ("syncthing", "syncthing.exe")), None)
    if not binary:
        raise unittest.SkipTest("the archive holds no syncthing binary")
    os.chmod(binary, 0o755)  # (the binary it runs: executable)
    home = tempfile.mkdtemp(prefix="home-", dir=scratch)
    cfg = os.path.join(home, "config.xml")
    # its key and config made, with the flags this version takes (syncthing_flags); one it won't make, or a config without
    # what's set below, is a failure with what Syncthing said: the live run no longer fits the Syncthing that's coming,
    # which needs a look (not a traceback)
    made = subprocess.run([binary, "generate", "--home", home, *syncthing_flags(binary, "generate")], capture_output=True, text=True, errors="replace")
    try:
        root = ET.parse(cfg).getroot() if made.returncode == 0 else None
    except (OSError, ET.ParseError):
        root = None
    gui, opts = (root.find("gui"), root.find("options")) if root is not None else (None, None)
    address, apikey = (gui.find("address"), gui.find("apikey")) if gui is not None else (None, None)
    if root is None or opts is None or address is None or apikey is None:
        said_there = (made.stdout + made.stderr).strip() or f"exit {made.returncode}, nothing said"
        raise AssertionError(f"Syncthing {rel['tag_name']} wouldn't set up for the live tests (syncthing generate: {said_there}). "
                             "The live run in tests/live_syncthing.py needs changing for it.")
    for folder in root.findall("folder"):   # (a default folder an older version made: none to sync)
        root.remove(folder)
    tree = ET.ElementTree(root)
    gui_port, sync_port = free_port(), free_port()
    address.text = f"127.0.0.1:{gui_port}"
    api_key = apikey.text
    for la in opts.findall("listenAddress"):
        opts.remove(la)
    ET.SubElement(opts, "listenAddress").text = f"tcp://127.0.0.1:{sync_port}"
    for tag, val in (("globalAnnounceEnabled", "false"), ("localAnnounceEnabled", "false"), ("relaysEnabled", "false"), ("natEnabled", "false"), ("urAccepted", "-1"), ("startBrowser", "false"), ("crashReportingEnabled", "false")):
        el = opts.find(tag)
        if el is None:
            el = ET.SubElement(opts, tag)
        el.text = val
    tree.write(cfg)
    proc = subprocess.Popen([binary, "serve", "--home", home, "--no-browser", "--no-restart", *syncthing_flags(binary, "serve")], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    live = Live(f"http://127.0.0.1:{gui_port}", api_key or "", sync_port, str(rel["tag_name"]), proc, scratch)
    deadline = time.time() + 60
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(live.url + "/rest/noauth/health", timeout=2) as r:
                if json.load(r).get("status") == "OK":
                    print(f"Syncthing up at {live.url}; the live tests against it:")
                    return live
        except Exception:  # noqa: BLE001
            time.sleep(1)
    live.stop()
    raise unittest.SkipTest("Syncthing didn't come up on its port")
