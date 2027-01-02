"""Sesi persisten (antrean, riwayat, lagu terakhir, posisi, volume) dalam satu berkas JSON.

Keterkaitan: dipakai ui/window.py (simpan dan pulihkan), memakai core/resolver.Track.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
from dataclasses import asdict, dataclass, field

from core.log import STATE_DIR
from core.resolver import Track

log = logging.getLogger("raaplay.session")

SESSION_FILE = STATE_DIR / "session.json"
VERSION = 1
MAX_QUEUE, MAX_HISTORY = 500, 50
_VIDEO_ID = re.compile(r"^[\w-]{11}$")


@dataclass
class Session:
    """Ini berfungsi untuk menampung keadaan yang dipulihkan (cermin atribut RaaPlayWindow)."""
    queue: list = field(default_factory=list)
    history: list = field(default_factory=list)
    current: Track | None = None
    position: float = 0.0
    volume: int = 80


def _track(raw) -> Track | None:
    """Ini berfungsi untuk mengubah dict JSON menjadi Track; entri rusak dilewati (dipakai load)."""
    try:
        if not _VIDEO_ID.match(raw["video_id"]):
            raise ValueError("video_id tidak valid")
        return Track(video_id=raw["video_id"], title=str(raw["title"]), creator=str(raw["creator"]),
                     duration=max(0, int(raw.get("duration", 0))),
                     kind=str(raw.get("kind", "video")), thumb=str(raw.get("thumb", "")))
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        log.warning("Satu lagu di sesi rusak dan dilewati (%s: %s).", type(exc).__name__, exc)
        return None


class SessionStore:
    """Ini berfungsi untuk membaca/menulis session.json secara atomik.

    Keterkaitan: RaaPlayWindow._restore_session() memanggil load(), _save_session() memanggil save().
    """

    def __init__(self, path=SESSION_FILE):
        """Ini berfungsi untuk menetapkan lokasi berkas sesi. Dibuat RaaPlayWindow.__init__."""
        self.path = path
        self._last = None          # isi terakhir di disk: hindari menulis ulang hal yang sama
        self._writable = True      # False jika berkas ada tapi tak terbaca: jangan ditimpa

    def load(self, default_volume: int) -> Session:
        """Ini berfungsi untuk memulihkan sesi; berkas hilang/rusak menghasilkan sesi kosong."""
        empty = Session(volume=default_volume)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("version") != VERSION:
                raise ValueError("format atau versi tidak dikenal")
            queue = data.get("queue", [])[:MAX_QUEUE]
            history = data.get("history", [])[-MAX_HISTORY:]
            current = _track(data["current"]) if data.get("current") else None
            position = float(data.get("position", 0.0))
            return Session(
                queue=[t for t in map(_track, queue) if t],
                history=[t for t in map(_track, history) if t],
                current=current,
                position=position if current and math.isfinite(position) and position > 0 else 0.0,
                volume=max(0, min(100, int(data.get("volume", default_volume)))),
            )
        except FileNotFoundError:
            log.info("Belum ada sesi tersimpan di %s.", self.path)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            backup = self.path.with_name(self.path.name + ".corrupt")
            try:
                os.replace(self.path, backup)
                log.warning("Sesi rusak (%s). Disalin ke %s, mulai dari kosong.", exc, backup)
            except OSError as err:
                self._writable = False
                log.error("Sesi rusak dan gagal dicadangkan (%s). Cek izin %s.", err, self.path)
        except OSError as exc:
            self._writable = False
            log.error("Sesi tidak bisa dibaca (%s). Cek izin %s; penyimpanan sesi dimatikan.", exc, self.path)
        return empty

    def save(self, session: Session) -> bool:
        """Ini berfungsi untuk menulis sesi hanya jika berubah (tmp lalu os.replace)."""
        if not self._writable:
            return False
        data = {"version": VERSION, **asdict(session)}
        data["queue"] = data["queue"][:MAX_QUEUE]
        data["history"] = data["history"][-MAX_HISTORY:]
        text = json.dumps(data, ensure_ascii=False)
        if text == self._last:
            return True
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.error("Gagal menyimpan sesi ke %s (%s). Cek ruang disk dan izin folder.", self.path, exc)
            return False
        self._last = text
        return True
