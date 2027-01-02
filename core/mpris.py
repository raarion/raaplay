"""MPRIS2 lewat Gio D-Bus (tanpa dependensi baru): tombol media, panel Xfce, playerctl.

Keterkaitan: dibuat ui/window.py; membaca current/queue/volume/player miliknya dan
memanggil aksi toggle_play, next_track, prev_track, seek_to, set_volume_level, dst.
Semua callback berjalan di thread GTK.
"""
from __future__ import annotations

import logging

from gi.repository import Gio, GLib

log = logging.getLogger("raaplay.mpris")

BUS_NAME = "org.mpris.MediaPlayer2.raaplay"
PATH = "/org/mpris/MediaPlayer2"
ROOT_IFACE = "org.mpris.MediaPlayer2"
PLAYER_IFACE = ROOT_IFACE + ".Player"
NO_TRACK = "/org/mpris/MediaPlayer2/TrackList/NoTrack"


def _props(sig: str, names: str, access: str = "read") -> str:
    """Ini berfungsi untuk merangkai XML properti introspeksi (dipakai XML di bawah)."""
    return "".join(f'<property name="{n}" type="{sig}" access="{access}"/>' for n in names.split())


XML = f"""<node>
<interface name="{ROOT_IFACE}">
 <method name="Raise"/><method name="Quit"/>
 {_props("b", "CanQuit CanRaise HasTrackList")}{_props("s", "Identity DesktopEntry")}
 {_props("as", "SupportedUriSchemes SupportedMimeTypes")}
</interface>
<interface name="{PLAYER_IFACE}">
 <method name="Next"/><method name="Previous"/><method name="Pause"/><method name="PlayPause"/>
 <method name="Stop"/><method name="Play"/>
 <method name="Seek"><arg type="x" direction="in"/></method>
 <method name="SetPosition"><arg type="o" direction="in"/><arg type="x" direction="in"/></method>
 <method name="OpenUri"><arg type="s" direction="in"/></method>
 <signal name="Seeked"><arg type="x"/></signal>
 {_props("s", "PlaybackStatus")}{_props("d", "Rate Volume", "readwrite")}
 {_props("d", "MinimumRate MaximumRate")}{_props("a{sv}", "Metadata")}{_props("x", "Position")}
 {_props("b", "CanGoNext CanGoPrevious CanPlay CanPause CanSeek CanControl")}
</interface>
</node>"""


def track_path(video_id: str) -> str:
    """Ini berfungsi untuk object path per lagu; hex karena '-' di video_id tidak sah di D-Bus."""
    return "/org/raaplay/track/" + video_id.encode().hex()


class Mpris:
    """Ini berfungsi untuk menerbitkan RaaPlay sebagai pemutar MPRIS2 di session bus."""

    def __init__(self, window):
        """Ini berfungsi untuk meminta nama bus MPRIS dan memulai timer sync. Dibuat RaaPlayWindow._init_player."""
        self.win = window
        self._conn = None
        self._ids: list[int] = []
        self._sent: dict = {}
        self._owner = Gio.bus_own_name(Gio.BusType.SESSION, BUS_NAME, Gio.BusNameOwnerFlags.NONE,
                                       self._on_bus, None, self._on_name_lost)
        self._timer = GLib.timeout_add(500, self.sync)

    # ------------------------------------------------------------- siklus hidup
    def _on_bus(self, conn, _name) -> None:
        """Ini berfungsi untuk mendaftarkan dua interface begitu session bus tersambung."""
        self._conn = conn
        try:
            for iface in Gio.DBusNodeInfo.new_for_xml(XML).interfaces:
                self._ids.append(conn.register_object(PATH, iface, self._on_call, self._on_get, self._on_set))
            log.info("MPRIS aktif: %s", BUS_NAME)
        except GLib.Error as exc:
            log.error("Gagal mendaftarkan MPRIS (%s). Tombol media nonaktif; restart aplikasi.", exc.message)

    def _on_name_lost(self, *_a) -> None:
        """Ini berfungsi untuk melaporkan bus/nama tak tersedia; aplikasi tetap jalan."""
        log.warning("Nama %s tidak didapat. Cek session D-Bus atau instance RaaPlay lain.", BUS_NAME)

    def close(self) -> None:
        """Ini berfungsi untuk melepas timer, objek, dan nama bus (dipanggil quit_app)."""
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self._conn:
            for reg in self._ids:
                self._conn.unregister_object(reg)
        self._ids, self._conn = [], None
        Gio.bus_unown_name(self._owner)

    # ------------------------------------------------------------- properti
    def _status(self) -> str:
        """Ini berfungsi untuk PlaybackStatus; sesi yang dipulihkan dilaporkan Paused."""
        w = self.win
        if w.current is None or w.stopped:
            return "Stopped"
        return "Playing" if w.player and w.player.active and not w.player.paused else "Paused"

    def _metadata(self) -> GLib.Variant:
        """Ini berfungsi untuk judul, artis, durasi, cover (panel Xfce dan playerctl)."""
        t = self.win.current
        data = {"mpris:trackid": GLib.Variant("o", track_path(t.video_id) if t else NO_TRACK)}
        if t:
            data["xesam:title"] = GLib.Variant("s", t.title)
            data["xesam:artist"] = GLib.Variant("as", [t.creator])
            data["xesam:url"] = GLib.Variant("s", f"https://www.youtube.com/watch?v={t.video_id}")
            seconds = (self.win.player and self.win.player.active and self.win.player.duration) or t.duration
            if seconds:
                data["mpris:length"] = GLib.Variant("x", int(seconds * 1_000_000))
            if t.thumb.startswith("http"):
                data["mpris:artUrl"] = GLib.Variant("s", t.thumb)
        return GLib.Variant("a{sv}", data)

    def _player_props(self) -> dict:
        """Ini berfungsi untuk semua properti Player yang bisa berubah (tanpa Position)."""
        w = self.win
        has = w.current is not None
        flag = lambda v: GLib.Variant("b", bool(v))
        return {
            "PlaybackStatus": GLib.Variant("s", self._status()),
            "Metadata": self._metadata(),
            "Volume": GLib.Variant("d", w.volume / 100),
            "CanGoNext": flag(w.queue), "CanGoPrevious": flag(has),
            "CanPlay": flag(has or w.queue), "CanPause": flag(has), "CanSeek": flag(has),
        }

    def _on_get(self, _conn, _sender, _path, iface, name):
        """Ini berfungsi untuk menjawab Properties.Get/GetAll."""
        if iface == ROOT_IFACE:
            if name in ("CanQuit", "CanRaise", "HasTrackList"):
                return GLib.Variant("b", name != "HasTrackList")
            if name in ("Identity", "DesktopEntry"):
                return GLib.Variant("s", "RaaPlay" if name == "Identity" else "raaplay")
            return GLib.Variant("as", [])
        if name == "Position":
            return GLib.Variant("x", int(self.win._position() * 1_000_000))
        if name in ("Rate", "MinimumRate", "MaximumRate"):
            return GLib.Variant("d", 1.0)
        if name == "CanControl":
            return GLib.Variant("b", True)
        return self._player_props().get(name)

    def _on_set(self, _conn, _sender, _path, _iface, name, value) -> bool:
        """Ini berfungsi untuk Properties.Set: Volume diterapkan, Rate tetap 1.0."""
        if name == "Volume":
            self.win.set_volume_level(max(0.0, min(1.0, value.get_double())) * 100)
            self.sync()
        return True

    # ------------------------------------------------------------- metode & sinyal
    def _on_call(self, _conn, _sender, _path, iface, method, params, invocation) -> None:
        """Ini berfungsi untuk meneruskan metode MPRIS ke aksi jendela."""
        w = self.win
        try:
            if method == "OpenUri":
                invocation.return_dbus_error("org.freedesktop.DBus.Error.NotSupported", "OpenUri belum didukung")
                return
            simple = {"Raise": w.raise_window, "Next": w.next_track, "Previous": w.prev_track,
                      "PlayPause": w.toggle_play, "Play": w.play, "Pause": w.pause, "Stop": w.stop}
            if method in simple:
                simple[method]()
            elif method == "Seek" and w.current:
                w.seek_to(w._position() + params[0] / 1_000_000)
            elif method == "SetPosition" and w.current:
                path, usec = params.unpack()
                length = w.current.duration
                if path == track_path(w.current.video_id) and usec >= 0 and (not length or usec <= length * 1e6):
                    w.seek_to(usec / 1_000_000)
            invocation.return_value(None)
            if method == "Quit":
                GLib.idle_add(w.quit_app)          # balas dulu, baru tutup
            else:
                self.sync()
        except Exception as exc:                    # noqa: BLE001
            log.error("Perintah MPRIS %s gagal: %s. Lihat traceback.", method, exc, exc_info=True)
            invocation.return_dbus_error("org.freedesktop.DBus.Error.Failed", str(exc))

    def _emit(self, iface: str, name: str, args: GLib.Variant) -> None:
        """Ini berfungsi untuk mengirim sinyal D-Bus; kegagalan hanya dicatat."""
        if not self._conn:
            return
        try:
            self._conn.emit_signal(None, PATH, iface, name, args)
        except GLib.Error as exc:
            log.warning("Sinyal %s gagal dikirim (%s). Cek session D-Bus.", name, exc.message)

    def seeked(self, seconds: float) -> None:
        """Ini berfungsi untuk sinyal Seeked (dipanggil RaaPlayWindow.seek_to)."""
        self._emit(PLAYER_IFACE, "Seeked", GLib.Variant("(x)", (int(seconds * 1_000_000),)))

    def sync(self) -> bool:
        """Ini berfungsi untuk mengirim PropertiesChanged hanya bagi nilai yang berubah.

        Dipanggil timer 500 ms (tetap jalan saat jendela di tray) dan setelah perintah.
        """
        if self._conn:
            props = self._player_props()
            changed = {k: v for k, v in props.items() if k not in self._sent or not v.equal(self._sent[k])}
            if changed:
                self._sent = props
                self._emit("org.freedesktop.DBus.Properties", "PropertiesChanged",
                           GLib.Variant("(sa{sv}as)", (PLAYER_IFACE, changed, [])))
        return True
