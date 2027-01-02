"""Panel antrean: overlay seperti modal pencarian (putar sekarang, naik/turun, hapus, kosongkan)."""
from __future__ import annotations

import logging

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from ui.playlist_view import PlaylistView, bookmark_menu  # noqa: E402
from ui.widgets import ICON_BOOKMARK, ICON_CLOSE, ICON_DOWN, ICON_REMOVE, ICON_UP, IconButton, fmt_time  # noqa: E402

log = logging.getLogger("raaplay.queue_panel")


class QueuePanel(Gtk.Box):
    """Ini berfungsi untuk menampilkan dan mengatur antrean.

    Keterkaitan: dibuat RaaPlayWindow._build_ui; callback on_play/on_move/on_remove/on_clear/on_close
    milik jendela, yang memegang data antrean (self.queue) dan memanggil refresh().
    """

    def __init__(self, library, on_play, on_move, on_remove, on_clear, on_close, on_play_track,
                 on_play_all, on_save_queue, on_bookmark_current,
                 autoplay: bool, on_autoplay):
        """Ini berfungsi untuk menyusun judul, tombol Kosongkan/Tutup, status, dan daftar."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.on_play, self.on_move, self.on_remove = on_play, on_move, on_remove
        self.on_clear, self.on_close = on_clear, on_close
        self._open = False
        self.library = library
        self.get_style_context().add_class("raa-modal")
        self.set_valign(Gtk.Align.START)

        top = Gtk.Box(spacing=6)
        self.title = Gtk.RadioButton.new_with_label(None, "Antrean")
        self.list_tab = Gtk.RadioButton.new_with_label_from_widget(self.title, "Playlist")
        tabs = Gtk.Box()
        for tab in (self.title, self.list_tab):
            tab.set_mode(False)
            tab.set_focus_on_click(False)
            tab.get_style_context().add_class("raa-pill")
            tabs.pack_start(tab, False, False, 0)
        self.list_tab.connect("toggled", self._on_tab)
        self.clear_btn = Gtk.Button(label="Kosongkan")
        self.clear_btn.set_focus_on_click(False)
        self.clear_btn.get_style_context().add_class("raa-pill")
        self.clear_btn.connect("clicked", self._on_clear_clicked)
        close = IconButton(ICON_CLOSE, "Tutup (Esc)")
        close.connect("clicked", lambda *_: self.on_close())
        top.pack_start(tabs, True, True, 0)
        top.pack_start(close, False, False, 0)

        actions = Gtk.Box(spacing=4)
        for label, action in (("Simpan antrean", on_save_queue), ("Simpan lagu ini", on_bookmark_current)):
            button = Gtk.Button(label=label)
            button.set_focus_on_click(False)
            button.get_style_context().add_class("raa-pill")
            button.connect("clicked", lambda b, a=action: a(b))
            actions.pack_start(button, False, False, 0)
        actions.pack_end(self.clear_btn, False, False, 0)

        self.status = Gtk.Label(label="Antrean kosong. Tambah lagu dari pencarian (Ctrl+K).", xalign=0)
        self.status.set_line_wrap(True)
        self.status.get_style_context().add_class("raa-status")

        self.listbox = Gtk.ListBox()
        self.listbox.get_style_context().add_class("raa-chips")
        self.listbox.connect("row-activated", lambda _lb, row: self.on_play(row.track))
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        scroller.add(self.listbox)

        self.pack_start(top, False, False, 0)
        queue_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        queue_page.pack_start(actions, False, False, 0)
        queue_page.pack_start(self.status, False, False, 0)
        queue_page.pack_start(scroller, True, True, 0)
        auto = Gtk.CheckButton(label="Autoplay radio (khusus lagu)")
        auto.set_focus_on_click(False)
        auto.set_tooltip_text("Saat antrean habis, lanjut dengan lagu serupa. Memakai kuota.")
        auto.get_style_context().add_class("raa-status")
        auto.set_active(autoplay)
        auto.connect("toggled", lambda b: on_autoplay(b.get_active()))
        queue_page.pack_end(auto, False, False, 0)
        self.playlists = PlaylistView(library, on_play_track, on_play_all)
        self.stack = Gtk.Stack()
        self.stack.add_named(queue_page, "queue")
        self.stack.add_named(self.playlists, "playlists")
        self.pack_start(self.stack, True, True, 0)
        self.show_all()
        self.set_no_show_all(True)
        self.hide()

    def is_open(self) -> bool:
        """Ini berfungsi untuk tahu apakah panel terbuka (dipakai RaaPlayWindow._overlay_open)."""
        return self._open

    def open(self, queue: list) -> None:
        """Ini berfungsi untuk menampilkan panel berisi antrean saat ini."""
        self._open = True
        self.title.set_active(True)
        self.stack.set_visible_child_name("queue")
        self.refresh(queue)
        self.show()

    def close(self) -> None:
        """Ini berfungsi untuk menyembunyikan panel."""
        self._open = False
        self._reset_clear()
        self.hide()

    def _on_tab(self, button) -> None:
        """Ini berfungsi untuk pindah antara tab Antrean dan Playlist."""
        if button.get_active():
            self.playlists.show_list()
        self.stack.set_visible_child_name("playlists" if button.get_active() else "queue")

    def refresh(self, queue: list) -> None:
        """Ini berfungsi untuk membangun ulang baris setelah antrean berubah."""
        for row in self.listbox.get_children():
            row.destroy()
        for index, track in enumerate(queue):
            self.listbox.add(self._make_row(track, index, len(queue)))
        self.listbox.show_all()
        self.title.set_label(f"Antrean ({len(queue)})")
        self.status.set_visible(not queue)
        self.clear_btn.set_sensitive(bool(queue))
        self._reset_clear()

    def _make_row(self, track, index: int, total: int) -> Gtk.ListBoxRow:
        """Ini berfungsi untuk satu baris: judul, kreator, tombol naik/turun/hapus (row.track dipakai klik)."""
        row = Gtk.ListBoxRow()
        row.track = track
        row.get_style_context().add_class("raa-chip")
        row.set_tooltip_text(f"{track.title} – {track.creator} ({fmt_time(track.duration)}). Klik untuk putar.")
        box = Gtk.Box(spacing=2)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for value, css in ((track.title, "raa-chip-title"), (track.creator, "raa-chip-sub")):
            label = Gtk.Label(label=value, xalign=0)
            label.set_ellipsize(3)                  # Pango.EllipsizeMode.END
            label.set_width_chars(8)
            label.set_max_width_chars(28)
            label.get_style_context().add_class(css)
            text.pack_start(label, False, False, 0)
        box.pack_start(text, True, True, 0)
        buttons = (
            (ICON_BOOKMARK, "Tambah ke playlist", True,
             lambda b: bookmark_menu(self.library, track, b, self._note)),
            (ICON_UP, "Naikkan", index > 0, lambda *_: self.on_move(track, -1)),
            (ICON_DOWN, "Turunkan", index < total - 1, lambda *_: self.on_move(track, 1)),
            (ICON_REMOVE, "Hapus dari antrean", True, lambda *_: self.on_remove(track)),
        )
        for icon, tip, enabled, action in buttons:
            button = IconButton(icon, tip)
            button.set_sensitive(enabled)
            button.connect("clicked", action)
            box.pack_start(button, False, False, 0)
        row.add(box)
        return row

    def _note(self, text: str) -> None:
        """Ini berfungsi untuk umpan balik bookmark lewat tooltip judul tab."""
        self.title.set_tooltip_text(text)

    def _on_clear_clicked(self, button) -> None:
        """Ini berfungsi untuk konfirmasi dua klik sebelum mengosongkan (tak bisa dibatalkan)."""
        if button.get_label() == "Kosongkan":
            button.set_label("Yakin?")
            return
        log.info("Antrean dikosongkan oleh pengguna.")
        self.on_clear()

    def _reset_clear(self) -> None:
        """Ini berfungsi untuk mengembalikan label tombol Kosongkan."""
        self.clear_btn.set_label("Kosongkan")
