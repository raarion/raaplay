"""Mesin pemutar dual mode (audio / video) di atas satu instance mpv.

Modul ini tidak tahu apa-apa soal GTK. Callback `on_end` dipanggil dari thread
mpv, jadi UI wajib memindahkannya ke thread utama (GLib.idle_add).
"""
from __future__ import annotations

import locale
import shutil
import sys
from pathlib import Path

try:
    import mpv
    MPV_ERROR = None
except (ImportError, OSError) as exc:          # OSError = libmpv.so tidak ditemukan
    mpv = None
    MPV_ERROR = exc

AUDIO_FORMAT = "bestaudio/best"


def video_format(height: int) -> str:
    """Utamakan H.264 (avc1): decode-nya jauh lebih ringan daripada VP9/AV1 di CPU lawas."""
    return (
        f"bestvideo[height<={height}][vcodec^=avc1]+bestaudio[ext=m4a]/"
        f"bestvideo[height<={height}]+bestaudio/"
        f"best[height<={height}]/best"
    )


def _find(obj, key):
    """Cari nilai `key` di struktur dict/list bersarang (bentuk event beda antar versi python-mpv)."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            found = _find(v, key)
            if found is not None:
                return found
    return None


class Player:
    AUDIO = "audio"
    VIDEO = "video"

    def __init__(self, cfg, wid=None, on_end=None):
        if mpv is None:
            raise RuntimeError(
                "python-mpv atau libmpv tidak bisa dimuat.\n"
                "Pasang: sudo apt install libmpv2 (Mint 22) atau libmpv1 (Mint 21), "
                f"lalu pip install python-mpv.\nDetail: {MPV_ERROR}"
            )
        locale.setlocale(locale.LC_NUMERIC, "C")   # wajib: libmpv menolak locale lain

        self._on_end = on_end
        self._mode = self.AUDIO
        self._height = int(cfg["video_quality"])
        self._pending_seek: float | None = None
        self.current = None

        ytdlp = shutil.which("yt-dlp") or str(Path(sys.prefix) / "bin" / "yt-dlp")
        opts = dict(
            vo=cfg["vo"],
            hwdec=cfg["hwdec"],
            ytdl="yes",                             # libmpv: hook yt-dlp mati secara bawaan
            ytdl_format=AUDIO_FORMAT,
            script_opts=f"ytdl_hook-ytdl_path={ytdlp}",
            input_default_bindings="no",            # tombol & mouse ditangani GTK, bukan mpv
            input_vo_keyboard="no",
            input_cursor="no",
            osc="no",
            cursor_autohide="no",
            idle="yes",
            keep_open="no",
            force_window="no",
            volume=str(cfg["volume"]),
            cache="yes",
            demuxer_max_bytes="32MiB",              # batas RAM buffer
            demuxer_max_back_bytes="8MiB",
        )
        if wid:
            opts["wid"] = str(int(wid))
        self._mpv = mpv.MPV(**opts)
        self._apply_format()
        self._mpv.event_callback("file-loaded")(self._handle_loaded)
        self._mpv.event_callback("end-file")(self._handle_end)

    # ------------------------------------------------------------ properti
    @property
    def mode(self) -> str:
        return self._mode

    @property
    def time_pos(self) -> float | None:
        try:
            return self._mpv.time_pos
        except Exception:                           # noqa: BLE001
            return None

    @property
    def duration(self) -> float | None:
        try:
            return self._mpv.duration
        except Exception:                           # noqa: BLE001
            return None

    @property
    def paused(self) -> bool:
        try:
            return bool(self._mpv.pause)
        except Exception:                           # noqa: BLE001
            return True

    @property
    def idle(self) -> bool:
        try:
            return bool(self._mpv.idle_active)
        except Exception:                           # noqa: BLE001
            return True

    # ------------------------------------------------------------- kontrol
    def play(self, track, mode=None, start=0.0, height=None, keep_pause=False):
        if mode:
            self._mode = mode
        if height:
            self._height = int(height)
        self.current = track
        self._pending_seek = start if start and start > 1 else None
        self._apply_format()
        if not keep_pause:
            self._mpv.pause = False
        self._mpv.loadfile(track.url)

    def toggle_pause(self) -> None:
        self._mpv.pause = not self.paused

    def seek_abs(self, seconds: float) -> None:
        try:
            self._mpv.seek(max(0.0, float(seconds)), "absolute")
        except Exception:                           # noqa: BLE001
            pass

    def set_mode(self, mode: str, height: int | None = None) -> None:
        """Ganti Audio <-> Video: posisi disimpan, aliran baru dimuat, lalu di-seek kembali."""
        if height:
            self._height = int(height)
        if mode == self._mode:
            return
        self._mode = mode
        if self.current is not None:
            self.play(self.current, start=self.time_pos or 0.0, keep_pause=True)
        else:
            self._apply_format()

    def set_quality(self, height: int) -> None:
        height = int(height)
        if height == self._height:
            return
        self._height = height
        if self._mode == self.VIDEO and self.current is not None:
            self.play(self.current, start=self.time_pos or 0.0, keep_pause=True)

    def shutdown(self) -> None:
        try:
            self._mpv.terminate()
        except Exception:                           # noqa: BLE001
            pass

    # ------------------------------------------------------------- internal
    def _apply_format(self) -> None:
        if self._mode == self.AUDIO:
            fmt, vid = AUDIO_FORMAT, "no"
        else:
            fmt, vid = video_format(self._height), "auto"
        self._mpv.ytdl_format = fmt
        try:
            self._mpv["options/vid"] = vid          # opsi mentah: valid walau belum ada file
        except Exception:                           # noqa: BLE001
            try:
                self._mpv.vid = vid
            except Exception:                       # noqa: BLE001
                pass

    def _handle_loaded(self, _event) -> None:
        if self._pending_seek is not None:
            target, self._pending_seek = self._pending_seek, None
            self.seek_abs(target)

    def _handle_end(self, event) -> None:
        try:
            data = event.as_dict() if hasattr(event, "as_dict") else {}
        except Exception:                           # noqa: BLE001
            data = {}
        reason = _find(data, "reason")
        if isinstance(reason, bytes):
            reason = reason.decode(errors="ignore")
        finished = reason in (0, "eof")
        failed = reason in (4, "error")
        if (finished or failed) and self._on_end:
            self._on_end(failed)
