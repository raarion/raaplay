"""Adapter pencarian YouTube dan YouTube Music.

Urutan:
  Musik  -> ytmusicapi            -> cadangan Piped / Invidious
  Semua  -> yt-dlp (extract_flat) -> cadangan Piped / Invidious

Semua fungsi di sini memblokir (jaringan). Panggil dari thread latar belakang.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass

import requests

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) RaaPlay/1.0"}
TIMEOUT = 7


class SearchError(Exception):
    """Ini berfungsi untuk menandai semua sumber pencarian gagal (bukan hasil kosong). Dilempar Resolver.search."""


log = logging.getLogger("raaplay.resolver")


@dataclass(frozen=True)
class Track:
    """Ini berfungsi untuk data satu lagu/video. Dipakai antrean, sesi, pencarian, dan MPRIS."""
    video_id: str
    title: str
    creator: str
    duration: int = 0
    kind: str = "video"      # "music" | "video"
    thumb: str = ""

    @property
    def url(self) -> str:
        """Ini berfungsi untuk URL tonton YouTube yang dimuat mpv."""
        return f"https://www.youtube.com/watch?v={self.video_id}"


def _seconds(value) -> int:
    """Ini berfungsi untuk mengubah 215, "215", atau "3:35" / "1:02:03" menjadi detik."""
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value:
        try:
            total = 0
            for part in value.split(":"):
                total = total * 60 + int(part)
            return total
        except ValueError:
            log.debug("Durasi tidak dikenali: %r; dipakai 0.", value)
            return 0
    return 0


def _cover_candidates(track: Track) -> list[str]:
    """Ini berfungsi untuk menyusun URL cover dari yang diutamakan sampai cadangan i.ytimg."""
    urls = []
    if track.thumb:
        t = track.thumb
        if "googleusercontent" in t or "ggpht" in t:
            t = re.sub(r"=w\d+-h\d+.*$", "=w240-h240-l90-rj", t)
        urls.append(t)
    urls.append(f"https://i.ytimg.com/vi/{track.video_id}/mqdefault.jpg")
    return urls


class Resolver:
    """Ini berfungsi untuk mencari lagu dan mengambil cover. Dipakai SearchModal dan RaaPlayWindow."""
    def __init__(self, cfg):
        """Ini berfungsi untuk menyimpan config; klien YTMusic dibuat belakangan oleh _get_ytm."""
        self.cfg = cfg
        self._ytm = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ publik
    def search(self, query: str, scope: str = "all", limit: int | None = None) -> list[Track]:
        """Ini berfungsi untuk mencari: sumber utama sesuai scope, lalu instance Piped/Invidious sebagai cadangan."""
        limit = limit or int(self.cfg["search_limit"])
        primary = self._ytmusic if scope == "music" else self._ytdlp
        errors: list[str] = []

        try:
            return primary(query, limit)          # hasil kosong tetap dianggap sukses
        except Exception as exc:                  # noqa: BLE001 - sumber apa pun boleh gagal
            errors.append(f"{type(exc).__name__}: {exc}")
            log.warning("Sumber utama pencarian gagal (%s). Mencoba cadangan.", exc)

        inst = self.cfg["fallback_instances"]
        for base in inst.get("piped", []):
            try:
                return self._piped(base, query, scope, limit)
            except Exception as exc:              # noqa: BLE001
                errors.append(f"{base}: {exc}")
                log.warning("Instance %s gagal (%s). Cek fallback_instances di config.", base, exc)
        for base in inst.get("invidious", []):
            try:
                return self._invidious(base, query, scope, limit)
            except Exception as exc:              # noqa: BLE001
                errors.append(f"{base}: {exc}")
                log.warning("Instance %s gagal (%s). Cek fallback_instances di config.", base, exc)

        log.error("Semua sumber pencarian gagal. Cek koneksi internet atau perbarui yt-dlp.")
        raise SearchError("; ".join(errors[:3]))

    def radio(self, track: Track, exclude=(), limit: int = 5) -> list[Track]:
        """Ini berfungsi untuk lagu lanjutan dari radio YouTube Music (tanpa login).

        Keterkaitan: autoplay di RaaPlayWindow. Lagu di `exclude` (baru diputar) dilewati.
        """
        try:
            rows = self._get_ytm().get_watch_playlist(videoId=track.video_id, radio=True, limit=25)["tracks"]
        except Exception as exc:                    # noqa: BLE001
            log.warning("Radio untuk %s gagal (%s). Cek koneksi atau perbarui ytmusicapi.", track.video_id, exc)
            return []
        skip, out = set(exclude) | {track.video_id}, []
        for r in rows:
            vid = r.get("videoId")
            if not vid or vid in skip:
                continue
            skip.add(vid)
            artists = ", ".join(a["name"] for a in (r.get("artists") or []) if a.get("name"))
            thumbs = r.get("thumbnail") or []
            out.append(Track(video_id=vid, title=r.get("title") or "Tanpa judul",
                             creator=artists or "Artis tidak diketahui",
                             duration=_seconds(r.get("length")), kind="music",
                             thumb=thumbs[-1]["url"] if thumbs else ""))
        if not out:
            log.warning("Radio tidak memberi lagu baru untuk %s.", track.video_id)
        return out[:limit]

    def fetch_cover_bytes(self, track: Track) -> bytes | None:
        """Ini berfungsi untuk mengunduh cover (< 2 MB). Dipanggil dari thread RaaPlayWindow._fetch_cover."""
        for url in _cover_candidates(track):
            try:
                r = requests.get(url, timeout=TIMEOUT, headers=UA)
                if r.ok and 0 < len(r.content) < 2_000_000:
                    return r.content
            except requests.RequestException as exc:
                log.debug("Cover gagal dari %s (%s); coba URL berikutnya.", url, exc)
                continue
        return None

    # ----------------------------------------------------------- sumber
    def _get_ytm(self):
        """Ini berfungsi untuk membuat klien YTMusic sekali saja, aman antar-thread."""
        with self._lock:
            if self._ytm is None:
                from ytmusicapi import YTMusic   # impor malas: hemat RAM saat start
                self._ytm = YTMusic()
            return self._ytm

    def _ytmusic(self, query: str, limit: int) -> list[Track]:
        """Ini berfungsi untuk mencari lagu di YouTube Music."""
        rows = self._get_ytm().search(query, filter="songs", limit=limit)
        out = []
        for r in rows:
            vid = r.get("videoId")
            if not vid:
                continue
            artists = ", ".join(a["name"] for a in (r.get("artists") or []) if a.get("name"))
            thumbs = r.get("thumbnails") or []
            out.append(Track(
                video_id=vid,
                title=r.get("title") or "Tanpa judul",
                creator=artists or "Artis tidak diketahui",
                duration=_seconds(r.get("duration_seconds") or r.get("duration")),
                kind="music",
                thumb=thumbs[-1]["url"] if thumbs else "",
            ))
        return out[:limit]

    def _ytdlp(self, query: str, limit: int) -> list[Track]:
        """Ini berfungsi untuk mencari video lewat yt-dlp tanpa mengurai stream."""
        import yt_dlp                              # impor malas
        opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,                  # tidak mengurai stream tiap hasil
            "skip_download": True,
            "noplaylist": True,
            "socket_timeout": 10,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
        out = []
        for e in (info or {}).get("entries") or []:
            vid = e.get("id")
            if not vid or len(str(vid)) != 11:     # buang channel / playlist
                continue
            out.append(Track(
                video_id=vid,
                title=e.get("title") or "Tanpa judul",
                creator=e.get("channel") or e.get("uploader") or "Kreator tidak diketahui",
                duration=_seconds(e.get("duration")),
                kind="video",
            ))
        return out[:limit]

    def _piped(self, base: str, query: str, scope: str, limit: int) -> list[Track]:
        """Ini berfungsi untuk mencari lewat instance Piped (cadangan)."""
        flt = "music_songs" if scope == "music" else "videos"
        r = requests.get(f"{base.rstrip('/')}/search", params={"q": query, "filter": flt},
                         timeout=TIMEOUT, headers=UA)
        r.raise_for_status()
        out = []
        for it in r.json().get("items", []):
            m = re.search(r"v=([\w-]{11})", it.get("url", ""))
            if not m:
                continue
            out.append(Track(
                video_id=m.group(1),
                title=it.get("title") or "Tanpa judul",
                creator=it.get("uploaderName") or "Kreator tidak diketahui",
                duration=_seconds(it.get("duration")),
                kind="music" if scope == "music" else "video",
            ))
        return out[:limit]

    def _invidious(self, base: str, query: str, scope: str, limit: int) -> list[Track]:
        """Ini berfungsi untuk mencari lewat instance Invidious (cadangan)."""
        r = requests.get(f"{base.rstrip('/')}/api/v1/search",
                         params={"q": query, "type": "video"}, timeout=TIMEOUT, headers=UA)
        r.raise_for_status()
        out = []
        for it in r.json():
            vid = it.get("videoId")
            if not vid:
                continue
            out.append(Track(
                video_id=vid,
                title=it.get("title") or "Tanpa judul",
                creator=it.get("author") or "Kreator tidak diketahui",
                duration=_seconds(it.get("lengthSeconds")),
                kind="music" if scope == "music" else "video",
            ))
        return out[:limit]
