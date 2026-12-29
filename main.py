#!/usr/bin/env python3
"""RaaPlay - pemutar YouTube / YouTube Music ringan untuk Linux Mint Xfce (GTK3 + libmpv)."""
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
from core.resolver import Resolver      # noqa: E402
from ui.widgets import apply_theme      # noqa: E402
from ui.window import RaaPlayWindow     # noqa: E402


class RaaPlayApp(Gtk.Application):
    """Gtk.Application memberi satu instance saja: menjalankan lagi hanya memunculkan jendela lama."""

    def __init__(self):
        super().__init__(application_id="id.raaplay.App", flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.cfg = None
        self.win = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()                              # tetap hidup walau jendela disembunyikan ke tray
        self.cfg = Config.load()
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
        apply_theme(self.cfg["accent"])

    def do_activate(self):
        if self.win is None:
            self.win = RaaPlayWindow(self, self.cfg, Resolver(self.cfg))
            self.add_window(self.win)
        else:
            self.win.toggle_visibility() if not self.win.get_visible() else self.win.present()


def main():
    app = RaaPlayApp()
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, app.quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, app.quit)
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
