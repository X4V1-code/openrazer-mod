"""LED feedback backends: paint ripple/hold frames on the keyboard.

Two backends, one interface:

  OpenRGBBackend    — via OpenRGB's SDK server (preferred while OpenRGB is
                      running: frames composite over the user's actual
                      per-LED scheme, and there is exactly one writer).
  OpenrazerBackend  — via the openrazer daemon's D-Bus API (used when
                      OpenRGB isn't running).

A backend exposes: rows, cols, knob_pos, can_hold, paint_grid(grid),
refresh(), restore(). A grid is rows x cols of None (= the backend's base
color for that cell) or an (r, g, b) tuple. Construction raises when the
backend's service is unavailable; callers retry later.

All the geometry lives here too, shared by both backends.
"""
import math

DBUS_TIMEOUT_S = 2.0


def ring_grid(rows, cols, origin, rgb, radius, width):
    """One ripple frame: a ring of `rgb` at `radius` from `origin`; the
    origin cell (the knob) is always painted."""
    oy, ox = origin
    grid = []
    for row in range(rows):
        line = []
        for col in range(cols):
            d = math.hypot(row - oy, col - ox)
            lit = abs(d - radius) <= width / 2 or (row, col) == (oy, ox)
            line.append(rgb if lit else None)
        grid.append(line)
    return grid


def hold_grid(rows, cols, origin, rgb):
    """Steady frame: base everywhere, `rgb` held on the knob cell."""
    oy, ox = origin
    return [[rgb if (row, col) == (oy, ox) else None
             for col in range(cols)] for row in range(rows)]


def max_radius(rows, cols, origin):
    oy, ox = origin
    return math.hypot(rows - 1 - oy, cols - 1 - ox)


class OpenRGBBackend:
    """Composites frames over the user's per-LED colors via the SDK server.

    Base colors are captured at construction; edits made in the OpenRGB GUI
    while the daemon holds a frame are picked up on reconnect (backends are
    rebuilt after any error), not live. can_hold is always True: the hold
    frame repaints the user's own scheme plus the knob cell.
    """

    can_hold = True
    supports_dim = True  # brightness = scaling our frames; never sends
    #                      openrazer brightness commands, which make the
    #                      keyboard firmware redraw its stored effect over
    #                      whatever custom frame is showing

    def __init__(self, device_vid_pid, fallback_origin, dim=1.0):
        from openrgb import OpenRGBClient
        from openrgb.utils import DeviceType, RGBColor
        self._RGBColor = RGBColor
        self.dim = dim
        self.cli = OpenRGBClient(name="detent")
        vid, pid = device_vid_pid
        self.dev = None
        for dev in self.cli.get_devices_by_type(DeviceType.KEYBOARD):
            meta = f"{dev.metadata.vendor} {dev.name}".lower()
            if "razer" in meta and dev.zones and dev.zones[0].matrix_map:
                self.dev = dev
                break
        if self.dev is None:
            self.cli.disconnect()
            raise OSError("OpenRGB: no matching keyboard with a matrix zone")
        self.zone = self.dev.zones[0]
        self.rows, self.cols = self.zone.mat_height, self.zone.mat_width
        # dimensions come from an unauthenticated localhost socket: clamp
        # before they size any allocation or loop
        if not (1 <= self.rows <= 64 and 1 <= self.cols <= 64
                and len(self.zone.leds) <= 4096):
            self.cli.disconnect()
            raise OSError(f"OpenRGB: implausible matrix "
                          f"{self.rows}x{self.cols}")
        self.matrix = self.zone.matrix_map
        self.knob_pos = fallback_origin
        for row in range(self.rows):
            for col in range(self.cols):
                idx = self.matrix[row][col]
                if idx is not None and "dial" in self.zone.leds[idx].name.lower():
                    self.knob_pos = (row, col)
        self.base = list(self.zone.colors)
        self._last_written = None

    def refresh(self):
        """Adopt external scheme changes as the new base.

        Our own writes update OpenRGB's zone state, so 'current state' alone
        can't be the base — that's how a stale base once re-painted itself
        over every user reset. Instead: re-fetch, and if the state differs
        from the last frame WE wrote, someone else painted — adopt it.
        """
        self.dev.update()
        self.zone = self.dev.zones[0]
        self.matrix = self.zone.matrix_map
        cur = list(self.zone.colors)
        if (self._last_written is None
                or [(c.red, c.green, c.blue) for c in cur]
                != self._last_written):
            self.base = cur

    def _scaled(self, r, g, b):
        return self._RGBColor(int(r * self.dim), int(g * self.dim),
                              int(b * self.dim))

    def _write(self, colors):
        self.zone.set_colors(colors, fast=True)
        self._last_written = [(c.red, c.green, c.blue) for c in colors]

    def paint_grid(self, grid):
        colors = [self._scaled(c.red, c.green, c.blue) for c in self.base]
        for row in range(self.rows):
            for col in range(self.cols):
                cell = grid[row][col]
                idx = self.matrix[row][col]
                if cell is not None and idx is not None:
                    colors[idx] = self._scaled(*cell)
        self._write(colors)

    def restore(self):
        # the user's scheme comes back at full strength; the dim factor is
        # a Detent-session concept, not device state
        self._write(list(self.base))

    def close(self):
        try:
            self.cli.disconnect()
        except Exception:
            pass


class OpenrazerBackend:
    """Paints whole custom frames via the openrazer daemon.

    A Razer custom frame replaces the entire effect, so the base is the
    user's static color when their effect is static (re-rendered
    faithfully; can_hold=True) and black otherwise (can_hold=False —
    animated effects are restored after the ripple, not frozen).
    """

    supports_dim = False  # brightness goes through openrazer hardware calls

    def __init__(self, dbus_bus, serial, fallback_origin):
        import dbus
        dev = dbus_bus.get_object("org.razer", f"/org/razer/device/{serial}")
        self.ch = dbus.Interface(dev, "razer.device.lighting.chroma")
        misc = dbus.Interface(dev, "razer.device.misc")
        self.rows, self.cols = (int(x) for x in
                                misc.getMatrixDimensions(timeout=DBUS_TIMEOUT_S))
        self.knob_pos = fallback_origin
        self.effect = None
        self.colors = [0] * 9
        self.base = (0, 0, 0)
        self.can_hold = False
        self.refresh()

    def refresh(self):
        """Re-capture the base state unless the device is showing our own
        frame ('custom' = nobody painted since we did)."""
        cur = str(self.ch.getEffect(timeout=DBUS_TIMEOUT_S))
        if self.effect is None or cur != "custom":
            self.effect = cur
            self.colors = list(bytes(
                self.ch.getEffectColors(timeout=DBUS_TIMEOUT_S))) + [0] * 9
        self.can_hold = self.effect == "static"
        self.base = tuple(self.colors[:3]) if self.can_hold else (0, 0, 0)

    def paint_grid(self, grid):
        for row in range(self.rows):
            data = [row, 0, self.cols - 1]
            for col in range(self.cols):
                cell = grid[row][col]
                data += list(cell) if cell is not None else list(self.base)
            self.ch.setKeyRow(bytes(data), timeout=DBUS_TIMEOUT_S)
        self.ch.setCustom(timeout=DBUS_TIMEOUT_S)

    def restore(self):
        restore_effect(self.ch, self.effect, self.colors)
        self.effect = None  # force re-capture on next refresh

    def close(self):
        pass


def restore_effect(ch, effect, c):
    if effect == "static":
        ch.setStatic(c[0], c[1], c[2], timeout=DBUS_TIMEOUT_S)
    elif effect == "spectrum":
        ch.setSpectrum(timeout=DBUS_TIMEOUT_S)
    elif effect == "none":
        ch.setNone(timeout=DBUS_TIMEOUT_S)
    elif effect == "breathSingle":
        ch.setBreathSingle(c[0], c[1], c[2], timeout=DBUS_TIMEOUT_S)
    elif effect == "breathDual":
        ch.setBreathDual(c[0], c[1], c[2], c[3], c[4], c[5],
                         timeout=DBUS_TIMEOUT_S)
    elif effect == "breathRandom":
        ch.setBreathRandom(timeout=DBUS_TIMEOUT_S)
    else:
        print(f"detent led: cannot restore effect '{effect}'; "
              f"re-set it via your lighting app", flush=True)
