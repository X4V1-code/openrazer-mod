"""Configuration: load, validate, and write ~/.config/detent/config.toml.

Schema (version 1):

    version = 1

    [settings]                      # all optional
    led_feedback = "auto"           # auto | on | off
    ripple_duration_s = 0.825       # LED ripple tuning
    ripple_fps = 24
    ripple_ring_width = 9.0

    [[modes]]                       # ordered; the dial press cycles them
    name = "Vertical scroll"
    icon = "🟡"
    action = "vscroll"              # any name in detent.actions.REGISTRY
    rgb = [255, 180, 0]             # dial LED color; omit for none
    invert = false
    # [modes.params]                # per-action parameters
    # cw = ["LEFTCTRL", "EQUAL"]

Validation failures raise ConfigError with the offending file and field
named; a running daemon treats them as "keep the previous config".
"""
import copy
import os
import tomllib

from .modes import ModeSet

VERSION = 1

LED_FEEDBACK_VALUES = ("auto", "on", "off")

# settings key -> (validator, profile attribute or None)
_RIPPLE_SETTINGS = {
    "ripple_duration_s": "RIPPLE_DURATION_S",
    "ripple_fps": "RIPPLE_FPS",
    "ripple_ring_width": "RIPPLE_RING_WIDTH",
}


class ConfigError(ValueError):
    pass


class Config:
    def __init__(self, modeset, led_feedback="auto", ripple=None,
                 specs=None, raw_settings=None):
        self.modeset = modeset
        self.led_feedback = led_feedback
        self.ripple = dict(ripple or {})  # profile attr -> value
        # what the file literally said, for editors (GUI): action params as
        # written, settings as written — Mode/Action objects compile these
        # away (e.g. key names become codes)
        self.specs = list(specs or [])
        self.raw_settings = dict(raw_settings or {})

    def apply_ripple(self, profile):
        # settings removed from the file must fall back to the profile's
        # class defaults, not linger as stale instance overrides
        for attr in _RIPPLE_SETTINGS.values():
            if attr in self.ripple:
                setattr(profile, attr, self.ripple[attr])
            else:
                try:
                    delattr(profile, attr)
                except AttributeError:
                    pass


def default_path():
    base = os.environ.get("XDG_CONFIG_HOME",
                          os.path.expanduser("~/.config"))
    return os.path.join(base, "detent", "config.toml")


def load(path):
    """Parse and validate; returns Config. Raises ConfigError."""
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except OSError as ex:
        raise ConfigError(f"{path}: {ex}") from ex
    except tomllib.TOMLDecodeError as ex:
        raise ConfigError(f"{path}: invalid TOML: {ex}") from ex

    version = raw.pop("version", None)
    if isinstance(version, bool) or version != VERSION:
        raise ConfigError(f"{path}: expected 'version = {VERSION}' "
                          f"(got {version!r})")

    settings = raw.pop("settings", {})
    if not isinstance(settings, dict):
        raise ConfigError(f"{path}: [settings] must be a table")
    raw_settings = dict(settings)
    specs = raw.pop("modes", None)
    if raw:
        raise ConfigError(f"{path}: unknown top-level keys "
                          f"{sorted(raw)}")
    if not specs:
        raise ConfigError(f"{path}: at least one [[modes]] entry required")

    led = settings.pop("led_feedback", "auto")
    if led not in LED_FEEDBACK_VALUES:
        raise ConfigError(f"{path}: led_feedback must be one of "
                          f"{LED_FEEDBACK_VALUES}, got {led!r}")
    ripple = {}
    for key, attr in _RIPPLE_SETTINGS.items():
        if key in settings:
            value = settings.pop(key)
            if isinstance(value, bool) or \
                    not isinstance(value, (int, float)) or value <= 0:
                raise ConfigError(f"{path}: {key} must be a positive "
                                  f"number, got {value!r}")
            ripple[attr] = value
    if settings:
        raise ConfigError(f"{path}: unknown [settings] keys "
                          f"{sorted(settings)}")

    # structural validation first: tomllib guarantees types per-entry, but
    # nothing stops `modes = 3` — and TypeError must never reach the
    # daemon's reload path
    if not isinstance(specs, list) or \
            not all(isinstance(s, dict) for s in specs):
        raise ConfigError(f"{path}: 'modes' must be [[modes]] tables")
    for i, spec in enumerate(specs):
        params = spec.get("params", {})
        if not isinstance(params, dict):
            raise ConfigError(f"{path}: modes[{i}]: 'params' must be a "
                              f"table, got {params!r}")
    try:
        modeset = ModeSet.from_specs(specs)
    except (ValueError, TypeError) as ex:
        raise ConfigError(f"{path}: {ex}") from ex

    names = [m.name for m in modeset.modes]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ConfigError(f"{path}: duplicate mode names {dupes} (names "
                          f"must be unique so reloads can keep your place)")

    specs_copy = copy.deepcopy(specs)
    for spec in specs_copy:
        # normalize: an explicit `invert = false` is the absence of invert;
        # keeps editor round-trips dict-equal, not just semantically equal
        if "invert" in spec and not spec["invert"]:
            del spec["invert"]
    return Config(modeset, led_feedback=led, ripple=ripple,
                  specs=specs_copy, raw_settings=raw_settings)


def _toml_str(value):
    # JSON string escaping is a subset of TOML basic strings — but only
    # with ensure_ascii off: \uXXXX surrogate pairs (emoji!) are valid
    # JSON and invalid TOML.
    import json
    return json.dumps(str(value), ensure_ascii=False)


def _toml_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return _toml_str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise ValueError(f"cannot render {value!r} as TOML")


def render_config(specs, settings=None, header=()):
    """Render a config file from spec dicts (the from_specs shape) and a
    [settings] dict. The single writer used by defaults and editors."""
    lines = list(header)
    if lines:
        lines.append("")
    lines += [f"version = {VERSION}"]
    settings = dict(settings or {})
    if settings:
        lines += ["", "[settings]"]
        for key in sorted(settings):
            lines.append(f"{key} = {_toml_value(settings[key])}")
    for spec in specs:
        lines += ["", "[[modes]]"]
        for field in ("name", "icon", "action", "rgb", "invert"):
            if field in spec and spec[field] not in ("", None):
                if field == "rgb":
                    lines.append(f"rgb = {_toml_value(list(spec['rgb']))}")
                elif field == "invert":
                    if spec["invert"]:
                        lines.append("invert = true")
                else:
                    lines.append(f"{field} = {_toml_str(spec[field])}")
        params = spec.get("params") or {}
        if params:
            lines.append("[modes.params]")
            for key in sorted(params):
                lines.append(f"{key} = {_toml_value(params[key])}")
    lines.append("")
    return "\n".join(lines)


def write_atomic(path, text):
    """Write via temp+rename so the daemon's reload never sees half a file."""
    tmp = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def render_default(default_modes):
    """The default config file text, generated from the built-in modes so
    the two can never drift apart."""
    lines = [
        "# Detent configuration — https://gitlab.com/dustinwidmann/detentd",
        "# The dial press cycles through the [[modes]] entries in order.",
        "# Validate edits with:  detentd --check-config",
        "# A running detentd reloads this file automatically on save.",
        "",
        f"version = {VERSION}",
        "",
        "[settings]",
        '# led_feedback = "auto"     # auto | on | off',
        "# ripple_duration_s = 0.825",
        "# ripple_fps = 24",
        "# ripple_ring_width = 9.0",
    ]
    for spec in default_modes:
        lines += ["", "[[modes]]"]
        lines.append(f'name = {_toml_str(spec["name"])}')
        if spec.get("icon"):
            lines.append(f'icon = {_toml_str(spec["icon"])}')
        lines.append(f'action = {_toml_str(spec["action"])}')
        if spec.get("rgb") is not None:
            lines.append(f'rgb = {list(spec["rgb"])}')
    lines += [
        "",
        "# Custom chords example (any action in detent.actions.REGISTRY):",
        "# [[modes]]",
        '# name = "Font size"',
        '# action = "keys"',
        '# rgb = [180, 0, 255]',
        "# [modes.params]",
        '# cw = ["LEFTCTRL", "EQUAL"]',
        '# ccw = ["LEFTCTRL", "MINUS"]',
        "",
    ]
    return "\n".join(lines)


def load_or_create(path, default_modes):
    """Load `path`; if absent, write the default config there first.

    Any filesystem failure surfaces as ConfigError so callers can fall
    back to built-in defaults instead of crashing at startup.
    """
    if not os.path.exists(path):
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)),
                        exist_ok=True)
            # "x": if something else created it in the window, use theirs
            with open(path, "x", encoding="utf-8") as f:
                f.write(render_default(default_modes))
            print(f"wrote default config to {path}", flush=True)
        except FileExistsError:
            pass
        except OSError as ex:
            raise ConfigError(f"{path}: cannot write default config: "
                              f"{ex}") from ex
    return load(path)
