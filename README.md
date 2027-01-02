# RaaPlay

Pemutar YouTube / YouTube Music ringan untuk Linux Mint Xfce (X11). GTK3 + libmpv + yt-dlp.
Dirancang untuk RAM 2 GB: satu proses Python, satu instance mpv, tanpa thumbnail di daftar hasil.

## Pasang

```bash
unzip raaplay.zip && cd raaplay
./install.sh          # APT + venv + pintasan menu (sekali saja)
./run.sh              # atau cari "RaaPlay" di menu aplikasi
```

`install.sh` memasang: python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, mpv, ffmpeg, libmpv2 (Mint 22) / libmpv1 (Mint 21),
lalu membuat `.venv` dengan `--system-site-packages` (wajib agar PyGObject terbaca) dan memasang
python-mpv, yt-dlp, ytmusicapi, requests.

## Struktur

| Berkas | Tugas |
|---|---|
| `main.py` | Entry point, Gtk.Application (satu instance), memuat tema |
| `ui/window.py` | Jendela, 4 tampilan, geometri 30%x50% / 30%x60px / fullscreen, pintasan, tray |
| `ui/search_modal.py` | Modal pencarian, debounce 400 ms, chip hasil, thread latar belakang |
| `core/resolver.py` | ytmusicapi (Musik), yt-dlp `extract_flat` (Semua), cadangan Piped/Invidious |
| `core/player.py` | mpv dual mode, simpan `time_pos` lalu seek ulang saat ganti mode/kualitas |
| `core/config.py`, `ui/widgets.py`, `ui/style.css` | Konfigurasi, komponen UI, tema |

## Pintasan

Spasi putar/jeda, panah atas/bawah volume, A panel antrean dan playlist, B bookmark lagu aktif, Ctrl+K cari, M Audio/Video, P Expanded/Pill, F layar penuh (mode Video), Esc tutup modal / keluar fullscreen, Ctrl+Q keluar.
Pada hasil: klik kiri putar, klik kanan atau Shift+Klik masuk antrean.

## Konfigurasi `~/.config/raaplay/config.json`

- `accent`: `"green"` (#1DB954), `"pink"` (#FF4D6D), atau hex bebas.
- `video_quality` 360/480/720 (expanded), `fullscreen_quality` 480/720/1080.
- `always_on_top`, `minimize_to_tray`, `type_hint` (`normal` tampil di taskbar, `utility` tidak).
- `vo`: ganti ke `"x11"` jika GPU/driver bermasalah. `hwdec`: `"no"` jika video hijau/berkedip.
- `fallback_instances`: daftar Piped/Invidious. Instance publik sering mati; ganti sesuai kebutuhan.

## Kontrol desktop (MPRIS)

Tombol media, plugin audio panel Xfce (aktifkan kontrol pemutar media), dan `playerctl -p raaplay` mengontrol RaaPlay. Perilaku di lock screen bergantung pada screensaver yang dipakai.

Pemutaran YouTube butuh Deno; sudah masuk `requirements.txt` (sekitar 95 MB).

## Autoplay

Saklar di panel antrean (default mati). Saat antrean habis, lagu serupa dari radio YouTube Music diputar. Hanya untuk hasil kategori Musik.

## Playlist

Disimpan di `~/.local/share/raaplay/library.db` (SQLite).

## Sesi dan log

- Antrean, lagu terakhir, posisi, dan volume disimpan di `~/.local/state/raaplay/session.json`; dibuka lagi dalam keadaan jeda.
- Log: `~/.local/state/raaplay/raaplay.log`. Detail: `RAAPLAY_LOG=DEBUG ./run.sh`.
- `volume` di config hanya nilai awal sebelum ada sesi.

## Perilaku yang perlu diketahui

- Kontrol video (seekbar, tombol) berupa jendela kecil terpisah di atas video, karena widget GTK tidak bisa
  digambar di atas jendela X milik mpv. Muncul saat kursor bergerak, hilang setelah 2,5 detik diam (tetap tampil saat video dijeda).
- Masuk mode Pill dari Video otomatis beralih ke audio saja (hemat bandwidth/CPU); video kembali saat diperluas.
- Modal pencarian menyembunyikan kanvas video sementara, lalu menampilkannya lagi.
- Minimize di Pill: disembunyikan ke ikon tray (audio jalan terus). Jika panel tidak punya Notification Area, jatuh ke iconify.
- Tanpa compositor xfwm4, sudut membulat dibuat dengan mask bentuk (tepi agak bergerigi) dan latar tidak tembus pandang.
  Aktifkan: Pengaturan > Penyetel Jendela > Compositor, untuk translusen penuh.

## Jika bermasalah

- **Gagal memutar / "Perbarui yt-dlp"**: `.venv/bin/pip install -U yt-dlp ytmusicapi`. YouTube sering mengubah internalnya;
  versi baru yt-dlp bisa meminta JS runtime (lihat wiki yt-dlp), misalnya `sudo apt install nodejs`.
- **`libmpv.so` tidak ditemukan**: `sudo apt install libmpv2` (atau `libmpv1`).
- **Video tidak muncul di jendela**: pastikan sesi X11 (`echo $XDG_SESSION_TYPE`), dan coba `"vo": "x11"`.
- **Tip RAM**: `run.sh` sudah memakai `MALLOC_ARENA_MAX=2`; buffer mpv dibatasi 32 MiB depan / 8 MiB belakang
  (ubah di `core/player.py`); H.264 diutamakan karena decode-nya paling ringan.
