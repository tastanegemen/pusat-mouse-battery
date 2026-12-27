#!/usr/bin/env bash
# Usage: sudo bash install.sh
set -euo pipefail
DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
# Translated message, or the given English text where Python is not installed yet.
msg() {
    HOME="${TARGET_HOME:-$HOME}" /usr/bin/python3 -B "$DIR/mouse_i18n.py" "$1" 2>/dev/null || echo "$2"
}
if [[ $EUID -ne 0 ]]; then
    msg install_user 'Run "sudo bash install.sh" from your desktop user account.' >&2
    exit 1
fi
TARGET_USER="${SUDO_USER:-}"
if [[ -z "$TARGET_USER" || "$TARGET_USER" == root ]]; then
    msg install_user 'Run "sudo bash install.sh" from your desktop user account.' >&2
    exit 1
fi
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
TARGET_GROUP="$(id -gn "$TARGET_USER")"
if [[ -z "$TARGET_HOME" || ! -d "$TARGET_HOME" ]]; then
    msg install_home 'User home directory not found.' >&2
    exit 1
fi
if ! command -v udevadm >/dev/null; then
    msg install_requires "This installer requires udev. See README.md." >&2
    exit 1
fi
if [[ -x /usr/bin/python3 ]] && ! /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    msg install_python "Python 3.9 or later is required; your distribution's system Python is not supported." >&2
    exit 1
fi
# Select by package manager so derivatives work without a distribution list.
if command -v apt-get >/dev/null; then
    apt-get install -y --no-install-recommends python3-gi gir1.2-gtk-3.0 \
        gir1.2-gdkpixbuf-2.0 gir1.2-ayatanaappindicator3-0.1 librsvg2-common libnotify-bin
elif command -v dnf >/dev/null; then
    # Fedora ships the xlib typelib GTK needs in gobject-introspection.
    dnf install -y python3-gobject gobject-introspection gtk3 gdk-pixbuf2 \
        libayatana-appindicator-gtk3 librsvg2 libnotify
elif command -v pacman >/dev/null; then
    # No -y: refreshing without a full upgrade would cause a partial upgrade.
    pacman -S --needed --noconfirm python-gobject gtk3 gdk-pixbuf2 \
        libayatana-appindicator librsvg libnotify
elif command -v zypper >/dev/null; then
    zypper --non-interactive install python3 python3-gobject python3-gobject-Gdk \
        typelib-1_0-Gtk-3_0 typelib-1_0-GdkPixbuf-2_0 \
        typelib-1_0-AyatanaAppIndicator3-0_1 gdk-pixbuf-loader-rsvg libnotify-tools
else
    msg install_packages "No supported package manager found (apt-get, dnf, pacman, zypper). See README.md." >&2
    exit 1
fi
if ! /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    msg install_python "Python 3.9 or later is required; your distribution's system Python is not supported." >&2
    exit 1
fi
install -D -m 0644 "$DIR/70-mouse-battery.rules" /etc/udev/rules.d/70-mouse-battery.rules
# Remove the rule installed by earlier versions of this application.
rm -f /etc/udev/rules.d/99-mouse-battery.rules
udevadm control --reload-rules
udevadm trigger --subsystem-match=hidraw
udevadm settle
AUTOSTART="$TARGET_HOME/.config/autostart"
# Create as the desktop user to avoid root-owned configuration directories.
sudo -u "$TARGET_USER" mkdir -p "$AUTOSTART"
# Escape reserved characters for the desktop Exec field, including spaces.
ESCAPED_DIR="${DIR//\\/\\\\}"
ESCAPED_DIR="${ESCAPED_DIR//\"/\\\"}"
ESCAPED_DIR="${ESCAPED_DIR//\$/\\\$}"
ESCAPED_DIR="${ESCAPED_DIR//\`/\\\`}"
ESCAPED_DIR="${ESCAPED_DIR//%/%%}"
TEMP_DESKTOP="$(mktemp)"
trap 'rm -f "$TEMP_DESKTOP"' EXIT
cat > "$TEMP_DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Exec=/usr/bin/python3 "$ESCAPED_DIR/mouse_tray.py"
Hidden=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
Name=Mouse Battery Indicator
Comment=Monster Pusat mouse battery indicator
EOF
install -m 0644 -o "$TARGET_USER" -g "$TARGET_GROUP" "$TEMP_DESKTOP" "$AUTOSTART/mouse-battery-indicator.desktop"
msg install_done 'Installation complete. Battery reading test:'
sudo -H -u "$TARGET_USER" /usr/bin/python3 "$DIR/mouse_battery.py" || {
    msg install_retry 'Replug the receiver and try the test again with the mouse switched on.'
}
echo "$(msg install_start 'Start with:') /usr/bin/python3 \"$DIR/mouse_tray.py\""
msg install_extension 'On GNOME, the AppIndicator extension must be enabled for the icon to appear in the top bar.'
