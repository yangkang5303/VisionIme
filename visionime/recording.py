"""Mic recording while the combo is held, then transcribe speech->text.

Uses `arecord` (ALSA/PipeWire) streamed to a temp WAV file, then runs
faster-whisper for offline transcription.
"""
import os
import shutil
import subprocess
import tempfile
import threading
import wave

import numpy as np


def record_to_wav(duration_hint_seconds: int = 60,
                  device: str = "",
                  rate: int = 16000) -> subprocess.Popen:
    """Start recording to a temp WAV file; return the process (caller stops it)."""
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="visionime_")
    os.close(fd)
    cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(rate), "-c", "1",
           "--buffer-time=50000",
           "-d", str(duration_hint_seconds)]
    if device:
        cmd += ["-D", device]
    cmd.append(path)
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    proc._wav_path = path  # type: ignore[attr-defined]
    return proc


def stop_recording(proc: subprocess.Popen) -> str:
    """Stop recording and return the WAV path."""
    try:
        proc.send_signal(subprocess.SIGINT)  # arecord stops cleanly on INT
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()
    try:
        path = proc._wav_path  # type: ignore[attr-defined]
    except Exception:
        return ""
    if not os.path.exists(path) or os.path.getsize(path) <= 44:
        try:
            os.remove(path)
        except Exception:
            pass
        return ""
    return path


def ensure_arecord() -> bool:
    return shutil.which("arecord") is not None


def _load_wav_mono(path: str) -> np.ndarray:
    """Return int16 mono samples as float32 in [-1, 1]."""
    with wave.open(path, "rb") as w:
        n = w.getnframes()
        ch = w.getnchannels()
        data = w.readframes(n)
    arr = np.frombuffer(data, dtype=np.int16)
    if ch > 1:
        arr = arr.reshape(-1, ch).mean(axis=1).astype(np.int16)
    return arr.astype(np.float32) / 32768.0
