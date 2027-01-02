"""Mesin pemutar dual mode (audio / video) di atas satu instance mpv.

Modul ini tidak tahu apa-apa soal GTK. Callback `on_end` dipanggil dari thread
mpv, jadi UI wajib memindahkannya ke thread utama (GLib.idle_add).
"""
from __future__ import annotations

import locale
import logging
import re
import shutil
import time
import sys
from pathlib import Path

try:
    import mpv
    MPV_ERROR = None
except (ImportError, OSError) as exc:          # OSError = libmpv.so tidak ditemukan
    mpv = None
    MPV_ERROR = exc

log = logging.getLogger("raaplay.player")

AUDIO_FORMAT = "bestaudio/best"
# Jalur cepat: client YouTube tanpa JS (Deno tidak dijalankan). Keterkaitan: Player._load/_handle_end.
JSLESS_OPTS = "extractor-args=youtube:player_client=visionos;player_skip=js"


def video_format(height: int, prefer_hls: bool = False) -> str:
    """Ini berfungsi untuk selector yt-dlp mode video (dipakai Player._apply_format).

    H.264 (avc1) diutamakan: decode-nya jauh lebih ringan daripada VP9/AV1 di CPU lawas.
    prefer_hls=True (jalur cepat) mendahulukan HLS lewat hls_first().
    """
    chain = (
        f"bestvideo[height<={height}][vcodec^=avc1]+bestaudio/"
        f"bestvideo[height<={height}][vcodec!^=av01]+bestaudio/"   # AV1 tanpa hwdec = CPU berat
        f"best[height<={height}]/best"
    )
    return hls_first(height, chain) if prefer_hls else chain


def hls_first(height: int, fallback: str) -> str:
    """Ini berfungsi untuk mendahulukan HLS (m3u8) di jalur cepat video; HTTPS di sana sering 403.

    Keterkaitan: dipakai video_format; bila HLS tak ada, yt-dlp lanjut ke fallback di panggilan yang sama.
    """
    return (f"bestvideo[height<={height}][vcodec^=avc1][protocol^=m3u8]+bestaudio[protocol^=m3u8]/"
            + fallback)


def _find(obj, key):
    """Ini berfungsi untuk mencari `key` di dict/list bersarang (bentuk event beda antar versi python-mpv). Dipakai _handle_end."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            found = _find(v, key)
            if found is not None:
                return found
    return None


class Player:
    """Ini berfungsi untuk membungkus libmpv: putar, seek, mode audio/video, kualitas. Dipakai RaaPlayWindow dan Mpris."""
    AUDIO = "audio"
    VIDEO = "video"

    def __init__(self, cfg, wid=None, on_end=None):
        """Ini berfungsi untuk menyiapkan mpv beserta opsi dan event. wid = jendela video_area, on_end = callback akhir lagu."""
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
        self._loading = False       # True sejak loadfile sampai file-loaded / gagal
        self._last_pos = 0.0        # posisi valid terakhir (dipakai saat time_pos masih None)
        self._jsless = True         # False saat mengulang lewat Deno setelah jalur cepat gagal
        self._start = 0.0           # posisi awal pemuatan terakhir (dipakai saat mengulang)
        self._load_began = 0.0      # waktu mulai memuat, untuk log durasi
        self._check_mute = False    # True tiap memuat lagu: cek bisu dari server audio

        ytdlp = shutil.which("yt-dlp") or str(Path(sys.prefix) / "bin" / "yt-dlp")
        # runtime JS wajib untuk YouTube; "deno" dari pip ada di .venv/bin (PATH diatur run.sh)
        runtime = shutil.which("deno")
        log.info("yt-dlp: %s | deno: %s", ytdlp, runtime or "tidak ada")
        if not runtime:
            log.warning("Deno tidak ditemukan. Jalankan: .venv/bin/pip install -U 'yt-dlp[default]' deno")
        opts = dict(
            vo=cfg["vo"],
            hwdec=cfg["hwdec"],
            ytdl="yes",                             # libmpv: hook yt-dlp mati secara bawaan
            ytdl_format=AUDIO_FORMAT,
            # try_ytdl_first: jangan buang waktu membuka halaman YouTube mentah sebelum yt-dlp
            script_opts=f"ytdl_hook-ytdl_path={ytdlp},ytdl_hook-try_ytdl_first=yes",
            input_default_bindings="no",            # tombol & mouse ditangani GTK, bukan mpv
            input_vo_keyboard="no",
            input_cursor="no",
            osc="no",
            cursor_autohide="no",
            audio_client_name="RaaPlay",           # nama stream di PipeWire/Pulse (bukan "mpv")
            idle="yes",
            keep_open="no",
            force_window="no",
            volume=str(cfg["volume"]),
            cache="yes",
            demuxer_max_bytes="32MiB",              # batas RAM buffer
            demuxer_max_back_bytes="8MiB",
            log_handler=self._handle_mpv_log,
            # RAAPLAY_LOG=DEBUG: pesan rinci mpv + jam, untuk melihat tahap yang lambat
            loglevel="v" if log.isEnabledFor(logging.DEBUG) else "warn",
        )
        if wid:
            opts["wid"] = str(int(wid))
        self._mpv = mpv.MPV(**opts)
        self._apply_format()
        self._mpv.event_callback("file-loaded")(self._handle_loaded)
        self._mpv.event_callback("end-file")(self._handle_end)
        self._mpv.event_callback("playback-restart")(self._handle_audio_out)

    # ------------------------------------------------------------ properti
    @property
    def mode(self) -> str:
        """Ini berfungsi untuk membaca mode aktif (AUDIO atau VIDEO)."""
        return self._mode

    @property
    def time_pos(self) -> float | None:
        """Ini berfungsi untuk membaca posisi mpv; None bila belum tersedia. Dipakai position."""
        try:
            return self._mpv.time_pos
        except Exception as exc:                    # noqa: BLE001
            log.debug("time_pos belum terbaca (%s); dipakai None.", exc)
            return None

    @property
    def duration(self) -> float | None:
        """Ini berfungsi untuk membaca durasi dari mpv; None bila belum tersedia. Dipakai seekbar dan MPRIS."""
        try:
            return self._mpv.duration
        except Exception as exc:                    # noqa: BLE001
            log.debug("duration belum terbaca (%s); dipakai None.", exc)
            return None

    @property
    def paused(self) -> bool:
        """Ini berfungsi untuk tahu status jeda; True bila mpv tak bisa dibaca. Dipakai ikon play dan MPRIS."""
        try:
            return bool(self._mpv.pause)
        except Exception as exc:                    # noqa: BLE001
            log.debug("paused belum terbaca (%s); dipakai True.", exc)
            return True

    @property
    def idle(self) -> bool:
        """Ini berfungsi untuk tahu apakah mpv tidak memuat apa pun. Dipakai active."""
        try:
            return bool(self._mpv.idle_active)
        except Exception as exc:                    # noqa: BLE001
            log.debug("idle belum terbaca (%s); dipakai True.", exc)
            return True

    @property
    def active(self) -> bool:
        """Ini berfungsi untuk tahu apakah ada lagu sedang dimuat/dimainkan (dipakai ui/window.py)."""
        return self._loading or (self.current is not None and not self.idle)

    @property
    def position(self) -> float:
        """Ini berfungsi untuk posisi yang aman disimpan, juga saat stream masih loading.

        Keterkaitan: set_mode, set_quality, dan RaaPlayWindow._snapshot (sesi).
        """
        if not self._loading:
            now = self.time_pos
            if now is not None:
                self._last_pos = max(0.0, now)
        return self._last_pos

    def set_volume(self, volume: int) -> None:
        """Ini berfungsi untuk mengatur volume mpv 0-100 (dipanggil RaaPlayWindow.set_volume_level)."""
        try:
            self._mpv.volume = max(0, min(100, int(volume)))
        except Exception as exc:                    # noqa: BLE001
            log.warning("Volume gagal diubah (%s). Cek perangkat audio lalu coba lagi.", exc)

    # ------------------------------------------------------------- kontrol
    def play(self, track, mode=None, start=0.0, height=None, keep_pause=False):
        """Ini berfungsi untuk memutar track dengan mode, posisi, dan kualitas tertentu. Memakai _load."""
        if mode:
            self._mode = mode
        if height:
            self._height = int(height)
        self.current = track
        self._jsless = True                     # setiap lagu dicoba lewat jalur cepat dulu
        if not keep_pause:
            self._mpv.pause = False
        self._load(start)

    def _load(self, start: float) -> None:
        """Ini berfungsi untuk memuat self.current ke mpv.

        Keterkaitan: play() dan percobaan ulang di _handle_end(); memakai _jsless dan _apply_format.
        """
        self._start = start
        self._pending_seek = None              # hanya diisi bila pengguna seek saat loading
        self._last_pos = float(start) if start and start > 1 else 0.0
        if self._jsless:                       # percobaan ulang ikut dihitung dari awal
            self._load_began = time.monotonic()
        self._loading = True
        self._check_mute = True
        self._apply_format()
        try:
            # mulai langsung di posisi tujuan: sekali buffering, bukan muat dari 0 lalu seek
            self._mpv["start"] = f"{self._last_pos:.1f}" if self._last_pos else "none"
        except Exception as exc:                    # noqa: BLE001
            log.warning("Posisi awal gagal diset (%s), dipakai seek setelah termuat.", exc)
            self._pending_seek = self._last_pos or None
        try:
            self._mpv["ytdl-raw-options"] = JSLESS_OPTS if self._jsless else ""
        except Exception as exc:                    # noqa: BLE001
            log.warning("Opsi yt-dlp gagal diset (%s). Pemutaran memakai jalur bawaan.", exc)
        log.info("Memuat %s (mode=%s, jalur=%s).", self.current.video_id, self._mode,
                 "cepat" if self._jsless else "Deno")
        self._mpv.loadfile(self.current.url)

    def toggle_pause(self) -> None:
        """Ini berfungsi untuk membalik jeda. Dipanggil RaaPlayWindow.toggle_play."""
        self._mpv.pause = not self.paused

    def stop(self) -> None:
        """Ini berfungsi untuk melepas stream (dipakai RaaPlayWindow.stop)."""
        self._loading, self._pending_seek, self._last_pos = False, None, 0.0
        try:
            self._mpv.command("stop")
        except Exception as exc:                    # noqa: BLE001
            log.warning("Stop gagal (%s). Jika suara masih jalan, tutup aplikasi.", exc)

    def seek_abs(self, seconds: float) -> None:
        """Ini berfungsi untuk lompat posisi; saat loading, lompatan ditunda sampai _handle_loaded."""
        if self._loading:
            self._pending_seek = self._last_pos = max(0.0, float(seconds))
            return
        try:
            self._mpv.seek(max(0.0, float(seconds)), "absolute")
        except Exception as exc:                    # noqa: BLE001
            log.warning("Seek ke %.1f dtk gagal (%s). Tunggu stream siap lalu coba lagi.", seconds, exc)

    def set_mode(self, mode: str, height: int | None = None) -> None:
        """Ini berfungsi untuk ganti Audio <-> Video: aliran baru dimuat langsung di posisi terakhir."""
        if height:
            self._height = int(height)
        if mode == self._mode:
            return
        self._mode = mode
        if self.active:                                # lagu yang sudah selesai tidak diputar ulang
            self.play(self.current, start=self.position, keep_pause=True)
        else:
            self._apply_format()

    def set_quality(self, height: int) -> None:
        """Ini berfungsi untuk mengganti batas tinggi video; memuat ulang bila video sedang aktif."""
        height = int(height)
        if height == self._height:
            return
        self._height = height
        if self._mode == self.VIDEO and self.active:
            self.play(self.current, start=self.position, keep_pause=True)

    def shutdown(self) -> None:
        """Ini berfungsi untuk mematikan mpv saat aplikasi keluar (RaaPlayWindow.quit_app)."""
        try:
            self._mpv.terminate()
        except Exception as exc:                           # noqa: BLE001
            log.warning("mpv gagal dimatikan bersih (%s). Cek proses tersisa: pgrep -af raaplay.", exc)

    # ------------------------------------------------------------- internal
    def _apply_format(self) -> None:
        """Ini berfungsi untuk memasang format yt-dlp dan pilihan video sesuai _mode, _height, _jsless."""
        if self._mode == self.AUDIO:
            fmt, vid = AUDIO_FORMAT, "no"
        else:
            fmt, vid = video_format(self._height, prefer_hls=self._jsless), "auto"
        self._mpv.ytdl_format = fmt
        try:
            self._mpv["options/vid"] = vid          # opsi mentah: valid walau belum ada file
        except Exception:                           # noqa: BLE001
            try:
                self._mpv.vid = vid
            except Exception as exc:                       # noqa: BLE001
                log.warning("Pilihan video=%s gagal diset (%s). Ganti mode sekali lagi.", vid, exc)

    def _handle_loaded(self, _event) -> None:
        """Ini berfungsi untuk menandai lagu termuat, menjalankan seek tertunda, dan mencatat durasi muat."""
        if self._pending_seek is not None:
            target, self._pending_seek = self._pending_seek, None
            self._loading = False
            self.seek_abs(target)
        self._loading = False
        log.info("Termuat dalam %.1f dtk.", time.monotonic() - self._load_began)
        self._log_tracks()

    def _handle_audio_out(self, _event) -> None:
        """Ini berfungsi untuk mencatat keadaan keluaran audio tiap pemutaran mulai/lompat.

        Keterkaitan: event playback-restart didaftarkan di __init__; melengkapi _log_tracks.
        """
        try:
            out = self._mpv.audio_out_params or {}
            log.info("Keluaran audio: ao=%s codec=%s %s Hz, %s kanal.", self._mpv.current_ao,
                     self._mpv.audio_codec_name, out.get("samplerate"), out.get("channel-count"))
            if self._check_mute:                    # hanya pemutaran pertama tiap pemuatan
                log.info("Mulai berbunyi %.1f dtk sejak diminta.", time.monotonic() - self._load_began)
            self._unmute_stream()
        except Exception as exc:                    # noqa: BLE001
            log.warning("Status keluaran audio tidak terbaca (%s). Pemutaran tetap lanjut.", exc)

    def _unmute_stream(self) -> None:
        """Ini berfungsi untuk membuka bisu stream yang dipulihkan server audio (PipeWire/Pulse).

        Keterkaitan: dipanggil _handle_audio_out sekali per pemuatan (_check_mute dari _load),
        jadi mute manual di mixer saat lagu sedang jalan tidak dilawan.
        """
        if not self._check_mute:
            return
        try:
            if self._mpv.ao_mute:
                self._mpv.ao_mute = False
                log.warning("Stream RaaPlay dibisukan server audio, sudah dibuka. "
                            "Jika berulang, cek tab Playback di pavucontrol.")
            self._check_mute = False
        except Exception as exc:                    # noqa: BLE001
            log.warning("Status bisu stream tidak bisa dicek (%s). Cek mute di pavucontrol.", exc)

    def _log_tracks(self) -> None:
        """Ini berfungsi untuk mencatat codec terpilih; diagnosis video bisu atau CPU tinggi."""
        try:
            chosen = {t["type"]: t.get("codec") for t in self._mpv.track_list if t.get("selected")}
            log.info("Track dipakai: video=%s audio=%s mute=%s volume=%s", chosen.get("video"),
                     chosen.get("audio"), self._mpv.mute, self._mpv.volume)
            if "audio" not in chosen:
                log.warning("Tidak ada track audio. Kirim log ini dan hasil 'yt-dlp -F' lagu tersebut.")
        except Exception as exc:                    # noqa: BLE001
            log.warning("Daftar track tidak terbaca (%s). Pemutaran tetap lanjut.", exc)

    def _handle_end(self, event) -> None:
        """Ini berfungsi untuk menangani akhir berkas: ulang lewat Deno bila jalur cepat gagal, lalu memanggil on_end."""
        try:
            data = event.as_dict() if hasattr(event, "as_dict") else {}
        except Exception as exc:                           # noqa: BLE001
            log.warning("Data akhir lagu tidak terbaca (%s). Antrean mungkin tak lanjut otomatis.", exc)
            data = {}
        reason = _find(data, "reason")
        if isinstance(reason, bytes):
            reason = reason.decode(errors="ignore")
        finished = reason in (0, "eof")
        failed = reason in (4, "error")
        if finished or failed:                      # "stop" = diganti lagu lain: biarkan _loading
            self._loading = False
        if failed and self._jsless and self.current is not None:
            self._jsless = False                    # ulangi sekali lewat Deno
            log.warning("Jalur cepat gagal untuk %s, mengulang lewat Deno (lebih lambat).",
                        self.current.video_id)
            self._load(self._start)
            return
        if (finished or failed) and self._on_end:
            self._on_end(failed)

    def _handle_mpv_log(self, level: str, component: str, message: str) -> None:
        """Ini berfungsi untuk meneruskan error libmpv/yt-dlp ke log aplikasi (tanpa URL stream)."""
        clean = re.sub(r"(https?://[^\s?]+)\?\S+", r"\1?...", message.strip())
        hint = ""                                   # saran hanya bila memang relevan
        if level != "warn" and component.startswith("ao"):
            hint = " Cek perangkat audio (pavucontrol) dan PulseAudio/PipeWire."
        elif level != "warn" and component.startswith(("ytdl", "stream", "demux", "ffmpeg")):
            hint = " Cek koneksi; jika soal yt-dlp: .venv/bin/pip install -U 'yt-dlp[default]' deno"
        if level not in ("warn", "error", "fatal"):
            log.debug("mpv/%s: %s", component, clean)
            return
        emit = log.warning if level == "warn" else log.error
        if clean:
            emit("mpv/%s (%s): %s%s", component, level, clean, hint)
