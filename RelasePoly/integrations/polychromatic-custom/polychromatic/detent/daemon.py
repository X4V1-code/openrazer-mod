"""detentd — the Detent daemon.

Device-agnostic core: grabs a profile's rotation node, translates dial
rotation into the active mode's action via uinput, and cycles modes on
the profile's cycle key.

Requires read access to /dev/input/event* (usually the "input" group)
and write access to /dev/uinput (see packaging/70-detent.rules).
"""
import argparse
import fcntl
import os
import queue
import selectors
import shutil
import signal
import subprocess
import sys
import time

from evdev import UInput, ecodes as e

from . import __version__
from . import config as config_mod
from .modes import ModeSet
from .profiles import PROFILES

# --- Built-in defaults ---------------------------------------------------------
# Written to ~/.config/detent/config.toml on first run and used directly
# when no config is readable. Each entry names an action from
# detent.actions.REGISTRY, with optional per-action "params".
DEFAULT_MODES = [
    {"name": "Vertical scroll",   "action": "vscroll",    "rgb": (255, 180, 0)},
    {"name": "Horizontal scroll", "action": "hscroll",    "rgb": (255, 255, 255)},
    {"name": "Zoom",              "action": "zoom",       "rgb": (255, 0, 0)},
    {"name": "App switch",        "action": "appswitch",  "rgb": (0, 90, 255)},
    {"name": "Kbd brightness",    "action": "brightness", "rgb": (0, 255, 60)},
    {"name": "Tab switch",        "action": "tabswitch",  "rgb": (180, 0, 255)},
]

# LED feedback (ripple + held knob color): "on"/"auto" enable it, "off"
# disables it. The profile picks the backend: OpenRGB's SDK server while
# OpenRGB is running (frames composite over your actual scheme), otherwise
# the openrazer daemon.
LED_FEEDBACK = "auto"
# -------------------------------------------------------------------------------

# Relative axes we inject; key codes come from the mode set's actions.
# Both are unioned with the grabbed device's own capabilities so
# passthrough never silently drops an event (uinput discards writes for
# codes missing from the device's caps).
INJECT_RELS = {e.REL_WHEEL, e.REL_HWHEEL, e.REL_WHEEL_HI_RES, e.REL_HWHEEL_HI_RES}


class DialDaemon:
    def __init__(self, profile, modeset=None, led_enabled=True,
                 config_path=None):
        self.profile = profile
        self.modeset = modeset if modeset is not None \
            else ModeSet.from_specs(DEFAULT_MODES)
        self.led_enabled = led_enabled
        self.config_path = config_path
        self.commands = queue.Queue()  # ("set_mode"|"cycle"|"reload", arg)
        self.service = None            # detent.service handle, if available
        self._cfg_mtime = None
        self._reload_requested = False
        self._src_keys = None   # grabbed node's caps, kept for recreation
        self._src_rels = None
        self.held = {}          # modifier keycode -> release deadline
        self._shift_down = set()  # physical Shift state from press nodes
        self.ui = None
        self.ui_keys = set()
        self.ui_rels = set()
        self.warned_codes = set()
        self.notify_proc = None

    # -- uinput lifecycle ---------------------------------------------------
    def ensure_uinput(self, rot):
        src = rot.capabilities()
        self._src_keys = set(src.get(e.EV_KEY, []))
        self._src_rels = set(src.get(e.EV_REL, []))
        self._sync_uinput()

    def _make_uinput(self, caps):
        return UInput(caps, name="Detent Virtual Dial")

    def _sync_uinput(self):
        keys = self._src_keys | self.modeset.required_keys()
        rels = self._src_rels | INJECT_RELS
        if self.ui is not None:
            if self.modeset.required_keys() <= self.ui_keys:
                # keep the virtual device stable across replugs; just warn
                # if the rediscovered node grew caps we can't forward
                missing = (keys - self.ui_keys) | (rels - self.ui_rels)
                if missing:
                    print(f"warning: new source capabilities not in uinput "
                          f"device: {sorted(missing)}", flush=True)
                return
            # a config change introduced actions needing new key codes:
            # recreate the device (the kernel releases held keys on close)
            print("recreating uinput device for new action keys", flush=True)
            self.release_all_mods()
            self.ui.close()
            self.ui = None
        self.ui_keys, self.ui_rels = keys, rels
        # A keyless caps dict is legal but yields a device libinput may
        # not classify; omit EV_KEY entirely when empty (flagged for
        # udev-tag testing when configs can express key-free modesets).
        caps = {e.EV_REL: sorted(rels)}
        if keys:
            caps[e.EV_KEY] = sorted(keys)
        self.ui = self._make_uinput(caps)

    # -- output helpers -------------------------------------------------------
    def key_tap(self, *codes):
        for c in codes:
            self.ui.write(e.EV_KEY, c, 1)
        for c in reversed(codes):
            self.ui.write(e.EV_KEY, c, 0)
        self.ui.syn()

    def wheel(self, code, hi_code, val):
        self.ui.write(e.EV_REL, code, val)
        self.ui.write(e.EV_REL, hi_code, val * 120)
        self.ui.syn()

    def hold_mod(self, code, duration):
        """Press (or keep pressed) a modifier, auto-released after idle."""
        if code not in self.held:
            self.ui.write(e.EV_KEY, code, 1)
            self.ui.syn()
        self.held[code] = time.monotonic() + duration

    def release_due_mods(self, now=None):
        now = time.monotonic() if now is None else now
        for code, deadline in list(self.held.items()):
            if now >= deadline:
                self.ui.write(e.EV_KEY, code, 0)
                self.ui.syn()
                del self.held[code]

    def release_all_mods(self):
        if self.ui is None:  # nothing was ever injected through a device
            self.held.clear()
            return
        for code in list(self.held):
            self.ui.write(e.EV_KEY, code, 0)
            self.ui.syn()
            del self.held[code]

    # -- feedback -------------------------------------------------------------
    def notify(self, mode):
        if not shutil.which("notify-send"):
            return
        if self.notify_proc is not None:
            self.notify_proc.poll()  # reap the previous child if it exited
        self.notify_proc = subprocess.Popen(
            ["notify-send", "-t", "1500", "-a", "detent",
             "-h", "string:x-canonical-private-synchronous:detent",
             f"{mode.display_icon} Detent: {mode.name}".strip()],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # -- dial actions -----------------------------------------------------------
    def rotate(self, val):
        self.modeset.current.rotate(self, val)
        self.profile.dial_notches(abs(val))

    # -- config reload ----------------------------------------------------------
    def request_reload(self):
        self._reload_requested = True

    @staticmethod
    def _stat_sig(path):
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_ino, st.st_size)

    def mark_config_loaded(self):
        try:
            self._cfg_mtime = self._stat_sig(self.config_path)
        except OSError:
            self._cfg_mtime = None

    def apply_config(self, cfg):
        """Swap in a validated config, preserving the current mode by name."""
        current_name = self.modeset.current.name
        self.release_all_mods()
        self.modeset = cfg.modeset
        for i, mode in enumerate(cfg.modeset.modes):
            if mode.name == current_name:
                cfg.modeset.index = i
                break
        self.led_enabled = cfg.led_feedback != "off"
        cfg.apply_ripple(self.profile)
        if self._src_keys is not None:
            self._sync_uinput()

    def maybe_reload(self):
        """Reload the config when the file changed (or on SIGHUP)."""
        if self.config_path is None:
            return
        if not self._reload_requested:
            try:
                sig = self._stat_sig(self.config_path)
            except OSError:
                return
            if sig == self._cfg_mtime:
                return
        self._reload_requested = False
        self.mark_config_loaded()  # even on failure: report each save once
        try:
            cfg = config_mod.load(self.config_path)
        except config_mod.ConfigError as ex:
            print(f"config reload failed: {ex} — keeping previous config",
                  flush=True)
            return
        self.apply_config(cfg)
        # same feedback as entering a mode: hooks run and the LED shows the
        # (possibly recolored) current mode, keeping startup/reload parity
        self._enter_current_mode(notify=False)
        print(f"config reloaded, mode: {self.modeset.current.name}",
              flush=True)

    def _enter_current_mode(self, notify=True):
        """Feedback for the (new) current mode: hook, notification, LED,
        and state published to the D-Bus service."""
        mode = self.modeset.current
        mode.action.on_enter(self)
        if notify:
            self.notify(mode)
        led = getattr(self.profile, "led_feedback", None)
        if led is not None:
            led(mode.rgb if self.led_enabled else None)  # non-blocking; ripples out from the dial
        self.publish_state()

    def publish_state(self):
        if self.service is not None:
            self.service.publish([m.name for m in self.modeset.modes],
                                 self.modeset.current.name,
                                 self.modeset.index)

    def cycle_mode(self, step=1):
        # Release held modifiers first: pressing the dial while app-switching
        # is the natural "select this window" gesture (matches vendor
        # behavior), and a leaked Alt/Ctrl must never bleed into the next
        # mode's action.
        self.release_all_mods()
        mode = self.modeset.cycle(step)
        print(f"mode -> {mode.name}", flush=True)
        self._enter_current_mode()

    def set_mode(self, name):
        """Jump to a mode by name; returns False if unknown."""
        for i, mode in enumerate(self.modeset.modes):
            if mode.name == name:
                self.release_all_mods()
                self.modeset.index = i
                print(f"mode -> {mode.name} (requested)", flush=True)
                self._enter_current_mode()
                return True
        print(f"set_mode: unknown mode {name!r}", flush=True)
        return False

    def process_commands(self):
        """Execute service-enqueued commands on the daemon thread."""
        for _ in range(64):  # bound one tick's work; a flooder waits
            try:
                cmd, arg = self.commands.get_nowait()
            except queue.Empty:
                return
            if cmd == "set_mode":
                self.set_mode(arg)
            elif cmd == "cycle":
                self.cycle_mode(arg)
            elif cmd == "reload":
                self._reload_requested = True

    # -- main loop ------------------------------------------------------------
    def run(self):
        while True:
            rot, press = self.profile.find_devices()
            if rot is None:
                for d in press:
                    d.close()
                print(f"{self.profile.name}: rotation node not found, "
                      f"retrying in 3s", flush=True)
                self.maybe_reload()  # config edits apply even while unplugged
                self.process_commands()
                time.sleep(3)
                continue
            try:
                self.serve(rot, press)
            except OSError as ex:
                print(f"device lost ({ex}), rescanning", flush=True)
                self.release_all_mods()  # don't leave Alt/Ctrl stuck
                time.sleep(1)

    def serve(self, rot, press_devs):
        devs = [rot] + press_devs
        self._shift_down.clear()  # fresh nodes: don't trust stale state
        try:
            rot.grab()  # swallow raw rotation so apps only see our translation
            self.ensure_uinput(rot)
            print(f"grabbed {rot.path}; press nodes: "
                  f"{[d.path for d in press_devs]}", flush=True)
            with selectors.DefaultSelector() as sel:
                sel.register(rot, selectors.EVENT_READ, "rot")
                for d in press_devs:
                    sel.register(d, selectors.EVENT_READ, "press")
                forwarded = tuple(sorted(d.path for d in devs if d.name.startswith("input-remapper ")))
                next_scan = time.monotonic() + 1
                while True:
                    if time.monotonic() >= next_scan:
                        if self.profile.forwarded_nodes() != forwarded:
                            self.release_all_mods()
                            return
                        next_scan = time.monotonic() + 1
                    for key, _ in sel.select(timeout=0.2):
                        try:
                            events = list(key.fileobj.read())
                        except BlockingIOError:
                            continue  # spurious wakeup, not a lost device
                        for ev in events:
                            self.handle(key.data, ev)
                    self.release_due_mods()
                    self.maybe_reload()
                    self.process_commands()
        finally:
            for d in devs:
                try:
                    d.close()
                except OSError:
                    pass

    def handle(self, src, ev):
        if src == "rot":
            if ev.type == e.EV_REL and ev.code == e.REL_HWHEEL:
                self.rotate(ev.value)
            elif ev.type == e.EV_REL and ev.code == e.REL_HWHEEL_HI_RES:
                pass  # consumed together with REL_HWHEEL
            elif ev.type == e.EV_SYN and ev.code == e.SYN_REPORT:
                self.ui.syn()  # close the frame for any passthrough below
            elif ev.type in (e.EV_KEY, e.EV_REL):
                # pass through anything else from the grabbed node, batching
                # until the source report's SYN_REPORT
                caps = self.ui_keys if ev.type == e.EV_KEY else self.ui_rels
                if ev.code in caps:
                    self.ui.write(ev.type, ev.code, ev.value)
                elif ev.code not in self.warned_codes:
                    self.warned_codes.add(ev.code)
                    print(f"warning: dropping event not in uinput caps: "
                          f"type={ev.type} code={ev.code}", flush=True)
        elif src == "press":
            if ev.type != e.EV_KEY:
                return
            if ev.code in (e.KEY_LEFTSHIFT, e.KEY_RIGHTSHIFT):
                # track physical Shift so Shift+press cycles backward
                # (Synapse behavior); value 2 = autorepeat = still down
                if ev.value:
                    self._shift_down.add(ev.code)
                else:
                    self._shift_down.discard(ev.code)
            elif ev.code == self.profile.cycle_key and ev.value == 1:
                self.cycle_mode(-1 if self._shift_down else 1)


def acquire_lock():
    """Single-instance lock in the per-user runtime dir (not world-writable
    /tmp: no symlink games, no cross-user denial-of-service)."""
    rundir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    path = os.path.join(rundir, "detentd.lock")
    try:
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    except OSError as ex:
        sys.exit(f"cannot create lock {path}: {ex} "
                 f"(is XDG_RUNTIME_DIR / logind available?)")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("detentd is already running")
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())
    return fd  # keep open for the process lifetime


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="detentd",
        description="Modal dial daemon: press cycles modes, turn acts.")
    parser.add_argument("--config", metavar="PATH",
                        default=config_mod.default_path(),
                        help="config file (default: %(default)s)")
    parser.add_argument("--check-config", action="store_true",
                        help="validate the config file and exit")
    parser.add_argument("--version", action="version",
                        version=f"detentd {__version__}")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    if args.check_config:
        try:
            cfg = config_mod.load(args.config)
        except config_mod.ConfigError as ex:
            sys.exit(str(ex))
        n = len(cfg.modeset.modes)
        print(f"{args.config}: OK ({n} mode{'s' if n != 1 else ''})")
        return

    lock_fd = acquire_lock()  # noqa: F841 -- held until exit
    profile = PROFILES[0]()

    try:
        cfg = config_mod.load_or_create(args.config, DEFAULT_MODES)
    except config_mod.ConfigError as ex:
        print(f"{ex} — using built-in defaults", flush=True)
        cfg = None

    led_enabled = (cfg.led_feedback if cfg else LED_FEEDBACK) != "off"
    daemon = DialDaemon(profile,
                        modeset=cfg.modeset if cfg else None,
                        led_enabled=led_enabled,
                        config_path=args.config)
    if cfg is not None:
        cfg.apply_ripple(profile)
    daemon.mark_config_loaded()
    print(f"detentd started (profile: {profile.name}, config: {args.config}, "
          f"mode: {daemon.modeset.current.name})", flush=True)

    def _terminate(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, _terminate)
    signal.signal(signal.SIGINT, _terminate)
    signal.signal(signal.SIGHUP, lambda signum, frame: daemon.request_reload())

    from . import service as service_mod
    daemon.service = service_mod.start(daemon)
    daemon.publish_state()

    try:
        led = getattr(profile, "led_feedback", None)
        initial = daemon.modeset.current
        if led_enabled and led is not None and initial.rgb is not None:
            led(initial.rgb)  # show the initial mode on the dial
        daemon.run()
    finally:
        if daemon.ui is not None:
            try:
                daemon.release_all_mods()  # belt-and-suspenders; the kernel
            except OSError:                # also releases keys on uinput close
                pass
        if daemon.service is not None:
            daemon.service.stop()
        shutdown = getattr(profile, "led_shutdown", None)
        if shutdown is not None:
            shutdown()  # hand back the lighting state we captured, if any


if __name__ == "__main__":
    main()
