"""Global hotkey hold-detection using evdev (works on Wayland).

Monitors a keyboard event device for KEY_DOWN / KEY_UP and reports when a
configured combo (e.g. Ctrl+Win) transitions to "held" and back to "released".
"""
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Set

from evdev import InputDevice, ecodes, list_devices


def find_keyboard_device(dev_filter: str = "", quiet: bool = False) -> Optional[str]:
    """Pick the best keyboard event device. Prefers the given filter substring.

    A device is only considered a keyboard if it has both LeftCtrl and LeftMeta
    AND does not expose any pointer axes (EV_REL/EV_ABS) --- this excludes mice
    (e.g. gaming mice) that declare almost the whole key map.
    """
    candidates = []
    for path in list_devices():
        try:
            dev = InputDevice(path)
        except Exception:
            continue
        caps = getattr(dev, "capabilities", lambda: {})()
        keys = set()
        for code in caps.get(ecodes.EV_KEY, []):
            keys.add(code)
        if ecodes.KEY_LEFTCTRL not in keys or ecodes.KEY_LEFTMETA not in keys:
            dev.close()
            continue
        # Exclude pointer devices (mice).
        if caps.get(ecodes.EV_REL) or caps.get(ecodes.EV_ABS):
            dev.close()
            continue
        name = getattr(dev, "name", "") or ""
        candidates.append((path, name))
        dev.close()
    if not candidates:
        if not quiet:
            print("[hotkey] no keyboard device found (need 'input' group + udev rule)")
        return None
    if dev_filter:
        for path, name in candidates:
            if dev_filter in name or dev_filter in path:
                return path
    return candidates[0][0]


@dataclass
class HoldDetector:
    combo: List[str]
    on_hold: Callable[[], None] = None
    on_release: Callable[[], None] = None
    device_path: str = ""
    min_hold_s: float = 0.12

    _pressed: Set[int] = field(default_factory=set)
    _active: bool = False
    _active_since: float = 0.0
    _combo_codes: List[int] = field(default_factory=list)

    def _resolve_device(self) -> Optional[InputDevice]:
        path = self.device_path or find_keyboard_device()
        if not path:
            return None
        return InputDevice(path)

    def run(self) -> None:
        dev = self._resolve_device()
        if dev is None:
            print("[hotkey] aborting: no keyboard device available")
            raise RuntimeError("no keyboard device")
        self._combo_codes = [getattr(ecodes, k) for k in self.combo]
        print(f"[hotkey] listening on {dev.name} for {self.combo} (hold)")
        try:
            for event in dev.read_loop():
                if event.type != ecodes.EV_KEY:
                    continue
                code = event.code
                value = event.value  # 0=up, 1=down, 2=repeat
                if value == 1:
                    self._pressed.add(code)
                elif value == 0:
                    self._pressed.discard(code)
                self._evaluate()
        except KeyboardInterrupt:
            pass
        finally:
            dev.close()

    def _all_held(self) -> bool:
        return all(code in self._pressed for code in self._combo_codes)

    def _evaluate(self) -> None:
        if not self._active and self._all_held():
            self._active = True
            self._active_since = time.monotonic()
        elif self._active:
            if not self._all_held():
                held_for = time.monotonic() - self._active_since
                self._active = False
                # reset the fired flag so the combo can trigger again next press
                self._hold_fired = False
                if held_for >= self.min_hold_s:
                    if self.on_release:
                        self.on_release()
            else:
                # still fully held; fire the on_hold callback once shortly after
                # the combo became fully held (debounced)
                if not getattr(self, "_hold_fired", False) and \
                        time.monotonic() - self._active_since >= self.min_hold_s:
                    self._hold_fired = True
                    if self.on_hold:
                        self.on_hold()
