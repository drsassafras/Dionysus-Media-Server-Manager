"""Fake Plex and TrueNAS servers plus a fake media tree for tests and demos."""

import base64
import hashlib
import json
import os
import re
import ssl
import struct
import tempfile
import threading
import time
import urllib.parse
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from xml.sax.saxutils import quoteattr

from dionysus.mediaserver import MediaServer

MiB = 1024 * 1024


def _ebml_size(n: int) -> bytes:
    return b"\x01" + n.to_bytes(7, "big")  # 8-byte form, fine for any size


def ebml(id_hex: str, payload: bytes) -> bytes:
    return bytes.fromhex(id_hex) + _ebml_size(len(payload)) + payload


def make_mkv(path: str, size: int, cues_size: int = 4000, second_seekhead: bool = False, tags_size: int = 0):
    """A sparse file laid out like a real MKV: header and SeekHead at the start,
    clusters in the middle, Cues (and optionally Tags) at the end."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    header = ebml("1A45DFA3", ebml("4282", b"matroska"))
    seg_start = len(header) + 4 + 8
    cues = ebml("1C53BB6B", b"\x00" * cues_size)
    tags = ebml("1254C367", b"\x00" * tags_size) if tags_size else b""
    tags_at = size - len(cues) - len(tags)
    cues_at = size - len(cues)
    seek = lambda eid, at: ebml("4DBB", ebml("53AB", bytes.fromhex(eid)) + ebml("53AC", (at - seg_start).to_bytes(8, "big")))
    tail_head = b""
    if second_seekhead:
        # The first SeekHead points to a second one just before the end, which lists the Cues.
        tail_head = ebml("114D9B74", seek("1C53BB6B", cues_at))
        tail_head_at = tags_at - len(tail_head)
        first = ebml("114D9B74", seek("114D9B74", tail_head_at) + (seek("1254C367", tags_at) if tags else b""))
    else:
        first = ebml("114D9B74", seek("1C53BB6B", cues_at) + (seek("1254C367", tags_at) if tags else b""))
    body_start = seg_start + len(first)
    end_of_clusters = tags_at - len(tail_head)
    cluster = bytes.fromhex("1F43B675") + _ebml_size(end_of_clusters - body_start - 12)
    with open(path, "wb") as fh:
        fh.write(header + bytes.fromhex("18538067") + _ebml_size(size - seg_start) + first + cluster)
        fh.truncate(size)
        if tail_head:
            fh.seek(tags_at - len(tail_head))
            fh.write(tail_head)
        fh.seek(tags_at)
        fh.write(tags + cues)
    return {"cues_at": cues_at, "cues_len": len(cues), "tags_at": tags_at, "tags_len": len(tags)}


def make_mp4(path: str, size: int, moov_size: int = 300_000, faststart: bool = False):
    """A sparse MP4: ftyp, then moov before or after the media data."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ftyp = struct.pack(">I4s", 24, b"ftyp") + b"isom" + b"\x00\x00\x02\x00" + b"isomiso2"
    moov = struct.pack(">I4s", moov_size, b"moov")
    mdat_size = size - len(ftyp) - moov_size
    mdat = struct.pack(">I4s", mdat_size, b"mdat")
    with open(path, "wb") as fh:
        fh.truncate(size)
        fh.seek(0)
        if faststart:
            fh.write(ftyp + moov)
            fh.seek(len(ftyp) + moov_size)
            fh.write(mdat)
        else:
            fh.write(ftyp + mdat)
            fh.seek(len(ftyp) + mdat_size)
            fh.write(moov)
    return {"moov_at": size - moov_size if not faststart else len(ftyp), "moov_len": moov_size}


def make_media(root: str, movies: int = 4, seasons: int = 2, episodes: int = 3, tracks: int = 3) -> dict:
    """Create small sparse media files. Returns a catalogue for FakePlex."""
    cat: dict = {"movies": [], "episodes": [], "tracks": [], "tracks_b": [], "root": root}

    def mk(path, size):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.truncate(size)

    for i in range(movies):
        p = os.path.join(root, "Movies", f"Movie & Friends {i} (20{10 + i})", f"Movie {i}.mkv")
        make_mkv(p, 40 * MiB, cues_size=60_000)
        cat["movies"].append({"path": p, "size": 40 * MiB, "kbps": 18000 + i * 1000, "key": str(100 + i)})
    rk = 1000
    for s in range(1, seasons + 1):
        for e in range(1, episodes + 1):
            p = os.path.join(root, "TV", "Show's Name", f"Season {s:02d}", f"Show S{s:02d}E{e:02d}.mkv")
            make_mkv(p, 12 * MiB, cues_size=20_000)
            cat["episodes"].append({"path": p, "size": 12 * MiB, "kbps": 6500, "season": s, "episode": e, "key": str(rk)})
            rk += 1
    for t in range(tracks):
        p = os.path.join(root, "Audiobooks", "Author", "Book", f"{t:02d}.m4b")
        mk(p, 2 * MiB)
        # Audiobooks often have no bitrate in Plex; the client falls back to size/duration.
        cat["tracks"].append({"path": p, "size": 2 * MiB, "kbps": 0, "duration": 120000, "key": str(5000 + t)})
    # A second book by the same author (not in the library listing; only reached through the author).
    for t in range(2):
        p = os.path.join(root, "Audiobooks", "Author", "Book 2", f"{t:02d}.m4b")
        mk(p, 2 * MiB)
        cat["tracks_b"].append({"path": p, "size": 2 * MiB, "kbps": 0, "duration": 120000, "key": str(5100 + t)})
    return cat


class FakePlex:
    def __init__(self, cat: dict, token: str = "good-token", music_path: str = "/music", report_root: str | None = None):
        self.cat = cat
        self.token = token
        self.prefs = {"LanNetworksBandwidth": "", "customConnections": ""}  # (Settings → Network, as /:/prefs gives and takes them)
        # Pretend Plex sees the media under a different folder (like /data inside its own app).
        self.report_root = report_root
        # Names shown in the UI (the demo swaps in nicer ones for screenshots).
        self.show_name = "Show's Name"
        self.author = "Author"
        self.sessions: list[dict] = []
        self.requests: list[str] = []
        self.posts: list[tuple[str, bytes]] = []   # (each POST: its path and body)
        self.changed_at = "1"                      # (the libraries' contentChangedAt: a test moves it on)
        self.on_scan: Callable[[str], object] | None = None   # (a test's Plex "finding" files where a scan was asked for)
        self.agents: dict[str, str] = {}           # (a library's agent, by its key: Plex's own unless a test names an older one)
        self.found: dict[str, list[dict]] = {}     # (what Fix Match's search finds, by the title asked for: [{"guid", "name", "year", "score"}])
        # (the Audiobooks library's books, its albums: their fields and tags, the fields locked — edited — and the tracks'
        # files, from make_media; a test fills them in)
        self.albums: dict[str, dict] = {"600": {"title": "Book", "tracks": "tracks"}, "601": {"title": "Book 2", "tracks": "tracks_b"}}
        root = cat["root"]
        self.libraries = [
            ("1", "Movies", "movie", os.path.join(root, "Movies")),
            ("2", "TV Shows", "show", os.path.join(root, "TV")),
            ("3", "Audiobooks", "artist", os.path.join(root, "Audiobooks")),
            ("4", "Music", "artist", music_path),
            ("5", "Photos", "photo", os.path.join(root, "Photos")),
        ]
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002 — (http.server's own name for it)
                pass

            def do_GET(self):
                fake.requests.append(self.path)
                if self.path.split("?")[0] == "/identity":  # Plex answers this without a token
                    data = b'<MediaContainer size="0" machineIdentifier="abc" version="1.41.0"/>'
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if self.headers.get("X-Plex-Token") != fake.token:
                    self.send_response(401)
                    self.end_headers()
                    return
                body = fake.route(self.path, self.headers)
                if body is not None and fake.report_root:
                    body = body.replace(fake.cat["root"], fake.report_root)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/xml")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_PUT(self):
                fake.requests.append("PUT " + self.path)
                if self.headers.get("X-Plex-Token") != fake.token:
                    self.send_response(401)
                    self.end_headers()
                    return
                ok = fake.put(self.path)
                self.send_response(200 if ok else 404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                fake.requests.append("POST " + self.path)
                fake.posts = fake.posts + [(self.path, body)]
                parts = self.path.split("?")[0].split("/")
                if len(parts) == 5 and parts[4] in ("posters", "arts"):  # an image uploaded: chosen by hand now
                    m = next((m for m in fake.cat["movies"] if m["key"] == parts[3]), None)
                    if m is not None:
                        m["locked"] = sorted(set(m.get("locked", [])) | {"thumb" if parts[4] == "posters" else "art"})
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    # ------------------------------------------------------------------
    @staticmethod
    def _part(item, extra=""):
        size = item["size"]
        media_br = f' bitrate="{item["kbps"]}"' if item["kbps"] else ""
        dur = item.get("duration", 0)
        # the streams Plex probed, on the item's own page (item["streams"]: [{"type": 2, "codec", "channels", "bitrate", ...}])
        streams = "".join('<Stream id="%d" streamType="%s" index="%d" %s/>' % (i + 1, st.get("type", 2), i, " ".join(
            f'{k}={quoteattr(str(v))}' for k, v in st.items() if k != "type")) for i, st in enumerate(item.get("streams") or []))
        out = (f'<Media id="1"{media_br} duration="{dur}"><Part id="1" file={quoteattr(item["path"])} size="{size}"'
               f' duration="{dur}">{streams}</Part></Media>')
        for i, p in enumerate(item.get("more", [])):  # more versions (paths) on the same record: each a file of its own, as a
            # real one is — its size a little different (a version that's a copy of another: "more_sizes", its sizes)
            vsize = (item.get("more_sizes") or {}).get(p, size + i + 1)
            out += f'<Media id="{i + 2}"{media_br} duration="{dur}"><Part id="{i + 2}" file={quoteattr(p)} size="{vsize}" duration="{dur}"/></Media>'
        return out + extra

    def put(self, path) -> bool:
        """Plex's PUTs: a merge (the others' files become versions of the one kept), empty trash; an
        edit (fields and locks taking effect on the record), a match, a poster chosen."""
        from urllib.parse import parse_qs, urlparse
        u = urlparse(path)
        q = parse_qs(u.query)
        parts = u.path.split("/")
        self.puts = getattr(self, "puts", []) + [(u.path, {k: v if len(v) > 1 else v[0] for k, v in q.items()})]
        if u.path == "/:/prefs":
            for k, v in parse_qs(u.query, keep_blank_values=True).items():  # (a setting cleared: given as blank)
                self.prefs[k] = v[0]
            return True
        if u.path.startswith("/library/sections/") and u.path.endswith("/all") and q.get("id") and q["id"][0] in self.albums:  # an album edited
            a = self.albums[q["id"][0]]
            for k, v in parse_qs(u.query, keep_blank_values=True).items():  # (a field cleared: given as blank)
                if k.endswith(".value"):
                    a[k[:-6]] = v[0]
                elif k.endswith(".locked") and "[" not in k:
                    f, locked = k[:-7], set(a.get("locked", []))
                    (locked.add if v[0] == "1" else locked.discard)(f)
                    a["locked"] = sorted(locked)
                elif k.endswith(("].tag.tag", "].tag.tag-")):
                    lst = a.setdefault(k.split("[")[0], [])
                    for t in v[0].split(","):
                        if k.endswith("-"):
                            [lst.remove(t) for _ in range(lst.count(t))]
                        elif t not in lst:
                            lst.append(t)
            return True
        if u.path.startswith("/library/sections/") and u.path.endswith("/all") and q.get("id"):  # an edit
            m = next((m for m in self.cat["movies"] if m["key"] == q["id"][0]), None)
            if m is None:
                return False
            for k, v in q.items():
                if k.endswith(".value"):
                    m[k[:-6]] = v[0] if k[:-6] != "year" else int(v[0])
                elif k.endswith(".locked") and "[" not in k:
                    f, locked = k[:-7], set(m.get("locked", []))
                    (locked.add if v[0] == "1" else locked.discard)(f)
                    m["locked"] = sorted(locked)
                elif k.endswith(("].tag.tag", "].tag.tag-")):  # a tag field: "collection[0].tag.tag" added, "collection[].tag.tag-" taken off
                    field, plural = k.split("[")[0], {"collection": "collections", "label": "labels"}
                    lst = m.setdefault(plural.get(field, field), [])
                    for t in v[0].split(","):
                        if k.endswith("-"):
                            [lst.remove(t) for _ in range(lst.count(t))]
                        elif t not in lst:
                            lst.append(t)
                    lst.sort()
            return True
        if len(parts) == 5 and parts[1:3] == ["library", "metadata"] and parts[4] in ("match", "unmatch"):
            m = next((m for m in self.cat["movies"] if m["key"] == parts[3]), None)
            if m is None:
                return False
            m["guid"] = q["guid"][0] if parts[4] == "match" else f"local://{m['key']}"
            return True
        if len(parts) == 5 and parts[1:3] == ["library", "metadata"] and parts[4] in ("poster", "art"):
            return True
        if len(parts) == 5 and parts[1:3] == ["library", "metadata"] and parts[4] == "refresh":  # Refresh Metadata: its agent's values (m["agent"]) in the fields not locked
            m = next((m for m in self.cat["movies"] if m["key"] == parts[3]), None)
            if m is None:
                return False
            for f, v in (m.get("agent") or {}).items():
                if f not in m.get("locked", []):
                    m[f] = v
            self.refreshed = getattr(self, "refreshed", []) + [parts[3]]
            return True
        if len(parts) == 5 and parts[1:3] == ["library", "metadata"] and parts[4] == "merge":
            keep = next((m for m in self.cat["movies"] if m["key"] == parts[3]), None)
            if keep is None:
                return False
            for k in q.get("ids", [""])[0].split(","):
                other = next((m for m in self.cat["movies"] if m["key"] == k and m is not keep), None)
                if other is not None:
                    keep.setdefault("more", []).extend([other["path"]] + other.get("more", []))
                    self.cat["movies"].remove(other)
            self.merged = getattr(self, "merged", []) + [(parts[3], q.get("ids", [""])[0])]
            return True
        if len(parts) == 5 and parts[1:3] == ["library", "metadata"] and parts[4] == "split":  # Split Apart: each version a record again
            keep = next((m for m in self.cat["movies"] if m["key"] == parts[3]), None)
            if keep is None:
                return False
            for i, path in enumerate(keep.pop("more", [])):
                self.cat["movies"].append({"path": path, "size": keep["size"], "kbps": keep["kbps"], "key": f"{keep['key']}{i + 1}", "title": keep.get("title"), "year": keep.get("year"),
                                           "guid": keep.get("guid"), "duration": keep.get("duration")})
            self.split = getattr(self, "split", []) + [parts[3]]
            return True
        return len(parts) == 5 and parts[1:3] == ["library", "sections"] and parts[4] == "emptyTrash"

    def _album_xml(self, key: str) -> str:
        a = self.albums[key]
        return (f'<Directory type="album" ratingKey="{key}" parentRatingKey="700" parentTitle={quoteattr(self.author)} title={quoteattr(a.get("title", ""))}'
                + "".join(f" {f}={quoteattr(str(a[f]))}" for f in ("summary", "studio", "year", "originallyAvailableAt") if a.get(f))
                + f' thumb="/library/metadata/{key}/thumb/1">'
                + "".join(f'<Field locked="1" name="{n}"/>' for n in a.get("locked", []))
                + "".join(f'<{tag} tag={quoteattr(t)}/>' for field, tag in (("genre", "Genre"), ("mood", "Mood"), ("style", "Style"), ("label", "Label"), ("collection", "Collection"))
                          for t in a.get(field, []))
                + "</Directory>")

    def _movie_xml(self, m):
        return (f'<Video type="movie" ratingKey="{m["key"]}" title={quoteattr(m.get("title", "Movie"))}'
                + (f' year="{m["year"]}"' if m.get("year") else "") + (f' guid={quoteattr(m["guid"])}' if m.get("guid") else "")
                + (f' editionTitle={quoteattr(m["edition"])}' if m.get("edition") else "")
                + "".join(f" {f}={quoteattr(str(m[f]))}" for f in ("summary", "tagline", "studio") if m.get(f))
                + (f' thumb="/library/metadata/{m["key"]}/thumb/1"' if m.get("guid") else "") + (f' updatedAt="{m["updated_at"]}"' if m.get("updated_at") else "") + ">"
                + "".join(f'<Guid id={quoteattr(g)}/>' for g in m.get("guids", []))
                + "".join(f'<Field locked="1" name="{n}"/>' for n in m.get("locked", []))
                + "".join(f'<Collection tag={quoteattr(c)}/>' for c in m.get("collections", [])) + "".join(f'<Label tag={quoteattr(c)}/>' for c in m.get("labels", []))
                + f"{self._part(m)}</Video>")

    def _episode_xml(self, ep, extra_attrs=""):
        return (f'<Video type="episode" ratingKey="{ep["key"]}" grandparentRatingKey="500" grandparentTitle={quoteattr(self.show_name)} '
                f'parentIndex="{ep["season"]}" index="{ep["episode"]}" title={quoteattr(ep.get("title") or "Episode " + str(ep["episode"]))} {extra_attrs}>'
                f'{self._part(ep)}</Video>')

    def route(self, path, headers):
        from urllib.parse import parse_qs, urlparse

        u = urlparse(path)
        q = parse_qs(u.query)
        if u.path == "/":
            return '<MediaContainer friendlyName="Test Server" version="1.41.0" machineIdentifier="abc"/>'
        if u.path == "/:/prefs":
            return "<MediaContainer>" + "".join(f'<Setting id="{k}" type="text" value="{v}"/>' for k, v in self.prefs.items()) + "</MediaContainer>"
        if u.path == "/library/sections":
            dirs = "".join(
                f'<Directory key="{k}" title="{t}" type="{ty}" contentChangedAt="{self.changed_at}" language="en-US"'
                f' agent="{self.agents.get(k) or {"movie": "tv.plex.agents.movie", "show": "tv.plex.agents.series"}.get(ty, "tv.plex.agents.music")}">'
                + "".join(f'<Location id="{k}{i}" path={quoteattr(p)}/>' for i, p in enumerate(loc.split("|")))
                + "</Directory>"
                for k, t, ty, loc in self.libraries
            )
            return f"<MediaContainer>{dirs}</MediaContainer>"
        if u.path.startswith("/library/sections/") and u.path.endswith("/refresh"):  # a folder scanned: noted
            self.scanned = getattr(self, "scanned", []) + [q.get("path", [""])[0]]
            if self.on_scan is not None:  # (a test's Plex "finding" files there)
                self.on_scan(q.get("path", [""])[0])
            return "<MediaContainer/>"
        if u.path.startswith("/library/sections/") and u.path.endswith("/all"):
            key = u.path.split("/")[3]
            typ = q.get("type", [""])[0]
            if key == "1" and typ == "1":
                movies = [m for m in self.cat["movies"] if not q.get("title") or m.get("title", "Movie") == q["title"][0]]
                items = [self._movie_xml(m) for m in movies]
            elif key == "2" and typ == "4":
                items = [self._episode_xml(e) for e in self.cat["episodes"]]
            elif key == "2" and typ == "2":  # (the show the episodes are of)
                items = [f'<Directory type="show" ratingKey="500" title={quoteattr(self.show_name)}/>'] if self.cat["episodes"] else []
            elif key == "3" and typ == "10":
                items = [f'<Track type="track" ratingKey="{t["key"]}" title="Chapter">{self._part(t)}</Track>' for t in self.cat["tracks"]]
            elif key == "3" and typ == "9":  # (the books)
                items = [self._album_xml(k) for k in self.albums]
            elif key in ("3", "4") and typ == "8":  # (a music library's artists: a test's own, cat["artists"], each with its library "lib" — Music's by default)
                items = [f'<Directory type="artist" ratingKey="{a["key"]}" title={quoteattr(a["title"])} guid={quoteattr(a["guid"])}/>'
                         for a in self.cat.get("artists", []) if a.get("lib", "4") == key]
            elif key in ("1", "2", "3", "4"):
                items = []  # (a type the library holds none of — its seasons, its albums: an empty list, as Plex gives)
            else:
                return None
            start = int(headers.get("X-Plex-Container-Start", 0))
            size = int(headers.get("X-Plex-Container-Size", 10 ** 9))
            page = items[start:start + size]
            return f'<MediaContainer size="{len(page)}" totalSize="{len(items)}" offset="{start}">{"".join(page)}</MediaContainer>'
        if re.fullmatch(r"/library/metadata/(\d+)/matches", u.path):  # Fix Match's search: what a test says it finds for the title asked
            return "<MediaContainer>" + "".join(
                f'<SearchResult guid={quoteattr(r["guid"])} name={quoteattr(r.get("name", ""))} year="{r.get("year", "")}" score="{r.get("score", 90)}"/>'
                for r in self.found.get(q.get("title", [""])[0], [])) + "</MediaContainer>"
        m_item = re.fullmatch(r"/library/metadata/(\d+)", u.path)
        if m_item:  # an item's own page: the record with its files' streams
            key = m_item.group(1)
            movie = next((m for m in self.cat["movies"] if m["key"] == key), None)
            if movie and movie.get("guid"):  # (a test's own records; the plain catalogue's movies fall through to the page with their collection)
                return f"<MediaContainer>{self._movie_xml(movie)}</MediaContainer>"
            ep = next((e for e in self.cat["episodes"] if e["key"] == key), None)
            if ep:
                return f"<MediaContainer>{self._episode_xml(ep)}</MediaContainer>"
            if key in self.albums:  # a book's own page: its fields, tags and locks
                return f"<MediaContainer>{self._album_xml(key)}</MediaContainer>"
            tr = next((t for t in self.cat["tracks"] + self.cat.get("tracks_b", []) if t["key"] == key), None)
            if tr:
                return f'<MediaContainer><Track type="track" ratingKey="{tr["key"]}" title="Chapter">{self._part(tr)}</Track></MediaContainer>'
        if u.path in ("/library/metadata/600/children", "/library/metadata/601/children"):  # a book's tracks, in order
            book, name = (self.cat["tracks"], "Chapter") if "600" in u.path else (self.cat["tracks_b"], "Book 2, chapter")
            return "<MediaContainer>" + "".join(
                f'<Track type="track" ratingKey="{t["key"]}" index="{i + 1}" title="{name} {i + 1}" '
                f'duration="{t["duration"]}">{self._part(t)}</Track>' for i, t in enumerate(book)) + "</MediaContainer>"
        if u.path == "/library/metadata/700/children":  # the author's books
            return '<MediaContainer><Directory type="album" ratingKey="600"/><Directory type="album" ratingKey="601"/></MediaContainer>'
        # Movies 0-2 are a collection ("Trilogy"); the last movie is in none.
        if u.path == "/library/sections/1/collections":
            return '<MediaContainer><Directory ratingKey="900" title="Trilogy" type="collection"/></MediaContainer>'
        if u.path == "/library/collections/900/children":
            return "<MediaContainer>" + "".join(
                f'<Video type="movie" ratingKey="{m["key"]}" title="Part {i + 1}">{self._part(m)}</Video>'
                for i, m in enumerate(self.cat["movies"][:3])) + "</MediaContainer>"
        if u.path.startswith("/library/metadata/") and u.path.endswith("/thumb/1"):  # a poster's bytes
            return "IMG"
        if u.path.startswith("/library/metadata/") and u.path.endswith(("/posters", "/arts")):  # an item's images, the chosen one first
            return '<MediaContainer><Photo ratingKey="upload://posters/old" selected="1" thumb="/library/metadata/x/thumb/1"/><Photo ratingKey="metadata://posters/other" thumb="/t2"/></MediaContainer>'
        movie = next((m for m in self.cat["movies"] if u.path == f'/library/metadata/{m["key"]}'), None)
        if movie is not None and movie.get("guid"):  # (a test's own records: their page as the listing gives it)
            from urllib.parse import quote
            return self.route("/library/sections/1/all?type=1&title=" + quote(movie.get("title", "Movie")), headers)
        if movie is not None:
            tag = '<Collection id="77" tag="Trilogy"/>' if self.cat["movies"].index(movie) < 3 else ""
            return f'<MediaContainer><Video type="movie" ratingKey="{movie["key"]}" title="Movie">{self._part(movie)}{tag}</Video></MediaContainer>'
        if u.path == "/library/metadata/500/allLeaves":
            return f'<MediaContainer>{"".join(self._episode_xml(e) for e in self.cat["episodes"])}</MediaContainer>'
        if u.path == "/status/sessions":
            out = []
            for s in self.sessions:
                item = s["item"]
                player = (f'<Player title="{s.get("player", "Living room TV")}" state="{s.get("state", "playing")}" local="{1 if s.get("local", True) else 0}"/>'
                          f'<Session id="{s["id"]}"/>')
                markers = ""
                if s.get("credits"):
                    markers = f'<Marker type="credits" startTimeOffset="{s["credits"]}" endTimeOffset="{s["credits"] + 60000}"/>'
                section = "2" if "season" in item else "1"
                attrs = (f'viewOffset="{s["offset"]}" duration="{s["duration"]}" sessionKey="{s["id"]}" '
                         f'librarySectionID="{section}"')
                if "season" in item:
                    out.append(self._episode_xml(item, attrs).replace("</Video>", player + markers + "</Video>"))
                elif item["path"].endswith(".m4b"):
                    attrs = attrs.replace('librarySectionID="1"', 'librarySectionID="3"')
                    out.append(f'<Track type="track" ratingKey="{item["key"]}" parentRatingKey="600" grandparentRatingKey="700" grandparentTitle={quoteattr(self.author)} '
                               f'title="Chapter" {attrs}>{self._part(item)}{player}</Track>')
                else:
                    out.append(f'<Video type="movie" ratingKey="{item["key"]}" title={quoteattr(item.get("title", "A Movie"))} {attrs}>{self._part(item)}{player}</Video>')
            return f'<MediaContainer size="{len(out)}">{"".join(out)}</MediaContainer>'
        return None


class FakeMediaServer(MediaServer):
    """A media server of another kind than Plex, with the layer's core and not one capability (dionysus/mediaserver.py):
    what a test gives it of libraries, files and sessions, and each call noted. What every part of the app that isn't
    about Plex must be able to run on."""
    kind = "fake"
    product = "Fakeflix"
    capabilities: frozenset[str] = frozenset()

    def __init__(self, libraries=(), files=(), sessions=()):
        self._libraries, self._files, self._sessions = list(libraries), list(files), list(sessions)
        self.calls: list[str] = []

    def identity(self) -> dict:
        self.calls.append("identity")
        return {"version": "1.0", "machine_id": "fake-1", "ms": 1}

    def ping(self) -> dict:
        self.calls.append("ping")
        return {"name": "Fakeflix", "version": "1.0", "machine_id": "fake-1", "ms": 1}

    def verify_api(self) -> dict:
        self.calls.append("verify_api")
        return {}

    def libraries(self):
        self.calls.append("libraries")
        return list(self._libraries)

    def library_files(self, lib, limit=None):
        self.calls.append("library_files")
        return [f for f in self._files if f.library_key == lib.key][:limit]

    def sessions(self):
        self.calls.append("sessions")
        return list(self._sessions)


class _JsonFake:
    """A fake server that answers in JSON over HTTP: what the REST media servers' fakes share. A subclass gives
    ``allowed(headers)`` (is the key there), ``open_paths`` (answered without one) and ``route(method, path, query,
    body)`` — an answer to send as JSON, bytes to send as they are, or None for a 404."""
    open_paths: tuple[str, ...] = ()

    def __init__(self):
        self.requests: list[str] = []
        self.posts: list[tuple[str, dict]] = []   # (each POST: its path and its JSON body)
        self.patches: list[tuple[str, dict]] = []  # (each PATCH: its path and its JSON body)
        self.headers_seen: list[dict] = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002 — (http.server's own name for it)
                pass

            def _answer(self, method):
                fake.requests.append(self.path)
                fake.headers_seen.append({k.lower(): v for k, v in self.headers.items()})
                path, _, query = self.path.partition("?")
                body = {}
                if method in ("POST", "PATCH"):
                    raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                    body = json.loads(raw or b"{}")
                    (fake.posts if method == "POST" else fake.patches).append((path, body))
                if path not in fake.open_paths and not fake.allowed(self.headers):
                    self.send_response(401)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                got = fake.route(method, path, {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}, body)
                if got is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                data = got if isinstance(got, bytes) else json.dumps(got).encode()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg" if isinstance(got, bytes) else "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._answer("GET")

            def do_POST(self):
                self._answer("POST")

            def do_PATCH(self):
                self._answer("PATCH")

            def do_DELETE(self):
                self._answer("DELETE")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def allowed(self, headers) -> bool:
        raise NotImplementedError

    def route(self, method: str, path: str, query: dict, body: dict):
        raise NotImplementedError

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class FakeJellyfin(_JsonFake):
    """A Jellyfin server (``emby``: an Emby one) holding make_media's catalogue: the films in a Movies library (the first
    two in a box set, the first with a second version), the episodes of one show in a TV one, the book and the author's
    second book in an Audiobooks one, and a library of photos nothing is cached from. ``sessions``: what /Sessions
    answers (play() adds one). The key is taken the server's own way only: Jellyfin's Authorization header, Emby's
    X-Emby-Token."""
    open_paths = ("/System/Info/Public",)
    TICKS = 10_000

    def __init__(self, cat: dict, key: str = "jf-key", emby: bool = False):
        self.cat, self.key, self.emby = cat, key, emby
        self.sessions: list[dict] = []
        self.segments = True            # (a release with media segments: Jellyfin's credits)
        self.bare_sessions = False      # (a release whose /Sessions leaves the files out of what's playing)
        root = cat["root"]
        self.folders = [{"Name": "Movies", "Locations": [os.path.join(root, "Movies")], "CollectionType": "movies", "ItemId": "f1"},
                        {"Name": "TV Shows", "Locations": [os.path.join(root, "TV")], "CollectionType": "tvshows", "ItemId": "f2"},
                        {"Name": "Audiobooks", "Locations": [os.path.join(root, "Audiobooks")], "CollectionType": "books", "ItemId": "f3"},
                        {"Name": "Photos", "Locations": [os.path.join(root, "Photos")], "CollectionType": "homevideos", "ItemId": "f4"}]
        self.items: list[dict] = []
        for i, m in enumerate(cat["movies"]):
            src = [self._source(m, "s" + m["key"])] + ([self._source(dict(m, path=m["path"].replace(".mkv", " - 4K.mkv")), "s" + m["key"] + "b")] if i == 0 else [])
            self.items.append({"Id": m["key"], "Name": f"Movie & Friends {i}", "Type": "Movie", "ProductionYear": 2010 + i, "PremiereDate": f"{2010 + i}-01-01T00:00:00Z", "Path": m["path"],
                               "RunTimeTicks": 7_200_000 * self.TICKS, "MediaSources": src, "ProviderIds": {"Imdb": "tt1"} if i else {},
                               "ImageTags": {"Primary": "tag" + m["key"]}, "DateCreated": f"2024-01-0{i + 1}T00:00:00Z", "_lib": "f1", "_box": "8000" if i < 2 else ""})
        self.items.append({"Id": "8000", "Name": "The Friends Collection", "Type": "BoxSet", "_lib": ""})
        self.items.append({"Id": "9000", "Name": "Show's Name", "Type": "Series", "_lib": "f2"})
        for ep in cat["episodes"]:
            self.items.append({"Id": ep["key"], "Name": f"Episode {ep['episode']}", "Type": "Episode", "SeriesName": "Show's Name", "SeriesId": "9000", "SeasonId": f"90{ep['season']:02d}",
                               "ParentIndexNumber": ep["season"], "IndexNumber": ep["episode"], "Path": ep["path"], "RunTimeTicks": 1_800_000 * self.TICKS,
                               "MediaSources": [self._source(ep, "s" + ep["key"])], "ProviderIds": {"Tvdb": "1"}, "SeriesPrimaryImageTag": "showtag",
                               "DateCreated": "2024-02-01T00:00:00Z", "_lib": "f2"})
        for album, name, tracks in (("7000", "Book", cat["tracks"]), ("7100", "Book 2", cat["tracks_b"])):
            self.items.append({"Id": album, "Name": name, "Type": "MusicAlbum", "ProductionYear": 2001 if album == "7000" else 2005, "_lib": "f3", "_artist": "7500"})
            for n, t in enumerate(tracks):
                self.items.append({"Id": t["key"], "Name": f"Chapter {n + 1}", "Type": "AudioBook", "Album": name, "AlbumId": album, "AlbumPrimaryImageTag": "cover" + album, "IndexNumber": n + 1,
                                   "AlbumArtists": [{"Name": "Author", "Id": "7500"}], "Path": t["path"], "RunTimeTicks": t["duration"] * self.TICKS,
                                   "MediaSources": [self._source(t, "s" + t["key"])], "ProviderIds": {}, "DateCreated": "2024-03-01T00:00:00Z", "_lib": "f3"})
        super().__init__()

    def _source(self, f: dict, sid: str) -> dict:
        return {"Id": sid, "Path": f["path"], "Size": f["size"], "Protocol": "File", **({"Bitrate": f["kbps"] * 1000} if f["kbps"] else {}),
                "RunTimeTicks": f.get("duration", 0) * self.TICKS}

    def allowed(self, headers) -> bool:
        if self.emby:
            return headers.get("X-Emby-Token") == self.key
        return f'Token="{self.key}"' in (headers.get("Authorization") or "") and (headers.get("Authorization") or "").startswith("MediaBrowser ")

    def play(self, key: str, position_ms: int = 0, **more) -> dict:
        """Something playing: the item ``key`` at ``position_ms`` — ``more`` over the session's own fields."""
        item = self._public(next(i for i in self.items if i["Id"] == key))
        if self.bare_sessions:
            item = {k: v for k, v in item.items() if k not in ("Path", "MediaSources")}
        s = {"Id": "sess-" + key, "UserName": "me", "Client": "Jellyfin Web", "DeviceName": "Living Room", "RemoteEndPoint": "192.168.1.50",
             "NowPlayingItem": item, "PlayState": {"PositionTicks": position_ms * self.TICKS, "IsPaused": False, "PlayMethod": "DirectPlay", "MediaSourceId": "s" + key}}
        s.update(more)
        self.sessions.append(s)
        return s

    @staticmethod
    def _public(item: dict) -> dict:
        return {k: v for k, v in item.items() if not k.startswith("_")}

    def _listed(self, q: dict) -> dict:
        items = self.items
        if q.get("Ids"):
            items = [i for i in items if i["Id"] in q["Ids"].split(",")]
        if q.get("ParentId"):
            p = q["ParentId"]
            items = [i for i in items if i.get("_lib") == p or i.get("AlbumId") == p or i.get("_box") == p]
        if q.get("AlbumArtistIds"):
            items = [i for i in items if i.get("_artist") == q["AlbumArtistIds"]]
        if q.get("IncludeItemTypes"):
            items = [i for i in items if i["Type"] in q["IncludeItemTypes"].split(",")]
        if q.get("SortBy", "").startswith("DateCreated"):
            items = sorted(items, key=lambda i: i.get("DateCreated", ""), reverse=q.get("SortOrder") == "Descending")
        total = len(items)
        start = int(q.get("StartIndex") or 0)
        items = items[start:start + int(q["Limit"])] if q.get("Limit") else items[start:]
        return {"Items": [self._public(i) for i in items], "TotalRecordCount": total, "StartIndex": start}

    def route(self, method, path, query, body):
        info = {"ServerName": "Den", "Version": "4.8.11.0" if self.emby else "10.11.5", "Id": "0123456789abcdef0123456789abcdef", **({} if self.emby else {"ProductName": "Jellyfin Server"})}
        if path in ("/System/Info/Public", "/System/Info"):
            return info
        if path == "/Library/VirtualFolders":
            return self.folders
        if path == "/Library/Media/Updated" and method == "POST":
            return b""
        if path == "/Items":
            return self._listed(query)
        if path == "/Sessions":
            return self.sessions
        if path.startswith("/Shows/") and path.endswith("/Episodes"):
            show = path.split("/")[2]
            if not any(i["Id"] == show and i["Type"] == "Series" for i in self.items):
                return None
            return self._listed(dict(query, IncludeItemTypes="Episode", ParentId="f2"))
        if path.startswith("/MediaSegments/") and self.segments and not self.emby:
            return {"Items": [{"Type": "Outro", "StartTicks": 6_900_000 * self.TICKS, "EndTicks": 7_200_000 * self.TICKS}] if path.endswith("/" + self.cat["movies"][0]["key"]) else []}
        if path.startswith("/Items/") and path.endswith("/Images/Primary"):
            return b"JPEG:" + path.split("/")[2].encode() + b":" + str(query.get("maxWidth", "full")).encode()
        return None


class FakeAudiobookshelf(_JsonFake):
    """An Audiobookshelf server holding make_media's two books by one author in a library of books, and (``podcasts``) a
    library with one podcast of two episodes. ``sessions``: what's open (play() adds one). ``admin``: whether the key's
    user is one — only an admin is told what's playing."""
    open_paths = ("/status",)

    def __init__(self, cat: dict, key: str = "abs-key", admin: bool = True, podcasts: bool = False):
        self.cat, self.key, self.admin = cat, key, admin
        self.sessions: list[dict] = []
        # its own backups, as its BackupManager keeps them: past backups_to_keep, each one made deletes its oldest
        self.backups: list[dict] = [{"id": "2026-12-01T0300", "createdAt": 1764558000000, "fileSize": 7000000}]
        self.backups_to_keep = 2
        # its Match tab's providers and what each finds (GET /api/search/books), whatever the title
        self.providers = ["google", "audible", "audible.ca", "audiobookcovers", "custom-prov1"]
        self.provider_results: dict[str, list[dict]] = {}
        self.searched: list[str] = []
        self.no_length = False   # (its books' totals missing, as a book scanned without one has: its files' lengths alone)
        root = cat["root"]
        self.libraries = [{"id": "11111111-aaaa-4aaa-8aaa-000000000001", "name": "Books", "mediaType": "book", "createdAt": 1700000000000, "lastUpdate": 1700000500000,
                           "folders": [{"id": "fold1", "fullPath": os.path.join(root, "Audiobooks")}]}]
        self.items: dict[str, dict] = {}
        for n, (name, tracks) in enumerate((("Book", cat["tracks"]), ("Book 2", cat["tracks_b"]))):
            iid = f"22222222-bbbb-4bbb-8bbb-00000000000{n + 1}"
            files = [{"index": i + 1, "ino": t["key"], "metadata": {"filename": os.path.basename(t["path"]), "path": t["path"], "size": t["size"]},
                      "duration": t["duration"] / 1000, "bitRate": 64000 if n else 0, "exclude": False} for i, t in enumerate(tracks)]
            self.items[iid] = {"id": iid, "ino": "9" + str(n), "libraryId": self.libraries[0]["id"], "path": os.path.dirname(tracks[0]["path"]), "mediaType": "book", "updatedAt": 1700000100000 + n,
                               "media": {"id": "m" + str(n), "coverPath": "/metadata/items/" + iid + "/cover.jpg" if not n else None, "audioFiles": files,
                                         "metadata": {"title": name, "authorName": "Author", "authors": [{"id": "33333333-cccc-4ccc-8ccc-000000000001", "name": "Author"}], "asin": "B00X" if not n else None}}}
        if podcasts:
            lid, iid = "11111111-aaaa-4aaa-8aaa-000000000002", "22222222-bbbb-4bbb-8bbb-000000000009"
            self.libraries.append({"id": lid, "name": "Podcasts", "mediaType": "podcast", "createdAt": 1700000900000, "lastUpdate": 1700000950000, "folders": [{"id": "fold2", "fullPath": "/podcasts"}]})
            eps = [{"id": f"ep{i}", "index": i, "title": f"Episode {i}", "publishedAt": 1700000000000 + (3 - i) * 1000,
                    "audioFile": {"ino": f"p{i}", "metadata": {"filename": f"ep{i}.mp3", "path": f"/podcasts/Cast/ep{i}.mp3", "size": 9_000_000}, "duration": 600.5, "bitRate": 128000}} for i in (1, 2)]
            self.items[iid] = {"id": iid, "libraryId": lid, "path": "/podcasts/Cast", "mediaType": "podcast", "updatedAt": 1700000200000,
                               "media": {"coverPath": None, "episodes": eps, "metadata": {"title": "Cast", "author": "Host"}}}
        super().__init__()

    def allowed(self, headers) -> bool:
        return headers.get("Authorization") == "Bearer " + self.key

    def play(self, item_id: str, seconds: float = 0, **more) -> dict:
        """A session open on the item ``item_id``, ``seconds`` into it (the book's time) — ``more`` over its own fields."""
        item = self.items[item_id]
        s = {"id": "sess-" + item_id[-1], "userId": "u1", "libraryId": item["libraryId"], "libraryItemId": item_id, "episodeId": None, "mediaType": item["mediaType"],
             "displayTitle": item["media"]["metadata"]["title"], "displayAuthor": "Author", "duration": 360, "playMethod": 0, "mediaPlayer": "html5",
             "deviceInfo": {"ipAddress": "203.0.113.9", "clientName": "Abs Web", "deviceName": None}, "currentTime": seconds, "updatedAt": int(time.time() * 1000)}
        s.update(more)
        self.sessions.append(s)
        return s

    def _whole(self, item: dict) -> dict:
        out = json.loads(json.dumps(item))
        if item["mediaType"] == "book":
            start = 0.0
            out["media"]["tracks"] = []
            for f in out["media"]["audioFiles"]:
                if not f.get("exclude"):
                    out["media"]["tracks"].append(dict(f, startOffset=start, title=f["metadata"]["filename"]))
                    start += f["duration"]
        return out

    def route(self, method, path, query, body):
        if path == "/status":
            return {"app": "audiobookshelf", "serverVersion": "2.38.0", "isInit": True, "language": "en-us"}
        if path == "/api/libraries":
            return {"libraries": self.libraries}
        if path == "/api/sessions/open":
            return {"sessions": self.sessions, "shareSessions": []} if self.admin else None
        if path == "/api/backups" and method == "GET":
            return {"backups": self.backups, "backupLocation": "/metadata/backups"}
        if path == "/api/backups" and method == "POST":
            at = max([b["createdAt"] for b in self.backups] + [int(time.time() * 1000)]) + 1000
            self.backups.append({"id": f"made-{at}", "createdAt": at, "fileSize": 8000000})
            if len(self.backups) > self.backups_to_keep:
                self.backups.sort(key=lambda b: b["createdAt"])
                self.backups.pop(0)
            return {"backups": self.backups}
        if path.startswith("/api/backups/") and method == "DELETE":
            bid = path.rsplit("/", 1)[1]
            if not any(b["id"] == bid for b in self.backups):
                return None
            self.backups = [b for b in self.backups if b["id"] != bid]
            return {"backups": self.backups}
        if path == "/api/authorize" and method == "POST":
            return {"user": {"type": "root"}, "serverSettings": {"backupsToKeep": self.backups_to_keep}}
        if path == "/api/settings" and method == "PATCH":
            self.backups_to_keep = int(body.get("backupsToKeep") or self.backups_to_keep)
            return {"success": True, "serverSettings": {"backupsToKeep": self.backups_to_keep}}
        if path == "/api/search/providers":
            return {"providers": {"books": [{"value": p, "text": p} for p in self.providers if p != "audiobookcovers"], "podcasts": [{"value": "itunes", "text": "iTunes"}]}}
        if path == "/api/search/books":
            self.searched.append(str(query.get("provider") or ""))
            return list(self.provider_results.get(str(query.get("provider") or ""), []))
        if path == "/api/items/batch/get" and method == "POST":
            return {"libraryItems": [self._whole(self.items[i]) for i in body.get("libraryItemIds") or [] if i in self.items]}
        parts = path.strip("/").split("/")
        if parts[:2] == ["api", "libraries"] and len(parts) == 4 and parts[3] == "items":
            mine = [i for i in self.items.values() if i["libraryId"] == parts[2]]
            if not any(lib["id"] == parts[2] for lib in self.libraries):
                return None
            limit, page = int(query.get("limit") or 0), int(query.get("page") or 0)
            shown = mine[page * limit:(page + 1) * limit] if limit else mine
            return {"results": [{"id": i["id"], "mediaType": i["mediaType"], "media": {"metadata": {"title": i["media"]["metadata"]["title"]}}} for i in shown],
                    "total": len(mine), "limit": limit, "page": page}
        if parts[:2] == ["api", "libraries"] and len(parts) == 4 and parts[3] == "search":   # (its search box: books whose title has the words)
            q = str(query.get("q") or "").casefold()
            hits = [i for i in self.items.values() if i["libraryId"] == parts[2] and i["mediaType"] == "book" and q and q in i["media"]["metadata"]["title"].casefold()]
            return {"book": [{"libraryItem": dict(self._whole(i), media=dict(self._whole(i)["media"], duration=0 if self.no_length else sum(f["duration"] for f in i["media"]["audioFiles"])))} for i in hits],
                    "narrators": [], "tags": [], "genres": [], "series": [], "authors": []}
        if parts[:2] == ["api", "items"] and len(parts) == 4 and parts[3] == "media" and method == "PATCH":  # a book's details edited (its editor's call)
            item = self.items.get(parts[2])
            if item is None:
                return None
            item["media"]["metadata"].update(dict(body.get("metadata") or {}))
            if "tags" in body:
                item["media"]["tags"] = list(body["tags"])
            item["updatedAt"] += 1
            return {"updated": True, "libraryItem": self._whole(item)}
        if parts[:2] == ["api", "items"] and len(parts) == 3:
            return self._whole(self.items[parts[2]]) if parts[2] in self.items else None
        if parts[:2] == ["api", "items"] and len(parts) == 4 and parts[3] == "cover":
            return b"COVER:" + parts[2].encode() + b":" + str(query.get("width") or "raw").encode() if parts[2] in self.items else None
        if parts[:2] == ["api", "authors"] and len(parts) == 3:
            if parts[2] != "33333333-cccc-4ccc-8ccc-000000000001":
                return None
            return {"id": parts[2], "name": "Author", "libraryItems": [{"id": i["id"]} for i in self.items.values() if i["mediaType"] == "book"]}
        return None


class FakePlexTV:
    """plex.tv's PIN sign-in: POST /api/v2/pins gives an id and code; GET /api/v2/pins/<id>
    gives the token once the user has approved (``approved``)."""

    def __init__(self):
        self.approved = False
        self.fail = False
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002 — (http.server's own name for it)
                pass

            def _reply(self, data):
                if fake.fail:
                    self.send_response(503)
                    self.end_headers()
                    return
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                self._reply({"id": 4242, "code": "ABCD1234"})

            def do_GET(self):
                self._reply({"id": 4242, "authToken": "good-token" if fake.approved else None})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


# ---------------------------------------------------------------------------
# Fake TrueNAS JSON-RPC over TLS WebSocket
# ---------------------------------------------------------------------------

def self_signed_cert(directory: str) -> tuple[str, str]:
    """A certificate for the fakes' TLS: the one in tests/fixtures (self-signed, for "localhost", only
    ever used by these fakes), so no openssl is needed — the app's image has none."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
    return os.path.join(here, "localhost.crt"), os.path.join(here, "localhost.key")


class FakeTrueNAS:
    def __init__(self, api_key: str = "good-key", pool: dict | None = None, dataset_props=("metadata", "all"),
                 workdir: str | None = None):
        self.api_key = api_key
        self.calls: list[str] = []
        self.methods_missing: tuple[str, ...] | list[str] = ()   # (core.get_methods leaves these out: an older TrueNAS)
        self.interfaces: list[dict] = []   # (the host's interfaces: [{"name", "aliases": [{"type": "INET", "address"}], "state": {"aliases"}}])
        self.snapshot_api = "pool.snapshot"   # (the snapshot API by TrueNAS version: pool.snapshot.* from 25.04, zfs.snapshot.* before)
        self.snapshot_refused = ""            # (a snapshot refused with this message)
        self.pool_data = pool or {
            "name": "tank", "status": "ONLINE",
            "topology": {
                "data": [{"type": "RAIDZ1", "children": [{}, {}, {}, {}]}],
                "cache": [
                    {"type": "DISK", "disk": "nvme0n1", "status": "ONLINE", "stats": {"size": 480 * 10 ** 9}},
                    {"type": "DISK", "disk": "nvme1n1", "status": "ONLINE", "stats": {}},
                ],
            },
        }
        self.props = dataset_props
        self.per_dataset: dict[str, dict] = {}  # dataset -> {"primarycache":..., "recordsize": bytes, ...}
        self.recordsize, self.recordsize_bytes = "128K", 131072
        workdir = workdir or tempfile.mkdtemp()
        cert, key = self_signed_cert(workdir)
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(cert, key)
        import socket
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.url = f"https://127.0.0.1:{self.sock.getsockname()[1]}"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, raw):
        conn = raw
        try:
            conn = self.ctx.wrap_socket(raw, server_side=True)
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                buf += chunk
            head = buf.decode("latin-1")
            if "GET /api/current " not in head:
                conn.sendall(b"HTTP/1.1 404 Not Found\r\n\r\n")
                return
            key = next(ln.split(":", 1)[1].strip() for ln in head.split("\r\n") if ln.lower().startswith("sec-websocket-key"))
            accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            conn.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
            authed = False
            while True:
                msg = self._recv(conn)
                if msg is None:
                    return
                req = json.loads(msg)
                self.calls.append(req["method"])
                error = None
                result = None
                # an unrelated notification first, to test the client skips it
                self._send(conn, json.dumps({"jsonrpc": "2.0", "method": "collection_update", "params": {}}))
                if req["method"] == "auth.login_with_api_key":
                    authed = req["params"][0] == self.api_key
                    result = authed
                elif not authed:
                    self._send(conn, json.dumps({"jsonrpc": "2.0", "id": req["id"], "error": {"code": 13, "message": "Not authenticated"}}))
                    continue
                elif req["method"] == "test.error":
                    self._send(conn, json.dumps({"jsonrpc": "2.0", "id": req["id"],
                                                 "error": {"code": 22, "message": "EINVAL", "data": {"reason": "no such thing"}}}))
                    continue
                elif req["method"] == "test.garbage":
                    self._send(conn, "this is not json")
                    continue
                elif req["method"] == "core.get_methods":  # (every method this TrueNAS has, by name; methods_missing: left out)
                    have = ["auth.login_with_api_key", "system.version", "system.host_id", "interface.query", "pool.query", "pool.dataset.query", "zfs.dataset.query", "disk.query",
                            "app.query", "app.pull_images", "app.redeploy", "app.stop", "app.start", "app.image.query", "pool.snapshottask.query", "core.get_methods"] + \
                           [self.snapshot_api + x for x in (".query", ".create", ".delete", ".rollback")]
                    result = {m: {"description": ""} for m in have if m not in self.methods_missing}
                elif req["method"] == "system.version":
                    result = "TrueNAS-25.10.0"
                elif req["method"] == "system.host_id":
                    result = "d41d8cd98f00b204e9800998ecf8427e"
                elif req["method"] == "interface.query":
                    result = self.interfaces  # (a test gives the host its interfaces: [{"name", "aliases": [{"type": "INET", "address"}], "state": {"aliases"}}])
                elif req["method"] == "pool.query":
                    result = [self.pool_data]
                elif req["method"] == "pool.dataset.query":
                    ds = req["params"][0][0][2]
                    # Like a real system: common fields only, no primarycache/secondarycache.
                    result = [{"id": ds, "name": ds, "compression": {"value": "LZ4", "rawvalue": "lz4"}, "atime": {"value": "ON", "rawvalue": "on"},
                               "recordsize": {"value": self.recordsize, "rawvalue": str(self.recordsize_bytes)}}]
                elif req["method"] == "zfs.dataset.query":
                    ds = req["params"][0][0][2]
                    wanted = ((req["params"][1] if len(req["params"]) > 1 else {}).get("extra") or {}).get("properties") or []
                    o = self.per_dataset.get(ds, {})
                    pc, sc = o.get("primarycache", self.props[0]), o.get("secondarycache", self.props[1])
                    rsb = o.get("recordsize", self.recordsize_bytes)
                    rsv = f"{rsb // 1048576}M" if rsb >= 1048576 else f"{rsb // 1024}K"
                    allp = {"primarycache": {"value": pc, "rawvalue": pc, "source": "LOCAL"},
                            "secondarycache": {"value": sc, "rawvalue": sc, "source": "INHERITED"},
                            "recordsize": {"value": rsv, "rawvalue": str(rsb), "source": "LOCAL"}}
                    result = [{"id": ds, "name": ds, "properties": {k: v for k, v in allp.items() if k in wanted}}]
                elif req["method"] == "disk.query":
                    result = [{"name": "nvme1n1", "size": 480 * 10 ** 9}]
                elif req["method"] == "pool.snapshottask.query":  # (the periodic snapshot tasks: one, recursive, over the whole pool unless a test says)
                    result = getattr(self, "snapshot_tasks", [{"id": 1, "dataset": "tank", "recursive": True, "exclude": [], "enabled": True}])
                # the snapshot API by TrueNAS version: pool.snapshot.* from 25.04, zfs.snapshot.* before (snapshot_api
                # says which this fake TrueNAS has; the other name is "Method does not exist", as TrueNAS answers)
                elif req["method"].endswith((".snapshot.query", ".snapshot.delete", ".snapshot.create", ".snapshot.rollback")) and \
                        req["method"].rsplit(".", 1)[0] != self.snapshot_api:
                    self.snapshot_calls = getattr(self, "snapshot_calls", []) + [req["method"]]
                    error = {"code": -32601, "message": "Method does not exist", "data": {"reason": f"Method {req['method']} does not exist"}}
                elif req["method"].endswith(".snapshot.query"):
                    self.snapshot_calls = getattr(self, "snapshot_calls", []) + [req["method"]]
                    ds = req["params"][0][0][2]
                    result = [{"name": f"{ds}@{n}", "dataset": ds, "properties": {"creation": {"rawvalue": str(int(at))}}} for n, at in getattr(self, "snapshots", {}).get(ds, [])]
                elif req["method"].endswith(".snapshot.delete"):
                    self.snapshot_calls = getattr(self, "snapshot_calls", []) + [req["method"]]
                    ds, _, n = req["params"][0].partition("@")
                    self.snapshots = getattr(self, "snapshots", {})
                    self.snapshots[ds] = [x for x in self.snapshots.get(ds, []) if x[0] != n]
                    result = True
                elif req["method"].endswith(".snapshot.rollback"):
                    self.snapshot_calls = getattr(self, "snapshot_calls", []) + [req["method"]]
                    self.rolled_back = getattr(self, "rolled_back", []) + [req["params"][0]]
                    result = True
                elif req["method"].endswith(".snapshot.create"):
                    self.snapshot_calls = getattr(self, "snapshot_calls", []) + [req["method"]]
                    spec = req["params"][0]
                    if self.snapshot_refused:
                        error = {"code": 1, "message": self.snapshot_refused}
                    else:
                        self.snapshots = getattr(self, "snapshots", {})
                        self.snapshots.setdefault(spec["dataset"], []).append((spec["name"], time.time()))
                        result = True
                elif req["method"] in ("app.pull_images", "app.redeploy", "app.stop", "app.start"):  # (an app updated, restarted, stopped or started: noted)
                    self.apps_called = getattr(self, "apps_called", []) + [(req["method"], req.get("params"))]
                    result = True
                else:
                    result = None
                if error:
                    self._send(conn, json.dumps({"jsonrpc": "2.0", "id": req["id"], "error": error}))
                    continue
                # A big reply exercises the 16-bit length path.
                self._send(conn, json.dumps({"jsonrpc": "2.0", "id": req["id"], "result": result, "pad": "x" * 300}))
        except (OSError, ssl.SSLError, ValueError, IndexError):
            return
        finally:
            try:
                conn.close()
            except OSError:
                pass

    @staticmethod
    def _recv(conn):
        def rd(n):
            out = b""
            while len(out) < n:
                c = conn.recv(n - len(out))
                if not c:
                    raise OSError("closed")
                out += c
            return out
        try:
            b1, b2 = rd(2)
        except OSError:
            return None
        if b1 & 0x0F == 0x8:
            return None
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack("!H", rd(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", rd(8))[0]
        mask = rd(4)
        data = rd(n)
        return bytes(b ^ mask[i % 4] for i, b in enumerate(data)).decode()

    @staticmethod
    def _send(conn, text):
        data = text.encode()
        n = len(data)
        head = bytes([0x81]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack("!H", n) if n < 65536 else bytes([127]) + struct.pack("!Q", n))
        conn.sendall(head + data)

    def close(self):
        self.sock.close()


def make_proc(root: str, mount_point: str, dataset: str = "tank/plexfiles", l2_asize: int = 311 * 10 ** 9,
              extra: tuple = ()) -> str:
    """A fake /proc with arcstats and a mountinfo entry for the media dir.

    ``extra`` adds more (mount point, dataset) pairs, e.g. a child dataset."""
    proc = os.path.join(root, "proc")
    os.makedirs(os.path.join(proc, "spl/kstat/zfs"), exist_ok=True)
    os.makedirs(os.path.join(proc, "self"), exist_ok=True)
    stats = {"hits": 940000, "misses": 60000, "size": 48 * 2 ** 30, "c_max": 56 * 2 ** 30,
             "memory_free_bytes": 8 * 2 ** 30, "l2_hits": 5000, "l2_misses": 2000, "l2_size": l2_asize + 10 ** 9, "l2_asize": l2_asize}
    with open(os.path.join(proc, "spl/kstat/zfs/arcstats"), "w") as fh:
        fh.write("13 1 0x01 147 39984 1 1\nname                            type data\n")
        fh.writelines(f"{k:<32}4    {v}\n" for k, v in stats.items())
    with open(os.path.join(proc, "self/mountinfo"), "w") as fh:
        fh.write("22 1 0:21 / / rw,relatime - overlay overlay rw\n")
        esc = mount_point.replace(" ", "\\040")
        fh.write(f"300 22 0:55 /plexfiles {esc} ro,relatime - zfs {dataset} ro,xattr\n")
        for i, (mp, ds) in enumerate(extra):
            esc = mp.replace(" ", "\\040")
            fh.write(f"{301 + i} 22 0:{56 + i} / {esc} ro,relatime - zfs {ds} ro,xattr\n")
    return proc


def make_sys(root: str, params: dict) -> str:
    """A fake /sys with ZFS module parameters."""
    sysdir = os.path.join(root, "sys")
    pdir = os.path.join(sysdir, "module/zfs/parameters")
    os.makedirs(pdir, exist_ok=True)
    for k, v in params.items():
        with open(os.path.join(pdir, k), "w") as fh:
            fh.write(f"{v}\n")
    return sysdir


# ------------------------------------------------------------------ MQTT broker
class _MQTTConn(list):
    """One connection to the fake broker: [sock, [patterns], will] (as the tests unpack it), and what it said in CONNECT."""
    version = 4
    cid = ""
    will_delay = 0
    session_expiry = 0


class FakeMQTTBroker:
    """A tiny MQTT broker: one login, retained messages, subscriptions, last wills. ``versions``: the protocol versions it
    speaks, 4 (3.1.1) and 5 (5.0); one that speaks only 3.1.1 answers a 5.0 CONNECT as ``refuse5`` says: "connack" (a
    3.1.1 CONNACK refusing the version, 0x01 [MQTT-3.1.2-2]), "connack5" (5.0's 0x84 Unsupported Protocol Version
    [MQTT5-3.1.2-2]) or "hangup" (closes without a word). In 5.0 it keeps sessions for their Session Expiry Interval and
    holds a last will for its Will Delay Interval: a new connection to the session within it and the will isn't sent
    [MQTT5-3.1.3-9]; a new session (Clean Start) ends the old one, will and all. ``refuse_subs``: topic filters it refuses
    (SUBACK 0x87 in 5.0, 0x80 in 3.1.1); ``connack_props``: 5.0 properties added to CONNACK (raw bytes, after the length).
    ``packets``: (connection number, version, first byte, body) for everything clients sent, in arrival order."""

    def __init__(self, username="ha", password="secret", tls_dir=None, versions=(4, 5), refuse5="connack"):
        import socket as _s
        self.username, self.password = username, password
        self.versions, self.refuse5 = tuple(versions), refuse5
        self.tls = None
        if tls_dir:  # TLS on, with a self-signed certificate
            cert, key = self_signed_cert(tls_dir)
            self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.tls.load_cert_chain(cert, key)
        self.retained: dict = {}
        self.published: list = []  # (topic, payload, retain) in arrival order
        self.connects: list = []  # (client_id, username, accepted)
        self.protocols: list = []  # the protocol version of each CONNECT, in order
        self.packets: list = []  # (connection number, version, first byte, body)
        self.clients: list = []  # [sock, [patterns], will] (_MQTTConn)
        self.sessions: dict = {}  # 5.0 client ID -> when its session expires (inf while connected)
        self.pending_wills: dict = {}  # 5.0 client ID -> (timer, will): a will waiting out its delay
        self.refuse_subs: set = set()
        self.connack_props = b""
        self.active = 0  # connections still being served (including ones winding down)
        self._n = 0
        self.lock = threading.Lock()
        self.srv = _s.socket()
        self.srv.setsockopt(_s.SOL_SOCKET, _s.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self.closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        self.closed = True
        self.srv.close()
        with self.lock:
            for c in self.clients:
                try:
                    c[0].close()
                except OSError:
                    pass
            for timer, _ in self.pending_wills.values():
                timer.cancel()
            self.pending_wills.clear()

    def _gone(self, conn, will):
        """A connection ended without a clean goodbye: its will now, or (5.0, with a delay) once the delay has passed."""
        if not will:
            return
        if conn.version == 5 and conn.will_delay:
            def fire(cid=conn.cid):
                with self.lock:
                    got = self.pending_wills.pop(cid, None)
                if got:
                    self._route(*got[1])
            timer = threading.Timer(min(conn.will_delay, conn.session_expiry or conn.will_delay), fire)
            timer.daemon = True
            with self.lock:
                old = self.pending_wills.pop(conn.cid, None)
                self.pending_wills[conn.cid] = (timer, will)
            if old:
                old[0].cancel()
            timer.start()
        else:
            self._route(*will)

    def drop_clients(self):
        """Cut every connection without a goodbye (as if the network failed)."""
        with self.lock:
            clients, self.clients = self.clients, []
        for conn in clients:
            sock, _, will = conn
            try:
                sock.shutdown(2)
                sock.close()
            except OSError:
                pass
            if conn.version == 5:
                with self.lock:
                    self.sessions[conn.cid] = time.time() + conn.session_expiry
            self._gone(conn, will)

    def kick(self, code, reason=""):
        """End every 5.0 connection with a DISCONNECT carrying ``code`` (and a Reason String), as a broker may."""
        with self.lock:
            clients = [c for c in self.clients if c.version == 5]
        for conn in clients:
            props = (b"\x1f" + struct.pack("!H", len(reason.encode())) + reason.encode()) if reason else b""
            try:
                conn[0].sendall(self._packet(0xE0, bytes([code, len(props)]) + props))
            except OSError:
                pass

    def reset(self, timeout=10.0):
        """Cut every connection, wait until they've all finished, then forget everything."""
        import time as _t
        self.drop_clients()
        end = _t.time() + timeout
        while self.active and _t.time() < end:
            _t.sleep(0.02)
        with self.lock:
            for timer, _ in self.pending_wills.values():
                timer.cancel()
            self.pending_wills.clear()
            self.sessions.clear()
            self.retained.clear()
            self.published.clear()
            self.connects.clear()
            self.protocols.clear()
            self.packets.clear()
            self.refuse_subs.clear()
            self.connack_props = b""

    def inject(self, topic, payload):
        """Publish as if another client (Home Assistant) sent it."""
        self._route(topic, payload.encode() if isinstance(payload, str) else payload, False)

    def state(self, topic):
        with self.lock:
            return self.retained.get(topic)

    def retained_now(self) -> dict:
        """A copy of the retained messages, taken under the lock: the broker's threads add to them while a test reads."""
        with self.lock:
            return dict(self.retained)

    @staticmethod
    def _str(data, i):
        n = struct.unpack("!H", data[i:i + 2])[0]
        return data[i + 2:i + 2 + n], i + 2 + n

    @staticmethod
    def _vbi(data, i):
        value, mult = 0, 1
        while True:
            b = data[i]
            value += (b & 0x7F) * mult
            mult *= 128
            i += 1
            if not b & 0x80:
                return value, i

    @classmethod
    def _props(cls, data, i):
        """5.0 properties at data[i]: {identifier: value} for the four-byte ones the client sends, and where they end."""
        n, i = cls._vbi(data, i)
        end, out = i + n, {}
        while i < end:
            pid = data[i]
            if pid in (0x11, 0x18, 0x27, 0x02):
                out[pid] = struct.unpack("!I", data[i + 1:i + 5])[0]
                i += 5
            else:  # (nothing else is expected from this client: stop reading)
                out[pid] = None
                i = end
        return out, end

    @staticmethod
    def _packet(kind, body):
        n, length = len(body), b""
        while True:
            byte, n = n % 128, n // 128
            length += bytes([byte | (0x80 if n else 0)])
            if not n:
                break
        return bytes([kind]) + length + body

    def _accept(self):
        while not self.closed:
            try:
                sock, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(sock,), daemon=True).start()

    def _recv(self, sock, n):
        buf = b""
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError
            buf += chunk
        return buf

    def _read(self, sock):
        kind = self._recv(sock, 1)[0]
        mult, length = 1, 0
        while True:
            b = self._recv(sock, 1)[0]
            length += (b & 0x7F) * mult
            mult *= 128
            if not b & 0x80:
                break
        return kind, self._recv(sock, length) if length else b""

    def _send_publish(self, conn, kind, topic, payload):
        props = b"\x00" if conn.version == 5 else b""
        conn[0].sendall(self._packet(kind, struct.pack("!H", len(topic.encode())) + topic.encode() + props + payload))

    def _route(self, topic, payload, retain):
        from dionysus.mqttclient import topic_matches
        with self.lock:
            self.published.append((topic, payload, retain))
            if retain:
                if payload:
                    self.retained[topic] = payload
                else:
                    self.retained.pop(topic, None)
            targets = [c for c in self.clients if any(topic_matches(p, topic) for p in c[1])]
        for c in targets:
            try:
                self._send_publish(c, 0x30, topic, payload)
            except OSError:
                pass

    def _serve(self, sock):
        from dionysus.mqttclient import topic_matches
        entry = None
        clean_end = False
        with self.lock:
            self.active += 1
            self._n += 1
            number = self._n
        try:
            if self.tls:
                sock = self.tls.wrap_socket(sock, server_side=True)
            kind, data = self._read(sock)
            if kind != 0x10:
                return
            _, i = self._str(data, 0)
            version, flags = data[i], data[i + 1]
            self.protocols.append(version)
            self.packets.append((number, version, kind, data))
            i += 4
            if version not in self.versions:
                if version == 5 and self.refuse5 == "connack":
                    sock.sendall(self._packet(0x20, bytes([0, 1])))
                elif version == 5 and self.refuse5 == "connack5":
                    sock.sendall(self._packet(0x20, bytes([0, 0x84, 0])))
                return
            conn = _MQTTConn([sock, [], None])
            conn.version = version
            if version == 5:
                p, i = self._props(data, i)
                conn.session_expiry = p.get(0x11) or 0
            cid, i = self._str(data, i)
            conn.cid = cid.decode()
            will = None
            if flags & 0x04:
                if version == 5:
                    wp, i = self._props(data, i)
                    conn.will_delay = wp.get(0x18) or 0
                wt, i = self._str(data, i)
                wm, i = self._str(data, i)
                will = (wt.decode(), wm, bool(flags & 0x20))
            user = pw = b""
            if flags & 0x80:
                user, i = self._str(data, i)
            if flags & 0x40:
                pw, i = self._str(data, i)
            ok = user.decode() == self.username and pw.decode() == self.password
            self.connects.append((cid.decode(), user.decode(), ok))
            if version == 5:
                present = 0
                with self.lock:
                    pending = self.pending_wills.pop(conn.cid, None)
                    had = self.sessions.get(conn.cid, 0) > time.time()
                if pending:
                    pending[0].cancel()
                if ok and not flags & 0x02 and had:
                    present = 1  # the session resumed: its will isn't sent [MQTT5-3.1.3-9]
                elif pending:
                    self._route(*pending[1])  # a new session ends the old one, and its will goes now
                code = 0 if ok else 0x87  # (Not authorized: as the 3.1.1 answer, 5)
                connack = self._packet(0x20, bytes([present if ok else 0, code]) + bytes([len(self.connack_props)]) + self.connack_props)
            else:
                connack = self._packet(0x20, bytes([0, 0 if ok else 5]))
            if not ok:
                sock.sendall(connack)
                return
            conn[2] = will
            entry = conn
            with self.lock:  # (the connection is the broker's before CONNACK goes: a client that has its CONNACK can be dropped at once)
                self.clients.append(entry)
                if version == 5:
                    self.sessions[conn.cid] = float("inf")
            sock.sendall(connack)
            while True:
                kind, data = self._read(sock)
                self.packets.append((number, version, kind, data))
                t = kind & 0xF0
                if t == 0x30:
                    n = struct.unpack("!H", data[:2])[0]
                    j = 2 + n
                    if version == 5:
                        _, j = self._props(data, j)
                    self._route(data[2:2 + n].decode(), data[j:], bool(kind & 1))
                elif t == 0x80:
                    pid, j, topics = data[:2], 2, []
                    if version == 5:
                        _, j = self._props(data, j)
                    while j < len(data):
                        tp, j = self._str(data, j)
                        j += 1
                        topics.append(tp.decode())
                    granted = [tp for tp in topics if tp not in self.refuse_subs]
                    entry[1].extend(granted)
                    codes = bytes([0 if tp in granted else (0x87 if version == 5 else 0x80) for tp in topics])
                    sock.sendall(self._packet(0x90, pid + (b"\x00" if version == 5 else b"") + codes))
                    with self.lock:
                        matches = [(tp, v) for tp, v in self.retained.items()
                                   for p in granted if topic_matches(p, tp)]
                    for tp, v in matches:
                        self._send_publish(entry, 0x31, tp, v)
                elif t == 0xC0:
                    sock.sendall(self._packet(0xD0, b""))
                elif t == 0xE0:
                    if not data or data[0] != 0x04:  # a clean goodbye: no last will (5.0's 0x04 asks for it)
                        entry[2] = None
                    clean_end = True
                    return
        except (ConnectionError, OSError, IndexError, struct.error, ssl.SSLError):
            pass
        finally:
            with self.lock:
                gone = entry in self.clients
                if gone:
                    self.clients.remove(entry)
                if entry is not None and gone and entry.version == 5:
                    self.sessions[entry.cid] = time.time() + entry.session_expiry
            if entry and gone and entry[2]:
                if clean_end:
                    self._route(*entry[2])
                else:
                    self._gone(entry, entry[2])
            try:
                sock.close()
            except OSError:
                pass
            with self.lock:
                self.active -= 1


# ---------------------------------------------------------------------------
# Fake Syncthing REST API
# ---------------------------------------------------------------------------

ST_MY_ID = "AAAAAAA-BBBBBBB-CCCCCCC-DDDDDDD-EEEEEEE-FFFFFFF-GGGGGGG-HHHHHHH"
ST_OTHER_ID = "ZZZZZZZ-YYYYYYY-XXXXXXX-WWWWWWW-VVVVVVV-UUUUUUU-TTTTTTT-SSSSSSS"


class FakeSyncthing:
    """Syncthing's REST API as far as the app asks it (dionysus/syncthing.py): the system's status and version, the
    config's folders and devices, the connections, a folder's status and ignore patterns — and what the app may change:
    a folder's settings (PATCH /rest/config/folders/<id>), its ignore patterns (POST /rest/db/ignores), a scan. Any key
    but its own is refused (403, as Syncthing does). ``folders``: as Syncthing's config lists them; ``plain``: answers
    HTML instead of JSON (something else at the address)."""

    def __init__(self, api_key: str = "st-key", folders: list | None = None, my_id: str = ST_MY_ID, other_id: str = ST_OTHER_ID):
        self.api_key, self.my_id, self.other_id = api_key, my_id, other_id
        self.devices: list[dict[str, Any]] = [{"deviceID": my_id, "name": "Starlit NAS"}, {"deviceID": other_id, "name": "Cottage NAS"}]
        self.folders: list[dict] = folders if folders is not None else []
        self.connected: dict[str, bool] = {other_id: True}
        self.connections_address: dict[str, str] = {}  # device -> "host:port" it's connected from
        self.connection_type: dict[str, str] = {}  # device -> "tcp-client" | "relay-client" …
        self.options: dict = {"globalAnnounceEnabled": True, "localAnnounceEnabled": True, "relaysEnabled": True, "natEnabled": True}
        self.ignores: dict[str, list[str]] = {}
        self.folder_status: dict[str, dict] = {}
        self.listing: dict[str, list[str]] = {}  # folder id -> the names at its top level (/rest/db/browse)
        self.need: dict[str, list[str]] = {}  # folder id -> files still to come here (/rest/db/need)
        self.remote_need: dict[tuple[str, str], list[str]] = {}  # (folder id, device) -> files that device still needs (/rest/db/remoteneed)
        self.start_time = "2026-01-01T00:00:00.123456789Z"  # when it last started (/rest/system/status startTime): long before any test's dataset
        self.last_scan: dict[str, str] = {}  # folder id -> when it last finished a scan (/rest/stats/folder lastScan)
        self.records: dict[tuple[str, str], bool] = {}  # (folder id, file) -> whether its record here says deleted (/rest/db/file); others unknown
        self.calls: list[tuple[str, str]] = []
        self.plain = False
        self.missing: set[str] = set()  # paths this release "hasn't got" (404), for the API compatibility light
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002 — (http.server's own name for it)
                pass

            def _reply(self, data, code=200):
                body = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _route(self):
                path, _, q = self.path.partition("?")
                params = dict(urllib.parse.parse_qsl(q))
                fake.calls.append((self.command, path))
                if fake.plain:
                    body = b"<html>not syncthing</html>"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return None
                if self.command == "GET" and path == "/rest/noauth/health":  # (no key needed: how a Syncthing is found)
                    return self._reply({"status": "OK"})
                if self.headers.get("X-API-Key") != fake.api_key:
                    body = b"Not Authorized"
                    self.send_response(403)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return None
                n = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(n) or b"{}") if n else {}
                if any(path == m or (m.endswith("/") and path.startswith(m)) for m in fake.missing):
                    return self._reply({"error": "404 page not found"}, 404)
                folder = next((f for f in fake.folders if f.get("id") == params.get("folder")), None)
                if folder is not None and folder.get("paused") and path in ("/rest/db/need", "/rest/db/remoteneed", "/rest/db/browse", "/rest/folder/errors"):
                    body = b"no such folder\n"  # (as Syncthing answers for a paused folder: its database isn't running)
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return None
                if self.command == "GET" and path == "/rest/system/status":
                    return self._reply({"myID": fake.my_id, "uptime": 100, "startTime": fake.start_time})
                if self.command == "GET" and path == "/rest/stats/folder":
                    return self._reply({f["id"]: {"lastScan": fake.last_scan.get(f["id"], "0001-01-01T00:00:00Z")} for f in fake.folders})
                if self.command == "GET" and path == "/rest/db/file":
                    gone = fake.records.get((params.get("folder", ""), params.get("file", "")))
                    if gone is None:
                        return self._reply({"error": "no such object in the index"}, 404)
                    rec = {"name": params.get("file"), "deleted": gone}
                    return self._reply({"local": rec, "global": rec, "availability": []})
                if self.command == "GET" and path == "/rest/system/version":
                    return self._reply({"version": "v1.29.2", "os": "linux", "arch": "amd64"})
                if self.command == "GET" and path == "/rest/config":
                    return self._reply({"version": 37, "folders": fake.folders, "devices": fake.devices, "options": fake.options})
                if self.command == "GET" and path == "/rest/system/connections":
                    return self._reply({"connections": {d: {"connected": on, "address": fake.connections_address.get(d, ""), "type": fake.connection_type.get(d, "tcp-client" if on else "")} for d, on in fake.connected.items()}})
                if self.command == "GET" and path == "/rest/db/status":
                    if folder is None:
                        return self._reply({"error": "no such folder"}, 404)
                    return self._reply(fake.folder_status.get(folder["id"]) or {"state": "idle", "needFiles": 0, "needBytes": 0, "globalFiles": 3})
                if path == "/rest/db/ignores":
                    if folder is None:
                        return self._reply({"error": "no such folder"}, 404)
                    if self.command == "POST":
                        fake.ignores[folder["id"]] = list(data.get("ignore") or [])
                    return self._reply({"ignore": fake.ignores.get(folder["id"]) or [], "expanded": []})
                if self.command == "GET" and path == "/rest/db/browse":
                    if folder is None:
                        return self._reply({"error": "no such folder"}, 404)
                    return self._reply([{"name": n, "type": "FILE_INFO_TYPE_DIRECTORY", "modTime": "2026-01-01T00:00:00Z"} for n in fake.listing.get(folder["id"]) or []])
                if self.command == "GET" and path == "/rest/db/need":
                    if folder is None:
                        return self._reply({"error": "no such folder"}, 404)
                    names = fake.need.get(folder["id"]) or []
                    return self._reply({"progress": [{"name": n} for n in names[:1]], "queued": [{"name": n} for n in names[1:]], "rest": [], "page": 1, "perpage": 500})
                if self.command == "GET" and path == "/rest/db/remoteneed":
                    if folder is None:
                        return self._reply({"error": "no such folder"}, 404)
                    return self._reply({"files": [{"name": n} for n in fake.remote_need.get((folder["id"], params.get("device", ""))) or []], "page": 1, "perpage": 500})
                if self.command == "POST" and path == "/rest/db/scan":
                    return self._reply({})
                if self.command == "POST" and path == "/rest/config/folders":
                    fake.folders.append(dict(data))
                    return self._reply({})
                if self.command == "PATCH" and path.startswith("/rest/config/folders/"):
                    fid = urllib.parse.unquote(path.rsplit("/", 1)[1])
                    f = next((f for f in fake.folders if f.get("id") == fid), None)
                    if f is None:
                        return self._reply({"error": "no such folder"}, 404)
                    f.update(data)
                    return self._reply({})
                if self.command == "PATCH" and path.startswith("/rest/config/devices/"):
                    did = urllib.parse.unquote(path.rsplit("/", 1)[1])
                    d = next((d for d in fake.devices if d.get("deviceID") == did), None)
                    if d is None:
                        return self._reply({"error": "no such device"}, 404)
                    d.update(data)
                    return self._reply({})
                return self._reply({"error": "unknown"}, 404)

            do_GET = do_POST = do_PATCH = _route

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def folder(self, fid: str, path: str, label: str = "", **more) -> dict:
        """A folder added to the config, shared with the other device, set up as Dionysus likes it unless ``more`` says."""
        f = {"id": fid, "label": label or fid, "path": path, "paused": False, "order": "smallestFirst", "fsWatcherEnabled": True, "rescanIntervalS": 3600,
             "devices": [{"deviceID": self.my_id}, {"deviceID": self.other_id}]}
        f.update(more)
        self.folders.append(f)
        return f

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
