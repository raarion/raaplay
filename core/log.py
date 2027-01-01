"""Logging RaaPlay: ke terminal dan ~/.local/state/raaplay/raaplay.log (rotasi 2 x 512 KB)."""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "raaplay"
LOG_FILE = STATE_DIR / "raaplay.log"


def setup_logging() -> None:
    """Ini berfungsi untuk memasang handler log sekali saat start.

    Keterkaitan: dipanggil main.main(); semua modul memakai logger "raaplay.*".
    Level bisa diubah lewat env RAAPLAY_LOG=DEBUG.
    """
    root = logging.getLogger("raaplay")
    if root.handlers:
        return
    level = getattr(logging, os.environ.get("RAAPLAY_LOG", "INFO").upper(), logging.INFO)
    root.setLevel(level if isinstance(level, int) else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    file_error = None
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(LOG_FILE, maxBytes=512_000, backupCount=2, encoding="utf-8"))
    except OSError as exc:
        file_error = exc
    for handler in handlers:
        handler.setFormatter(fmt)
        root.addHandler(handler)
    if file_error:
        root.warning("File log %s tidak bisa dibuka (%s). Cek izin folder; log hanya ke terminal.",
                     LOG_FILE, file_error)
