"""How to do something in other software (TrueNAS, Plex, Syncthing, Cloudflare, Tailscale, Home Assistant…): every such
instruction the app gives, in one place, each written for the versions of that software it applies to.

    howto.say("truenas.restart_failed", app="plex", why="…")    # the instruction, as an M, for the version here
    howto.seen("truenas", "TrueNAS-SCALE-25.10.1")               # the version read from the software itself

An instruction (GUIDES) is one or more texts, each under the first version of its software it's right for ("" for
any version: the steps haven't changed as far back as the app goes). The one said is the newest text whose version is at
or below the version this app has read from the software (seen); before every text's version, the oldest; with no
version read (software the app can't ask, or hasn't yet), the newest. It never fails and never says the version is
wrong: a version the texts don't name is quietly given the closest.

What's said beside it (``label``), so nobody has to look up their version to compare:
* "yours": the version read is one the instructions were checked against (SOFTWARE's ``verified``);
* "closest": it's read but isn't one checked: the checked version nearest below it (or the oldest) is named;
* "latest": it isn't read: the newest version checked is named, and the page lets the person pick theirs
  (``choices``: the versions whose texts differ), kept in their browser.

SOFTWARE (howto.toml) says, for each, whether the app reads its version, where its releases are published (``releases``,
in callboard's Dependencies' words: github:<owner>/<repo>, pypi:<name>, npm:<name>, endoflife:<product>, page:<url>
/<re>/), and the versions the instructions were checked against, each with the day. Software without version numbers (a web
dashboard) is ``dated``: a version is the month it was checked, and it's checked again every DATED_DAYS. Callboard's
Instructions check (callboard tool guides) reads this file: a release newer than the newest checked is a warning until
it's checked and added here; a dated one is due again after DATED_DAYS. The releases it last saw are kept beside this
file (howto-releases.json), so the unit tests hold the table to them without the network (InstructionTests).

The texts are M messages: each is translated by its English template like any other, so moving one here changes
nothing in the catalogs.
"""

from __future__ import annotations

import json
import os
import re
import threading
import tomllib
from dataclasses import dataclass, field

from .i18n import M


@dataclass(frozen=True)
class Software:
    """One piece of other software the app tells people how to use."""

    name: str
    releases: str = ""                            # where its new releases are looked for (callboard's Dependencies' sources)
    verified: dict[str, str] = field(default_factory=dict)   # version → the day (YYYY-MM-DD) the instructions were checked on it
    detected: bool = False                        # the app reads its version from it (seen)
    dated: bool = False                           # no version numbers: a version is the month checked ("2026-12")
    notes: str = ""                               # where its release notes are, for whoever checks a new release
    major: int = 1                                # how many of its numbers name a major release: the rest are minor ones,
                                                  # presumed to keep the steps of the major release they belong to


# Each software, as dionysus/howto.toml says it (where its releases are, the versions checked: callboard's Instructions
# check reads the same file)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "howto.toml"), "rb") as _fh:
    _TABLE = tomllib.load(_fh)
SOFTWARE: dict[str, Software] = {k: Software(**v) for k, v in _TABLE["software"].items()}
DATED_DAYS: int = _TABLE.get("dated_days", 90)   # a dated (unversioned) software's instructions are checked again within this many days
PLACES: dict[str, str] = _TABLE.get("places", {})   # this app's own places the texts name ("System → Access") → page#card


# Each instruction: its id (the software's, a dot, what it's for) → {the first version it's right for: its text}
GUIDES: dict[str, dict[str, M]] = {
    # ---- TrueNAS: the app's YAML, restarting and updating apps (Apps, from 24.10's Docker apps on)
    "truenas.update_dionysus": {"24.10": M(
        "Dionysus can’t update itself without the TrueNAS API ([System → TrueNAS](/system#truenas), with a key allowed to "
        "manage apps). Update it in TrueNAS: Apps → dionysus → Update.")},
    "truenas.restart_dionysus": {"24.10": M(
        "Dionysus can’t restart itself without the TrueNAS API ([System → TrueNAS](/system#truenas), with a key allowed to "
        "manage apps). Restart it in TrueNAS: Apps → dionysus → Restart.")},
    "truenas.restart_failed": {"24.10": M("TrueNAS didn’t restart {app}: {why}. Restart it there: Apps → {app} → Restart.")},
    "truenas.restart_plex_noapi": {"24.10": M(
        "Dionysus can’t restart Plex through TrueNAS ({reason}). Restart it there (Apps → Plex → Restart), then press I’ve "
        "Restarted Plex.")},
    "truenas.restart_plex_hint": {"24.10": M(
        "Restart Plex Now has TrueNAS restart {app}, and this step sees it come back by itself. If that doesn’t work, "
        "restart it in TrueNAS (Apps → {app} → Restart), then press I’ve Restarted Plex.")},
    "truenas.restart_plex_failed": {"24.10": M(
        "TrueNAS didn’t restart {app}: {why}. Restart it there (Apps → {app} → Restart), then press I’ve Restarted Plex.")},
    "truenas.restart_plex_yourself": {"24.10": M(
        "Dionysus can’t restart it through TrueNAS ({reason}). Restart it yourself (in TrueNAS: Apps → Plex → Restart), "
        "play something from {library} to test it, then press I’ve Restarted Plex.")},
    "truenas.stop_apps_hint": {"24.10": M(
        "Stop These Apps Now has TrueNAS stop them, and this step sees them stopped by itself; they’re started again once "
        "the dataset is in place. If that doesn’t work, stop them in TrueNAS (Apps → each app → Stop), then press I’ve "
        "Stopped Them.")},
    "truenas.stop_apps_yourself": {"24.10": M(
        "Dionysus can’t see TrueNAS’s apps ({reason}). In TrueNAS (Apps), stop every app that has {folder} or a folder "
        "above it among its storage — its media server (Plex, Audiobookshelf, Jellyfin…) and any other that reads or "
        "writes it — then press I’ve Stopped Them. Running, they keep the old folder open where the dataset will be.")},
    "truenas.stop_apps_failed": {"24.10": M(
        "TrueNAS didn’t stop {apps}: {why}. Stop them there (Apps → each app → Stop), then press I’ve Stopped Them.")},
    "truenas.apps_not_stopped": {"24.10": M(
        "TrueNAS hasn’t shown {apps} stopped after {waited}. Look at Apps in TrueNAS: once they’re stopped, press I’ve "
        "Stopped Them.")},
    "truenas.start_apps_hint": {"24.10": M(
        "Start These Apps Now has TrueNAS start them again, and this step sees them back by itself. If that doesn’t "
        "work, start them in TrueNAS (Apps → each app → Start), then press I’ve Started Them.")},
    "truenas.start_apps_yourself": {"24.10": M(
        "Start the apps you stopped again in TrueNAS (Apps → each app → Start), play something from {library} to test "
        "it, then press I’ve Started Them.")},
    "truenas.start_apps_failed": {"24.10": M(
        "TrueNAS didn’t start {apps}: {why}. Start them there (Apps → each app → Start), then press I’ve Started Them.")},
    "truenas.apps_not_back": {"24.10": M(
        "TrueNAS hasn’t shown {apps} running again after {waited}. Look at Apps in TrueNAS: once they run and something "
        "plays, press I’ve Started Them.")},
    "truenas.app_not_back": {"24.10": M(
        "TrueNAS hasn’t shown {app} running again after {waited}. Look at Apps → {app} in TrueNAS: once it runs and "
        "something plays, press I’ve Restarted Plex.")},
    "truenas.optimizer_not_back": {"24.10": M(
        "Dionysus was asked to restart {waited} ago, and the optimizer hasn’t come back. Restart it in TrueNAS: "
        "Apps → {app} → Restart, then check again.")},
    "truenas.signin_yaml": {"24.10": M(
        "To require a sign-in, set DIONYSUS_TEMPORARY_PASSWORD in the app’s YAML (Apps → dionysus → Edit), then open "
        "Dionysus, type it in the password field and choose a new password.")},
    "truenas.signin_old_lines": {"24.10": M(
        "Take the PLEXCACHE_USERNAME and PLEXCACHE_PASSWORD lines out of the app’s YAML (Apps → dionysus → Edit).")},
    "truenas.temporary_remove": {"24.10": M(
        "Take the DIONYSUS_TEMPORARY_PASSWORD line out of the app’s YAML (Apps → dionysus → Edit).")},
    "truenas.default_password": {"24.10": M(
        "The example password can’t be used. Set your own DIONYSUS_TEMPORARY_PASSWORD in the app’s YAML in "
        "TrueNAS — Apps → dionysus → Edit — then type it here and choose a new password.")},
    "truenas.remove_mount": {"24.10": M(
        "If a library should be using it, check where that library’s folder is in [System → Media "
        "Mappings](/system#mappings). Otherwise remove the mount from this app’s volumes (Apps → dionysus → Edit).")},
    "truenas.update_image": {"24.10": M("In TrueNAS, Apps → {app}: update its image to the latest.")},
    "truenas.optimizer_add_service": {"24.10": M(
        "In TrueNAS, Apps → {app} → Edit. Paste the lines below under services: (next to {service}), and Save. The "
        "volumes are filled in from {service}'s own: the optimizer folder in its settings folder, read-only (the "
        "optimizer finds the app’s token there, and nothing else), and your media, writable — the optimizer can only "
        "change what’s mounted, so leave out any folder it shouldn’t touch.")},
    "truenas.optimizer_code_mount": {"24.10": M(
        "This app runs code mounted over its image (a test copy?). The optimizer needs the same code: add this line to its "
        "volumes, in Apps → {app} → Edit:")},
    "truenas.optimizer_logs": {"24.10": M(
        "Its logs say why: in TrueNAS, Apps → {app} → the optimizer’s container → View Logs. Most often the image is "
        "older than the optimizer: update it to the latest.")},
    "truenas.dionysus_add_service": {"24.10": M(
        "In TrueNAS, Apps → dionysus → Edit. Paste the lines below under services: (next to dionysus), and Save. "
        "If it’s already there, check it’s running: Apps → dionysus, and its logs.")},
    "truenas.optimizer_healthcheck": {"24.10": M(
        "Check its health check in the YAML is the one below, and its logs (Apps → {app} → the optimizer’s "
        "container → View Logs).")},
    "truenas.optimizer_add_lines": {"24.10": M(
        "In Apps → {app} → Edit, add these lines to the optimizer service (next to its volumes), or update the image to "
        "the latest:")},
    "truenas.optimizer_user": {"24.10": M(
        "In Apps → {app} → Edit, run the optimizer as user 568 (apps), or add it to that group (group_add: [\"568\"]).")},
    "truenas.optimizer_token_folder": {"24.10": M(
        "In Apps → {app} → Edit, add the app’s token folder to the optimizer’s volumes, read-only:")},
    "truenas.optimizer_settings_folder": {"24.10": M(
        "In Apps → {app} → Edit: mount the same settings folder in both services, and remove "
        "DIONYSUS_OPTIMIZER_TOKEN (or set it the same in both).")},
    "truenas.optimizer_image_build": {"24.10": M(
        "This app’s code is mounted over its image (a test copy), but MKVToolNix and ffmpeg come with the image itself, "
        "not the code: it needs an image built from this code. Then, in TrueNAS, Apps → {app}: update its image.")},
    "truenas.optimizer_media": {"24.10": M(
        "In Apps → {app} → Edit, add your media folders to the optimizer’s volumes, the same as {app}'s but without :ro.")},
    # ---- TrueNAS: pools, datasets and the system
    "truenas.config_folder": {"24.10": M(
        "In TrueNAS: check that the folder on the /config line of the app’s YAML exists (Datasets → Add Dataset, "
        "Dataset Preset “Apps”), then Edit Permissions on it and give user “apps” read and write.")},
    "truenas.init_script": {"24.10": M(
        "To keep it after a reboot, add it (without sudo — these run as root) in TrueNAS under System → Advanced "
        "Settings → Init/Shutdown Scripts (Type: Command, When: Post Init).")},
    "truenas.atime_off": {"24.10": M(
        "Run in the TrueNAS shell (or edit the dataset in TrueNAS: Advanced Options → Atime → Off). If you do want "
        "access times, tick “Keep access times” in [System → TrueNAS](/system#truenas).")},
    "truenas.check_pool": {"24.10": M("Check the pool in TrueNAS → Storage.")},
    "truenas.add_l2arc": {"24.10": M(
        "Add an SSD to the pool as a Cache (L2ARC) vdev in TrueNAS → Storage — or, to run on RAM only, tick “I won’t use "
        "an L2ARC” on [the SSD Cache page](/ssd).")},
    "truenas.snapshots_not_recursive": {"24.10": M(
        "The periodic snapshot task for {parent} isn’t recursive, so it leaves {name} out once it’s a dataset of its own: "
        "nothing would let you get its files back. In TrueNAS, Data Protection → Periodic Snapshot Tasks, make that task "
        "recursive, or add one for {name}.")},
    "truenas.snapshots_none": {"24.10": M(
        "No periodic snapshot task in TrueNAS covers {name}: nothing would let you get its files back. In TrueNAS, Data "
        "Protection → Periodic Snapshot Tasks, add one for it, or make its parent’s recursive.")},
    # ---- Plex: Settings → Network and Remote Access
    "plex.custom_urls_unreachable": {"": M(
        "{what}. A remote client given it can’t reach this server. Settings → Network → Custom server access URLs in Plex.")},
    "plex.custom_urls_each": {"": M(
        "{what}. A remote client given it can’t reach this server: each address below says what it goes through and what "
        "to check, or take it out of Settings → Network → Custom server access URLs in Plex.")},
    "plex.custom_urls_none": {"": M(
        "None needed: this NAS has no tailnet address. One for a public domain is yours to add in Plex (Settings → Network).")},
    "plex.preferred_interface": {"": M(
        "Plex answers only on its network interface {iface} (Settings → Network → Preferred network interface): Answer on "
        "All Networks sets it to any.")},
    "plex.lan_networks": {"": M(
        "Plex marks a stream to a player on these as remote, so Syncthing would give way for a viewer at home or on your "
        "tailnet, and Plex may send them through its relay. Add Subnets to Plex LAN sets Settings → Network → LAN "
        "Networks to {merged}.")},
    "plex.check_interface": {"": M("Check Plex’s Preferred network interface (Settings → Network) is any, so it answers on every network.")},
    "plex.remote_access": {"": M(
        "Check the router forwards port {port} to this NAS, and Plex’s Remote Access (Settings → Remote Access) says "
        "it’s reachable.")},
    # ---- Syncthing: its web UI
    "syncthing.api_key": {"": M(
        "Paste its key below: in Syncthing, Actions → Settings → General → API Key. It only reads until you press a "
        "button here.")},
    "syncthing.api_key_again": {"": M(
        "Copy the key again (Syncthing → Actions → Settings → General → API Key) and paste it on [System → "
        "Syncthing](/system#syncthing).")},
    "syncthing.ignore_plexcache": {"": M(
        "The folder’s ignore patterns in Syncthing leave out the hidden .plexcache folder, so the markers and claims never "
        "reach the other site. Remove the pattern in Syncthing (the folder → Edit → Ignore Patterns).")},
    "syncthing.ignore_plexcache_library": {"": M(
        "Syncthing’s ignore patterns for this folder leave out this library’s .plexcache, so the markers and claims don’t "
        "reach the other site. Remove the pattern in Syncthing (Edit → Ignore Patterns):")},
    "syncthing.ignore_add": {"": M(
        "Syncthing’s folder is {root}, above the library folder: it would send the new dataset to the other site as a "
        "second copy, and the set-aside as every file deleted. Add these lines to its ignore patterns on this server "
        "(Syncthing → the folder → Edit → Ignore Patterns, kept in {file}), then check again:")},
    "syncthing.pause_folder": {"": M(
        "Pause the folder in Syncthing on this server (Folders → {name} → Pause), or whatever else syncs it, before the "
        "old folder is set aside, and leave it paused until the dataset is in place. What the other site changes "
        "meanwhile waits there, and comes over once it’s resumed.")},
    "syncthing.ignore_by_hand": {"": M(
        "If Syncthing’s folder is one above {folder}, first add these lines to its ignore patterns on this server "
        "(Syncthing → the folder → Edit → Ignore Patterns), so the new dataset isn’t sent to the other side as a second "
        "copy, nor the set-aside as every file deleted:")},
    "truenas.acl_by_hand": {"24.10": M(
        "rsync may not carry permissions given as an ACL in TrueNAS. If the folder has one, give each new dataset the "
        "same before the switch (Datasets → select it → Edit Permissions).")},
    "truenas.restart_media_apps": {"24.10": M(
        "In TrueNAS, restart every app that mounts the folder (Apps → the app → Restart): Plex, Dionysus, its optimizer, "
        "and Syncthing. Until then each still holds the old folder. Then resume the folder in Syncthing.")},
    # ---- Home Assistant
    "homeassistant.mosquitto_tls": {"2026.2": M(". Port 1883 is open, so the broker is running without TLS. Turn on its TLS listener (Home Assistant’s Mosquitto app only opens 8883 when its certificate files exist), or use 1883 without TLS"),
        "": M(
        ". Port 1883 is open, so the broker is running without TLS. Turn on its TLS listener "
        "(Home Assistant’s Mosquitto add-on only opens 8883 when its certificate files exist), "
        "or use 1883 without TLS")},
    # ---- Cloudflare's dashboard
    "cloudflare.events": {"2026-10": M("In Cloudflare, Security → Analytics → Events shows the block and which rule or feature made it."),
        "": M("In Cloudflare, Security → Events shows the block and which rule or feature made it.")},
    "cloudflare.bot_fight": {"2026-10": M("Turn off Bot Fight Mode (Security → Settings, under Bot traffic) for this site: on the Free plan no rule can skip it, and it stops media players."),
        "": M(
        "Turn off Bot Fight Mode (Security → Bots) for this site: on the Free plan no rule can skip it, and it stops "
        "media players.")},
    "cloudflare.waf_skip": {"2026-10": M("Add a custom rule (Security → Security rules → Create rule) that skips the managed rules and rate limits for {host}."),
        "": M("Add a custom rule (Security → WAF) that skips the managed rules and rate limits for {host}.")},
    "cloudflare.browser_check": {"2026-10": M("Turn off Browser Integrity Check (Security → Settings) for this site, or add a custom rule (Security → Security rules → Create rule) that skips it for {host}."),
        "": M("Turn off Browser Integrity Check (Security → Settings) for this site, or add a custom rule (Security → WAF) that skips it for {host}.")},
    "cloudflare.ip_rules": {"2026-10": M("Check your custom rules and IP access rules (Security → Security rules) for one that blocks this NAS’s address, network or country, and let {host} through."),
        "": M("Check your custom rules and IP access rules (Security → WAF) for one that blocks this NAS’s address, network or country, and let {host} through.")},
    "cloudflare.access_bypass": {"": M(
        "If Cloudflare Access protects {host}, give it a Bypass policy: media players can’t sign in to Access.")},
    "cloudflare.dns_only": {"": M(
        "Or set {host} to DNS only (grey cloud) and forward the port to the server: Cloudflare’s terms limit video through "
        "its proxy, and media servers work best reached directly.")},
    "cloudflare.ports": {"": M(
        "Cloudflare’s proxy only passes ports such as 80, 443 and 8443, so port {port} on {host} never reaches the server: "
        "use 443, or set {host} to DNS only (grey cloud).")},
    "cloudflare.origin": {"": M(
        "Check the tunnel or the origin address in Cloudflare points at the server’s port, and that it’s running.")},
    "cloudflare.ssl_mode": {"": M(
        "Check the SSL/TLS mode (SSL/TLS → Overview): Full suits a server with its own certificate; Full (strict) needs "
        "one Cloudflare trusts.")},
    "cloudflare.dns_record": {"": M(
        "Nothing answered: check {host}’s DNS record in Cloudflare and that the proxy (orange cloud) or tunnel is on.")},
    "cloudflare.tunnel": {"2026-10": M("Check the tunnel (Networking → Tunnels) is healthy, or that the router forwards the port to the server."),
        "": M(
        "Check the tunnel (Zero Trust → Networks → Tunnels) is healthy, or that the router forwards the port to the server.")},
    # ---- Tailscale
    "tailscale.status": {"": M(
        "Check Tailscale is running and signed in on this NAS (‘tailscale status’), and on the device you watch from.")},
    "tailscale.acls": {"": M(
        "Check your tailnet’s access rules (ACLs or grants, in Tailscale’s admin console) let devices reach port {port} "
        "on this NAS.")},
    # ---- texts the page draws itself (app.js: howtoH)
    "truenas.record_size_library": {"24.10": M("in TrueNAS, Datasets → the library’s dataset → Edit → Advanced Options → <strong>Record Size</strong>: the recommended size.")},
    "truenas.record_size": {"24.10": M("in TrueNAS, Datasets → the dataset → Edit → Advanced Options → <strong>Record Size</strong>.")},
    "truenas.own_dataset": {"24.10": M("If no one size suits every library, give the library named a dataset of its own (TrueNAS → Datasets → Add Dataset), move its files there, then point its folder in Plex and in <a href=\"/system#mappings\" data-nav>System → Media Mappings</a> at the new place.")},
    "truenas.compression": {"24.10": M("in TrueNAS, Datasets → the dataset → Edit → Advanced Options → <strong>Compression Level</strong>: ZSTD.")},
    "truenas.atime_dataset": {"24.10": M("in TrueNAS, Datasets → the dataset → Edit → Advanced Options → <strong>Atime</strong>: Off, or run <code>sudo zfs set atime=off</code> and the dataset’s name in the TrueNAS shell.")},
    "truenas.dataset_settings_first": {"24.10": M("Files take their dataset’s settings when they’re written, so change these first, in TrueNAS (Datasets → the dataset → Edit → Advanced Options): optimizing before that means writing every file twice.")},
    "truenas.snapshots_list": {"24.10": M("You can tell it apart in TrueNAS → Datasets → Snapshots.")},
    "truenas.mounts": {"24.10": M("Mounts are set in TrueNAS: Apps → this app → Edit.")},
    "truenas.app_edit_step": {"24.10": M("In TrueNAS: Apps → {app} → Edit.")},
    "plex.merge_items": {"": M("{server} added the MKV as an item of its own. Merge the two in {server} (select both → Merge) and this carries on — or keep both files.")},
    "truenas.delete_dataset": {"24.10": M("The new dataset {name} is still there, with what was copied: delete it in TrueNAS (Datasets → select it → Delete) to free its space — or Pick Up This Conversion, below, carries on from it.")},
    "truenas.add_dataset_step": {"24.10": M("Datasets → select {parent} → Add Dataset.")},
    "truenas.add_dataset_settings": {"24.10": M("Name: {name}. Under Advanced Options: Record Size {size}, Compression Level ZSTD. Save.")},
    "truenas.dataset_permissions": {"24.10": M("Select it → Edit Permissions: owner {uid}, group {gid} (the folder’s). Save.")},
    "plex.empty_trash": {"": M("First, in Plex, turn off <strong>Empty trash automatically after every scan</strong> (Settings → Library) until the end, so files briefly out of sight don’t lose their metadata. Pause anything else that writes to this folder: downloads, Sonarr or Readarr.")},
    "plex.library_agent": {"": M("This library’s agent isn’t {agent} yet: set it in Plex first (the library’s Edit → Advanced → Agent). Its older titles are then matched again here, one by one.")},
    "plex.music_agent": {"": M("To have Plex match them again with {agent}: set this library’s agent to {agent} in Plex (the library’s Edit → Advanced → Agent), then refresh it there (the library’s ⋯ → Refresh All Metadata).")},
    "plex.empty_trash_off_failed": {"": M("Plex’s Empty trash automatically after every scan couldn’t be turned off. Turn it off in Plex (Settings → Library), then try again.")},
    "plex.empty_trash_back_failed": {"": M("Plex’s Empty trash automatically after every scan couldn’t be set back to how it was when you started: check it in Plex (Settings → Library).")},
    "truenas.rename_dataset": {"24.10": M("Or in the TrueNAS web UI, if your version offers it: Datasets → select {name} → Rename.")},
    "truenas.add_l2arc_vdev": {"24.10": M("No L2ARC found. To add one in TrueNAS: Storage → your media pool → Manage Devices → Add VDEV → Cache, and pick an SSD.")},
    "syncthing.key_open_settings": {"": M("In Syncthing, open <strong>Actions → Settings</strong> (top right).")},
    "syncthing.key_copy": {"": M("On the <strong>General</strong> tab, copy the <strong>API Key</strong>.")},
    "truenas.api_key_open": {"25.04": M("In TrueNAS, open your user menu (top right) → <strong>My API Keys</strong>."),
        "24.10": M("In TrueNAS, open your user menu (top right) → <strong>API Keys</strong>.")},
    "truenas.api_key_add": {"25.10": M("Choose <strong>Add API Key</strong>, name it “dionysus”, and save."),
        "24.10": M("Choose <strong>Add</strong>, name it “dionysus”, and save.")},
    "truenas.api_key_copy": {"24.10": M("Copy the key it shows (it’s only shown once) and paste it above.")},
    "plex.lan_button": {"": M("Adds the networks Plex answers on — this NAS’s, and Tailscale’s range when Plex is on your tailnet — to Plex’s LAN Networks (Settings → Network), keeping what’s there.")},
    "plex.iface_button": {"": M("Sets Plex’s Preferred network interface (Settings → Network) to any, so Plex answers on every network this NAS is on.")},
    "plex.urls_button": {"": M("Adds this NAS’s tailnet address, on Plex’s port, to Plex’s Custom server access URLs (Settings → Network), keeping what’s there.")},
    "homeassistant.mqtt_setup": {"2026.2": M("Install the <strong>Mosquitto broker</strong> app and the <strong>MQTT</strong> integration, add a Home Assistant user for this app (Settings → People → Users; turn on Advanced mode in your profile to see it), and enter its name and password here."),
        "": M("Install the <strong>Mosquitto broker</strong> add-on and the <strong>MQTT</strong> integration, add a Home Assistant user for this app (Settings → People → Users), and enter its name and password here.")},
    # ---- the pages anyone may open: the sign-in page (login.html) and the trust page's steps for each system (trust.html)
    # (opening the file only adds it to the login keychain, untrusted: the Trust step is the one that counts, and a browser
    # left open keeps its last answer — seen on macOS 26, 2026-12-10)
    "macos.trust_certificate": {"": M("<strong>Mac:</strong> download the certificate and open it. Keychain Access adds it to your <strong>login</strong> keychain, but doesn’t trust it yet, and doesn’t list it until you search: type <strong>Dionysus</strong> in its search box and double-click <strong>Dionysus local authority</strong>. Under <strong>Trust</strong>, set <strong>When using this certificate</strong> to <strong>Always Trust</strong> (it isn’t at first), then close the window and enter your password (that’s what saves it). This page moves on by itself once it’s trusted.")},
    "macos.trust_certificate_terminal": {"": M("Or, once it’s downloaded, in Terminal (it asks for your password): <code>security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db ~/Downloads/dionysus-authority.crt</code>")},
    "windows.trust_certificate": {"": M("<strong>Windows:</strong> download the certificate and open it. Choose <strong>Install Certificate</strong>, then <strong>Local Machine</strong>, and place it in <strong>Trusted Root Certification Authorities</strong>.")},
    "ios.trust_certificate": {"": M("<strong>iPhone or iPad:</strong> download the profile, then install it in <strong>Settings → General → VPN &amp; Device Management</strong>. Then turn it on in <strong>Settings → General → About → Certificate Trust Settings</strong>.")},
    "android.trust_certificate": {"14": M("<strong>Android:</strong> download the certificate, then open <strong>Settings → Security &amp; privacy → More security settings → Encryption &amp; credentials → Install a certificate → CA certificate</strong> and choose it."),
        "": M("<strong>Android:</strong> download the certificate, then open <strong>Settings → Security → More security settings → Install from device storage → CA certificate</strong> and choose it.")},
    "linux.trust_certificate": {"": M("<strong>Linux:</strong> download the certificate, then in a terminal: <code>sudo cp ~/Downloads/dionysus-authority.crt /usr/local/share/ca-certificates/ &amp;&amp; sudo update-ca-certificates</code> (Fedora: copy it to <code>/etc/pki/ca-trust/source/anchors/</code> and run <code>sudo update-ca-trust</code>). Chrome, Brave and Edge keep their own list on Linux: <strong>Settings → Privacy and security → Security → Manage certificates</strong>, and import it as a trusted authority.")},
    "firefox.trust_certificate": {"": M("<strong>Firefox</strong> keeps its own list: <strong>Settings → Privacy &amp; Security → Certificates → View Certificates → Authorities → Import</strong>."),
                                  "149": M("<strong>Firefox</strong> keeps its own list: <strong>Settings → Privacy and security → Certificates → Manage certificates → Authorities → Import…</strong>, then tick <strong>Trust this CA to identify websites</strong>.")},
    "truenas.signin_where": {"24.10": M("<strong>Setting a temporary password:</strong> in TrueNAS, open <strong>Apps → dionysus → Edit</strong>. Under <code>environment:</code>, set <code>DIONYSUS_TEMPORARY_PASSWORD</code> to something new and save; the app restarts. Then type it in the password field here and choose a new password.")},
}

_NUM = re.compile(r"\d+(?:\.\d+)*")
_seen: dict[str, str] = {}   # software → the version read from it
_lock = threading.Lock()


def version_key(v: str) -> tuple[int, ...]:
    """A version as numbers to compare: "TrueNAS-SCALE-24.10.2" → (24, 10, 2), "v2.0.14" → (2, 0, 14), "2026-12" →
    (2026, 12); () where it has none ("" sorts first)."""
    m = _NUM.search(v.replace("-", ".") if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", v or "") else v or "")
    return tuple(int(x) for x in m.group(0).split(".")) if m else ()


def seen(software: str, version: str | None) -> None:
    """The version read from a piece of software (its API's answer, as it gave it): what its instructions follow."""
    if software in SOFTWARE:
        with _lock:
            if version and version_key(str(version)):
                _seen[software] = str(version)
            else:
                _seen.pop(software, None)


def detected(software: str) -> str:
    """The version last read from ``software`` ("" when none has been)."""
    return _seen.get(software, "")


def _pick(texts: dict[str, M], have: tuple[int, ...]) -> str:
    """The version key of the text for ``have``: the newest at or below it; the oldest before them all; the newest without one."""
    keys = sorted(texts, key=version_key)
    if not have:
        return keys[-1]
    under = [k for k in keys if version_key(k) <= have]
    return under[-1] if under else keys[0]


def _matches(verified: str, have: tuple[int, ...], major: int = 1) -> bool:
    """Whether a checked version covers the version read: the same major release, its first ``major`` numbers ("2.0"
    covers (2, 2, 0); with major 2, "25.10" covers (25, 10, 1) and not (25, 4)). Minor releases keep the same steps."""
    vk = version_key(verified)
    return bool(vk) and bool(have) and have[:major] == vk[:major]


def label(software: str, version: str | None = None) -> dict:
    """What's said beside the software's instructions: {"basis": "yours" | "closest" | "latest", "version": the checked
    version named ("" for "yours", and where nothing is checked yet), "name"}. Never fails."""
    sw = SOFTWARE.get(software)
    if sw is None:
        return {"basis": "latest", "version": "", "name": software}
    have = version_key(version if version is not None else detected(software))
    checked = sorted(sw.verified, key=version_key)
    if not have or not checked:
        return {"basis": "latest", "version": checked[-1] if checked else "", "name": sw.name}
    if any(_matches(v, have, sw.major) for v in checked):
        return {"basis": "yours", "version": "", "name": sw.name}
    under = [v for v in checked if version_key(v) <= have]
    return {"basis": "closest", "version": under[-1] if under else checked[0], "name": sw.name}


def say(guide: str, version: str | None = None, **params) -> M:
    """The instruction ``guide`` as an M, for the version of its software read here (or ``version``), its values filled
    in; it carries what's said beside it (``howto``: the id, the software and its label). Never fails: an id that isn't in
    GUIDES (a test says none is used) says nothing."""
    texts = GUIDES.get(guide)
    if not texts:
        return M("")
    software = guide.split(".", 1)[0]
    have = version_key(version if version is not None else detected(software))
    text = texts[_pick(texts, have)]
    out = M(text.tmpl, **params)
    out.howto = {"id": guide, "software": software, **label(software, version)}
    return out


def choices(guide: str) -> list[str]:
    """The versions someone may pick for ``guide``: each version its texts differ at, as the checked version that
    names it best (the newest checked at or past it, before the next text), newest first. One entry: nothing to pick."""
    texts = GUIDES.get(guide) or {}
    sw = SOFTWARE.get(guide.split(".", 1)[0])
    checked = sorted(sw.verified, key=version_key) if sw else []
    out = []
    keys = sorted(texts, key=version_key)
    for i, k in enumerate(keys):
        nxt = version_key(keys[i + 1]) if i + 1 < len(keys) else None
        inside = [v for v in checked if version_key(v) >= version_key(k) and (nxt is None or version_key(v) < nxt)]
        out.append(inside[-1] if inside else k)
    return out[::-1]


def table(signed_in: bool = False) -> dict:
    """For the page (page_block): each software's name, the versions checked, and its label; each instruction's texts by
    version (templates, translated there), so the page says the one for the version there, or for the one someone picks.
    The versions read from the software (``seen``) only for someone signed in: a page anyone may open (the sign-in page,
    the trust page) says the newest, and never tells which TrueNAS or Plex this is."""
    return {"software": {k: {"name": s.name, "detected": s.detected, "dated": s.dated,
                             "verified": sorted(s.verified, key=version_key),
                             "seen": detected(k) if signed_in else "",
                             **label(k, None if signed_in else "")} for k, s in SOFTWARE.items()},
            "guides": {g: {"software": g.split(".", 1)[0], "texts": {v: t.tmpl for v, t in texts.items()}, "choices": choices(g)}
                       for g, texts in GUIDES.items()}}


def page_block(signed_in: bool = False) -> str:
    """The table as the data block a page is served with (``<script type="application/json" id="howto">``), read by
    i18n.js as the page loads, so every instruction is there from the start without asking the server again."""
    data = json.dumps(table(signed_in), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return '<script type="application/json" id="howto">' + data.replace("<", "\\u003c") + "</script>"
