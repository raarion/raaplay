#!/usr/bin/env python3
"""RaaPlay - pemutar YouTube / YouTube Music ringan untuk Linux Mint Xfce (GTK3 + libmpv)."""
import logging
import os
import signal
import sys
from pathlib import Path

os.environ.setdefault("GDK_BACKEND", "x11")      # wid libmpv hanya berfungsi di X11

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.config import Config          # noqa: E402
from core.log import setup_logging      # noqa: E402
from core.resolver import Resolver      # noqa: E402
from ui.widgets import apply_theme      # noqa: E402
from ui.window import RaaPlayWindow     # noqa: E402


class RaaPlayApp(Gtk.Application):
    """Ini berfungsi untuk aplikasi GTK satu instance: menjalankan lagi hanya memunculkan jendela lama."""

    def __init__(self):
        """Ini berfungsi untuk menyiapkan aplikasi GTK satu instance."""
        super().__init__(application_id="id.raaplay.App", flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.cfg = None
        self.win = None

    def do_startup(self):
        """Ini berfungsi untuk memuat config dan tema sekali saat aplikasi mulai."""
        Gtk.Application.do_startup(self)
        self.hold()                              # tetap hidup walau jendela disembunyikan ke tray
        self.cfg = Config.load()
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
        apply_theme(self.cfg["accent"])

    def do_activate(self):
        """Ini berfungsi untuk membuat jendela, atau memunculkannya bila aplikasi dijalankan lagi."""
        if self.win is None:
            self.win = RaaPlayWindow(self, self.cfg, Resolver(self.cfg))
            self.add_window(self.win)
        else:
            self.win.toggle_visibility() if not self.win.get_visible() else self.win.present()


    def do_shutdown(self):
        """Ini berfungsi untuk jaring pengaman: simpan sesi bila aplikasi ditutup GTK."""
        if self.win is not None:
            self.win.save_session()
        Gtk.Application.do_shutdown(self)

    def request_quit(self, signame="signal"):
        """Ini berfungsi untuk keluar rapi saat menerima sinyal (logout, Ctrl+C, kill)."""
        logging.getLogger("raaplay.app").info("Menerima %s, menyimpan sesi lalu keluar.", signame)
        if self.win is not None:
            self.win.quit_app()
        else:
            self.quit()
        return False


def main():
    """Ini berfungsi untuk entry point: pasang log, jalankan aplikasi, hubungkan sinyal OS."""
    setup_logging()
    app = RaaPlayApp()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, app.request_quit, sig.name)
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
