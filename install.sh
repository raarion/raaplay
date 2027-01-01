#!/usr/bin/env bash
# Pemasangan RaaPlay di Linux Mint Xfce 21.x / 22.x
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"

echo "==> 1/4  Paket sistem (butuh sudo)"
sudo apt update
sudo apt install -y python3 python3-venv python3-gi python3-gi-cairo \
     gir1.2-gtk-3.0 gir1.2-gdkpixbuf-2.0 mpv ffmpeg
# libmpv: Mint 22 = libmpv2, Mint 21 = libmpv1
if apt-cache show libmpv2 >/dev/null 2>&1; then
  sudo apt install -y libmpv2
else
  sudo apt install -y libmpv1
fi

echo "==> 2/4  Virtualenv (--system-site-packages agar PyGObject dari APT terbaca)"
python3 -m venv --system-site-packages .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -U -r requirements.txt   # -U: jangan puas dengan yt-dlp lama bawaan apt

echo "==> 3/4  Cek impor"
.venv/bin/python - <<'PY'
import gi
gi.require_version("Gtk", "3.0"); gi.require_version("GdkX11", "3.0")
from gi.repository import Gtk, GdkX11
import mpv, yt_dlp, ytmusicapi, requests
print("   semua modul termuat")
PY

echo "==> 4/4  Pintasan menu aplikasi"
chmod +x run.sh main.py
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/raaplay.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=RaaPlay
Comment=Pemutar YouTube / YouTube Music ringan
Exec=$DIR/run.sh
Icon=multimedia-player
Terminal=false
Categories=AudioVideo;Audio;Player;
StartupWMClass=raaplay
DESK
echo "Selesai. Jalankan: $DIR/run.sh   (atau cari 'RaaPlay' di menu aplikasi)"
