"""Desktop notifications (notify-send). Supports time-limited notifications."""
import subprocess


def notify(summary: str, body: str = "", urgency: str = "normal",
           persistent: bool = False, replaces_id: str = None,
           persist_ms: int = 20000):
    """Send a notification. persistent=True keeps it on screen for persist_ms
    (default 60s) before auto-dismissing. NOTE: KDE ignores -t for 'critical'
    urgency (it pins those), so persistent uses 'normal' urgency + a timeout.
    replaces_id can update an earlier one."""
    level = urgency if not persistent else "normal"  # critical would ignore the timeout
    cmd = ["notify-send", "-u", level, "-a", "VisionIme"]
    if replaces_id:
        cmd += ["-r", replaces_id]
    if persistent:
        cmd += ["-t", str(persist_ms)]  # timeout (ms) before auto-dismiss
    cmd += [summary, body]
    try:
        subprocess.run(cmd, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
