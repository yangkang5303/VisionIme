#!/usr/bin/env bash
# VisionIme setup: installs Python deps into a venv, adds the udev rule for
# keyboard access + uinput, installs helper packages, and registers a
# systemd --user service so the daemon starts at login.
set -euo pipefail

cd "$(dirname "$0")"
APP_DIR="$(pwd)"

echo "==> VisionIme setup"
echo "    project: $APP_DIR"

# 1) Python venv + dependencies
echo "==> [1/5] Creating virtualenv and installing Python deps"
python3 -m venv .venv
./.venv/bin/pip install --upgrade pip >/dev/null
./.venv/bin/pip install opencv-python-headless evdev numpy faster-whisper openai

# 2) System packages (helper tools) - needs sudo
echo "==> [2/5] Installing helper tools (alsa-utils, wl-clipboard, libnotify) - sudo required"
sudo pacman -S --needed --noconfirm alsa-utils wl-clipboard libnotify procps-ng

# 3) udev rule: grant input group access to /dev/input and /dev/uinput
echo "==> [3/5] Installing udev rule for keyboard + uinput - sudo required"
read -r -d '' RULE <<'EOF' || true
# VisionIme: allow group 'input' to read keyboards and create virtual input
KERNEL=="event*", SUBSYSTEM=="input", GROUP="input", MODE="0660"
KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"
EOF
echo "$RULE" | sudo tee /etc/udev/rules.d/90-visionime-input.rules >/dev/null
sudo udevadm control --reload-rules
sudo udevadm trigger

# 4) Add current user to the 'input' group
echo "==> [4/5] Adding user to 'input' group - sudo required"
sudo usermod -aG input "$USER"
echo "    NOTE: you must log out & back in (or reboot) for the group to take effect."

# 5) systemd --user service
echo "==> [5/5] Installing systemd --user service"
mkdir -p ~/.config/systemd/user
CUDALIB=""
if [ -d "$HOME/.lmstudio/extensions/backends/vendor/linux-llama-cuda12-vendor-v1" ]; then
    CUDALIB="$HOME/.lmstudio/extensions/backends/vendor/linux-llama-cuda12-vendor-v1"
fi
cat > ~/.config/systemd/user/visionime.service <<SVC
[Unit]
Description=VisionIme ambient dictation + scene describe daemon
After=graphical-session.target

[Service]
Type=simple
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/main.py
Restart=on-failure
Environment=DISPLAY=:1
Environment=WAYLAND_DISPLAY=wayland-0
Environment=XDG_RUNTIME_DIR=/run/user/$(id -u)
Environment=LD_LIBRARY_PATH=$CUDALIB

[Install]
WantedBy=default.target
SVC

systemctl --user daemon-reload
echo
echo "==> Done."
echo "    Write default config:  $APP_DIR/.venv/bin/python $APP_DIR/main.py --init-config"
echo "    Start now:             systemctl --user start visionime"
echo "    Enable at login:       systemctl --user enable visionime"
echo "    Logs:                  journalctl --user -u visionime -f"
echo
echo "    IMPORTANT: log out and back in so the 'input' group applies,"
echo "    and load your vision LLM in LM Studio (Server on port 1234)."
