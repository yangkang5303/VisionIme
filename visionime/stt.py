"""Speech-to-text via faster-whisper (offline, optional GPU)."""
import threading

from .recording import _load_wav_mono


class STT:
    def __init__(self, config):
        self._cfg = config
        self._model = None
        self._lock = threading.Lock()
        self._init_args = dict(
            model_size_or_path=config["whisper_model"],
            device=config["stt_device"],
            compute_type=self._pick_compute(),
        )

    def _pick_compute(self):
        dev = self._cfg["stt_device"]
        if dev == "cpu":
            return "int8"
        return "auto"

    def _ensure_model(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            self._model = WhisperModel(**self._init_args)
        return self._model

    def transcribe(self, wav_path: str) -> str:
        with self._lock:
            audio = _load_wav_mono(wav_path)
            if audio.size == 0:
                return ""
            model = self._ensure_model()
            lang = self._cfg.get("whisper_language") or None
            segments, _info = model.transcribe(
                audio,
                language=lang,
                beam_size=5,
                vad_filter=True,
                condition_on_previous_text=False,
            )
            return "".join(s.text for s in segments).strip()
