#!/bin/bash
# Installs the latest FG-Slim for the current user. No root needed.
# FG-Slim-Linux-SteamDeck-Installer.desktop downloads and runs this.
set -euo pipefail

releases="https://github.com/navewave/FG-Slim/releases"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
home="$data/FG-Slim"
app="$home/app"
new="$home/app.new"

stop() { echo; echo "FG-Slim was not installed: $1"; exit 1; }
trap 'rm -rf "$new" "$home/download"' EXIT

[ "$(uname -m)" = x86_64 ] || stop "it needs a 64-bit PC."
for pid in $(pgrep -x FG-Slim || true); do
    [ "$(readlink "/proc/$pid/exe")" != "$app/FG-Slim" ] || stop "it is open. Close it and try again."
done

# The list that updates use has the name and checksum of the newest version.
list="$(curl -fsSL "$releases/latest/download/update.json")" || stop "GitHub can't be reached."
part="${list#*app_linux}"
value() { grep -oP "^[^}]*?\\\\\"$1\\\\\": \\\\\"\K[\w.-]+" <<<"$part" || true; }
version="$(value version)" tag="$(value tag)" file="$(value file)" sha256="$(value sha256)"
[ -n "$version" ] && [ -n "$tag" ] && [ -n "$file" ] && [ -n "$sha256" ] || stop "the download list can't be read."

rm -rf "$new"
mkdir -p "$new"
echo "Downloading FG-Slim $version"
curl -fL --progress-bar -o "$home/download" "$releases/download/$tag/$file" || stop "the download failed."
echo "$sha256  $home/download" | sha256sum --check --quiet >/dev/null 2>&1 || stop "the download is damaged. Try again."

echo "Installing"
tar -xzf "$home/download" -C "$new" --strip-components=1
"$new/python/bin/python3" -c "import numpy" || stop "it doesn't run on this system."

cat > "$new/uninstall.sh" <<'END'
#!/bin/bash
# Removes FG-Slim. Trimmed games, safety copies, settings and trim records stay.
main() {
    app="$(dirname "$(readlink -f "$0")")"
    data="${XDG_DATA_HOME:-$HOME/.local/share}"
    text="Uninstall FG-Slim? Your games and safety copies stay as they are."
    if [ "${1:-}" != --yes ]; then
        if command -v kdialog >/dev/null; then kdialog --title FG-Slim --warningcontinuecancel "$text" || exit 1
        elif command -v zenity >/dev/null; then zenity --title FG-Slim --question --text "$text" || exit 1
        else read -rp "$text [y/N] " answer; [ "$answer" = y ] || exit 1
        fi
    fi
    for pid in $(pgrep -x FG-Slim); do
        if [ "$(readlink "/proc/$pid/exe")" = "$app/FG-Slim" ]; then
            text="FG-Slim is open. Close it first."
            kdialog --title FG-Slim --error "$text" 2>/dev/null || zenity --title FG-Slim --error --text "$text" 2>/dev/null || echo "$text"
            exit 1
        fi
    done
    [ "$app" = "$data/FG-Slim/app" ] || exit 1
    rm -f "$data/applications/fg-slim.desktop" "$data/FG-Slim/icon.png"
    rm -rf "$data/FG-Slim/scripts" "$app"
    exit 0
}
main "$@"
END
chmod +x "$new/uninstall.sh"

if [ -d "$app" ]; then
    cp -n "$app"/tools/* "$new/tools/" 2>/dev/null || true  # files that were added by hand
    rm -rf "$app"
fi
mv "$new" "$app"
echo "FG-Slim is installed. It is in the app menu."
# It adds itself to the app menu when it opens.
if [ "${1:-}" != --no-open ]; then
    setsid -f "$app/FG-Slim" </dev/null >/dev/null 2>&1
    sleep 2
fi
