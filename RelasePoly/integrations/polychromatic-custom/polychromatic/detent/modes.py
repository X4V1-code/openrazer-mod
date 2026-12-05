"""Modes and mode sets.

A Mode pairs an action with its presentation (name, icon, LED color) and
direction preference. A ModeSet is the ordered collection the dial press
cycles through. The daemon holds one active ModeSet today; per-application
mode sets are an anticipated extension (add more ModeSets plus a selector,
not a schema change).
"""
from . import actions

# LED color -> nearest colored-circle glyph, so every icon anywhere (the
# notification, the docs) agrees with the mode's LED color by construction
_CIRCLES = [
    ((235, 30, 30), "\U0001F534"),    # red
    ((255, 130, 0), "\U0001F7E0"),    # orange
    ((250, 200, 30), "\U0001F7E1"),   # yellow (amber leans here, not orange)
    ((40, 190, 60), "\U0001F7E2"),    # green
    ((40, 90, 240), "\U0001F535"),    # blue
    ((160, 60, 240), "\U0001F7E3"),   # purple
    ((150, 100, 60), "\U0001F7E4"),   # brown
    ((25, 25, 25), "⚫"),
    ((240, 240, 240), "⚪"),
]


def nearest_circle(rgb):
    r, g, b = rgb
    return min(_CIRCLES,
               key=lambda c: (c[0][0] - r) ** 2 + (c[0][1] - g) ** 2
               + (c[0][2] - b) ** 2)[1]


class Mode:
    def __init__(self, name, action, icon="", rgb=None, invert=False):
        if not isinstance(name, str):
            raise ValueError(f"mode name must be a string, got {name!r}")
        if not isinstance(icon, str):
            raise ValueError(f"mode {name!r}: icon must be a string")
        if not isinstance(invert, bool):
            raise ValueError(f"mode {name!r}: invert must be true/false, "
                             f"got {invert!r}")
        if rgb is not None:
            if (isinstance(rgb, str) or len(tuple(rgb)) != 3
                    or not all(isinstance(c, int) and not isinstance(c, bool)
                               and 0 <= c <= 255 for c in tuple(rgb))):
                raise ValueError(f"mode {name!r}: rgb must be three "
                                 f"integers 0-255, got {rgb!r}")
        self.name = name
        self.action = action
        self.icon = icon
        self.rgb = tuple(rgb) if rgb is not None else None
        self.invert = invert

    @property
    def display_icon(self):
        """The LED color decides the glyph; an explicit icon only fills in
        when there is no LED color to derive from."""
        if self.rgb is not None:
            return nearest_circle(self.rgb)
        return self.icon

    def rotate(self, out, val):
        self.action.rotate(out, -val if self.invert else val)


class ModeSet:
    def __init__(self, modes):
        if not modes:
            raise ValueError("a mode set needs at least one mode")
        self.modes = list(modes)
        self.index = 0

    @property
    def current(self):
        return self.modes[self.index]

    def cycle(self, step=1):
        """Advance (or rewind, step=-1) and return the new current mode."""
        self.index = (self.index + step) % len(self.modes)
        return self.current

    def required_keys(self):
        keys = set()
        for mode in self.modes:
            keys |= mode.action.required_keys()
        return keys

    @classmethod
    def from_specs(cls, specs):
        """Build from declarative dicts — the shape the config file uses.

        spec: {"name": str, "action": str, "params": {...}, "icon": str,
               "rgb": [r, g, b], "invert": bool}
        """
        if not 1 <= len(specs) <= 8:
            raise ValueError("Choose one to eight Command Dial profiles")
        modes = []
        for spec in specs:
            spec = dict(spec)  # don't mutate the caller's data
            name = spec.pop("name", None) or spec.get("action") or "mode"
            action_name = spec.pop("action", None)
            if action_name is None:
                raise ValueError(f"mode {name!r}: missing 'action'")
            try:
                action = actions.create(action_name,
                                        **spec.pop("params", {}))
            except ValueError as ex:
                raise ValueError(f"mode {name!r}: {ex}") from ex
            unknown = set(spec) - {"icon", "rgb", "invert"}
            if unknown:
                raise ValueError(f"mode {name!r}: unknown fields "
                                 f"{sorted(unknown)}")
            modes.append(Mode(name, action, **spec))
        return cls(modes)
