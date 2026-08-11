"""Configuration for the ambient vision + dictation daemon."""
import json
import os
from pathlib import Path

APP_DIR = Path(os.environ.get("VISIONIME_HOME", Path.home() / ".config" / "visionime"))
CONFIG_FILE = APP_DIR / "config.json"


def _defaults():
    return {
        # ---- hotkeys (evdev key names, see `evdev.ecodes.KEY_*`) ----
        "dictation_combo": ["KEY_LEFTCTRL", "KEY_LEFTMETA"],   # hold Ctrl+Win -> dictate
        "scene_combo": ["KEY_LEFTCTRL", "KEY_LEFTSHIFT", "KEY_LEFTMETA"],  # hold Ctrl+Shift+Win -> describe scene
        # if empty, auto-detect keyboard device; otherwise an explicit path
        "keyboard_device": "",
        "scan_hz": 60,

        # ---- audio / speech-to-text ----
        "mic_device": "",                 # empty -> default ALSA/PipeWire source
        "sample_rate": 16000,
        "stt_engine": "faster-whisper",
        "whisper_model": "small",         # tiny/base/small/medium/large-v3
        "whisper_language": "zh",         # "" = auto
        "stt_device": "auto",             # auto/cpu/cuda
        "llm_correction": True,           # use local LLM to fix STT homophone errors

        # ---- text output ----
        "paste_clipboard_cmd": "wl-copy", # clipboard writer (wl-clipboard)
        "paste_inject": "uinput",         # uinput = virtual keyboard Ctrl+V, or "none"
        "min_hold_ms": 120,               # ignore accidental taps

        # ---- vision / scene description ----
        "camera_index": 0,
        "camera_width": 1280,
        "camera_height": 720,
        "detection": {
            "method": "contour",          # "contour" (no model) or "yolo" (weights in models/)
            "yolo_config": "models/yolov8n.onnx",
            "confidence": 0.35,
            "min_area_ratio": 0.005,
        },
        "lm_studio": {
            "base_url": "http://127.0.0.1:1234/v1",
            "model": "",                  # "" -> ask server for first loaded model
            "language": "zh",
        },

        # ---- logging ----
        "log_file": str(APP_DIR / "visionime.log"),
        "log_level": "INFO",
    }


def load():
    cfg = _defaults()
    if CONFIG_FILE.exists():
        try:
            user = json.loads(CONFIG_FILE.read_text())
            cfg.update(user)
        except Exception:
            pass
    return cfg


def save(cfg):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2))


def ensure_defaults():
    if not CONFIG_FILE.exists():
        save(_defaults())
        return True
    return False
