"""Actions: what a dial's rotation does while a mode is active.

Each action is a small class registered by name. An action receives an
output facade `out` — in practice the DialDaemon — offering:

    out.wheel(code, hi_code, value)    inject a (hi-res paired) wheel event
    out.key_tap(*codes)                press+release a chord
    out.hold_mod(code, duration)       hold a modifier, auto-released after
                                       `duration` of inactivity
    out.profile                        the device profile (extras such as
                                       brightness_step / brightness_invalidate)

Actions declare `required_keys()` so the daemon can size its uinput
device's capabilities before any injection happens.

The registry (`create(name, **params)`) is the single construction point;
the config file maps directly onto it.
"""
import inspect

from evdev import ecodes as e

REGISTRY = {}


def _register(cls):
    REGISTRY[cls.name] = cls
    return cls


def create(name, **params):
    """Instantiate the action registered under `name`.

    All schema-level mistakes (unknown action, wrong parameter names,
    invalid parameter values) surface as ValueError naming the action;
    genuine bugs inside an action's constructor keep their own type.
    """
    try:
        cls = REGISTRY[name]
    except KeyError:
        raise ValueError(f"unknown action {name!r}; known: "
                         f"{', '.join(sorted(REGISTRY))}") from None
    try:
        inspect.signature(cls).bind(**params)
    except TypeError as ex:
        raise ValueError(f"bad parameters for action {name!r}: {ex}") from None
    try:
        return cls(**params)
    except (ValueError, TypeError) as ex:
        # TypeError included: config-supplied params of the wrong shape
        # (e.g. cw = 3) must surface as schema errors, never crash a
        # running daemon's reload path
        raise ValueError(f"bad parameters for action {name!r}: {ex}") from ex


def resolve_key(name):
    """'C', 'KEY_C', 'leftctrl', 'BTN_LEFT' -> evdev key/button code."""
    if not isinstance(name, str):
        raise ValueError(f"key name must be a string, got {name!r}")
    upper = name.upper()
    for attr in ((upper,) if upper.startswith(("KEY_", "BTN_"))
                 else (f"KEY_{upper}", f"BTN_{upper}")):
        code = getattr(e, attr, None)
        if isinstance(code, int):
            return code
    raise ValueError(f"unknown key name {name!r}")


def _positive(value, what):
    value = float(value)
    if value <= 0:
        raise ValueError(f"{what} must be positive, got {value}")
    return value


class Action:
    """Base class; subclasses set `name` and implement rotate()."""

    name = None

    def on_enter(self, out):
        """Called when the mode becomes active."""

    def rotate(self, out, val):
        """Called per dial click; val is +1 (CW) / -1 (CCW), post-invert."""
        raise NotImplementedError

    def required_keys(self):
        """Key codes this action may inject."""
        return set()


@_register
class VScroll(Action):
    name = "vscroll"

    def rotate(self, out, val):
        # CW (val>0) scrolls down, like rolling a mouse wheel toward you
        out.wheel(e.REL_WHEEL, e.REL_WHEEL_HI_RES, -val)


@_register
class HScroll(Action):
    name = "hscroll"

    def rotate(self, out, val):
        out.wheel(e.REL_HWHEEL, e.REL_HWHEEL_HI_RES, val)


@_register
class Zoom(Action):
    name = "zoom"

    def __init__(self, hold_s=0.8):
        # held Ctrl (not per-click taps): survives consecutive clicks and
        # avoids fighting a physically held Ctrl on every release
        self.hold_s = _positive(hold_s, "hold_s")

    def rotate(self, out, val):
        out.hold_mod(e.KEY_LEFTCTRL, self.hold_s)
        out.wheel(e.REL_WHEEL, e.REL_WHEEL_HI_RES, val)

    def required_keys(self):
        return {e.KEY_LEFTCTRL}


@_register
class AppSwitch(Action):
    name = "appswitch"

    def __init__(self, hold_s=1.2):
        self.hold_s = _positive(hold_s, "hold_s")

    def rotate(self, out, val):
        out.hold_mod(e.KEY_LEFTALT, self.hold_s)
        if val > 0:
            out.key_tap(e.KEY_TAB)
        else:
            out.key_tap(e.KEY_LEFTSHIFT, e.KEY_TAB)

    def required_keys(self):
        return {e.KEY_LEFTALT, e.KEY_LEFTSHIFT, e.KEY_TAB}


@_register
class Brightness(Action):
    name = "brightness"

    def __init__(self, step=10):
        self.step = _positive(step, "step")
        self._warned = False

    def on_enter(self, out):
        invalidate = getattr(out.profile, "brightness_invalidate", None)
        if invalidate is not None:
            invalidate()  # pick up external changes since last time

    def rotate(self, out, val):
        step = getattr(out.profile, "brightness_step", None)
        if step is not None:
            step(self.step if val > 0 else -self.step)
        elif not self._warned:
            self._warned = True
            print(f"brightness mode: profile {out.profile.name!r} has no "
                  f"brightness support; doing nothing", flush=True)


@_register
class Keys(Action):
    """Tap one chord clockwise, another counter-clockwise.

    Key names as evdev names with or without the KEY_ prefix,
    e.g. cw=["LEFTCTRL", "EQUAL"], ccw=["LEFTCTRL", "MINUS"].
    """

    name = "keys"

    def __init__(self, cw=(), ccw=()):
        self.cw = tuple(resolve_key(k) for k in cw)
        self.ccw = tuple(resolve_key(k) for k in ccw)

    def rotate(self, out, val):
        chord = self.cw if val > 0 else self.ccw
        if chord:
            out.key_tap(*chord)

    def required_keys(self):
        return set(self.cw) | set(self.ccw)


@_register
class TabSwitch(Keys):
    name = "tabswitch"

    def __init__(self):
        super().__init__(cw=["LEFTCTRL", "TAB"], ccw=["LEFTCTRL", "LEFTSHIFT", "TAB"])

    def rotate(self, out, val):
        for _ in range(abs(val)):
            super().rotate(out, val)


@_register
class Mouse(Action):
    """Click a mouse button per detent, e.g. cw="BTN_SIDE" / cw="LEFT"."""

    name = "mouse"

    def __init__(self, cw=None, ccw=None):
        self.cw = resolve_key(cw) if cw else None
        self.ccw = resolve_key(ccw) if ccw else None

    def rotate(self, out, val):
        button = self.cw if val > 0 else self.ccw
        if button is not None:
            out.key_tap(button)

    def required_keys(self):
        return {b for b in (self.cw, self.ccw) if b is not None}


@_register
class Launch(Action):
    """Run a program (argv list) or open a URL/path per detent.

    cw/ccw: either a list argv (["firefox", "--new-window"]) or a string,
    which is passed to xdg-open (URLs, files). Never goes through a shell.
    """

    name = "launch"

    def __init__(self, cw=None, ccw=None):
        self.cw = self._to_argv(cw)
        self.ccw = self._to_argv(ccw)

    @staticmethod
    def _to_argv(spec):
        if spec is None:
            return None
        if isinstance(spec, str):
            return ["xdg-open", spec]
        argv = [str(part) for part in spec]
        if not argv:
            raise ValueError("launch: empty command")
        return argv

    def rotate(self, out, val):
        import subprocess
        argv = self.cw if val > 0 else self.ccw
        if argv is not None:
            subprocess.Popen(argv, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             start_new_session=True)


# ASCII -> (keycode, needs_shift); US layout, the honest MVP. Full Unicode
# needs compositor input-method cooperation and is documented as a
# limitation rather than half-implemented.
_SHIFT_PAIRS = {
    '!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6', '&': '7',
    '*': '8', '(': '9', ')': '0', '_': '-', '+': '=', '{': '[', '}': ']',
    '|': '\\', ':': ';', '"': "'", '<': ',', '>': '.', '?': '/', '~': '`',
}
_PLAIN_NAMES = {
    ' ': 'SPACE', '-': 'MINUS', '=': 'EQUAL', '[': 'LEFTBRACE',
    ']': 'RIGHTBRACE', '\\': 'BACKSLASH', ';': 'SEMICOLON',
    "'": 'APOSTROPHE', ',': 'COMMA', '.': 'DOT', '/': 'SLASH',
    '`': 'GRAVE', '\n': 'ENTER', '\t': 'TAB',
}


def _char_events(char):
    """-> (keycode, shifted) for one ASCII char."""
    if char.isalpha() and char.isascii():
        return resolve_key(char.lower()), char.isupper()
    if char.isdigit():
        return resolve_key(char), False
    if char in _SHIFT_PAIRS:
        code, _ = _char_events(_SHIFT_PAIRS[char])
        return code, True
    if char in _PLAIN_NAMES:
        return resolve_key(_PLAIN_NAMES[char]), False
    raise ValueError(f"text: cannot type {char!r} (ASCII US-layout only)")


@_register
class Text(Action):
    """Type a string per detent (cw/ccw). ASCII, assumes a US layout."""

    name = "text"

    def __init__(self, cw="", ccw=""):
        self.cw = [_char_events(c) for c in cw]
        self.ccw = [_char_events(c) for c in ccw]

    def rotate(self, out, val):
        for code, shifted in (self.cw if val > 0 else self.ccw):
            if shifted:
                out.key_tap(e.KEY_LEFTSHIFT, code)
            else:
                out.key_tap(code)

    def required_keys(self):
        keys = {code for code, _ in self.cw + self.ccw}
        if any(shifted for _, shifted in self.cw + self.ccw):
            keys.add(e.KEY_LEFTSHIFT)
        return keys


@_register
class Disable(Action):
    name = "disable"

    def rotate(self, out, val):
        pass
