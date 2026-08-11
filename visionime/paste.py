"""Put text into the focused application: copy to clipboard + inject paste keys.

On Wayland, arbitrary key injection is blocked, so we:
  1. write the text to the clipboard via `wl-copy` (wl-clipboard),
  2. inject the paste shortcut through a virtual uinput keyboard, choosing
     Ctrl+V for normal apps and Ctrl+Shift+V when the focused window is a
     terminal (which uses Ctrl+Shift+V for paste).
If injection is unavailable, we only set the clipboard and notify.
"""
import os
import subprocess
import time
from pathlib import Path

from evdev import UInput, ecodes

# resourceClass values that use Ctrl+Shift+V (or don't handle plain Ctrl+V)
TERMINAL_CLASSES = {
    "org.kde.konsole", "konsole",
    "org.gnome.Terminal", "gnome-terminal", "gnome-terminal-server",
    "org.xfce.Terminal", "xfce4-terminal", "xfce-terminal",
    "kitty", "Alacritty", "alacritty", "Foot", "foot", "wezterm",
    "org.codeberg.dnkl.foot", "rxvt-unicode", "urxvt",
    "Hyper", "hyper", "xterm", "XTerm", "tilix", "Tilix", "pantheon-terminal",
    "io.elementary.terminal", "termite", "st", "com.deepin.Terminal",
    "deepin-terminal", "org.gnome.Console",
}


def get_focused_resource_class() -> str:
    """Return the resourceClass of the focused window (e.g. org.kde.konsole).

    Tries, in order: KWin QScript output, then xprop on the focused X window.
    Empty string means unknown (-> normal paste).
    """
    rc = _kwin_rc()
    if rc:
        return rc
    return _xprop_rc()


def _kwin_rc() -> str:
    """Load a KWin script that prints VISIONIME_RC=<resourceClass>, then read
    the line that appears AFTER we triggered the load (avoids stale log lines)."""
    script_path = str(
        (Path(__file__).resolve().parent.parent / "scripts" / "activewindow.js"))
    if not script_path.endswith(".js") or not os.path.exists(script_path):
        return ""
    try:
        import datetime as dt
        before = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        subprocess.run(["qdbus6", "org.kde.KWin", "/Scripting",
                        "org.kde.kwin.Scripting.loadScript", script_path],
                       capture_output=True, timeout=4)
        subprocess.run(["qdbus6", "org.kde.KWin", "/Scripting",
                        "org.kde.kwin.Scripting.start"],
                       capture_output=True, timeout=4)
    except Exception:
        return ""
    # collect/filter our markers, then filter by --since to drop stale lines
    cmd = ["journalctl", "--user", "-u", "plasma-kwin_wayland",
           "--no-pager", "--since", before, "-o", "cat"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=4).stdout
    except Exception:
        return ""
    for line in reversed(out.splitlines()):
        if "VISIONIME_RC=" in line:
            val = line.split("VISIONIME_RC=", 1)[1].strip()
            if val:
                return val
    return ""


def _xprop_rc() -> str:
    try:
        win = subprocess.run(["xdotool", "getactivewindow"],
                             capture_output=True, text=True, timeout=3).stdout.strip()
        if not win:
            return ""
        out = subprocess.run(["xprop", "-id", win, "WM_CLASS"],
                             capture_output=True, text=True, timeout=3).stdout
        # WM_CLASS(STRING) = "konsole", "Konsole"
        second = out.rsplit('"', 2)[-2] if out.count('"') >= 2 else ""
        return second
    except Exception:
        return ""


def _is_terminal(resource_class: str) -> bool:
    return resource_class.lower() in {c.lower() for c in TERMINAL_CLASSES}


def set_clipboard(text: str, cmd: str = "wl-copy") -> bool:
    try:
        p = subprocess.Popen([cmd], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        p.communicate(text.encode("utf-8"))
        time.sleep(0.05)  # let the clipboard daemon pick it up
        return p.returncode == 0
    except Exception:
        return False


def _uinput_send(keys_down, keys_tap):
    """Send a chord via a virtual keyboard. keys_down/keys_tap are evdev codes."""
    with UInput({ecodes.EV_KEY: [ecodes.KEY_LEFTCTRL, ecodes.KEY_LEFTSHIFT, ecodes.KEY_V]}) as ui:
        for k in keys_down:
            ui.write(ecodes.EV_KEY, k, 1)
        for k in keys_tap:
            ui.write(ecodes.EV_KEY, k, 1)
        ui.syn()
        time.sleep(0.03)
        for k in keys_tap:
            ui.write(ecodes.EV_KEY, k, 0)
        for k in keys_down:
            ui.write(ecodes.EV_KEY, k, 0)
        ui.syn()


def _uinput_paste(shift=False):
    mods = [ecodes.KEY_LEFTCTRL]
    if shift:
        mods.append(ecodes.KEY_LEFTSHIFT)
    _uinput_send(mods, [ecodes.KEY_V])


def paste_text(text: str, clipboard_cmd: str = "wl-copy",
               inject: str = "uinput") -> tuple:
    """Return (ok: bool, message: str)."""
    if not text:
        return False, "no_text"
    ok_clip = set_clipboard(text, clipboard_cmd)
    if not ok_clip:
        return False, "clipboard_failed"
    if inject == "uinput":
        try:
            rc = get_focused_resource_class()
            shift = _is_terminal(rc)
            _uinput_paste(shift=shift)
            mode = "terminal_shiftV" if shift else "normal_ctrlV"
            return True, f"pasted_{mode}"
        except Exception as e:
            return False, f"uinput_failed: {e}"
    return True, "in_clipboard_only"
