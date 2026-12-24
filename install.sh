#!/usr/bin/env bash
# Install or update DS4 Tool for the current user.
#
# The only step that asks for sudo is the udev rule (one time): it grants the
# user access to the controller LED and touchpad. After that, enabling or
# disabling the touchpad as a mouse needs no password.
#
# Usage:  ./install.sh            # install everything (asks sudo only for udev)
#         ./install.sh --no-udev  # skip the sudo step
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
    echo "Rode como seu usuário normal (não com sudo)." >&2
    exit 1
fi

NO_UDEV=0
if [ "${1:-}" = "--no-udev" ]; then
    NO_UDEV=1
elif [ -n "${1:-}" ]; then
    echo "Uso: $0 [--no-udev]" >&2
    exit 2
fi

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
USER_NAME="$(id -un)"
HOME_DIR="$HOME"
BIN_DIR="$HOME_DIR/.local/bin"
LIB_DIR="$HOME_DIR/.local/lib/ds4-tool"
APP_DIR="$HOME_DIR/.local/share/applications"
UNIT_DIR="$HOME_DIR/.config/systemd/user"
AUTOSTART_DIR="$HOME_DIR/.config/autostart"

# ---------------------------------------------------------------------------
# Program files (no sudo)
# ---------------------------------------------------------------------------
mkdir -p "$BIN_DIR" "$LIB_DIR" "$APP_DIR" "$UNIT_DIR" "$AUTOSTART_DIR"

for prog in ds4-tool ds4-touchpad ds4-combo-off ds4-off ds4-install-permissions; do
    if [ ! -f "$SRC_DIR/$prog" ]; then
        echo "Faltando $SRC_DIR/$prog" >&2
        exit 1
    fi
    install -m 755 "$SRC_DIR/$prog" "$BIN_DIR/$prog"
done
install -m 644 "$SRC_DIR/ds4lib.py" "$LIB_DIR/ds4lib.py"

# ---------------------------------------------------------------------------
# Desktop entries (no sudo)
# ---------------------------------------------------------------------------
write_desktop() {
    local target="$1"
    mkdir -p "$(dirname "$target")"
    cat > "$target" <<EOF
[Desktop Entry]
Type=Application
Name=DS4 Tool
GenericName=Configurações do controle
Comment=Configura LED, vibração e atalho do DualShock 4 (USB ou Bluetooth) e mostra a bateria
Exec=$BIN_DIR/ds4-tool
Icon=input-gaming
Terminal=false
Categories=Settings;HardwareSettings;Game;
Keywords=dualshock;ds4;controle;gamepad;bluetooth;usb;bateria;
StartupNotify=true
EOF
    chmod 644 "$target"
}

write_desktop "$APP_DIR/ds4-tool.desktop"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ -d "$DESKTOP_DIR" ]; then
    write_desktop "$DESKTOP_DIR/ds4-tool.desktop"
    chmod +x "$DESKTOP_DIR/ds4-tool.desktop"
    gio set "$DESKTOP_DIR/ds4-tool.desktop" metadata::trusted true 2>/dev/null || true
fi

# ---------------------------------------------------------------------------
# Autostart for the window (no sudo)
# ---------------------------------------------------------------------------
cat > "$AUTOSTART_DIR/io.github.felipe.Ds4Tool.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=DS4 Tool
Comment=Configura o DualShock 4 e mostra a bateria
Exec=$BIN_DIR/ds4-tool
Icon=input-gaming
Terminal=false
StartupNotify=true
X-GNOME-Autostart-enabled=true
EOF

# ---------------------------------------------------------------------------
# systemd user services (no sudo)
# ---------------------------------------------------------------------------
cat > "$UNIT_DIR/ds4-touchpad.service" <<EOF
[Unit]
Description=Desativa o touchpad do DualShock 4 como mouse
After=graphical-session.target

[Service]
Environment=PYTHONUNBUFFERED=1
ExecStart=$BIN_DIR/ds4-touchpad
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
EOF

cat > "$UNIT_DIR/ds4-combo.service" <<EOF
[Unit]
Description=Desliga o DualShock 4 com Share+Options
After=graphical-session.target

[Service]
Environment=PYTHONUNBUFFERED=1
ExecStart=$BIN_DIR/ds4-combo-off
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
EOF

if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
    systemctl --user daemon-reload
    systemctl --user enable ds4-touchpad.service ds4-combo.service
    systemctl --user restart ds4-touchpad.service ds4-combo.service
else
    echo "Aviso: systemd do usuário indisponível; serviços não reiniciados." >&2
fi

# ---------------------------------------------------------------------------
# udev (one time, asks sudo only if the rule changed)
# ---------------------------------------------------------------------------
if [ "$NO_UDEV" -eq 0 ]; then
    if "$BIN_DIR/ds4-install-permissions" --check "$USER_NAME"; then
        echo "Regra udev já estava atualizada."
    else
        # The password prompt happens here (graphical sudo window).
        sudo "$BIN_DIR/ds4-install-permissions" "$USER_NAME"
    fi
fi

echo
echo "Pronto."
echo "  - Janela abre no login (~/.config/autostart)."
echo "  - Atalho de desligar e touchpad rodam em segundo plano."
"$BIN_DIR/ds4-tool" --check || true
"$BIN_DIR/ds4-touchpad" --status || true
"$BIN_DIR/ds4-combo-off" --status || true
