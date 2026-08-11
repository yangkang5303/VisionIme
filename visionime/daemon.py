"""Resident daemon: listens for the dictation & scene hotkeys and runs actions.

Architecture:
  * Hotkey monitor (evdev) detects the hold of Ctrl+Win (dictate) and the
    scene combo.
  * Dictation: while held -> record mic; on release -> transcribe (faster-whisper)
    -> copy to clipboard -> inject Ctrl+V into the focused app.
  * Scene: on activation -> capture webcam frame -> OpenCV detection ->
    send image + labels to local vision LLM -> copy description to clipboard
    -> inject Ctrl+V.

The whole thing runs in the background; use `run()`, or the `main` entry point.
"""
import logging
import os
import sys
import threading
import time
import traceback

from . import config as config_mod
from .notify import notify
from .recording import ensure_arecord, record_to_wav, stop_recording


class VisionImeDaemon:
    def __init__(self, cfg=None, verbose=False):
        self.cfg = cfg or config_mod.load()
        logging.basicConfig(
            filename=self.cfg.get("log_file"),
            level=getattr(logging, self.cfg.get("log_level", "INFO").upper(), logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        self.log = logging.getLogger("visionime")
        self._active_rec = None      # (thread, proc) for active dictation
        self._dictation_lock = threading.Lock()
        self._stt = None
        self._scene = None
        self._openai_broken = False
        if not verbose:
            # keep stdout clean; runtime output goes to log + notifications
            sys.stderr = open(os.devnull, "w") if not verbose else sys.stderr
        else:
            self._enable_console_log()

    def _enable_console_log(self):
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        self.log.addHandler(h)

    # ---------- dictation ----------
    def _start_dictation(self):
        if not ensure_arecord():
            notify("VisionIme", "arecord not found; install alsa-utils", "critical")
            return
        with self._dictation_lock:
            if self._active_rec is not None:
                return
            try:
                proc = record_to_wav(device=self.cfg.get("mic_device", ""),
                                     rate=self.cfg.get("sample_rate", 16000))
            except Exception as e:
                self.log.error("record start failed: %s", e)
                return
            self._active_rec = [threading.current_thread(), proc, time.monotonic()]
            self._notif_persistent("听写中…", "松开 Ctrl+Win 结束", stage="rec")
            self._stage_ttl = 20000  # persistent notifications auto-dismiss after 20s

    def _stop_dictation(self):
        with self._dictation_lock:
            if not self._active_rec:
                return
            _t, proc, started = self._active_rec
            self._active_rec = None
        path = stop_recording(proc)
        if not path:
            notify("听写", "未捕获到声音", "normal")
            return
        text = self._transcribe(path)
        try:
            os.remove(path)
        except Exception:
            pass
        if not text:
            self._notif_persistent("听写", "未识别到内容", stage="err")
            return
        if self.cfg.get("llm_correction", False):
            self._notif_persistent("解析并修正中…", "正在用本地大模型纠正错别字", stage="corr")
            text = self._correct(text)
        self._output_text(text, what="dictation")

    def _notif_persistent(self, summary, body, stage=None):
        """Persistent notification, replacing the previous stage so the chain
        (recording -> parsing -> result) stays visible on screen."""
        nid = getattr(self, "_stage_nid", None)
        notify(summary, body, urgency="normal", persistent=True, replaces_id=nid)
        # capture a fresh id (notify-send prints it with -p) so we can replace
        try:
            nid = self._spawn_notify_id(summary, body)
        except Exception:
            pass
        self._stage_nid = nid

    def _spawn_notify_id(self, summary, body):
        import subprocess as sp
        ttl = getattr(self, "_stage_ttl", 20000)
        out = sp.run(
            ["notify-send", "-u", "normal", "-p", "-t", str(ttl),
             "-a", "VisionIme", summary, body],
            capture_output=True, text=True,
        ).stdout.strip()
        return out or None

    def _correct(self, text):
        try:
            from .lmstudio import SceneDescriber
            if self._scene is None:
                self._scene = SceneDescriber(self.cfg)
            corrected = self._scene.correct_text(
                text, self.cfg.get("whisper_language") or self.cfg["lm_studio"].get("language", "zh"))
            if corrected:
                return corrected
        except Exception as e:
            self.log.error("llm correction failed, keeping raw: %s", e)
        return text

    def _transcribe(self, path):
        try:
            if self._stt is None:
                from .stt import STT
                self._stt = STT(self.cfg)
            return self._stt.transcribe(path)
        except Exception as e:
            self.log.error("transcribe failed: %s\n%s", e, traceback.format_exc())
            notify("听写", f"识别失败: {e}", "critical")
            return ""

    def _output_text(self, text, what):
        from .paste import paste_text
        ok, msg = paste_text(text,
                             clipboard_cmd=self.cfg.get("paste_clipboard_cmd", "wl-copy"),
                             inject=self.cfg.get("paste_inject", "uinput"))
        self.log.info("%s -> %r (ok=%s, %s)", what, text, ok, msg)
        if ok:
            notify("VisionIme", f"{text}\n（已{ '粘贴到终端' if '_term' in msg else '粘贴' }）",
                   urgency="critical", persistent=True, replaces_id=getattr(self, "_stage_nid", None))
        elif msg == "clipboard_failed":
            notify("VisionIme", "wl-copy 不可用，请安装 wl-clipboard", "critical")
        elif msg.startswith("uinput_failed"):
            notify("VisionIme", f"已复制到剪贴板，但自动粘贴失败: {msg}", "normal")
            self._clipboard_fallback(text)

    def _clipboard_fallback(self, text):
        # Put text in clipboard even if paste injection failed
        from .paste import set_clipboard
        set_clipboard(text, self.cfg.get("paste_clipboard_cmd", "wl-copy"))
        notify("VisionIme", "结果已复制到剪贴板，请手动 Ctrl+V")

    # ---------- scene ----------
    def _describe_scene(self):
        if self._openai_broken:
            self._notify_no_model()
            return
        try:
            from .vision import run_detection
            from .lmstudio import SceneDescriber
        except Exception as e:
            self.log.error("import vision/lmstudio failed: %s", e)
            notify("场景描述", f"组件加载失败: {e}", "critical")
            return
        notify("场景识别中…", "正在分析摄像头画面", urgency="critical", persistent=True)
        # run in background to not block the hotkey thread
        threading.Thread(target=self._describe_scene_bg, daemon=True).start()

    def _describe_scene_bg(self):
        from .vision import run_detection
        from .lmstudio import SceneDescriber
        res = run_detection(self.cfg)
        if not res.get("ok"):
            notify("场景描述", f"图像获取失败: {res.get('error')}", "critical")
            return
        if not res.get("labels"):
            notify("场景描述", "未检测到明显物体", "normal")
        try:
            if self._scene is None:
                self._scene = SceneDescriber(self.cfg)
            desc = self._scene.describe(res["b64_image"], res["labels"])
        except Exception as e:
            self.log.error("LLM describe failed: %s", e)
            self._openai_broken = True
            self._notify_no_model(str(e))
            return
        self._output_text(desc or "(空)", what="scene")

    def _notify_no_model(self, detail=""):
        notify("场景描述", f"本地模型不可用：{detail}. 请在 LM Studio 加载视觉模型并启动服务(端口1234)", "critical")

    # ---------- runner ----------
    def run(self):
        from .hotkey import HoldDetector, find_keyboard_device
        dev = self.cfg.get("keyboard_device") or find_keyboard_device(quiet=True)
        if not dev:
            notify("VisionIme", "无法访问键盘设备，请运行 setup.sh 添加 input 组", "critical")
            self.log.error("no keyboard device")
            return 1
        self.cfg["keyboard_device"] = dev

        d = HoldDetector(
            self.cfg["dictation_combo"],
            on_hold=self._start_dictation,
            on_release=self._stop_dictation,
            device_path=dev,
            min_hold_s=self.cfg.get("min_hold_ms", 120) / 1000.0,
        )
        s = HoldDetector(
            self.cfg["scene_combo"],
            on_hold=self._describe_scene,
            device_path=dev,
            min_hold_s=self.cfg.get("min_hold_ms", 120) / 1000.0,
        )
        # Poll both detectors from one loop over the same device.
        from evdev import InputDevice, ecodes
        dev_obj = InputDevice(dev)
        dt_sets = set(getattr(ecodes, k) for k in d.combo)
        sc_sets = set(getattr(ecodes, k) for k in s.combo)
        # share the pressed-key state across both trackers
        d._pressed = s._pressed = pressed = set()
        d._combo_codes = list(dt_sets)
        s._combo_codes = list(sc_sets)
        self.log.info("listening on %s", dev)
        notify("VisionIme", "已启动：按住 Ctrl+Win 听写；按住 Ctrl+右Win 描述场景", "normal")
        try:
            for event in dev_obj.read_loop():
                if event.type != ecodes.EV_KEY:
                    continue
                if event.value == 1:
                    pressed.add(event.code)
                elif event.value == 0:
                    pressed.discard(event.code)
                d._evaluate()
                s._evaluate()
        except KeyboardInterrupt:
            pass
        finally:
            dev_obj.close()
        return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="VisionIme - ambient dictation + scene describe")
    ap.add_argument("--init-config", action="store_true", help="write default config and exit")
    ap.add_argument("--verbose", action="store_true", help="also log to console")
    ap.add_argument("--test-scene", action="store_true", help="run one scene capture + describe, print result")
    ap.add_argument("--test-vision", action="store_true", help="run one OpenCV detection and print labels")
    args = ap.parse_args(argv)

    if args.init_config:
        created = config_mod.ensure_defaults()
        print(f"config: {config_mod.CONFIG_FILE} {'written' if created else 'exists'}")
        return 0

    cfg = config_mod.load()
    daemon = VisionImeDaemon(cfg, verbose=args.verbose)

    if args.test_vision:
        from .vision import run_detection
        res = run_detection(cfg)
        print(res)
        return 0
    if args.test_scene:
        from .vision import run_detection
        from .lmstudio import SceneDescriber
        res = run_detection(cfg)
        if not res.get("ok"):
            print("capture failed:", res)
            return 1
        print("labels:", res.get("labels"))
        desc = SceneDescriber(cfg).describe(res["b64_image"], res["labels"])
        print("description:", desc)
        return 0

    return daemon.run()


if __name__ == "__main__":
    raise SystemExit(main())
