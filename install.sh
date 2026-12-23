#!/usr/bin/env bash
# User-local installer for Kil's LACB4U.
set -euo pipefail

app_id=kils-lacb4u
data_home=${XDG_DATA_HOME:-"$HOME/.local/share"}
app_dir="$data_home/$app_id"
bin_dir="$HOME/.local/bin"
launcher="$bin_dir/$app_id"
desktop_file="$data_home/applications/$app_id.desktop"
marker="$app_dir/.lacb4u-install"
repository=https://github.com/Lufiisgreat/kils-lacb4u

fail() {
    printf 'LACB4U: %s\n' "$*" >&2
    exit 1
}

check_managed_paths() {
    if [[ -e "$app_dir" || -L "$app_dir" ]]; then
        [[ ! -L "$app_dir" && -f "$marker" ]] || fail "Installation path already exists: $app_dir"
    fi
    if [[ -e "$launcher" || -L "$launcher" ]]; then
        [[ -L "$launcher" && $(readlink -- "$launcher") == "$app_dir/install.sh" ]] ||
            fail "Command path already exists: $launcher"
    fi
    if [[ -e "$desktop_file" || -L "$desktop_file" ]]; then
        [[ ! -L "$desktop_file" ]] && grep -qx 'X-LACB4U-Installer=true' "$desktop_file" ||
            fail "Desktop entry already exists: $desktop_file"
    fi
}

case "${1:-}" in
    --help|-h)
        printf '%s\n' 'Usage: bash install.sh [--uninstall]' 'Launch after install: ~/.local/bin/kils-lacb4u'
        exit 0
        ;;
    --uninstall)
        check_managed_paths
        rm -f -- "$launcher" "$desktop_file"
        if [[ -f "$marker" ]]; then
            rm -rf -- "$app_dir"
        fi
        printf '%s\n' 'Kil’s LACB4U removed. Settings and logs were kept.'
        exit 0
        ;;
    '')
        if [[ ${0##*/} == "$app_id" ]]; then
            export LACB4U_DESKTOP_ID="$app_id"
            exec python3 "$app_dir/chust_control.py"
        fi
        ;;
    *) fail "Unknown option: $1" ;;
esac

[[ $(uname -s) == Linux && $(uname -m) == x86_64 ]] ||
    fail 'The installer currently supports x86_64 Linux with KDE Plasma on Wayland.'
(( EUID != 0 )) || fail 'Run this as your regular desktop user.'
for tool in curl tar sha256sum cargo cc python3 magick tesseract flock setsid; do
    command -v "$tool" >/dev/null || fail "Install the required command: $tool"
done
python3 -c 'import PySide6.QtQml, PySide6.QtSvg; from gi.repository import Gio' ||
    fail 'Install PySide6 and PyGObject for your system Python.'
[[ -x "$HOME/.local/bin/kwin-mcp-cli" ]] ||
    fail 'Install kwin-mcp-cli at ~/.local/bin/kwin-mcp-cli. See the README for dependencies.'

mkdir -p -- "$data_home/applications" "$bin_dir"
check_managed_paths
stage=$(mktemp -d "$data_home/.lacb4u-install.XXXXXXXX")
cleanup() {
    if [[ -d "$stage/previous" && ! -e "$app_dir" ]]; then
        mv -- "$stage/previous" "$app_dir"
    fi
    rm -rf -- "$stage"
}
trap cleanup EXIT

download() {
    curl --fail --silent --show-error --location --retry 2 --output "$2" "$1"
    if [[ -n ${3:-} ]]; then
        printf '%s  %s\n' "$3" "$2" | sha256sum --check --status ||
            fail "Checksum mismatch for ${2##*/}"
    fi
}

printf '%s\n' 'Downloading Kil’s LACB4U and building its Rust backend…'
source_dir="$stage/source"
mkdir -- "$source_dir"
download "$repository/archive/refs/heads/main.tar.gz" "$stage/source.tar.gz"
tar -xzf "$stage/source.tar.gz" --strip-components=1 -C "$source_dir"
CARGO_TARGET_DIR="$stage/build" cargo build --locked --release --manifest-path "$source_dir/Cargo.toml"

payload="$stage/app"
mkdir -p -- "$payload/target/release" "$payload/stockfish"
install -m755 "$stage/build/release/chust" "$payload/target/release/chust"
install -m755 "$source_dir/install.sh" "$source_dir/kwin_bridge.py" "$source_dir/run_bot_forever.sh" "$payload"
install -m644 "$source_dir"/{chust_control.py,chust_hud.qml,chust_shortcuts.py,chust_visuals.py,chust-icon.png,detect_pov.py,detect_turn.py} "$payload"
cp -R -- "$source_dir/assets" "$payload/assets"

printf '%s\n' 'Downloading the board model, English OCR data, and Stockfish…'
download 'https://github.com/Zai-Kun/2d-chess-pieces-detection/releases/download/v0.0.4/chess_detectionv0.0.4.onnx' \
    "$payload/chess_detection.onnx" '77e6f6e3160a84b102b60190cdde2839f733b6c6ff91d03f0e9245d27c5977aa'
download 'https://raw.githubusercontent.com/tesseract-ocr/tessdata/4.1.0/eng.traineddata' \
    "$payload/eng.traineddata" 'daa0c97d651c19fba3b25e81317cd697e9908c8208090c94c3905381c23fc047'
stockfish_archive=stockfish-linux-x86-64-universal.tar.gz
download "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/$stockfish_archive" \
    "$stage/$stockfish_archive" '9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f'
tar -xzf "$stage/$stockfish_archive" -C "$payload" \
    stockfish/stockfish-linux-x86-64-universal stockfish/Copying.txt
touch "$payload/.lacb4u-install"

python3 - "$stage/launcher.desktop" "$launcher" "$app_dir/chust-icon.png" <<'PY'
import sys
from pathlib import Path

filename, command, icon = sys.argv[1:]
exec_command = "".join("\\" + c if c in '\\"$`' else c for c in command)
exec_command = exec_command.replace("\\", "\\\\").replace("%", "%%")
icon = icon.replace("\\", "\\\\")
Path(filename).write_text(f"""[Desktop Entry]
Type=Application
Name=Kil’s LACB4U
Comment=Local chess bot and move guide
Exec="{exec_command}"
Icon={icon}
Terminal=false
Categories=Game;Utility;
StartupNotify=true
X-LACB4U-Installer=true
""", encoding="utf-8")
PY

check_managed_paths
if [[ -d "$app_dir" ]]; then
    mv -- "$app_dir" "$stage/previous"
fi
mv -- "$payload" "$app_dir"
if [[ ! -L "$launcher" ]]; then
    ln -s -- "$app_dir/install.sh" "$launcher"
fi
install -m644 "$stage/launcher.desktop" "$desktop_file"
printf '\nInstalled Kil’s LACB4U. Open it from the application menu or run:\n  %s\n' "$launcher"
printf 'To uninstall, run:\n  %s --uninstall\n' "$launcher"
