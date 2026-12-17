#!/data/data/com.termux/files/usr/bin/bash
set -e
pkg update -y && pkg upgrade -y
pkg install -y python rust binutils clang make ffmpeg libjpeg-turbo libpng git cronie
pkg install -y python-pillow || true
pip install -r requirements.txt
[ -f .env ] || cp .env.example .env
mkdir -p inbox posted rejected tmp
chmod +x run.sh
echo "Pronto. Edite o .env com: nano .env"
