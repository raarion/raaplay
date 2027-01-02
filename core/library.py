"""Playlist bookmark di SQLite (~/.local/share/raaplay/library.db).

Keterkaitan: dipakai ui/playlist_view.py (kelola) dan ui/window.py (bookmark); memakai core/resolver.Track.
"""
from __future__ import annotations

import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from core.resolver import Track

log = logging.getLogger("raaplay.library")

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "raaplay"
DB_FILE = DATA_DIR / "library.db"
SCHEMA = """
CREATE TABLE IF NOT EXISTS playlist(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS item(
  id INTEGER PRIMARY KEY, playlist_id INTEGER NOT NULL REFERENCES playlist(id) ON DELETE CASCADE,
  video_id TEXT NOT NULL, title TEXT, creator TEXT, duration INTEGER, kind TEXT, thumb TEXT,
  UNIQUE(playlist_id, video_id));
"""


class Library:
    """Ini berfungsi untuk operasi playlist. Koneksi dibuka dan ditutup per operasi.

    Semua kegagalan database dicatat dan dikembalikan sebagai nilai kosong/False, tanpa menghapus berkas.
    """

    def __init__(self, path: Path = DB_FILE):
        """Ini berfungsi untuk menyimpan lokasi database dan menyiapkan tabel."""
        self.path = Path(path)
        self._run("menyiapkan database", lambda db: db.executescript(SCHEMA))

    def _run(self, what: str, action, default=None):
        """Ini berfungsi untuk satu pintu koneksi, transaksi, dan log error semua operasi."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
                db.execute("PRAGMA foreign_keys = ON")
                return action(db)
        except (OSError, sqlite3.Error) as exc:
            log.error("Gagal %s (%s). Cek izin, ruang disk, atau cadangkan lalu pindahkan %s.",
                      what, exc, self.path)
            return default

    def playlists(self) -> list:
        """Ini berfungsi untuk daftar (id, nama, jumlah lagu)."""
        return self._run("membaca daftar playlist", lambda db: db.execute(
            "SELECT p.id, p.name, COUNT(i.id) FROM playlist p LEFT JOIN item i ON i.playlist_id = p.id "
            "GROUP BY p.id ORDER BY p.name COLLATE NOCASE").fetchall(), [])

    def create(self, name: str = "Favorit", tracks=()):
        """Ini berfungsi untuk membuat playlist; nama bentrok diberi nomor. Mengembalikan (id, nama) atau None."""
        base = name.strip() or "Playlist"

        def action(db):
            used = {row[0] for row in db.execute("SELECT name FROM playlist")}
            final, n = base, 2
            while final in used:
                final, n = f"{base} {n}", n + 1
            pid = db.execute("INSERT INTO playlist(name) VALUES(?)", (final,)).lastrowid
            for track in tracks:
                self._insert(db, pid, track)
            return pid, final
        return self._run("membuat playlist", action)

    def rename(self, pid: int, name: str) -> bool:
        """Ini berfungsi untuk mengganti nama; nama kosong atau sudah dipakai ditolak."""
        name = name.strip()
        if not name:
            log.warning("Nama playlist kosong. Isi nama lalu tekan Enter.")
            return False
        return self._run("mengganti nama playlist", lambda db: db.execute(
            "UPDATE playlist SET name = ? WHERE id = ?", (name, pid)).rowcount == 1, False)

    def delete(self, pid: int) -> bool:
        """Ini berfungsi untuk menghapus playlist beserta isinya."""
        return self._run("menghapus playlist", lambda db: db.execute(
            "DELETE FROM playlist WHERE id = ?", (pid,)).rowcount == 1, False)

    @staticmethod
    def _insert(db, pid: int, t: Track) -> bool:
        """Ini berfungsi untuk menambah satu lagu; duplikat diabaikan."""
        return db.execute(
            "INSERT OR IGNORE INTO item(playlist_id, video_id, title, creator, duration, kind, thumb) "
            "VALUES(?,?,?,?,?,?,?)",
            (pid, t.video_id, t.title, t.creator, t.duration, t.kind, t.thumb)).rowcount == 1

    def add(self, pid: int, track: Track):
        """Ini berfungsi untuk bookmark: True = ditambah, False = sudah ada, None = gagal."""
        return self._run("menambah lagu", lambda db: self._insert(db, pid, track))

    def items(self, pid: int) -> list:
        """Ini berfungsi untuk isi playlist sebagai (item_id, Track) sesuai urutan masuk."""
        rows = self._run("membaca isi playlist", lambda db: db.execute(
            "SELECT id, video_id, title, creator, duration, kind, thumb FROM item "
            "WHERE playlist_id = ? ORDER BY id", (pid,)).fetchall(), [])
        return [(row[0], Track(*row[1:])) for row in rows]

    def remove_item(self, item_id: int) -> bool:
        """Ini berfungsi untuk mengeluarkan satu lagu dari playlist."""
        return self._run("menghapus lagu", lambda db: db.execute(
            "DELETE FROM item WHERE id = ?", (item_id,)).rowcount == 1, False)
