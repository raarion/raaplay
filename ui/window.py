"""Jendela utama RaaPlay: 4 tampilan, geometri otomatis, pintasan, orkestrasi pemutaran."""
from __future__ import annotations

import logging
import threading
from dataclasses import replace

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
try:
    gi.require_version("GdkX11", "3.0")
    from gi.repository import GdkX11
except (ValueError, ImportError):
    GdkX11 = None
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import cairo  # noqa: E402

from core.config import CACHE_DIR  # noqa: E402
from core.library import Library  # noqa: E402
from core.mpris import Mpris  # noqa: E402
from core.player import Player  # noqa: E402
from core.session import Session, SessionStore  # noqa: E402
from ui.playlist_view import bookmark_menu  # noqa: E402
from ui.queue_panel import QueuePanel  # noqa: E402
from ui.search_modal import SearchModal  # noqa: E402
from ui.widgets import (  # noqa: E402
    AUDIO, ICON_CLOSE, ICON_COLLAPSE, ICON_EXPAND, ICON_MIN, ICON_PAUSE, ICON_PIN,
    ICON_PLAY, ICON_QUEUE, ICON_SEARCH, VIDEO, ControlsBar, CoverArt, FloatingControls, IconButton,
    Marquee, square_pixbuf,
)

log = logging.getLogger("raaplay.window")

SAVE_EVERY = 5           # detik antar simpan sesi otomatis
VOLUME_STEP = 5
EXPANDED, PILL, FULL = "expanded", "pill", "fullscreen"
PILL_H = 60
MIN_W, MIN_H = 340, 330
IDLE_HIDE = 2.5          # detik kursor diam sebelum kontrol video disembunyikan
EMPTY_TITLE = "Belum ada yang diputar"
EMPTY_HINT = "Tekan Ctrl+K untuk mencari"


class RaaPlayWindow(Gtk.Window):
    """Ini berfungsi untuk jendela utama: UI, antrean, mode, sesi. Penghubung Player, Resolver, Mpris."""
    def __init__(self, app, cfg, resolver):
        """Ini berfungsi untuk menyiapkan state, membangun UI, memulihkan sesi, dan memasang timer."""
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.app, self.cfg, self.resolver = app, cfg, resolver
        self.player: Player | None = None
        self.state = EXPANDED
        self.mode = cfg["last_mode"] if cfg["last_mode"] in (AUDIO, VIDEO) else AUDIO
        self.queue: list = []
        self.history: list = []
        self.current = None
        self.store = SessionStore()
        self.library = Library()
        self._play_gen = 0               # naik tiap play_track/stop: hasil radio basi diabaikan
        self.mpris = None
        self.stopped = False             # True setelah Stop MPRIS, sampai diputar/seek lagi
        self.volume = int(cfg["volume"])
        self._resume_pos = 0.0           # posisi lagu saat mpv belum memuat apa pun

        self._anchor = None              # (tepi kanan, titik tengah vertikal) pilihan pengguna
        self._applying = False
        self._iconified = False
        self._shape_key = None
        self._search_from_pill = False
        self._resume_video = False
        self._cover_gen = 0
        self._popup_on = False
        self._popup_sync_id = 0
        self._last_ptr = (0, 0)
        self._last_move = 0.0
        self._cursor_hidden = False
        self.tray = None

        self._setup_window()
        self._build_ui()
        self._wire()
        self._setup_tray()
        self.show_all()
        self.modal.hide()
        self.queue_panel.hide()
        self._restore_session()
        GLib.idle_add(self._init_player)
        GLib.timeout_add(250, self._tick)
        GLib.timeout_add(150, self._poll_pointer)
        GLib.timeout_add_seconds(SAVE_EVERY, self.save_session)

    # ================================================================ setup
    def _setup_window(self) -> None:
        """Ini berfungsi untuk properti jendela: tanpa dekorasi, always-on-top, transparansi, ukuran."""
        self.set_title("RaaPlay")
        self.set_decorated(False)
        hint = Gdk.WindowTypeHint.UTILITY if self.cfg["type_hint"] == "utility" else Gdk.WindowTypeHint.NORMAL
        self.set_type_hint(hint)
        self.set_keep_above(bool(self.cfg["always_on_top"]))
        self.set_icon_name("multimedia-player")
        self.set_role("raaplay")
        screen = self.get_screen()
        vis = screen.get_rgba_visual()
        self.composited = bool(vis) and screen.is_composited()
        if self.composited:
            self.set_visual(vis)
        ctx = self.get_style_context()
        ctx.add_class("raa-window")
        if not self.composited:
            ctx.add_class("solid")
        w, h = self._target_size(EXPANDED)
        self.set_default_size(w, h)

    def _build_ui(self) -> None:
        """Ini berfungsi untuk menyusun halaman full, pill, modal pencarian, dan kontrol mengambang."""
        overlay = Gtk.Overlay()
        self.add(overlay)

        self.stack = Gtk.Stack()
        self.stack.set_hhomogeneous(False)
        self.stack.set_vhomogeneous(False)
        overlay.add(self.stack)

        # ---- halaman "full" (expanded + fullscreen)
        full = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.header = self._build_header()
        full.pack_start(self.header, False, False, 0)

        self.media_stack = Gtk.Stack()
        self.media_stack.set_hhomogeneous(False)
        self.media_stack.set_vhomogeneous(False)
        self.media_stack.add_named(self._build_audio_page(), "audio")

        self.video_frame = Gtk.Box()
        self.video_frame.get_style_context().add_class("raa-video-frame")
        self.video_area = Gtk.DrawingArea()
        self.video_area.get_style_context().add_class("raa-video")
        self.video_area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.video_frame.pack_start(self.video_area, True, True, 0)
        self.media_stack.add_named(self.video_frame, "video")
        self.media_stack.add_named(Gtk.Box(), "blank")
        full.pack_start(self.media_stack, True, True, 0)

        self.controls_holder = Gtk.Box()
        self.controls = ControlsBar()
        self.controls_holder.pack_start(self.controls, True, True, 0)
        full.pack_start(self.controls_holder, False, False, 0)
        self.stack.add_named(full, "full")

        # ---- halaman "pill"
        self.stack.add_named(self._build_pill(), "pill")

        # ---- modal pencarian (menimpa semuanya)
        self.modal = SearchModal(
            self.resolver, on_play=self._modal_play, on_queue=self._modal_queue, on_close=self.close_search,
            on_play_next=self.queue_next, on_bookmark=self.bookmark,
        )
        overlay.add_overlay(self.modal)
        overlay.set_overlay_pass_through(self.modal, False)

        # ---- panel antrean (overlay yang sama gayanya)
        self.queue_panel = QueuePanel(self.library, on_play=self.queue_play, on_move=self.queue_move,
                                      on_remove=self.queue_remove, on_clear=self.queue_clear,
                                      on_close=self.close_queue, on_play_track=self.play_track,
                                      on_play_all=self.play_all, on_save_queue=self.save_queue_as_playlist,
                                      on_bookmark_current=self.bookmark_current,
                                      autoplay=self.cfg["autoplay"], on_autoplay=self.set_autoplay)
        overlay.add_overlay(self.queue_panel)

        # ---- kontrol mengambang untuk video
        self.float = FloatingControls(self.composited)

        self.controls.set_mode(self.mode)
        self._set_idle_text()

    def _build_header(self) -> Gtk.EventBox:
        """Ini berfungsi untuk header (cari, pin, ciutkan, keluar) yang bisa diseret."""
        eb = Gtk.EventBox()
        eb.connect("button-press-event", self._drag)
        box = Gtk.Box(spacing=2)
        box.set_margin_start(14)
        box.set_margin_end(8)
        box.set_margin_top(8)
        box.set_margin_bottom(4)
        name = Gtk.Label(label="RaaPlay", xalign=0)
        name.get_style_context().add_class("raa-appname")
        box.pack_start(name, True, True, 0)

        self.search_btn = IconButton(ICON_SEARCH, "Cari (Ctrl+K)")
        self.queue_btn = IconButton(ICON_QUEUE, "Antrean (A)")
        self.queue_btn.connect("clicked", lambda *_: self.toggle_queue())
        self.pin_btn = IconButton(ICON_PIN, "Selalu di atas")
        self.collapse_btn = IconButton(ICON_COLLAPSE, "Ciutkan ke pill (P)")
        self.close_btn = IconButton(ICON_CLOSE, "Keluar (Ctrl+Q)")
        if self.cfg["always_on_top"]:
            self.pin_btn.get_style_context().add_class("on")
        self.search_btn.connect("clicked", lambda *_: self.open_search())
        self.pin_btn.connect("clicked", self._toggle_pin)
        self.collapse_btn.connect("clicked", lambda *_: self.set_state(PILL))
        self.close_btn.connect("clicked", lambda *_: self.quit_app())
        for b in (self.search_btn, self.queue_btn, self.pin_btn, self.collapse_btn, self.close_btn):
            box.pack_start(b, False, False, 0)
        eb.add(box)
        return eb

    def _build_audio_page(self) -> Gtk.Box:
        """Ini berfungsi untuk halaman audio: cover, title_lbl, creator_lbl."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        page.set_margin_start(16)
        page.set_margin_end(16)
        page.set_margin_top(4)
        self.cover = CoverArt("rounded", ring=False, min_size=96, max_side=240, radius=14)
        self.cover.set_vexpand(True)
        self.title_lbl = Gtk.Label(label=EMPTY_TITLE)
        self.title_lbl.set_ellipsize(3)
        self.title_lbl.set_max_width_chars(40)
        self.title_lbl.get_style_context().add_class("raa-title")
        self.creator_lbl = Gtk.Label(label=EMPTY_HINT)
        self.creator_lbl.set_ellipsize(3)
        self.creator_lbl.set_max_width_chars(40)
        self.creator_lbl.get_style_context().add_class("raa-creator")
        page.pack_start(self.cover, True, True, 0)
        page.pack_start(self.title_lbl, False, False, 0)
        page.pack_start(self.creator_lbl, False, False, 4)
        return page

    def _build_pill(self) -> Gtk.EventBox:
        """Ini berfungsi untuk tampilan pill ringkas."""
        eb = Gtk.EventBox()
        eb.connect("button-press-event", self._drag)
        eb.set_size_request(-1, PILL_H)
        box = Gtk.Box(spacing=6)
        box.set_margin_start(10)
        box.set_margin_end(14)
        self.pill_cover = CoverArt("round", ring=True, min_size=44, max_side=36)
        self.pill_cover.set_valign(Gtk.Align.CENTER)
        self.marquee = Marquee()
        self.pill_play = IconButton(ICON_PLAY, "Putar / Jeda", css="raa-play", size=16)
        self.pill_play.get_style_context().add_class("small")
        self.pill_play.set_valign(Gtk.Align.CENTER)
        self.pill_search = IconButton(ICON_SEARCH, "Cari (Ctrl+K)")
        self.pill_expand = IconButton(ICON_EXPAND, "Perluas (P)")
        self.pill_min = IconButton(ICON_MIN, "Sembunyikan (audio tetap jalan)")
        for b in (self.pill_search, self.pill_expand, self.pill_min):
            b.set_valign(Gtk.Align.CENTER)
        self.pill_play.connect("clicked", lambda *_: self.toggle_play())
        self.pill_search.connect("clicked", lambda *_: self.open_search())
        self.pill_expand.connect("clicked", lambda *_: self.set_state(EXPANDED))
        self.pill_min.connect("clicked", lambda *_: self.minimize())
        box.pack_start(self.pill_cover, False, False, 0)
        box.pack_start(self.marquee, True, True, 4)
        for w in (self.pill_play, self.pill_search, self.pill_expand, self.pill_min):
            box.pack_start(w, False, False, 0)
        eb.add(box)
        return eb

    def _wire(self) -> None:
        """Ini berfungsi untuk menghubungkan sinyal jendela dan callback ControlsBar."""
        self.connect("key-press-event", self._on_key)
        self.connect("configure-event", self._on_configure)
        self.connect("window-state-event", self._on_window_state)
        self.connect("size-allocate", self._apply_shape)
        self.connect("delete-event", lambda *_: (self.quit_app(), True)[1])
        self.video_area.connect("button-press-event", self._on_video_click)
        self.video_area.connect("size-allocate", lambda *_: self._queue_popup_sync())

        c = self.controls
        c.on_prev, c.on_next = self.prev_track, self.next_track
        c.on_toggle = self.toggle_play
        c.on_seek = self.seek_to
        c.on_volume = self.set_volume_level
        c.on_mode = lambda m: self._switch_mode(m)
        c.on_fullscreen = self.toggle_fullscreen

    def _setup_tray(self) -> None:
        """Ini berfungsi untuk ikon tray; tray=None bila tidak tersedia."""
        try:
            self.tray = Gtk.StatusIcon.new_from_icon_name("multimedia-player")
            self.tray.set_tooltip_text("RaaPlay")
            self.tray.connect("activate", lambda *_: self.toggle_visibility())
            self.tray.connect("popup-menu", self._tray_menu)
        except Exception as exc:                            # noqa: BLE001
            log.warning("Ikon tray tidak tersedia (%s). Minimize memakai taskbar.", exc)
            self.tray = None

    def _init_player(self) -> bool:
        """Ini berfungsi untuk membuat Player (butuh XID video_area) lalu Mpris, setelah jendela tampil."""
        try:
            self.video_area.realize()
            gdkwin = self.video_area.get_window()
            gdkwin.ensure_native()
            xid = None
            if GdkX11 is not None and isinstance(gdkwin, GdkX11.X11Window):
                xid = gdkwin.get_xid()
            self.player = Player(self.cfg, wid=xid, on_end=lambda failed: GLib.idle_add(self._on_track_end, failed))
        except Exception as exc:                            # noqa: BLE001
            log.critical("Pemutar gagal dibuat (%s). Cek libmpv2 dan python-mpv.", exc, exc_info=True)
            dlg = Gtk.MessageDialog(
                transient_for=self, modal=True, message_type=Gtk.MessageType.ERROR,
                buttons=Gtk.ButtonsType.CLOSE, text="RaaPlay tidak bisa memulai pemutar",
            )
            dlg.format_secondary_text(str(exc))
            dlg.run()
            dlg.destroy()
            self.app.quit()
            return False
        self.player.set_volume(self.volume)
        self.mpris = Mpris(self)
        self._apply_state()
        self._update_nav()
        self._tick()
        return False

    # ============================================================ geometri
    def _monitor_rects(self):
        """Ini berfungsi untuk geometri dan area kerja monitor tempat jendela berada."""
        display = Gdk.Display.get_default()
        mon = None
        gw = self.get_window()
        if gw is not None:
            mon = display.get_monitor_at_window(gw)
        if mon is None:
            mon = display.get_primary_monitor() or display.get_monitor(0)
        return mon.get_geometry(), mon.get_workarea()

    def _target_size(self, state):
        """Ini berfungsi untuk ukuran jendela sesuai state (EXPANDED, PILL, FULL)."""
        geo, wa = self._monitor_rects()
        if state == FULL:
            return geo.width, geo.height
        w = max(int(wa.width * 0.30), MIN_W)
        h = PILL_H if state == PILL else max(int(wa.height * 0.50), MIN_H)
        return w, h

    def _apply_geometry(self) -> None:
        """Ini berfungsi untuk mengatur ukuran dan posisi berdasarkan _anchor pengguna."""
        if self.state == FULL:
            return                                           # dipegang window manager
        w, h = self._target_size(self.state)
        _geo, wa = self._monitor_rects()
        right, cy = self._anchor or (
            wa.x + wa.width - int(self.cfg["margin_right"]),
            wa.y + int(wa.height * 0.46),                    # sedikit di atas tengah
        )
        x = max(wa.x, min(right - w, wa.x + wa.width - w))
        y = max(wa.y, min(cy - h // 2, wa.y + wa.height - h))
        self._applying = True
        self.resize(w, h)
        self.move(x, y)
        GLib.timeout_add(350, self._end_applying)

    def _end_applying(self) -> bool:
        """Ini berfungsi untuk membuka kembali pencatatan _anchor setelah resize otomatis."""
        self._applying = False
        return False

    def _on_configure(self, _w, _ev) -> bool:
        """Ini berfungsi untuk mengingat posisi yang dipilih pengguna dan menggeser popup."""
        if not self._applying and self.state != FULL and self.get_window() and not self._iconified:
            x, y = self.get_position()
            w, h = self.get_size()
            self._anchor = (x + w, y + h // 2)
        self._queue_popup_sync()
        return False

    def _apply_shape(self, _w, alloc) -> None:
        """Ini berfungsi untuk membuat sudut membulat dengan mask X11 saat tak ada compositor."""
        gw = self.get_window()
        if self.composited or gw is None:
            return
        radius = 0 if self.state == FULL else (30 if self.state == PILL else 16)
        key = (alloc.width, alloc.height, radius)
        if key == self._shape_key or alloc.width < 2 or alloc.height < 2:
            return
        self._shape_key = key
        if radius == 0:
            gw.shape_combine_region(None, 0, 0)
            return
        surf = cairo.ImageSurface(cairo.FORMAT_A1, alloc.width, alloc.height)
        cr = cairo.Context(surf)
        from ui.widgets import rounded_rect
        rounded_rect(cr, 0, 0, alloc.width, alloc.height, radius)
        cr.fill()
        gw.shape_combine_region(Gdk.cairo_region_create_from_surface(surf), 0, 0)

    # ========================================================= state tampilan
    def set_state(self, new: str) -> None:
        """Ini berfungsi untuk pindah EXPANDED/PILL/FULL, termasuk audio sementara di pill."""
        old = self.state
        if new == old:
            return
        if new == FULL and self.mode != VIDEO:
            return
        if new == PILL and self.mode == VIDEO:
            self._resume_video = True                        # audio saja di pill, video kembali saat diperluas
            self._switch_mode(AUDIO, persist=False, force=True)
        elif old == PILL and new == EXPANDED and not self._search_from_pill and self._resume_video:
            self._resume_video = False
            self._switch_mode(VIDEO, persist=False)
        self.state = new
        if old == FULL:
            self.unfullscreen()
        if new == FULL:
            self.fullscreen()
        self._apply_state()

    def _apply_state(self) -> None:
        """Ini berfungsi untuk menerapkan state ke CSS, halaman, kontrol, ukuran, dan kualitas."""
        s = self.state
        ctx = self.get_style_context()
        for n in (EXPANDED, PILL, FULL):
            ctx.remove_class("state-" + n)
        ctx.add_class("state-" + s)
        self._shape_key = None
        self.stack.set_visible_child_name("pill" if s == PILL else "full")
        self.header.set_visible(s == EXPANDED)
        self.controls.set_mode(self.mode, fullscreen=(s == FULL))
        self._sync_media_page()
        self._place_controls()
        self._apply_geometry()
        self._apply_quality()
        if s == FULL or self.mode == VIDEO:
            self._last_move = GLib.get_monotonic_time() / 1e6
            self._popup_on = True
        self._queue_popup_sync()
        self._tick()

    def toggle_fullscreen(self) -> None:
        """Ini berfungsi untuk masuk/keluar layar penuh (hanya mode video)."""
        if self.state == FULL:
            self.set_state(EXPANDED)
        elif self.state == EXPANDED and self.mode == VIDEO:
            self.set_state(FULL)

    def toggle_pill(self) -> None:
        """Ini berfungsi untuk ciutkan atau perluas jendela."""
        self.set_state(EXPANDED if self.state == PILL else PILL)

    def _sync_media_page(self) -> None:
        """Ini berfungsi untuk memilih halaman audio/video/kosong sesuai mode dan modal."""
        if self._overlay_open():
            page = "blank"                                   # jendela X mpv menutupi widget GTK, jadi disembunyikan
        else:
            page = "video" if self.mode == VIDEO else "audio"
        self.media_stack.set_visible_child_name(page)

    def _place_controls(self) -> None:
        """Ini berfungsi untuk memindahkan ControlsBar antara jendela utama dan popup video."""
        floating = self.mode == VIDEO and self.state in (EXPANDED, FULL)
        target = self.float.holder if floating else self.controls_holder
        parent = self.controls.get_parent()
        if parent is not target:
            if parent is not None:
                parent.remove(self.controls)
            target.pack_start(self.controls, True, True, 0)
        self.controls.show()

    def _quality_for_state(self) -> int:
        """Ini berfungsi untuk tinggi video sesuai state (biasa atau layar penuh)."""
        return int(self.cfg["fullscreen_quality"] if self.state == FULL else self.cfg["video_quality"])

    def _apply_quality(self) -> None:
        """Ini berfungsi untuk meneruskan kualitas ke Player.set_quality."""
        if self.player:
            self.player.set_quality(self._quality_for_state())

    # ------------------------------------------------------------- mode
    def _switch_mode(self, mode: str, persist: bool = True, force: bool = False) -> None:
        """Ini berfungsi untuk ganti Audio/Video; persist=True menyimpannya ke config."""
        if mode == self.mode and not force:
            return
        if mode == AUDIO and self.state == FULL:
            self.set_state(EXPANDED)
        self.mode = mode
        if persist:
            self.cfg["last_mode"] = mode
            self.cfg.save()
        if self.player:
            self.player.set_mode(mode, height=self._quality_for_state())
        self.controls.set_mode(mode, fullscreen=(self.state == FULL))
        self._sync_media_page()
        self._place_controls()
        self._last_move = GLib.get_monotonic_time() / 1e6
        self._popup_on = mode == VIDEO
        self._queue_popup_sync()

    # =========================================================== popup video
    def _video_rect(self):
        """Ini berfungsi untuk posisi layar video_area, dasar penempatan popup."""
        a = self.video_area.get_allocation()
        gw = self.video_area.get_window()
        if gw is None:
            return None
        res = gw.get_origin()
        return res[-2], res[-1], a.width, a.height

    def _popup_allowed(self) -> bool:
        """Ini berfungsi untuk tahu apakah popup kontrol boleh tampil."""
        return (self.mode == VIDEO and self.state in (EXPANDED, FULL) and self.get_visible()
                and not self._iconified and not self._overlay_open() and self.get_window() is not None)

    def _queue_popup_sync(self) -> None:
        """Ini berfungsi untuk menjadwalkan satu _popup_sync saat GTK idle."""
        if not self._popup_sync_id:
            self._popup_sync_id = GLib.idle_add(self._popup_sync)

    def _popup_sync(self) -> bool:
        """Ini berfungsi untuk menampilkan/menyembunyikan popup sesuai _popup_on."""
        self._popup_sync_id = 0
        rect = self._video_rect() if self._popup_allowed() else None
        if rect is None or not self._popup_on or rect[2] < 50:
            self.float.hide()
            return False
        self.float.place(rect, fullscreen=(self.state == FULL))
        self.float.show()
        return False

    def _poll_pointer(self) -> bool:
        """Ini berfungsi untuk auto-hide popup dan kursor berdasarkan gerak mouse (timer 150 ms)."""
        if not (self.mode == VIDEO and self.state in (EXPANDED, FULL)) or not self._popup_allowed():
            if self._cursor_hidden:
                self._set_cursor_hidden(False)
            return True
        seat = Gdk.Display.get_default().get_default_seat()
        _scr, px, py = seat.get_pointer().get_position()
        now = GLib.get_monotonic_time() / 1e6
        x, y = self.get_position()
        w, h = self.get_size()
        inside = x <= px < x + w and y <= py < y + h
        moved = (px, py) != self._last_ptr
        self._last_ptr = (px, py)
        if inside and moved:
            self._last_move = now
        if inside and self.float.get_visible():             # kursor di atas kontrol: biarkan tampil
            fx, fy = self.float.get_position()
            fw, fh = self.float.get_size()
            if fx <= px < fx + fw and fy <= py < fy + fh:
                self._last_move = now
        paused = bool(self.player and self.player.paused)
        want = inside and ((now - self._last_move) < IDLE_HIDE or paused)
        if want != self._popup_on:
            self._popup_on = want
            self._queue_popup_sync()
        self._set_cursor_hidden(self.state == FULL and not want and inside)
        return True

    def _set_cursor_hidden(self, hide: bool) -> None:
        """Ini berfungsi untuk menyembunyikan kursor di layar penuh."""
        if hide == self._cursor_hidden:
            return
        self._cursor_hidden = hide
        cur = Gdk.Cursor.new_for_display(Gdk.Display.get_default(), Gdk.CursorType.BLANK_CURSOR) if hide else None
        for w in (self.get_window(), self.video_area.get_window()):
            if w is not None:
                w.set_cursor(cur)

    def _on_video_click(self, _w, ev) -> bool:
        """Ini berfungsi untuk klik video = putar/jeda, klik ganda = layar penuh."""
        if ev.type == Gdk.EventType._2BUTTON_PRESS and ev.button == 1:
            self.toggle_fullscreen()
        elif ev.type == Gdk.EventType.BUTTON_PRESS and ev.button == 1:
            self.toggle_play()
        return True

    # ============================================================== jendela
    def _drag(self, _w, ev) -> bool:
        """Ini berfungsi untuk menggeser jendela dari header atau pill."""
        if ev.button == 1 and ev.type == Gdk.EventType.BUTTON_PRESS and self.state != FULL:
            self.begin_move_drag(1, int(ev.x_root), int(ev.y_root), ev.time)
            return True
        return False

    def _toggle_pin(self, *_a) -> None:
        """Ini berfungsi untuk menyalakan/mematikan always-on-top dan menyimpannya."""
        on = not self.cfg["always_on_top"]
        self.cfg["always_on_top"] = on
        self.cfg.save()
        self.set_keep_above(on)
        sc = self.pin_btn.get_style_context()
        (sc.add_class if on else sc.remove_class)("on")

    def _on_window_state(self, _w, ev) -> bool:
        """Ini berfungsi untuk merespons minimize dan fullscreen dari window manager."""
        st, changed = ev.new_window_state, ev.changed_mask
        self._iconified = bool(st & Gdk.WindowState.ICONIFIED)
        if changed & Gdk.WindowState.FULLSCREEN:
            is_fs = bool(st & Gdk.WindowState.FULLSCREEN)
            if not is_fs:
                if self.state == FULL:                       # keluar dari fullscreen lewat WM
                    self.state = EXPANDED
                    self._apply_state()
                else:
                    self._apply_geometry()                   # kembali dari fullscreen: pasang ulang ukuran
        if changed & (Gdk.WindowState.FULLSCREEN | Gdk.WindowState.ICONIFIED):
            self._queue_popup_sync()
        return False

    def minimize(self) -> None:
        """Ini berfungsi untuk sembunyi ke tray, atau iconify bila tray tak ada."""
        if self.cfg["minimize_to_tray"] and self.tray is not None and self.tray.is_embedded():
            self.float.hide()
            self.hide()                                      # audio tetap jalan; panggil lewat ikon tray
        else:
            self.iconify()

    def toggle_visibility(self) -> None:
        """Ini berfungsi untuk tampilkan/sembunyikan jendela dari tray."""
        if self.get_visible() and not self._iconified:
            self.minimize()
        else:
            self.show()
            self.deiconify()
            self.present()
            self._queue_popup_sync()

    def _tray_menu(self, icon, button, time) -> None:
        """Ini berfungsi untuk menu klik kanan ikon tray."""
        menu = Gtk.Menu()
        for label, fn in (("Putar / Jeda", self.toggle_play), ("Berikutnya", self.next_track),
                          ("Tampilkan", self.toggle_visibility), ("Keluar", self.quit_app)):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda _i, f=fn: f())
            menu.append(item)
        menu.show_all()
        menu.popup(None, None, Gtk.StatusIcon.position_menu, icon, button, time)

    def quit_app(self) -> None:
        """Ini berfungsi untuk menyimpan config + sesi lalu menutup mpv dan jendela."""
        if self.mpris:
            self.mpris.close()
            self.mpris = None
        self.save_session()                                  # harus sebelum mpv dimatikan
        self.cfg.save()
        if self.player:
            self.player.shutdown()
            self.player = None
        self.float.destroy()
        self.app.quit()

    # ============================================================= keyboard
    def _on_key(self, _w, ev) -> bool:
        """Ini berfungsi untuk pintasan keyboard jendela."""
        name = (Gdk.keyval_name(ev.keyval) or "")
        ctrl = bool(ev.state & Gdk.ModifierType.CONTROL_MASK)
        low = name.lower()
        if ctrl and low == "k":
            self.open_search()
            return True
        if ctrl and low == "q":
            self.quit_app()
            return True
        if name == "Escape":
            if self.modal.is_open():
                self.close_search()
                return True
            if self.queue_panel.is_open():
                self.close_queue()
                return True
            if self.state == FULL:
                self.set_state(EXPANDED)
                return True
            return False
        if isinstance(self.get_focus(), Gtk.Editable) or ctrl:
            return False
        if name == "space":
            self.toggle_play()
        elif low == "b":
            self.bookmark_current(self.queue_btn)
        elif low == "a":
            self.toggle_queue()
        elif low == "m":
            self._switch_mode(AUDIO if self.mode == VIDEO else VIDEO)
        elif low == "p":
            self.toggle_pill()
        elif low == "f":
            self.toggle_fullscreen()
        elif name in ("Up", "Down") and not self._overlay_open():
            self.set_volume_level(self.volume + (VOLUME_STEP if name == "Up" else -VOLUME_STEP))
        else:
            return False
        return True

    # ============================================================== pencarian
    # ---------------------------------------------------------------- antrean
    def _overlay_open(self) -> bool:
        """Ini berfungsi untuk tahu apakah pencarian atau panel antrean sedang menutupi pemutar."""
        return self.modal.is_open() or self.queue_panel.is_open()

    def toggle_queue(self) -> None:
        """Ini berfungsi untuk buka/tutup panel antrean (tombol header atau tombol A)."""
        if self.queue_panel.is_open():
            self.close_queue()
            return
        if self.modal.is_open():
            self.close_search()
        if self.state == PILL:
            self.set_state(EXPANDED)
        self._position_overlay(self.queue_panel)
        self.queue_panel.open(self.queue)
        self.float.hide()
        self._sync_media_page()

    def close_queue(self) -> None:
        """Ini berfungsi untuk menutup panel antrean dan menampilkan lagi video/kontrol."""
        self.queue_panel.close()
        self._sync_media_page()
        self._queue_popup_sync()

    def _queue_changed(self) -> None:
        """Ini berfungsi untuk satu pintu setelah self.queue berubah: tombol Next, panel, sesi."""
        self._update_nav()
        if self.queue_panel.is_open():
            self.queue_panel.refresh(self.queue)
        self.save_session()

    def _queue_index(self, track):
        """Ini berfungsi untuk mencari posisi objek yang sama (bukan sekadar lagu yang sama)."""
        for index, item in enumerate(self.queue):
            if item is track:
                return index
        log.warning("%s sudah tidak ada di antrean. Buka ulang panel antrean.", track.video_id)
        return None

    def queue_next(self, track) -> None:
        """Ini berfungsi untuk Play Next: taruh di urutan pertama antrean."""
        self.queue.insert(0, replace(track))          # salinan: tiap baris antrean unik
        log.info("Play Next: %s.", track.video_id)
        self._queue_changed()

    def queue_add(self, track) -> None:
        """Ini berfungsi untuk Add to Queue: taruh di ujung antrean."""
        self.queue.append(replace(track))
        log.info("Masuk antrean: %s (total %d).", track.video_id, len(self.queue))
        self._queue_changed()

    def queue_remove(self, track) -> None:
        """Ini berfungsi untuk menghapus satu baris antrean."""
        index = self._queue_index(track)
        if index is not None:
            del self.queue[index]
            self._queue_changed()

    def queue_move(self, track, step: int) -> None:
        """Ini berfungsi untuk menggeser baris naik (-1) atau turun (+1)."""
        index = self._queue_index(track)
        if index is not None and 0 <= index + step < len(self.queue):
            self.queue.insert(index + step, self.queue.pop(index))
            self._queue_changed()

    def queue_clear(self) -> None:
        """Ini berfungsi untuk mengosongkan antrean; lagu yang sedang diputar tetap jalan."""
        self.queue.clear()
        self._queue_changed()

    def queue_play(self, track) -> None:
        """Ini berfungsi untuk memutar baris yang diklik sekarang juga."""
        if self.player is None:
            log.warning("Pemutar belum siap. Coba klik lagi sebentar.")
            return
        index = self._queue_index(track)
        if index is not None:
            del self.queue[index]
            self.play_track(track)
            self._queue_changed()

    def open_search(self) -> None:
        """Ini berfungsi untuk membuka/menutup modal pencarian, termasuk dari pill."""
        if self.modal.is_open():
            self.close_search()
            return
        if self.queue_panel.is_open():
            self.close_queue()
        if not self.get_visible():
            self.toggle_visibility()
        if self.state == PILL:
            self._search_from_pill = True                    # naik ke tinggi expanded sementara
            self.set_state(EXPANDED)
        self._position_overlay(self.modal)
        self.modal.open(self.mode)
        self.float.hide()
        self._sync_media_page()

    def close_search(self) -> None:
        """Ini berfungsi untuk menutup modal dan kembali ke pill bila asalnya dari sana."""
        self.modal.close()
        self._sync_media_page()
        if self._search_from_pill:
            self._search_from_pill = False
            self.set_state(PILL)
        self._queue_popup_sync()

    def _position_overlay(self, m) -> None:
        """Ini berfungsi untuk ukuran overlay (pencarian atau antrean) sesuai state jendela."""
        w, h = self.get_size()
        if self.state == FULL:
            m.set_halign(Gtk.Align.CENTER)
            m.set_size_request(min(560, int(w * 0.9)), min(int(h * 0.7), 520))
            for side in ("start", "end", "bottom"):
                getattr(m, f"set_margin_{side}")(0)
            m.set_margin_top(int(h * 0.08))
        else:
            m.set_halign(Gtk.Align.FILL)
            m.set_size_request(-1, int(h * 0.82))
            for side in ("start", "end", "top"):
                getattr(m, f"set_margin_{side}")(8)
            m.set_margin_bottom(0)

    # ---------------------------------------------------------------- playlist
    def bookmark(self, track, widget, done=None) -> None:
        """Ini berfungsi untuk membuka menu "tambah ke playlist" bagi satu lagu."""
        bookmark_menu(self.library, track, widget, done)

    def bookmark_current(self, widget) -> None:
        """Ini berfungsi untuk bookmark lagu yang sedang aktif (tombol panel atau tombol B)."""
        if self.current is None:
            log.warning("Belum ada lagu untuk disimpan. Putar satu lagu dulu.")
            return
        self.bookmark(self.current, widget, widget.set_tooltip_text)

    def save_queue_as_playlist(self, widget) -> None:
        """Ini berfungsi untuk menyimpan lagu aktif + antrean sebagai playlist baru."""
        tracks = ([self.current] if self.current else []) + self.queue
        if not tracks:
            log.warning("Tidak ada lagu untuk disimpan. Tambah ke antrean dulu.")
            return
        made = self.library.create("Antrean", tracks)
        widget.set_label("Tersimpan!" if made else "Gagal")
        GLib.timeout_add(1500, lambda: widget.set_label("Simpan antrean"))

    def play_all(self, tracks: list) -> None:
        """Ini berfungsi untuk memutar playlist: lagu pertama sekarang, sisanya di depan antrean lama."""
        if not tracks or self.player is None:
            log.warning("Playlist kosong atau pemutar belum siap.")
            return
        self.queue[0:0] = tracks[1:]
        self.play_track(tracks[0])
        self._queue_changed()

    def _modal_play(self, track) -> None:
        """Ini berfungsi untuk memutar hasil yang dipilih lalu menutup modal."""
        self.play_track(track)
        self.close_search()

    def _modal_queue(self, track) -> None:
        """Ini berfungsi untuk Add to Queue dari hasil pencarian (tombol, klik kanan, Shift+klik)."""
        self.queue_add(track)

    # =========================================================== pemutaran
    def play_track(self, track, from_history: bool = False, start: float = 0.0) -> None:
        """Ini berfungsi untuk memutar lagu; terkait antrean, riwayat, cover, dan sesi."""
        if self.player is None:
            log.warning("Pemutar belum siap, permintaan putar diabaikan. Coba lagi sebentar.")
            return
        if self.current is not None and not from_history:
            self.history.append(self.current)
            del self.history[:-50]
        self.current = track
        self._play_gen += 1
        self._resume_pos = start
        self.stopped = False
        self.player.play(track, self.mode, start=start, height=self._quality_for_state())
        self._show_track(track)
        self._update_nav()
        self.save_session()

    def _show_track(self, track) -> None:
        """Ini berfungsi untuk mengisi judul, kreator, marquee pill, dan cover."""
        self.title_lbl.set_text(track.title)
        self.creator_lbl.set_text(track.creator)
        self.marquee.set_text(track.title, track.creator)
        self._fetch_cover(track)

    def toggle_play(self) -> None:
        """Ini berfungsi untuk putar/jeda; sesi yang dipulihkan mulai dari posisi tersimpan."""
        if self.player is None:
            return
        if self.current is None:
            if self.queue:
                self.next_track()
            else:
                self.open_search()
        elif not self.player.active:             # habis dipulihkan, selesai, atau gagal
            self.play_track(self.current, from_history=True, start=self._resume_pos)
        else:
            self.stopped = False
            self.player.toggle_pause()
            self.save_session()
        self._tick()

    def next_track(self) -> None:
        """Ini berfungsi untuk memutar item antrean terdepan."""
        if self.queue and self.player:
            self.play_track(self.queue.pop(0))
            self._queue_changed()

    def prev_track(self) -> None:
        """Ini berfungsi untuk ulang dari awal (> 5 dtk) atau mundur ke riwayat."""
        if not self.player or self.current is None:
            return
        if self._position() > 5 or not self.history:
            self.seek_to(0)
            return
        prev = self.history.pop()
        self.queue.insert(0, self.current)                   # "Berikutnya" kembali ke lagu tadi
        self.play_track(prev, from_history=True)
        self._queue_changed()

    def seek_to(self, seconds: float) -> None:
        """Ini berfungsi untuk seek dari seekbar, termasuk saat lagu belum dimuat."""
        if self.player is None or self.current is None:
            return
        if self.player.active:
            self.player.seek_abs(seconds)
        else:
            self._resume_pos = max(0.0, float(seconds))
        self.stopped = False
        if self.mpris:
            self.mpris.seeked(max(0.0, float(seconds)))
        self._tick()

    def play(self) -> None:
        """Ini berfungsi untuk perintah Play MPRIS (tidak menjeda bila sudah berjalan)."""
        if self.player and (not self.player.active or self.player.paused):
            self.toggle_play()

    def pause(self) -> None:
        """Ini berfungsi untuk perintah Pause MPRIS."""
        if self.player and self.player.active and not self.player.paused:
            self.toggle_play()

    def stop(self) -> None:
        """Ini berfungsi untuk perintah Stop MPRIS: lepas stream, posisi kembali ke 0."""
        if self.player is None or self.current is None:
            return
        self.player.stop()
        self._play_gen += 1
        self.stopped, self._resume_pos = True, 0.0
        self.save_session()
        self._tick()

    def raise_window(self) -> None:
        """Ini berfungsi untuk Raise MPRIS: tampilkan jendela dari tray/minimize."""
        self.show()
        self.deiconify()
        self.present()
        self._queue_popup_sync()

    def set_volume_level(self, value: float) -> None:
        """Ini berfungsi untuk satu pintu volume: slider, panah atas/bawah, sesi (nanti MPRIS)."""
        self.volume = max(0, min(100, int(round(value))))
        if self.player:
            self.player.set_volume(self.volume)
        self.controls.set_volume(self.volume)

    # ---------------------------------------------------------------- sesi
    def _position(self) -> float:
        """Ini berfungsi untuk posisi efektif: dari mpv jika aktif, jika tidak dari _resume_pos."""
        if self.player and self.player.active:
            return self.player.position
        return self._resume_pos

    def _restore_session(self) -> None:
        """Ini berfungsi untuk memulihkan sesi dalam keadaan jeda (tanpa memuat stream)."""
        s = self.store.load(default_volume=self.volume)
        self.queue, self.history, self.current = s.queue, s.history, s.current
        self._resume_pos, self.volume = s.position, s.volume
        self.controls.set_volume(self.volume)
        if self.current:
            self._show_track(self.current)
        log.info("Sesi dipulihkan: antrean=%d, posisi=%.0f dtk, volume=%d.",
                 len(self.queue), self._resume_pos, self.volume)

    def save_session(self) -> bool:
        """Ini berfungsi untuk menyimpan sesi; dipanggil timer, aksi pengguna, dan saat keluar.

        Mengembalikan True agar timer GLib tetap berjalan.
        """
        if self.player is not None:              # None saat belum siap / sudah ditutup
            if self.player.active:
                self._resume_pos = self.player.position
            self.store.save(Session(self.queue, self.history, self.current, self._resume_pos, self.volume))
        return True

    def _on_track_end(self, failed: bool) -> bool:
        """Ini berfungsi untuk menangani lagu selesai/gagal lalu lanjut antrean."""
        if self.player is None:
            return False
        self._resume_pos = self.player.position if failed else 0.0
        if failed:
            log.error("Gagal memutar %s. Perbarui yt-dlp atau cek koneksi.",
                      self.current.video_id if self.current else "?")
            self.creator_lbl.set_text("Gagal memutar. Perbarui yt-dlp, lalu coba lagi.")
        if self.queue:
            self.next_track()
        elif not failed:                            # lagu gagal tidak memicu radio (hindari putaran error)
            self._start_autoplay()
        self.save_session()
        return False

    # ---------------------------------------------------------------- autoplay
    def set_autoplay(self, enabled: bool) -> None:
        """Ini berfungsi untuk menyimpan saklar autoplay dari panel antrean."""
        self.cfg["autoplay"] = bool(enabled)
        self.cfg.save()
        log.info("Autoplay %s.", "aktif" if enabled else "mati")

    def _start_autoplay(self) -> None:
        """Ini berfungsi untuk mengambil radio di thread latar setelah lagu habis dan antrean kosong."""
        seed = self.current
        if not self.cfg["autoplay"] or seed is None or seed.kind != "music":
            return
        generation = self._play_gen
        recent = [t.video_id for t in self.history]
        log.info("Antrean habis, mencari radio dari %s.", seed.video_id)

        def work():
            """Ini berfungsi untuk memanggil Resolver.radio tanpa membekukan UI."""
            GLib.idle_add(self._autoplay_ready, generation, self.resolver.radio(seed, recent))

        threading.Thread(target=work, daemon=True).start()

    def _autoplay_ready(self, generation: int, tracks: list) -> bool:
        """Ini berfungsi untuk memutar hasil radio bila pengguna belum melakukan hal lain."""
        stale = (generation != self._play_gen or self.queue or not self.cfg["autoplay"]
                 or self.player is None)
        if stale:
            log.info("Hasil radio diabaikan karena keadaan sudah berubah.")
        elif tracks:
            self.queue.extend(tracks)
            self.next_track()
        return False

    def _update_nav(self) -> None:
        """Ini berfungsi untuk mengaktifkan tombol Prev/Next sesuai lagu aktif dan antrean."""
        self.controls.set_nav(can_prev=self.current is not None, can_next=bool(self.queue))

    def _set_idle_text(self) -> None:
        """Ini berfungsi untuk teks awal saat belum ada lagu."""
        self.marquee.set_text(EMPTY_TITLE, EMPTY_HINT)
        self.controls.set_nav(False, False)

    # ------------------------------------------------------------- cover
    def _fetch_cover(self, track) -> None:
        """Ini berfungsi untuk mengambil cover di thread latar; _cover_gen mencegah cover basi."""
        self._cover_gen += 1
        gen = self._cover_gen
        self.cover.set_pixbuf(None)
        self.pill_cover.set_pixbuf(None)

        def work():
            """Ini berfungsi untuk mengunduh cover di thread latar."""
            data = self.resolver.fetch_cover_bytes(track)
            if data:
                GLib.idle_add(self._cover_ready, gen, data)

        threading.Thread(target=work, daemon=True).start()

    def _cover_ready(self, gen: int, data: bytes) -> bool:
        """Ini berfungsi untuk memasang cover ke dua CoverArt dan menyimpannya ke cache."""
        if gen != self._cover_gen:
            return False
        pb = square_pixbuf(data, 240)
        if pb is not None:
            self.cover.set_pixbuf(pb)
            self.pill_cover.set_pixbuf(pb)
            try:                                             # satu berkas saja, selalu ditimpa
                (CACHE_DIR / "cover.jpg").write_bytes(data)
            except OSError as exc:
                log.warning("Cover tidak bisa disimpan ke %s (%s). Cek izin folder.", CACHE_DIR, exc)
        return False

    # ---------------------------------------------------------------- tick
    def _tick(self) -> bool:
        """Ini berfungsi untuk memperbarui UI waktu/progres tiap 250 ms selagi terlihat."""
        if self.player is None or not self.get_visible() or self._iconified:
            return True
        if self.player.active:
            pos, dur, paused = self.player.position, self.player.duration, self.player.paused
        else:                                    # dipulihkan / selesai: tampilkan posisi tersimpan
            track = self.current
            pos, dur, paused = self._resume_pos, (track.duration if track else None), True
        self.controls.update(pos, dur, paused)
        self.pill_play.set_icon(ICON_PLAY if paused else ICON_PAUSE)
        self.pill_cover.set_progress((pos / dur) if (pos and dur) else 0.0)
        return True
