"""The backups another media server makes of itself (mediaserver.BACKUPS: Audiobookshelf's), asked for by the app before
Sync Audiobooks changes that server's books — where the server's own settings say so (its card on the System page:
"Back it up before Sync Audiobooks changes it", off unless turned on) — and expired by the app itself.

Audiobookshelf keeps a number of backups ("Backups to keep"), whoever made them: past it, each one it makes deletes its
oldest. It never deletes one for its age. So the app keeps a list of the backups it made (STORE), deletes those itself —
once they're older than the server's "Delete them after" days, or more than its "Keep at most" — never one it didn't
make, and raises the server's own number to hold its backups as well as yours: yours (the number the server had before
the app first raised it, or the one you've set there since) plus the app's. Pruned hourly (App's loop) and before each
backup is made.
"""

import threading
import time

from .i18n import M
from .mediaserver import BACKUPS

STORE = "server-backups.json"
_lock = threading.Lock()


def _state(app) -> dict:
    """{server id: {"made": [{"id", "at", "size"}], "theirs": how many backups are yours, "set": the number the app set}}, read once."""
    if getattr(app, "_server_backups", None) is None:
        got = (app._load_json(STORE) or {}).get("servers") or {}
        app._server_backups = {str(k): v for k, v in got.items() if isinstance(v, dict)}
    return app._server_backups


def _save(app) -> None:
    with _lock:
        data = {"servers": {k: dict(v, made=list(v.get("made") or [])) for k, v in _state(app).items()}}
    app._save_json(STORE, data)


def wanted(app, sid: str) -> dict | None:
    """A server's settings for the backups made before Sync Audiobooks' Apply — {"keep", "days"} — or None: not asked for
    there, or a kind that makes none."""
    from . import mediaserver
    sv = (app.settings.get().get("servers") or {}).get(str(sid)) or {}
    if not sv.get("backup_before_apply") or BACKUPS not in getattr(mediaserver.kind(sv.get("kind") or ""), "capabilities", ()):
        return None
    return {"keep": int(sv.get("backups_keep") or 50), "days": int(sv.get("backups_days") or 30)}


def prune(app, sid: str, client=None, room: int = 0) -> int:
    """The backups the app made on a server deleted once their days are up or past its "Keep at most" (``room``: as many
    more gone, to make room for ones about to be made). Those the server no longer lists forgotten. How many went."""
    want = wanted(app, sid)
    with _lock:
        st = _state(app).get(str(sid))
        made = list((st or {}).get("made") or [])
    if not made:
        return 0
    keep, days = (want["keep"], want["days"]) if want else (0, 0)  # (the switch turned off: the app's own go, as they would have)
    client = client or app.server_client(str(sid), timeout=120)
    listed = {b["id"] for b in client.backups()}
    made = [b for b in made if b["id"] in listed]
    now, gone = time.time(), 0
    go = [b for b in made if days and now - float(b.get("at") or 0) > days * 86400]
    rest = [b for b in made if b not in go]
    over = len(rest) - max(0, keep - room) if want else len(rest)
    go += sorted(rest, key=lambda b: float(b.get("at") or 0))[:max(0, over)]
    for b in go:
        client.remove_backup(b["id"])
        gone += 1
    with _lock:
        cur = _state(app).setdefault(str(sid), {})
        cur["made"] = [b for b in made if b not in go]
    _save(app)
    return gone


def prune_all(app) -> int:
    """Every server's backups the app made, pruned (the App's hourly loop). A server away is tried next time."""
    n = 0
    for sid in list(_state(app)):
        try:
            n += prune(app, sid)
        except Exception:  # noqa: BLE001 — the server away: next time
            pass
    return n


def before_change(app, sid: str, log) -> dict | None:
    """A backup made on a server before Sync Audiobooks changes it, where its settings ask for one: the app's older ones
    pruned first, the server's own number raised to hold the app's as well as yours, then the backup. {"id", "at",
    "size"}, or None: none asked for. ValueError when it can't be made (nothing is changed then)."""
    want = wanted(app, sid)
    if want is None:
        return None
    try:
        client = app.server_client(str(sid), timeout=900)
        prune(app, sid, client, room=1)
        with _lock:
            st = _state(app).setdefault(str(sid), {"made": []})
        kept = client.backups_kept()
        if st.get("set") != kept:   # (never raised, or changed there since: that's the number for yours)
            st["theirs"] = kept
        need = int(st.get("theirs") or kept) + want["keep"]
        if kept < need:
            client.keep_backups(need)
            st["set"] = need
            log(M("{server} now keeps {n} backups: yours, and the {keep} the app makes", server=client.product, n=need, keep=want["keep"]))
        made = client.make_backup()
    except Exception as e:  # noqa: BLE001 — said, and nothing changes
        raise ValueError(M("The backup of {server} couldn’t be made: {why}", server=app.server_offers(server=str(sid)).product, why=str(e))) from None
    with _lock:
        st["made"] = list(st.get("made") or []) + [made]
    _save(app)
    log(M("{server} backed up ({size})", server=client.product, size=f"{made['size'] / 1e6:.0f} MB"))
    return made
