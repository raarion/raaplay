"""Tab Playlist di panel antrean, plus menu "tambah ke playlist"."""
from __future__ import annotations

import logging

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from ui.widgets import ICON_PLAY, ICON_PREV, ICON_REMOVE, IconButton  # noqa: E402

log = logging.getLogger("raaplay.playlist_view")


def bookmark_menu(library, track, widget, done=None) -> Gtk.Menu:
    """Ini berfungsi untuk menu pilih playlist bagi `track` (dipakai pencarian, antrean, tombol B).

    Gtk.Menu adalah jendela sendiri, jadi tidak terpotong di jendela kecil. done(pesan) untuk umpan balik.
    """
    def add(pid, name):
        """Ini berfungsi untuk menambah track ke playlist terpilih lalu melapor."""
        added = library.add(pid, track)
        note = "Gagal menyimpan" if added is None else f"{'Tersimpan di' if added else 'Sudah ada di'} {name}"
        log.info("%s: %s.", note, track.video_id)
        if done:
            done(note)

    def add_new(*_):
        """Ini berfungsi untuk membuat playlist baru berisi track ini."""
        made = library.create("Favorit")
        add(*made) if made else done and done("Gagal menyimpan")

    menu = Gtk.Menu()
    for pid, name, _count in library.playlists():
        item = Gtk.MenuItem(label=name)
        item.connect("activate", lambda _i, p=pid, n=name: add(p, n))
        menu.append(item)
    new = Gtk.MenuItem(label="+ Playlist baru")
    new.connect("activate", add_new)
    menu.append(new)
    menu.show_all()
    menu.attach_to_widget(widget, None)
    menu.connect("selection-done", lambda m: m.destroy())
    menu.popup_at_pointer(None)
    return menu


def text_row(title: str, sub: str, buttons) -> Gtk.ListBoxRow:
    """Ini berfungsi untuk baris dua teks + tombol; buttons = (ikon, tooltip, aksi)."""
    row = Gtk.ListBoxRow()
    row.get_style_context().add_class("raa-chip")
    box = Gtk.Box(spacing=2)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    for value, css in ((title, "raa-chip-title"), (sub, "raa-chip-sub")):
        label = Gtk.Label(label=value, xalign=0)
        label.set_ellipsize(3)                      # Pango.EllipsizeMode.END
        label.set_width_chars(8)
        label.set_max_width_chars(28)
        label.get_style_context().add_class(css)
        text.pack_start(label, False, False, 0)
    box.pack_start(text, True, True, 0)
    for icon, tip, action in buttons:
        button = IconButton(icon, tip)
        button.connect("clicked", action)
        box.pack_start(button, False, False, 0)
    row.add(box)
    return row


class PlaylistView(Gtk.Box):
    """Ini berfungsi untuk daftar playlist dan isinya.

    Keterkaitan: dipasang QueuePanel; data dari core.library.Library; on_play(track) dan
    on_play_all(tracks) milik RaaPlayWindow.
    """

    def __init__(self, library, on_play, on_play_all):
        """Ini berfungsi untuk menyusun bar aksi (kembali, nama, putar, hapus) dan daftar."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.library, self.on_play, self.on_play_all = library, on_play, on_play_all
        self.pid = None                             # None = tampilan daftar playlist

        self.bar = Gtk.Box(spacing=4)
        back = IconButton(ICON_PREV, "Kembali ke daftar playlist")
        back.connect("clicked", lambda *_: self.show_list())
        self.name = Gtk.Entry()
        self.name.get_style_context().add_class("raa-input")
        self.name.set_width_chars(8)
        self.name.set_tooltip_text("Ganti nama lalu tekan Enter")
        self.name.connect("activate", self._rename)
        play = IconButton(ICON_PLAY, "Putar semua (antrean lama tetap ada di bawahnya)")
        play.connect("clicked", lambda *_: self.on_play_all([t for _, t in self.library.items(self.pid)]))
        self.delete_btn = IconButton(ICON_REMOVE, "Hapus playlist (klik dua kali)")
        self.delete_btn.connect("clicked", self._delete)
        self._armed = False
        for child, expand in ((back, False), (self.name, True), (play, False), (self.delete_btn, False)):
            self.bar.pack_start(child, expand, expand, 0)

        self.status = Gtk.Label(xalign=0)
        self.status.set_line_wrap(True)
        self.status.get_style_context().add_class("raa-status")
        self.listbox = Gtk.ListBox()
        self.listbox.get_style_context().add_class("raa-chips")
        self.listbox.connect("row-activated", self._activate)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.listbox)
        self.pack_start(self.bar, False, False, 0)
        self.pack_start(self.status, False, False, 0)
        self.pack_start(scroller, True, True, 0)

    def _fill(self, rows, empty: str) -> None:
        """Ini berfungsi untuk mengganti isi daftar dan pesan kosong."""
        for child in self.listbox.get_children():
            child.destroy()
        for row in rows:
            self.listbox.add(row)
        self.listbox.show_all()
        self.status.set_text(empty)
        self.status.set_visible(not rows)

    def show_list(self) -> None:
        """Ini berfungsi untuk menampilkan semua playlist."""
        self.pid = None
        self.bar.hide()
        rows = []
        for pid, name, count in self.library.playlists():
            row = text_row(name, f"{count} lagu", ())
            row.entry = (pid, name)
            rows.append(row)
        self._fill(rows, "Belum ada playlist. Simpan antrean atau bookmark sebuah lagu.")

    def show_items(self, pid: int, name: str) -> None:
        """Ini berfungsi untuk menampilkan isi satu playlist."""
        self.pid, self._armed = pid, False
        self.name.set_text(name)
        self.bar.show_all()
        rows = []
        for item_id, track in self.library.items(pid):
            row = text_row(track.title, track.creator,
                           ((ICON_REMOVE, "Keluarkan dari playlist", lambda _b, i=item_id: self._remove(i)),))
            row.entry = track
            rows.append(row)
        self._fill(rows, "Playlist ini kosong.")

    def _activate(self, _listbox, row) -> None:
        """Ini berfungsi untuk klik baris: buka playlist, atau putar lagunya."""
        if self.pid is None:
            self.show_items(*row.entry)
        else:
            self.on_play(row.entry)

    def _remove(self, item_id: int) -> None:
        """Ini berfungsi untuk mengeluarkan lagu lalu menyegarkan daftar."""
        self.library.remove_item(item_id)
        self.show_items(self.pid, self.name.get_text())

    def _rename(self, entry) -> None:
        """Ini berfungsi untuk menyimpan nama baru dari kotak nama."""
        if self.library.rename(self.pid, entry.get_text()):
            self.listbox.grab_focus()
        else:
            entry.set_tooltip_text("Nama kosong atau sudah dipakai")

    def _delete(self, _button) -> None:
        """Ini berfungsi untuk konfirmasi dua klik sebelum menghapus playlist."""
        if not self._armed:
            self._armed = True
            self.status.set_text("Klik hapus sekali lagi untuk menghapus playlist ini.")
            self.status.show()
            return
        self.library.delete(self.pid)
        self.show_list()
