"""Device profiles: how to find a dial's input nodes and device extras.

A profile knows how to locate two things among evdev nodes:
  - the rotation node: emits REL_HWHEEL (or similar) per dial click
  - the press node(s): emit the mode-cycle key

Profiles may also provide optional "extras" — device-specific actions like
hardware backlight control or LED feedback — which must degrade gracefully
when their backing service is unavailable. Extras run on a dedicated
worker thread so the input event loop never blocks on them.
"""
from pathlib import Path
import os
import queue
import subprocess
import threading
import time

import evdev
from evdev import InputDevice, ecodes as e

from .led import (DBUS_TIMEOUT_S, OpenRGBBackend, OpenrazerBackend,
                  hold_grid, max_radius, ring_grid)


def _openrgb_running():
    # -u scopes to our own uid: another user's process named "openrgb" must
    # not steer us toward the unauthenticated localhost SDK port
    return subprocess.run(
        ["pgrep", "-x", "-u", str(os.getuid()), "openrgb"],
        capture_output=True).returncode == 0


class RazerBlackWidowV4Pro:
    """Razer BlackWidow V4 Pro Command Dial (openrazer driver mode).

    Protocol (reverse-engineered, openrazer/openrazer#2228):
      - dial press  -> proprietary report 04 60 -> razerkbd emits KEY_F24
      - dial rotate -> mouse interface AC Pan   -> hid-input emits REL_HWHEEL
    Requires openrazer >= 3.7.0 with the keyboard in driver mode.

    Extras run on a worker thread. LED feedback picks a backend: OpenRGB's
    SDK server while OpenRGB is running (frames composite over the user's
    actual scheme), otherwise the openrazer daemon over D-Bus. Brightness
    goes through openrazer either way. Without python-dbus AND without
    openrgb-python, LED feedback is disabled and brightness falls back to
    blocking busctl calls.
    """

    name = "Razer BlackWidow V4 Pro"
    VID, PID = 0x1532, 0x028D
    cycle_key = e.KEY_F24

    # Dial LED cell per OpenRGB's razer_blackwidow_v4_pro_layout ("Key: Dial"
    # at row 0 col 1). The OpenRGB backend re-derives it from LED names.
    RIPPLE_ORIGIN = (0, 1)
    RIPPLE_DURATION_S = 0.825
    RIPPLE_FPS = 24
    RIPPLE_RING_WIDTH = 9.0

    _NOTCH_WINDOW = 0.125
    _SHUTDOWN = object()

    def __init__(self):
        self._queue = None
        self._worker = None
        self._worker_unavailable = False
        self._next_notch = 0.0
        self._knob_rgb = None       # worker-thread state
        self._dim = 1.0             # software dim factor (OpenRGB backend)
        # last-resort sync fallback state (main-thread only)
        self._serial = None
        self._sync_brightness = None

    @staticmethod
    def forwarded_nodes():
        """Input Remapper can acquire or release interfaces while we run."""
        nodes = []
        for event in Path('/sys/class/input').glob('event*'):
            try:
                if (event / 'device/name').read_text().strip() == 'input-remapper Razer Razer BlackWidow V4 Pro forwarded':
                    path = '/dev/input/' + event.name
                    if os.access(path, os.R_OK):
                        nodes.append(path)
            except OSError:
                continue
        return tuple(sorted(nodes))

    def find_devices(self):
        """Return (rotation_device, [press_devices]); rotation may be None."""
        rot, press = None, []
        forwarded = self.forwarded_nodes()
        for path in sorted(evdev.list_devices(), key=lambda path: path in forwarded):
            try:
                dev = InputDevice(path)
            except OSError:
                continue
            if (dev.info.vendor, dev.info.product) != (self.VID, self.PID):
                dev.close()
                continue
            caps = dev.capabilities()
            rel = caps.get(e.EV_REL, [])
            # The dial rotation arrives on the mouse interface (REL_X/REL_Y +
            # REL_HWHEEL). The NKRO keyboard interface also advertises
            # REL_HWHEEL but no REL_X, and grabbing it swallows real
            # keystrokes — never treat a node with letter keys as the
            # rotation node.
            if (e.REL_HWHEEL in rel and e.REL_X in rel
                    and e.KEY_A not in caps.get(e.EV_KEY, [])):
                if rot is not None:
                    rot.close()
                rot = dev
            elif self.cycle_key in caps.get(e.EV_KEY, []):
                press.append(dev)
            else:
                dev.close()
        return rot, press

    # -- public extras API (called from the daemon's event thread) -----------

    def brightness_step(self, delta):
        """Adjust keyboard backlight by delta percent; non-blocking when the
        worker is available."""
        if self._ensure_worker():
            self._queue.put(("brightness", delta))
            return
        if self._sync_brightness is None:
            self._sync_brightness = self._get_brightness_sync()
            if self._sync_brightness is None:
                return
        self._sync_brightness = max(0.0, min(100.0,
                                             self._sync_brightness + delta))
        self._set_brightness_sync(self._sync_brightness)

    def brightness_invalidate(self):
        """Forget the cached brightness (picks up external changes)."""
        self._sync_brightness = None
        if self._queue is not None:
            self._queue.put(("invalidate",))

    def dial_notches(self, count):
        now = time.monotonic()
        if count and now >= self._next_notch and self._ensure_worker():
            self._next_notch = now + self._NOTCH_WINDOW
            self._queue.put(("notches", self._next_notch))

    def led_feedback(self, rgb):
        """Fire-and-forget: ripple in `rgb`, then hold it on the dial cell."""
        if self._ensure_worker():
            self._queue.put(("ripple", tuple(rgb) if rgb is not None else None))

    def led_shutdown(self):
        """Restore the captured lighting state; call before daemon exit."""
        if self._queue is None:
            return
        self._queue.put(self._SHUTDOWN)
        self._worker.join(timeout=DBUS_TIMEOUT_S + 2)

    def _ensure_worker(self):
        if self._worker is not None:
            return True
        if self._worker_unavailable:
            return False
        have_dbus = have_openrgb = False
        try:
            import dbus  # noqa: F401
            have_dbus = True
        except ImportError:
            pass
        try:
            import openrgb  # noqa: F401
            have_openrgb = True
        except ImportError:
            pass
        if not have_dbus and not have_openrgb:
            self._worker_unavailable = True
            print("neither python-dbus nor openrgb-python available: LED "
                  "feedback disabled, brightness will block briefly",
                  flush=True)
            return False
        self._queue = queue.Queue()
        self._worker = threading.Thread(target=self._extras_worker,
                                        daemon=True, name="detent-extras")
        self._worker.start()
        return True

    # -- extras worker thread -------------------------------------------------

    def _pick_backend(self):
        if _openrgb_running():
            try:
                backend = OpenRGBBackend((self.VID, self.PID),
                                         self.RIPPLE_ORIGIN, dim=self._dim)
                print("detent led: OpenRGB backend "
                      f"(knob at {backend.knob_pos})", flush=True)
                return backend
            except Exception as ex:
                raise OSError(
                    f"OpenRGB is running but unusable for LED feedback "
                    f"({ex!r}); enable its SDK server (openrgb --server, or "
                    f"the SDK Server tab) or quit OpenRGB") from ex
        import dbus
        bus = dbus.SessionBus()
        serial = self._openrazer_keyboard(bus)
        backend = OpenrazerBackend(bus, serial, self.RIPPLE_ORIGIN)
        print("detent led: openrazer backend", flush=True)
        return backend

    @staticmethod
    def _openrazer_keyboard(bus):
        import dbus
        root = dbus.Interface(bus.get_object("org.razer", "/org/razer"),
                              "razer.devices")
        for s in root.getDevices(timeout=DBUS_TIMEOUT_S):
            dev = bus.get_object("org.razer", f"/org/razer/device/{s}")
            misc = dbus.Interface(dev, "razer.device.misc")
            if str(misc.getDeviceName(timeout=DBUS_TIMEOUT_S)) == RazerBlackWidowV4Pro.name:
                return str(s)
        raise OSError("no openrazer keyboard on D-Bus")

    def _extras_worker(self):
        backend = None
        painted = False
        bus = None
        br_iface = None
        brightness = None

        def brightness_iface():
            nonlocal bus, br_iface
            import dbus
            if bus is None:
                bus = dbus.SessionBus()
            if br_iface is None:
                serial = self._openrazer_keyboard(bus)
                dev = bus.get_object("org.razer",
                                     f"/org/razer/device/{serial}")
                br_iface = dbus.Interface(dev,
                                          "razer.device.lighting.brightness")
            return br_iface

        dial_colored = False
        notch_iface = None

        def color_dial(rgb):
            nonlocal bus, dial_colored
            import dbus
            if bus is None:
                bus = dbus.SessionBus()
            serial = self._openrazer_keyboard(bus)
            dev = bus.get_object("org.razer", f"/org/razer/device/{serial}")
            chroma = dbus.Interface(dev, "razer.device.lighting.chroma")
            chroma.setCommandDialColor(dbus.ByteArray(bytes(rgb or ())), timeout=DBUS_TIMEOUT_S)
            dial_colored = rgb is not None

        def cleanup_backend():
            nonlocal backend, painted
            if backend is not None:
                backend.close()
                backend = None
            painted = False

        while True:
            item = self._queue.get()
            if item is self._SHUTDOWN:
                try:
                    if dial_colored:
                        color_dial(None)
                    if backend is not None and painted:
                        backend.restore()
                except Exception as ex:
                    print(f"detent extras: shutdown restore failed: {ex!r}",
                          flush=True)
                return
            try:
                while item is not None:
                    if item is self._SHUTDOWN:
                        if backend is not None and painted:
                            backend.restore()
                        return
                    kind = item[0]
                    if kind == "invalidate":
                        brightness = None
                        item = None
                    elif kind == "brightness":
                        # NEVER send openrazer brightness while OpenRGB owns
                        # lighting: the firmware redraws its stored effect
                        # (not the visible custom frame) on brightness
                        # writes, wiping the user's scheme. Dim in software
                        # through the backend instead.
                        if backend is None and _openrgb_running():
                            backend = self._pick_backend()
                        if backend is not None and backend.supports_dim:
                            backend.refresh()  # adopt external scheme edits
                            backend.dim = max(0.0, min(
                                1.0, backend.dim + item[1] / 100.0))
                            self._dim = backend.dim
                            backend.paint_grid(hold_grid(
                                backend.rows, backend.cols,
                                backend.knob_pos, self._knob_rgb))
                            painted = True
                        else:
                            try:
                                br = brightness_iface()
                                if brightness is None:
                                    brightness = float(br.getBrightness(
                                        timeout=DBUS_TIMEOUT_S))
                                brightness = max(0.0, min(100.0,
                                                          brightness + item[1]))
                                br.setBrightness(float(brightness),
                                                 timeout=DBUS_TIMEOUT_S)
                            except ImportError:
                                self._brightness_busctl(item[1])
                            if backend is not None and painted:
                                # firmware redraws its stored effect on
                                # brightness writes: repaint our frame
                                backend.paint_grid(hold_grid(
                                    backend.rows, backend.cols,
                                    backend.knob_pos, self._knob_rgb))
                        item = None
                    elif kind == "notches":
                        if notch_iface is None:
                            import dbus
                            if bus is None:
                                bus = dbus.SessionBus()
                            serial = self._openrazer_keyboard(bus)
                            device = bus.get_object("org.razer", f"/org/razer/device/{serial}")
                            notch_iface = dbus.Interface(device, "razer.device.lighting.chroma")
                        if time.monotonic() < item[1]:
                            notch_iface.commandDialNotches(1, timeout=DBUS_TIMEOUT_S)
                        item = None
                    elif kind == "ripple":
                        if not _openrgb_running():
                            color_dial(item[1])
                            item = None
                            continue
                        if item[1] is None:
                            if backend is not None and painted:
                                backend.restore()
                                painted = False
                            item = None
                            continue
                        if backend is None:
                            backend = self._pick_backend()
                        backend.refresh()
                        painted = True
                        item = self._run_ripple(backend, item[1])
                        if item is None:  # completed un-superseded: settle
                            if backend.can_hold:
                                backend.paint_grid(hold_grid(
                                    backend.rows, backend.cols,
                                    backend.knob_pos, self._knob_rgb))
                            else:
                                backend.restore()
                                painted = False
                    else:
                        item = None
            except Exception as ex:  # extras must never kill the daemon
                print(f"detent extras: {ex!r}", flush=True)
                cleanup_backend()
                br_iface = None
                notch_iface = None

    def _run_ripple(self, backend, rgb):
        """Animate one ripple; if superseded mid-flight, return the new queue
        item so the worker can chain into it, else None."""
        self._knob_rgb = tuple(rgb)
        reach = max_radius(backend.rows, backend.cols, backend.knob_pos)
        nframes = max(2, int(self.RIPPLE_DURATION_S * self.RIPPLE_FPS))
        for f in range(nframes + 1):
            radius = (f / nframes) * (reach + self.RIPPLE_RING_WIDTH)
            backend.paint_grid(ring_grid(backend.rows, backend.cols,
                                         backend.knob_pos, rgb, radius,
                                         self.RIPPLE_RING_WIDTH))
            time.sleep(1.0 / self.RIPPLE_FPS)
            try:
                return self._queue.get_nowait()  # superseded
            except queue.Empty:
                pass
        return None

    # -- last-resort sync fallback: blocking busctl, bounded timeouts ---------

    def _busctl(self, path, iface, method, *args):
        out = subprocess.run(
            ["busctl", "--user", "call", "org.razer", path, iface, method,
             *args],
            capture_output=True, text=True, timeout=0.5)
        return out.stdout

    def _keyboard_serial(self):
        serial = self._serial
        if serial is None:
            listing = self._busctl("/org/razer", "razer.devices", "getDevices")
            for cand in (t.strip('"') for t in listing.split()[2:]):
                dtype = self._busctl(f"/org/razer/device/{cand}",
                                     "razer.device.misc", "getDeviceType")
                if dtype.split()[-1].strip('"') == "keyboard":
                    serial = cand
                    break
            self._serial = serial
        return serial

    def _brightness_busctl(self, delta):
        cur = self._get_brightness_sync()
        if cur is not None:
            self._set_brightness_sync(max(0.0, min(100.0, cur + delta)))

    def _get_brightness_sync(self):
        try:
            serial = self._keyboard_serial()
            if serial is None:
                return None
            out = self._busctl(f"/org/razer/device/{serial}",
                               "razer.device.lighting.brightness",
                               "getBrightness")
            return float(out.split()[1])
        except (IndexError, ValueError, subprocess.SubprocessError, OSError):
            self._serial = None
            return None

    def _set_brightness_sync(self, value):
        try:
            serial = self._keyboard_serial()
            if serial is None:
                return
            self._busctl(f"/org/razer/device/{serial}",
                         "razer.device.lighting.brightness",
                         "setBrightness", "d", str(value))
        except (subprocess.SubprocessError, OSError):
            self._serial = None


PROFILES = [RazerBlackWidowV4Pro]
