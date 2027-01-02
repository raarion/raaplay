"""Konfigurasi RaaPlay, disimpan di ~/.config/raaplay/config.json"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "raaplay"
CONFIG_FILE = CONFIG_DIR / "config.json"
CACHE_DIR = CONFIG_DIR / "cache"

# Dua aksen bawaan. Di config.json boleh ditulis nama ("green"/"pink") atau hex sendiri.
ACCENTS = {"green": "#1DB954", "pink": "#FF4D6D"}

DEFAULTS = {
    "accent": "#1DB954",
    "always_on_top": True,
    "video_quality": 480,         # tinggi video saat mode expanded: 480 atau 720
    "fullscreen_quality": 720,    # tinggi video saat fullscreen: 720 atau 1080
    "last_mode": "audio",         # "audio" atau "video"
    "minimize_to_tray": True,     # False = iconify ke taskbar
    "type_hint": "normal",        # "normal" (muncul di taskbar) atau "utility"
    "margin_right": 12,
    "vo": "gpu",                  # "x11" = paling hemat di GPU tua, tapi lebih kasar
    "hwdec": "auto-safe",
    "volume": 80,
    "search_limit": 15,
    "autoplay": False,            # putar radio YouTube Music saat antrean habis (khusus lagu)
    "fallback_instances": {
        "piped": ["https://pipedapi.kavin.rocks"],
        "invidious": ["https://yewtu.be", "https://inv.nadeko.net"],
    },
}

log = logging.getLogger("raaplay.config")

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


class Config(dict):
    """Ini berfungsi untuk menyimpan pengaturan (dict + JSON). Dipakai main.py, RaaPlayWindow, Player, Resolver."""
    @classmethod
    def load(cls) -> "Config":
        """Ini berfungsi untuk membaca config.json, memvalidasi nilai terhadap DEFAULTS, dan membuat berkas bila belum ada."""
        cfg = cls(copy.deepcopy(DEFAULTS))
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as exc:
            log.warning("Config %s tidak terbaca (%s). Dipakai nilai bawaan; perbaiki JSON-nya.", CONFIG_FILE, exc)
            data = {}
        if isinstance(data, dict):
            for key, default in DEFAULTS.items():
                if key in data and isinstance(data[key], type(default)):
                    cfg[key] = data[key]

        accent = str(cfg["accent"]).strip()
        accent = ACCENTS.get(accent.lower(), accent)
        cfg["accent"] = accent if _HEX.match(accent) else DEFAULTS["accent"]

        if cfg["video_quality"] not in (360, 480, 720):
            cfg["video_quality"] = 480
        if cfg["fullscreen_quality"] not in (480, 720, 1080):
            cfg["fullscreen_quality"] = 720
        if cfg["last_mode"] not in ("audio", "video"):
            cfg["last_mode"] = "audio"
        cfg["volume"] = max(0, min(100, int(cfg["volume"])))

        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        if not CONFIG_FILE.exists():
            cfg.save()
        return cfg

    def save(self) -> None:
        """Ini berfungsi untuk menulis config secara atomik. Dipanggil saat ganti mode, pin, dan keluar."""
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            tmp = CONFIG_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, CONFIG_FILE)
        except OSError as exc:
            log.error("Gagal menyimpan config ke %s (%s). Cek ruang disk dan izin folder.", CONFIG_FILE, exc)
