"""Panel pencarian melayang + daftar chip hasil."""
from __future__ import annotations

import logging
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from ui.widgets import ICON_ADD, ICON_BOOKMARK, ICON_CLOSE, ICON_NEXT, IconButton  # noqa: E402

DEBOUNCE_MS = 400
MIN_CHARS = 2


log = logging.getLogger("raaplay.search")


class SearchModal(Gtk.Box):
    """Ini berfungsi untuk modal pencarian. Klik kiri/Enter = putar; klik kanan atau Shift+klik = antrean."""

    def __init__(self, resolver, on_play, on_queue, on_close, on_play_next, on_bookmark):
        """Ini berfungsi untuk membangun UI pencarian. Callback on_play/on_queue/on_close milik RaaPlayWindow."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.resolver = resolver
        self.on_play, self.on_queue, self.on_close = on_play, on_queue, on_close
        self.on_play_next = on_play_next
        self.on_bookmark = on_bookmark
        self._gen = 0
        self._debounce = 0
        self._silent = False
        self._open = False

        self.get_style_context().add_class("raa-modal")
        self.set_halign(Gtk.Align.FILL)
        self.set_valign(Gtk.Align.START)

        # baris input
        top = Gtk.Box(spacing=6)
        self.entry = Gtk.SearchEntry()
        self.entry.set_placeholder_text("Cari lagu atau video")
        self.entry.set_hexpand(True)
        self.entry.get_style_context().add_class("raa-input")
        self.entry.connect("changed", self._on_changed)
        self.entry.connect("activate", lambda *_: self._search_now())
        self.entry.connect("key-press-event", self._on_entry_key)
        close = IconButton(ICON_CLOSE, "Tutup (Esc)")
        close.connect("clicked", lambda *_: self.on_close())
        top.pack_start(self.entry, True, True, 0)
        top.pack_start(close, False, False, 0)

        # filter cepat
        scope = Gtk.Box(spacing=6)
        self.btn_all = Gtk.RadioButton.new_with_label_from_widget(None, "Semua")
        self.btn_music = Gtk.RadioButton.new_with_label_from_widget(self.btn_all, "Musik")
        self.btn_all.set_tooltip_text("Semua video YouTube")
        self.btn_music.set_tooltip_text("Lagu dari YouTube Music")
        for b in (self.btn_all, self.btn_music):
            b.set_mode(False)
            b.set_focus_on_click(False)
            b.get_style_context().add_class("raa-pill")
            b.connect("toggled", self._on_scope)
            scope.pack_start(b, False, False, 0)

        # status + daftar
        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("raa-status")
        self.status.set_line_wrap(True)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.set_activate_on_single_click(True)
        self.listbox.get_style_context().add_class("raa-chips")
        self.listbox.connect("row-activated", lambda _lb, row: self.on_play(row.track))
        self.listbox.connect("button-press-event", self._on_press)

        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.set_vexpand(True)
        sw.add(self.listbox)

        self.pack_start(top, False, False, 0)
        self.pack_start(scope, False, False, 0)
        self.pack_start(self.status, False, False, 0)
        self.pack_start(sw, True, True, 0)

        self.show_all()                 # anak-anak tampil; modal sendiri disembunyikan
        self.set_no_show_all(True)
        self.hide()
        self._set_status("Ketik minimal dua huruf. Tombol di tiap hasil: putar berikutnya atau masuk antrean.")

    # ------------------------------------------------------------- publik
    def is_open(self) -> bool:
        """Ini berfungsi untuk tahu apakah modal terbuka. Dipakai tombol keyboard dan popup kontrol video."""
        return self._open

    @property
    def scope(self) -> str:
        """Ini berfungsi untuk filter aktif: "music" atau "all"."""
        return "music" if self.btn_music.get_active() else "all"

    def open(self, mode: str) -> None:
        """Ini berfungsi untuk menampilkan modal dan memilih filter sesuai mode putar."""
        self._silent = True
        (self.btn_music if mode == "audio" else self.btn_all).set_active(True)
        self._silent = False
        self._open = True
        self.show()
        self.entry.grab_focus()
        self.entry.select_region(0, -1)

    def close(self) -> None:
        """Ini berfungsi untuk menutup modal dan mengabaikan hasil yang masih di jalan."""
        self._open = False
        self._gen += 1                  # hasil yang masih di jalan diabaikan
        self._cancel_debounce()
        self.hide()

    def flash_queued(self, row, note: str = "Masuk antrean") -> None:
        """Ini berfungsi untuk menandai sebentar baris yang masuk antrean."""
        lbl = row.sub
        old = row.track.creator
        lbl.set_text(note)
        lbl.get_style_context().add_class("queued")

        def restore():
            """Ini berfungsi untuk mengembalikan teks kreator setelah tanda antrean."""
            lbl.set_text(old)
            lbl.get_style_context().remove_class("queued")
            return False
        GLib.timeout_add(1200, restore)

    # ------------------------------------------------------------ input
    def _cancel_debounce(self) -> None:
        """Ini berfungsi untuk membatalkan timer pencarian tertunda."""
        if self._debounce:
            GLib.source_remove(self._debounce)
            self._debounce = 0

    def _on_changed(self, entry) -> None:
        """Ini berfungsi untuk menjadwalkan pencarian setelah pengguna berhenti mengetik."""
        self._cancel_debounce()
        if len(entry.get_text().strip()) < MIN_CHARS:
            self._gen += 1
            self._clear()
            self._set_status("Ketik minimal dua huruf.")
            return
        self._debounce = GLib.timeout_add(DEBOUNCE_MS, self._fire)

    def _fire(self) -> bool:
        """Ini berfungsi untuk menjalankan pencarian saat timer debounce habis."""
        self._debounce = 0
        self._search_now()
        return False

    def _on_scope(self, btn) -> None:
        """Ini berfungsi untuk mencari ulang ketika filter diganti."""
        if btn.get_active() and not self._silent and len(self.entry.get_text().strip()) >= MIN_CHARS:
            self._cancel_debounce()
            self._search_now()

    def _on_entry_key(self, _entry, ev) -> bool:
        """Ini berfungsi untuk pindah fokus ke hasil pertama dengan panah bawah."""
        if ev.keyval == Gdk.KEY_Down:
            row = self.listbox.get_row_at_index(0)
            if row:
                self.listbox.select_row(row)
                row.grab_focus()
                return True
        return False

    def _on_press(self, lb, ev) -> bool:
        """Ini berfungsi untuk klik kanan atau Shift+klik: masukkan ke antrean tanpa memutar."""
        row = lb.get_row_at_y(int(ev.y))
        if row is None:
            return False
        shift = bool(ev.state & Gdk.ModifierType.SHIFT_MASK)
        if ev.button == 3 or (ev.button == 1 and shift):
            self.on_queue(row.track)
            self.flash_queued(row)
            return True                 # cegah row-activated (putar)
        return False

    # ----------------------------------------------------------- pencarian
    def _search_now(self) -> None:
        """Ini berfungsi untuk mencari di thread terpisah; _gen mencegah hasil basi tampil."""
        query = self.entry.get_text().strip()
        if len(query) < MIN_CHARS:
            return
        self._cancel_debounce()
        self._gen += 1
        gen, scope = self._gen, self.scope
        self._set_status("Mencari…")

        def work():
            """Ini berfungsi untuk memanggil Resolver.search di thread latar dan mengirim hasil ke GTK."""
            try:
                results = self.resolver.search(query, scope)
            except Exception as exc:    # noqa: BLE001
                log.warning("Pencarian gagal (%s). Cek koneksi lalu tekan Enter.", exc)
                GLib.idle_add(self._show_error, gen, exc)
                return
            GLib.idle_add(self._show_results, gen, query, results)

        threading.Thread(target=work, daemon=True).start()

    def _show_results(self, gen, query, results) -> bool:
        """Ini berfungsi untuk mengisi daftar hasil bila masih pencarian terbaru."""
        if gen != self._gen:
            return False
        self._clear()
        if not results:
            self._set_status(f"Tidak ada hasil untuk “{query}”. Coba kata kunci lain.")
            return False
        self._set_status("")
        for track in results:
            self.listbox.add(self._make_row(track))
        self.listbox.show_all()
        return False

    def _show_error(self, gen, exc) -> bool:
        """Ini berfungsi untuk menampilkan pesan gagal mencari."""
        if gen == self._gen:
            self._clear()
            self._set_status("Pencarian gagal. Cek koneksi internet, lalu tekan Enter untuk mencoba lagi.")
        return False

    def _clear(self) -> None:
        """Ini berfungsi untuk mengosongkan daftar hasil."""
        for row in self.listbox.get_children():
            self.listbox.remove(row)

    def _set_status(self, text: str) -> None:
        """Ini berfungsi untuk mengisi atau menyembunyikan label status."""
        self.status.set_text(text)
        self.status.set_visible(bool(text))

    def _make_row(self, track) -> Gtk.ListBoxRow:
        """Ini berfungsi untuk membuat baris hasil; row.track dan row.sub dipakai klik dan flash_queued."""
        row = Gtk.ListBoxRow()
        row.track = track
        row.get_style_context().add_class("raa-chip")
        box = Gtk.Box(spacing=10)
        title = Gtk.Label(label=track.title, xalign=0)
        title.set_ellipsize(3)              # Pango.EllipsizeMode.END
        title.set_width_chars(8)
        title.set_hexpand(True)
        title.get_style_context().add_class("raa-chip-title")
        sub = Gtk.Label(label=track.creator, xalign=1)
        sub.set_ellipsize(3)
        sub.set_max_width_chars(14)
        sub.get_style_context().add_class("raa-chip-sub")
        box.pack_start(title, True, True, 0)
        box.pack_start(sub, False, False, 0)
        for icon, tip, action, note in ((ICON_NEXT, "Putar berikutnya", self.on_play_next, "Diputar berikutnya"),
                                        (ICON_ADD, "Tambah ke antrean", self.on_queue, "Masuk antrean")):
            button = IconButton(icon, tip)
            button.connect("clicked", lambda _b, a=action, n=note: (a(row.track), self.flash_queued(row, n)))
            box.pack_start(button, False, False, 0)
        star = IconButton(ICON_BOOKMARK, "Tambah ke playlist")
        star.connect("clicked", lambda b: self.on_bookmark(row.track, b, lambda n: self.flash_queued(row, n)))
        box.pack_start(star, False, False, 0)
        row.add(box)
        row.sub = sub
        return row
