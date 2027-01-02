"""Komponen UI kecil yang dipakai bersama: tema, tombol ikon, cover art, teks berjalan, bilah kontrol."""
from __future__ import annotations

import logging
import math
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

AUDIO, VIDEO = "audio", "video"

_ACCENT = (0.114, 0.725, 0.329)
_CHIP = (0.141, 0.153, 0.18)
_TEXT2 = (0.612, 0.639, 0.686)
CSS_PATH = Path(__file__).with_name("style.css")


# --------------------------------------------------------------------- tema
log = logging.getLogger("raaplay.widgets")


def set_accent(hex_color: str) -> None:
    """Ini berfungsi untuk menyimpan warna aksen bagi gambar cairo (_ACCENT)."""
    global _ACCENT
    h = hex_color.lstrip("#")
    _ACCENT = tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def apply_theme(accent: str) -> None:
    """Ini berfungsi untuk memuat CSS dan warna aksen ke seluruh layar. Dipanggil main.do_startup."""
    set_accent(accent)
    colors = (
        "@define-color raa_bg #111214;\n"
        "@define-color raa_card #1A1C20;\n"
        "@define-color raa_chip #24272E;\n"
        "@define-color raa_chip_hover #2F333C;\n"
        f"@define-color raa_accent {accent};\n"
        "@define-color raa_text #F3F4F6;\n"
        "@define-color raa_text2 #9CA3AF;\n"
        "@define-color raa_line rgba(255,255,255,0.08);\n"
    )
    provider = Gtk.CssProvider()
    try:
        provider.load_from_data((colors + CSS_PATH.read_text(encoding="utf-8")).encode())
    except GLib.Error as exc:
        log.error("CSS %s gagal dimuat (%s). Perbaiki sintaks atau pulihkan berkasnya.", CSS_PATH, exc)
        return
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


# ------------------------------------------------------------------ utilitas
def fmt_time(sec) -> str:
    """Ini berfungsi untuk format detik menjadi m:ss atau h:mm:ss."""
    if sec is None or sec < 0:
        return "0:00"
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def square_pixbuf(data: bytes, side: int = 240):
    """Ini berfungsi untuk mengubah bytes gambar menjadi pixbuf persegi (dipotong tengah); None jika rusak."""
    loader = GdkPixbuf.PixbufLoader()
    try:
        loader.write(data)
        loader.close()
        pb = loader.get_pixbuf()
    except GLib.Error as exc:
        log.warning("Gambar cover tidak bisa dibaca (%s). Dipakai placeholder.", exc)
        return None
    if pb is None:
        return None
    w, h = pb.get_width(), pb.get_height()
    s = min(w, h)
    pb = pb.new_subpixbuf((w - s) // 2, (h - s) // 2, s, s)
    return pb.scale_simple(side, side, GdkPixbuf.InterpType.BILINEAR)


def rounded_rect(cr, x, y, w, h, r) -> None:
    """Ini berfungsi untuk menggambar path persegi membulat (cover dan placeholder)."""
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


# --------------------------------------------------------------- tombol ikon
class IconButton(Gtk.Button):
    """Ini berfungsi untuk tombol datar berikon tema; `names` dipakai yang pertama tersedia."""

    def __init__(self, names, tooltip="", css="raa-btn", size=16):
        """Ini berfungsi untuk tombol ikon datar dengan tooltip dan kelas CSS."""
        super().__init__()
        self.set_relief(Gtk.ReliefStyle.NONE)
        self.set_focus_on_click(False)
        if tooltip:
            self.set_tooltip_text(tooltip)
        self._size = size
        self._cur = None
        self._img = Gtk.Image()
        self.add(self._img)
        self.get_style_context().add_class(css)
        self.set_icon(names)

    def set_icon(self, names) -> None:
        """Ini berfungsi untuk memakai ikon pertama yang ada di tema."""
        theme = Gtk.IconTheme.get_default()
        for name in names:
            if theme.has_icon(name):
                if name != self._cur:
                    self._img.set_from_icon_name(name, Gtk.IconSize.BUTTON)
                    self._img.set_pixel_size(self._size)
                    self._cur = name
                return
        self._img.set_from_icon_name("image-missing", Gtk.IconSize.BUTTON)


ICON_PLAY = ["media-playback-start-symbolic"]
ICON_PAUSE = ["media-playback-pause-symbolic"]
ICON_PREV = ["media-skip-backward-symbolic"]
ICON_NEXT = ["media-skip-forward-symbolic"]
ICON_ADD = ["list-add-symbolic"]
ICON_BOOKMARK = ["user-bookmarks-symbolic", "bookmark-new-symbolic"]
ICON_QUEUE = ["view-list-symbolic", "open-menu-symbolic"]
ICON_UP = ["go-up-symbolic"]
ICON_DOWN = ["go-down-symbolic"]
ICON_REMOVE = ["edit-delete-symbolic", "window-close-symbolic"]
ICON_SEARCH = ["system-search-symbolic", "edit-find-symbolic"]
ICON_CLOSE = ["window-close-symbolic"]
ICON_MIN = ["window-minimize-symbolic", "list-remove-symbolic"]
ICON_COLLAPSE = ["pan-down-symbolic", "go-down-symbolic"]
ICON_EXPAND = ["pan-up-symbolic", "go-up-symbolic"]
ICON_PIN = ["view-pin-symbolic", "emblem-default-symbolic"]
ICON_FULL = ["view-fullscreen-symbolic"]
ICON_UNFULL = ["view-restore-symbolic", "view-fullscreen-symbolic"]


# ------------------------------------------------------------------ cover art
class CoverArt(Gtk.DrawingArea):
    """Ini berfungsi untuk cover persegi membulat, atau lingkaran dengan cincin progres (mode pill)."""

    def __init__(self, shape="rounded", ring=False, min_size=64, max_side=240, radius=14):
        """Ini berfungsi untuk widget cover (expanded dan pill), opsional dengan cincin progres."""
        super().__init__()
        self.shape, self.ring_enabled = shape, ring
        self.max_side, self.radius = max_side, radius
        self._ring_pad = 5 if ring else 0
        self._pixbuf = None
        self._progress = 0.0
        self.set_size_request(min_size, min_size)
        self.connect("draw", self._draw)

    def set_pixbuf(self, pb) -> None:
        """Ini berfungsi untuk mengganti gambar cover; None = placeholder."""
        self._pixbuf = pb
        self.queue_draw()

    def set_progress(self, frac) -> None:
        """Ini berfungsi untuk memperbarui cincin progres, hanya bila berubah berarti."""
        frac = 0.0 if frac is None else max(0.0, min(1.0, frac))
        if abs(frac - self._progress) > 0.002:
            self._progress = frac
            self.queue_draw()

    def _draw(self, _w, cr) -> bool:
        """Ini berfungsi untuk menggambar cover, placeholder, dan cincin dengan cairo."""
        a = self.get_allocation()
        W, H = a.width, a.height
        side = min(W, H) - 2 * self._ring_pad
        if self.max_side:
            side = min(side, self.max_side)
        if side < 8:
            return False
        x, y = (W - side) / 2, (H - side) / 2

        cr.save()
        if self.shape == "round":
            cr.arc(W / 2, H / 2, side / 2, 0, 2 * math.pi)
        else:
            rounded_rect(cr, x, y, side, side, self.radius)
        cr.clip()
        if self._pixbuf is not None:
            cr.translate(x, y)
            s = side / self._pixbuf.get_width()
            cr.scale(s, s)
            Gdk.cairo_set_source_pixbuf(cr, self._pixbuf, 0, 0)
            cr.paint()
        else:
            cr.set_source_rgb(*_CHIP)
            cr.paint()
            cr.set_source_rgb(*_TEXT2)                 # tiga batang equalizer sebagai placeholder
            bw, gap = side * 0.09, side * 0.07
            base = y + side * 0.66
            for i, hgt in enumerate((0.20, 0.34, 0.26)):
                bx = W / 2 - (1.5 * bw + gap) + i * (bw + gap)
                rounded_rect(cr, bx, base - side * hgt, bw, side * hgt, bw / 2)
                cr.fill()
        cr.restore()

        if self.ring_enabled:
            rad = side / 2 + 3
            cr.set_line_width(2)
            cr.set_source_rgba(1, 1, 1, 0.14)
            cr.arc(W / 2, H / 2, rad, 0, 2 * math.pi)
            cr.stroke()
            if self._progress > 0:
                cr.set_source_rgb(*_ACCENT)
                cr.set_line_cap(1)  # ROUND
                cr.arc(W / 2, H / 2, rad, -math.pi / 2, -math.pi / 2 + 2 * math.pi * self._progress)
                cr.stroke()
        return False


# --------------------------------------------------------------- teks berjalan
class Marquee(Gtk.DrawingArea):
    """Ini berfungsi untuk baris 'Judul – Kreator' yang bergulir hanya bila tak muat."""
    GAP = 48

    def __init__(self):
        """Ini berfungsi untuk teks berjalan judul di mode pill."""
        super().__init__()
        self.set_size_request(40, 28)
        self.set_hexpand(True)
        self.set_valign(Gtk.Align.CENTER)
        self.get_style_context().add_class("raa-marquee")
        self._layout = None
        self._text_w = 0
        self._offset = 0.0
        self._hold = 0
        self._timer = 0
        self.connect("draw", self._draw)
        self.connect("size-allocate", lambda *_: self._check())
        self.connect("map", lambda *_: self._check())
        self.connect("unmap", lambda *_: self._stop())

    def set_text(self, title: str, creator: str = "") -> None:
        """Ini berfungsi untuk mengisi judul dan kreator lalu mengulang gulir."""
        esc = GLib.markup_escape_text
        markup = f"<span weight='600'>{esc(title)}</span>"
        if creator:
            markup += f"  <span foreground='#9CA3AF' size='smaller'>– {esc(creator)}</span>"
        self._layout = self.create_pango_layout("")
        self._layout.set_markup(markup, -1)
        self._text_w = self._layout.get_pixel_size()[0]
        self._offset, self._hold = 0.0, 25
        self.queue_draw()
        self._check()

    def _check(self) -> None:
        """Ini berfungsi untuk menyalakan timer gulir hanya bila teks meluap dan terlihat."""
        overflow = self._text_w > self.get_allocated_width() > 1
        if overflow and self.get_mapped() and not self._timer:
            self._timer = GLib.timeout_add(40, self._step)
        elif not overflow:
            self._stop()
            self._offset = 0.0
            self.queue_draw()

    def _stop(self) -> None:
        """Ini berfungsi untuk mematikan timer gulir."""
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _step(self) -> bool:
        """Ini berfungsi untuk menggeser teks satu langkah (timer 40 ms)."""
        if self._hold > 0:
            self._hold -= 1
            return True
        self._offset += 1.2
        if self._offset >= self._text_w + self.GAP:
            self._offset, self._hold = 0.0, 40
        self.queue_draw()
        return True

    def _draw(self, _w, cr) -> bool:
        """Ini berfungsi untuk menggambar teks, plus salinan kedua agar gulir menyambung."""
        if self._layout is None:
            return False
        a = self.get_allocation()
        ctx = self.get_style_context()
        _tw, th = self._layout.get_pixel_size()
        y = (a.height - th) / 2
        cr.rectangle(0, 0, a.width, a.height)
        cr.clip()
        Gtk.render_layout(ctx, cr, -self._offset, y, self._layout)
        if self._text_w > a.width:
            Gtk.render_layout(ctx, cr, -self._offset + self._text_w + self.GAP, y, self._layout)
        return False


# ----------------------------------------------------------------- bilah kontrol
class ControlsBar(Gtk.Box):
    """Ini berfungsi untuk seekbar, transport, Audio/Video, volume, dan fullscreen. Dipakai RaaPlayWindow."""

    def __init__(self):
        """Ini berfungsi untuk membangun seekbar, Audio/Video, transport, volume, fullscreen. Callback on_* diisi RaaPlayWindow._wire."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.get_style_context().add_class("raa-controls")
        self.on_prev = self.on_toggle = self.on_next = self.on_fullscreen = None
        self.on_seek = self.on_mode = self.on_volume = None
        self._dragging = False
        self._updating = False
        self._silent = False
        self._range = 0.0

        # baris 1: waktu + seekbar
        row1 = Gtk.Box(spacing=8)
        self.pos_lbl = Gtk.Label(label="0:00")
        self.dur_lbl = Gtk.Label(label="0:00")
        for lbl in (self.pos_lbl, self.dur_lbl):
            lbl.get_style_context().add_class("raa-time")
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 1)
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        self.scale.get_style_context().add_class("raa-seek")
        self.scale.connect("button-press-event", self._seek_press)
        self.scale.connect("button-release-event", self._seek_release)
        self.scale.connect("value-changed", self._seek_changed)
        row1.pack_start(self.pos_lbl, False, False, 0)
        row1.pack_start(self.scale, True, True, 0)
        row1.pack_start(self.dur_lbl, False, False, 0)

        # baris 2: toggle mode | transport | fullscreen
        row2 = Gtk.Box(spacing=6)
        row2.set_homogeneous(True)

        left = Gtk.Box(spacing=4)
        left.set_halign(Gtk.Align.START)
        self.btn_audio = Gtk.RadioButton.new_with_label_from_widget(None, "Audio")
        self.btn_video = Gtk.RadioButton.new_with_label_from_widget(self.btn_audio, "Video")
        for b, m in ((self.btn_audio, AUDIO), (self.btn_video, VIDEO)):
            b.set_mode(False)
            b.set_focus_on_click(False)
            b.get_style_context().add_class("raa-pill")
            b.connect("toggled", self._mode_toggled, m)
            left.pack_start(b, False, False, 0)

        mid = Gtk.Box(spacing=8)
        mid.set_halign(Gtk.Align.CENTER)
        self.prev_btn = IconButton(ICON_PREV, "Sebelumnya")
        self.play_btn = IconButton(ICON_PLAY, "Putar / Jeda (Spasi)", css="raa-play", size=18)
        self.next_btn = IconButton(ICON_NEXT, "Berikutnya")
        for b in (self.prev_btn, self.play_btn, self.next_btn):
            mid.pack_start(b, False, False, 0)
        self.prev_btn.connect("clicked", lambda *_: self.on_prev and self.on_prev())
        self.play_btn.connect("clicked", lambda *_: self.on_toggle and self.on_toggle())
        self.next_btn.connect("clicked", lambda *_: self.on_next and self.on_next())

        right = Gtk.Box(spacing=4)
        right.set_halign(Gtk.Align.END)
        # slider inline (bukan popover: popover terpotong di jendela kontrol video yang pendek)
        self.vol = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.vol.set_draw_value(False)
        self.vol.set_size_request(60, -1)
        self.vol.set_can_focus(False)
        self.vol.get_style_context().add_class("raa-seek")
        self.vol.connect("value-changed", self._volume_changed)
        right.pack_start(self.vol, False, False, 0)
        self.fs_btn = IconButton(ICON_FULL, "Layar penuh (F)")
        self.fs_btn.set_no_show_all(True)
        self.fs_btn.connect("clicked", lambda *_: self.on_fullscreen and self.on_fullscreen())
        right.pack_start(self.fs_btn, False, False, 0)

        row2.pack_start(left, True, True, 0)
        row2.pack_start(mid, True, True, 0)
        row2.pack_start(right, True, True, 0)

        self.pack_start(row1, False, False, 0)
        self.pack_start(row2, False, False, 0)
        self.show_all()
        self.fs_btn.hide()

    # --- API
    def set_mode(self, mode: str, fullscreen: bool = False) -> None:
        """Ini berfungsi untuk menyamakan tombol mode dan fullscreen tanpa memicu callback."""
        self._silent = True
        (self.btn_video if mode == VIDEO else self.btn_audio).set_active(True)
        self._silent = False
        self.fs_btn.set_visible(mode == VIDEO)
        self.fs_btn.set_icon(ICON_UNFULL if fullscreen else ICON_FULL)
        self.fs_btn.set_tooltip_text("Keluar layar penuh (F)" if fullscreen else "Layar penuh (F)")

    def update(self, pos, dur, paused: bool) -> None:
        """Ini berfungsi untuk memperbarui ikon play, seekbar, dan waktu dari RaaPlayWindow._tick."""
        self.play_btn.set_icon(ICON_PLAY if paused else ICON_PAUSE)
        if self._dragging:
            return
        self._updating = True
        try:
            if dur and dur > 0:
                if abs(dur - self._range) > 0.5:
                    self.scale.set_range(0, dur)
                    self._range = dur
                self.scale.set_value(pos or 0)
                self.dur_lbl.set_text(fmt_time(dur))
            else:
                self.scale.set_range(0, 1)
                self.scale.set_value(0)
                self._range = 0.0
                self.dur_lbl.set_text("0:00")
            self.pos_lbl.set_text(fmt_time(pos))
        finally:
            self._updating = False

    def set_volume(self, volume: int) -> None:
        """Ini berfungsi untuk menyamakan slider dengan RaaPlayWindow.volume tanpa memicu callback."""
        self._silent = True
        self.vol.set_value(volume)
        self.vol.set_tooltip_text(f"Volume {volume}% (panah atas/bawah)")
        self._silent = False

    def set_nav(self, can_prev: bool, can_next: bool) -> None:
        """Ini berfungsi untuk mengaktifkan tombol Prev/Next."""
        self.prev_btn.set_sensitive(can_prev)
        self.next_btn.set_sensitive(can_next)

    # --- sinyal internal
    def _volume_changed(self, scale) -> None:
        """Ini berfungsi untuk meneruskan geser/scroll slider ke RaaPlayWindow.set_volume_level."""
        if not self._silent and self.on_volume:
            self.on_volume(scale.get_value())

    def _mode_toggled(self, btn, mode) -> None:
        """Ini berfungsi untuk meneruskan pilihan Audio/Video ke on_mode."""
        if btn.get_active() and not self._silent and self.on_mode:
            self.on_mode(mode)

    def _seek_press(self, *_a) -> bool:
        """Ini berfungsi untuk menahan update seekbar selama digeser."""
        self._dragging = True
        return False

    def _seek_release(self, *_a) -> bool:
        """Ini berfungsi untuk mengirim posisi akhir geseran ke on_seek."""
        self._dragging = False
        if self.on_seek:
            self.on_seek(self.scale.get_value())
        return False

    def _seek_changed(self, scale) -> None:
        """Ini berfungsi untuk seek lewat keyboard/scroll pada seekbar."""
        if self._updating or self._dragging:
            return
        self.pos_lbl.set_text(fmt_time(scale.get_value()))
        if self.on_seek:
            self.on_seek(scale.get_value())        # geser lewat keyboard


# --------------------------------------------------------- kontrol mengambang
class FloatingControls(Gtk.Window):
    """Ini berfungsi untuk jendela popup kecil berisi kontrol di atas video."""

    def __init__(self, composited: bool):
        """Ini berfungsi untuk jendela popup kontrol di atas video (GTK tak bisa menimpa jendela mpv)."""
        super().__init__(type=Gtk.WindowType.POPUP)
        self.set_decorated(False)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_skip_taskbar_hint(True)
        screen = self.get_screen()
        vis = screen.get_rgba_visual()
        if composited and vis:
            self.set_visual(vis)
        ctx = self.get_style_context()
        ctx.add_class("raa-float")
        if not (composited and vis):
            ctx.add_class("solid")
        self.holder = Gtk.Box()
        self.add(self.holder)
        self.holder.show()

    def place(self, rect, fullscreen: bool) -> None:
        """Ini berfungsi untuk menempatkan popup di bawah area video."""
        x, y, w, h = rect
        margin = 8
        width = min(w - 2 * margin, 920) if fullscreen else w - 2 * margin
        width = max(width, 260)
        self.set_size_request(width, -1)
        self.resize(width, 1)
        ph = self.get_preferred_height()[0]
        self.move(x + (w - width) // 2, y + h - ph - (28 if fullscreen else margin))
