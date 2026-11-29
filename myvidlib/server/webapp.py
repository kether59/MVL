"""Serveur web local style Netflix : catalogue, lecture, utilisateurs, favoris."""

from __future__ import annotations

import html
import mimetypes
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, unquote, urlparse

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from myvidlib.config import get_settings
from myvidlib.core.services.users import UserService
from myvidlib.db.engine import session_scope
from myvidlib.db.models import Episode, MediaType, Movie, Season, Series, SeriesType, WatchedStatus
from myvidlib.utils.logging import get_logger

logger = get_logger("server.web")

_server: Optional[ThreadingHTTPServer] = None
_thread: Optional[threading.Thread] = None

CSS = """
:root{--bg:#141414;--card:#181818;--text:#fff;--muted:#b3b3b3;--accent:#e50914}
*{box-sizing:border-box}
body{margin:0;font-family:Helvetica Neue,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--text)}
a{color:inherit;text-decoration:none}
header{position:sticky;top:0;z-index:20;display:flex;gap:20px;align-items:center;flex-wrap:wrap;
  padding:14px 32px;background:linear-gradient(180deg,rgba(0,0,0,.95),rgba(0,0,0,.55))}
.logo{color:var(--accent);font-weight:800;font-size:22px}
header nav a{color:var(--muted);font-size:14px;margin-right:14px}
header nav a:hover,header nav a.active{color:#fff}
.userbar select,button,.chip{background:#333;color:#fff;border:0;border-radius:4px;padding:6px 10px;cursor:pointer}
.chip{display:inline-block;margin:2px;font-size:12px}
.chip.on{background:var(--accent)}
.hero{position:relative;min-height:48vh;display:flex;align-items:flex-end;background:#000 center/cover no-repeat;
  padding:48px 32px 32px;margin-bottom:8px}
.hero::after{content:"";position:absolute;inset:0;
  background:linear-gradient(90deg,rgba(0,0,0,.88) 15%,rgba(0,0,0,.25) 65%),linear-gradient(0deg,var(--bg),transparent 45%)}
.hero-content{position:relative;z-index:1;max-width:560px}
.hero h1{font-size:42px;margin:0 0 10px;text-shadow:0 2px 12px #000}
.hero p{color:var(--muted);line-height:1.45;margin:0 0 16px;font-size:14px}
.btn{display:inline-block;padding:10px 18px;border-radius:4px;font-weight:700;font-size:13px;margin:4px 6px 4px 0}
.btn-play{background:#fff;color:#000}.btn-info{background:rgba(109,109,110,.75);color:#fff}
.btn-fav{background:#333}.btn-fav.on{background:var(--accent)}
.section{padding:8px 32px 24px}.section h2{font-size:17px;margin:0 0 10px}
.row{display:flex;gap:8px;overflow-x:auto;padding-bottom:8px}
.tile{flex:0 0 140px;transition:transform .2s}.tile:hover{transform:scale(1.07)}
.tile img,.tile .ph{width:140px;height:210px;object-fit:cover;border-radius:4px;background:#222;display:block}
.tile .ph{display:flex;align-items:center;justify-content:center;color:#555;font-size:28px}
.tile .cap{font-size:11px;margin-top:5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:12px}
.detail{padding:0 32px 48px}
.detail-top{display:flex;gap:24px;flex-wrap:wrap;margin-top:-60px;position:relative;z-index:2}
.detail-poster{width:180px;border-radius:6px;box-shadow:0 8px 24px #000}
video{width:100%;max-width:960px;background:#000;border-radius:6px;margin:16px 0}
.eps{width:100%;border-collapse:collapse;margin-top:16px}
.eps th,.eps td{text-align:left;padding:9px 6px;border-bottom:1px solid #333;font-size:13px}
.eps tr:hover{background:#1f1f1f}
footer{padding:32px;color:#555;font-size:12px}
"""


def _shell(title: str, body: str, active: str = "", user_id: int = 1) -> bytes:
    def nav(href: str, label: str) -> str:
        cls = "active" if active == href else ""
        return f'<a class="{cls}" href="{href}">{label}</a>'

    users_opts = ""
    try:
        with session_scope() as s:
            svc = UserService(s)
            svc.ensure_default_user()
            s.commit()
            for u in svc.list_users():
                sel = " selected" if u.id == user_id else ""
                users_opts += f'<option value="{u.id}"{sel}>{html.escape(u.display_name or u.username)}</option>'
    except Exception:
        users_opts = f'<option value="{user_id}">Local</option>'

    doc = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{html.escape(title)} — MyVidLib</title>
<style>{CSS}</style></head><body>
<header>
  <a class="logo" href="/">MyVidLib</a>
  <nav>
    {nav("/", "Accueil")}
    {nav("/movies", "Films")}
    {nav("/series", "Séries")}
    {nav("/anime", "Animés")}
    {nav("/favorites", "Favoris")}
  </nav>
  <div class="userbar">
    <form method="get" action="/setuser" style="display:inline">
      <select name="uid" onchange="this.form.submit()">{users_opts}</select>
    </form>
  </div>
</header>
{body}
<footer>MyVidLib LAN · lecture locale · multi-profils</footer>
</body></html>"""
    return doc.encode("utf-8")


def _poster(url: Optional[str], cls: str = "") -> str:
    if url:
        return f'<img class="{cls}" src="{html.escape(url)}" alt="" loading="lazy"/>'
    return f'<div class="ph {cls}">▶</div>'


def _tile(href: str, title: str, sub: str, poster: Optional[str]) -> str:
    return (
        f'<a class="tile" href="{href}">'
        f"{_poster(poster)}"
        f'<div class="cap">{html.escape(title)}</div>'
        f'<div class="cap">{html.escape(sub)}</div></a>'
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        logger.debug("web %s - " + fmt, self.address_string(), *args)

    def _user_id(self) -> int:
        cookie = self.headers.get("Cookie", "")
        m = re.search(r"mvl_uid=(\d+)", cookie)
        if m:
            return int(m.group(1))
        with session_scope() as s:
            u = UserService(s).ensure_default_user()
            s.commit()
            return u.id

    def _redirect(self, location: str, set_cookie: Optional[str] = None) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        if set_cookie:
            self.send_header("Set-Cookie", set_cookie)
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            if path == "/setuser":
                uid = int(qs.get("uid", ["1"])[0])
                self._redirect("/", f"mvl_uid={uid}; Path=/; Max-Age=31536000")
                return
            if path.startswith("/stream/"):
                self._stream(path)
                return
            uid = self._user_id()
            if path in ("/", "/index.html"):
                data = self._home(uid)
            elif path == "/movies":
                data = self._list_movies(uid)
            elif path == "/series":
                data = self._list_series(uid, False)
            elif path == "/anime":
                data = self._list_series(uid, True)
            elif path == "/favorites":
                data = self._favorites(uid)
            elif path.startswith("/movie/"):
                data = self._movie_detail(uid, int(path.split("/")[2]))
            elif path.startswith("/series/"):
                data = self._series_detail(uid, int(path.split("/")[2]))
            elif path.startswith("/action/"):
                self._action(uid, path, qs)
                return
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError) as exc:
            logger.debug("Client deconnecte pendant stream: %s", type(exc).__name__)
            return
        except Exception as exc:
            logger.exception("web error")
            # send_error exige du latin-1 : message ASCII seulement
            try:
                self.send_error(500, "Internal server error")
            except Exception:
                pass

    def _action(self, uid: int, path: str, qs: dict) -> None:
        # /action/fav?type=movie&id=1
        # /action/status?type=movie&id=1&status=watched
        parts = path.strip("/").split("/")
        kind = parts[1] if len(parts) > 1 else ""
        media_type = MediaType.MOVIE if qs.get("type", ["movie"])[0] == "movie" else MediaType.SERIES
        mid = int(qs.get("id", ["0"])[0])
        back = qs.get("back", ["/"])[0]
        with session_scope() as s:
            svc = UserService(s)
            if kind == "fav":
                svc.toggle_favorite(uid, media_type, mid)
            elif kind == "status":
                st = qs.get("status", ["unwatched"])[0]
                mapping = {
                    "unwatched": WatchedStatus.UNWATCHED,
                    "to_watch": WatchedStatus.TO_WATCH,
                    "in_progress": WatchedStatus.IN_PROGRESS,
                    "watched": WatchedStatus.WATCHED,
                }
                svc.set_status(uid, media_type, mid, mapping.get(st, WatchedStatus.UNWATCHED))
            s.commit()
        self._redirect(back)

    def _stream(self, path: str) -> None:
        # /stream/movie/123 or /stream/episode/456
        parts = path.strip("/").split("/")
        if len(parts) < 3:
            self.send_error(404)
            return
        kind, mid = parts[1], int(parts[2])
        file_path = None
        with session_scope() as s:
            if kind == "movie":
                m = s.get(Movie, mid)
                if m and m.file:
                    file_path = m.file.absolute_path
            elif kind == "episode":
                e = s.get(Episode, mid)
                if e and e.file:
                    file_path = e.file.absolute_path
        if not file_path or not Path(file_path).is_file():
            self.send_error(404, "Fichier introuvable")
            return
        self._send_file_range(Path(file_path))

    def _send_file_range(self, path: Path) -> None:
        size = path.stat().st_size
        ext = path.suffix.lower()
        mime_map = {
            ".mp4": "video/mp4",
            ".webm": "video/webm",
            ".ogg": "video/ogg",
            ".ogv": "video/ogg",
            ".mkv": "video/webm",  # best-effort; many browsers still fail on mkv
            ".m4v": "video/mp4",
            ".mov": "video/mp4",
            ".avi": "video/mp4",
        }
        ctype = mime_map.get(ext) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        range_header = self.headers.get("Range")
        if range_header:
            m = re.match(r"bytes=(\d+)-(\d*)", range_header)
            if m:
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
                end = min(end, size - 1)
                length = end - start + 1
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                with open(path, "rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(1024 * 256, remaining))
                        if not chunk:
                            break
                        try:
                            self.wfile.write(chunk)
                        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                            return
                        remaining -= len(chunk)
                return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(size))
        self.end_headers()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(1024 * 256)
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                    return

    def _status_chips(self, uid: int, mtype: MediaType, mid: int, back: str) -> str:
        with session_scope() as s:
            svc = UserService(s)
            cur = svc.get_status(uid, mtype, mid)
            fav = svc.is_favorite(uid, mtype, mid)
        chips = []
        for key, label in [
            ("unwatched", "Non vu"),
            ("to_watch", "À voir"),
            ("in_progress", "À suivre"),
            ("watched", "Visionné"),
        ]:
            on = " on" if cur.value == key else ""
            chips.append(
                f'<a class="chip{on}" href="/action/status?type={mtype.value}&id={mid}&status={key}&back={html.escape(back)}">{label}</a>'
            )
        fav_on = " on" if fav else ""
        chips.append(
            f'<a class="chip btn-fav{fav_on}" href="/action/fav?type={mtype.value}&id={mid}&back={html.escape(back)}">★ Favori</a>'
        )
        return " ".join(chips)

    def _home(self, uid: int) -> bytes:
        with session_scope() as session:
            movies = list(session.scalars(select(Movie).order_by(Movie.title).limit(14)).all())
            series = list(session.scalars(select(Series).order_by(Series.title).limit(14)).all())
            anime = list(
                session.scalars(
                    select(Series).where(Series.series_type == SeriesType.ANIME).order_by(Series.title).limit(14)
                ).all()
            )
            hero = movies[0] if movies else (series[0] if series else None)
            hero_html = ""
            if hero is not None:
                backdrop = getattr(hero, "backdrop_path", None) or getattr(hero, "poster_path", None) or ""
                href = f"/movie/{hero.id}" if isinstance(hero, Movie) else f"/series/{hero.id}"
                style = f' style="background-image:url(\'{html.escape(backdrop)}\')"' if backdrop else ""
                hero_html = f"""
                <section class="hero"{style}><div class="hero-content">
                  <h1>{html.escape(hero.title)}</h1>
                  <p>{html.escape((getattr(hero, "synopsis", None) or "")[:260])}</p>
                  <a class="btn btn-play" href="{href}">Voir / Lire</a>
                </div></section>"""

            def row(label, items, kind):
                if not items:
                    return ""
                tiles = []
                for it in items:
                    if kind == "movie":
                        tiles.append(_tile(f"/movie/{it.id}", it.title, str(it.year or ""), it.poster_path))
                    else:
                        sub = f"{it.total_episodes_owned}/{it.total_episodes_ref or '?'} ép."
                        tiles.append(_tile(f"/series/{it.id}", it.title, sub, it.poster_path))
                return f'<section class="section"><h2>{label}</h2><div class="row">{"".join(tiles)}</div></section>'

            body = hero_html
            body += row("Films", movies, "movie")
            body += row("Séries", [s for s in series if s.series_type != SeriesType.ANIME], "series")
            body += row("Animés", anime, "series")
        return _shell("Accueil", body, "/", uid)

    def _list_movies(self, uid: int) -> bytes:
        with session_scope() as session:
            rows = list(session.scalars(select(Movie).order_by(Movie.title)).all())
        tiles = "".join(_tile(f"/movie/{m.id}", m.title, str(m.year or ""), m.poster_path) for m in rows)
        body = f'<section class="section"><h2>Films ({len(rows)})</h2><div class="grid">{tiles}</div></section>'
        return _shell("Films", body, "/movies", uid)

    def _list_series(self, uid: int, anime: bool) -> bytes:
        with session_scope() as session:
            q = select(Series).order_by(Series.title)
            q = q.where(Series.series_type == SeriesType.ANIME) if anime else q.where(Series.series_type != SeriesType.ANIME)
            rows = list(session.scalars(q).all())
        tiles = [
            _tile(f"/series/{s.id}", s.title, f"{s.total_episodes_owned}/{s.total_episodes_ref or '?'} ép.", s.poster_path)
            for s in rows
        ]
        title = "Animés" if anime else "Séries"
        path = "/anime" if anime else "/series"
        body = f'<section class="section"><h2>{title} ({len(rows)})</h2><div class="grid">{"".join(tiles)}</div></section>'
        return _shell(title, body, path, uid)

    def _favorites(self, uid: int) -> bytes:
        tiles = []
        with session_scope() as s:
            svc = UserService(s)
            for fav in svc.list_favorites(uid):
                if fav.media_type == MediaType.MOVIE:
                    m = s.get(Movie, fav.media_id)
                    if m:
                        tiles.append(_tile(f"/movie/{m.id}", m.title, str(m.year or ""), m.poster_path))
                else:
                    ser = s.get(Series, fav.media_id)
                    if ser:
                        tiles.append(
                            _tile(
                                f"/series/{ser.id}",
                                ser.title,
                                f"{ser.total_episodes_owned} ép.",
                                ser.poster_path,
                            )
                        )
        body = f'<section class="section"><h2>Favoris</h2><div class="grid">{"".join(tiles) or "<p>Aucun favori</p>"}</div></section>'
        return _shell("Favoris", body, "/favorites", uid)

    def _movie_detail(self, uid: int, mid: int) -> bytes:
        with session_scope() as session:
            m = session.get(Movie, mid)
            if not m:
                return _shell("Introuvable", "<p>Film introuvable</p>", "/movies", uid)
            title = m.title
            backdrop = m.backdrop_path or m.poster_path or ""
            style = f' style="background-image:url(\'{html.escape(backdrop)}\')"' if backdrop else ""
            genres = ", ".join(m.genres or [])
            has_file = bool(m.file and m.file.absolute_path and Path(m.file.absolute_path).is_file())
            player = ""
            if has_file:
                fname = (m.file.filename or "").lower()
                risky = fname.endswith((".mkv", ".avi", ".m2ts", ".ts", ".wmv", ".flv"))
                if risky:
                    note = (
                        '<p class="badges">Format potentiellement non supporté par le navigateur (MKV/AVI…). '
                        "Préférez MP4/WebM, ou ouvrez le fichier depuis l'app desktop.</p>"
                    )
                else:
                    note = ""
                player = f'''
                {note}
                <video controls preload="metadata" src="/stream/movie/{m.id}">
                  Lecture HTML5 non supportée pour ce format.
                </video>'''
            chips = self._status_chips(uid, MediaType.MOVIE, mid, f"/movie/{mid}")
            body = f"""
            <section class="hero"{style}><div class="hero-content">
              <h1>{html.escape(m.title)}</h1>
              <p class="badges">{m.year or ""} · ★ {m.rating or "—"} · {html.escape(genres)}</p>
            </div></section>
            <div class="detail">
              <div class="detail-top">
                {_poster(m.poster_path, "detail-poster")}
                <div class="detail-meta">
                  <p>{html.escape(m.synopsis or "Pas de synopsis.")}</p>
                  <div>{chips}</div>
                  {player if has_file else '<p class="badges">Aucun fichier local pour la lecture.</p>'}
                </div>
              </div>
            </div>"""
        return _shell(title, body, "/movies", uid)

    def _series_detail(self, uid: int, sid: int) -> bytes:
        with session_scope() as session:
            s = session.scalar(
                select(Series)
                .where(Series.id == sid)
                .options(selectinload(Series.seasons).selectinload(Season.episodes).selectinload(Episode.file))
            )
            if not s:
                return _shell("Introuvable", "<p>Série introuvable</p>", "/series", uid)
            title = s.title
            backdrop = s.backdrop_path or s.poster_path or ""
            style = f' style="background-image:url(\'{html.escape(backdrop)}\')"' if backdrop else ""
            genres = ", ".join(s.genres or [])
            chips = self._status_chips(uid, MediaType.SERIES, sid, f"/series/{sid}")
            rows = []
            first_ep_id = None
            for season in sorted(s.seasons, key=lambda x: x.number):
                for e in sorted(season.episodes, key=lambda x: x.number):
                    if e.file_id and first_ep_id is None:
                        first_ep_id = e.id
                    play = f'<a href="/stream/episode/{e.id}">▶</a>' if e.file_id else "—"
                    local = e.file.filename if e.file else "—"
                    rows.append(
                        f"<tr><td>S{season.number}</td><td>{e.number}</td>"
                        f"<td>{html.escape(e.title or '—')}</td>"
                        f"<td>{html.escape((local or '—')[:40])}</td><td>{play}</td></tr>"
                    )
            player = ""
            if first_ep_id:
                player = f'<video controls preload="metadata" src="/stream/episode/{first_ep_id}"></video>'
            body = f"""
            <section class="hero"{style}><div class="hero-content">
              <h1>{html.escape(s.title)}</h1>
              <p>{s.start_year or ""} · {s.total_episodes_owned}/{s.total_episodes_ref or "?"} ép. · {html.escape(genres)}</p>
            </div></section>
            <div class="detail">
              <div class="detail-top">
                {_poster(s.poster_path, "detail-poster")}
                <div class="detail-meta">
                  <p>{html.escape(s.synopsis or "Pas de synopsis.")}</p>
                  <div>{chips}</div>
                  {player}
                </div>
              </div>
              <table class="eps"><thead><tr><th>Saison</th><th>Ép.</th><th>Titre</th><th>Fichier</th><th></th></tr></thead>
              <tbody>{''.join(rows)}</tbody></table>
            </div>"""
        return _shell(title, body, "/series", uid)


def start_web_server(host: Optional[str] = None, port: Optional[int] = None) -> str:
    global _server, _thread
    if _server is not None:
        return f"http://{_server.server_address[0]}:{_server.server_address[1]}/"
    settings = get_settings()
    host = host or settings.web_server_host or "0.0.0.0"
    port = int(port or settings.web_server_port or 8765)
    _server = ThreadingHTTPServer((host, port), Handler)
    _thread = threading.Thread(target=_server.serve_forever, daemon=True)
    _thread.start()
    logger.info("Serveur web démarré sur %s:%s", host, port)
    display = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    return f"http://{display}:{port}/"


def stop_web_server() -> None:
    global _server, _thread
    if _server is not None:
        _server.shutdown()
        _server = None
        _thread = None


def is_running() -> bool:
    return _server is not None
