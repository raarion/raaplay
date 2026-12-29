#!/usr/bin/env bash
# Peluncur RaaPlay: pakai venv, paksa X11, batasi arena memori glibc (hemat RAM).
DIR="$(cd "$(dirname "$0")" && pwd)"
export PATH="$DIR/.venv/bin:$PATH"
export GDK_BACKEND=x11
export MALLOC_ARENA_MAX=2
exec "$DIR/.venv/bin/python" "$DIR/main.py" "$@"
