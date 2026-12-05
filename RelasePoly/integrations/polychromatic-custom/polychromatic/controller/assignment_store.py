# SPDX-License-Identifier: GPL-3.0-or-later
"""Device-scoped profile storage and Input Remapper 2.x integration."""
import copy
import json
import os
import re
import tempfile
from pathlib import Path

import dbus
import evdev
from evdev import ecodes as e
from inputremapper.configs.input_config import InputCombination
from inputremapper.configs.mapping import Mapping
from inputremapper.configs.paths import PathUtils
from inputremapper.groups import groups
from inputremapper.utils import get_device_hash

PREFIX = 'Polychromatic - '


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.polychromatic-')
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def event_name(type_, code):
    name = e.bytype.get(type_, {}).get(code, str(code))
    return name[0] if isinstance(name, (list, tuple)) else name


KEY_LABELS = {
    'ESC': 'Escape', 'LEFTCTRL': 'Left Ctrl', 'RIGHTCTRL': 'Right Ctrl',
    'LEFTSHIFT': 'Left Shift', 'RIGHTSHIFT': 'Right Shift',
    'LEFTALT': 'Left Alt', 'RIGHTALT': 'Right Alt (AltGr)',
    'LEFTMETA': 'Left Super / Windows', 'RIGHTMETA': 'Right Super / Windows',
    'CAPSLOCK': 'Caps Lock', 'NUMLOCK': 'Num Lock', 'SCROLLLOCK': 'Scroll Lock',
    'BACKSPACE': 'Backspace', 'ENTER': 'Enter', 'SPACE': 'Space', 'TAB': 'Tab',
    'PAGEUP': 'Page Up', 'PAGEDOWN': 'Page Down', 'SYSRQ': 'Print Screen',
    'PRINT': 'Print Screen', 'COMPOSE': 'Menu / Compose', 'CONTEXT_MENU': 'Menu',
    'UP': 'Up arrow', 'DOWN': 'Down arrow', 'LEFT': 'Left arrow', 'RIGHT': 'Right arrow',
    'VOLUMEUP': 'Volume up', 'VOLUMEDOWN': 'Volume down', 'MUTE': 'Mute audio',
    'PLAYPAUSE': 'Play / pause', 'NEXTSONG': 'Next track', 'PREVIOUSSONG': 'Previous track',
    'STOPCD': 'Stop playback', 'MICMUTE': 'Mute microphone',
    'BRIGHTNESSUP': 'Screen brightness up', 'BRIGHTNESSDOWN': 'Screen brightness down',
    'KBDILLUMUP': 'Keyboard brightness up', 'KBDILLUMDOWN': 'Keyboard brightness down',
    'KBDILLUMTOGGLE': 'Toggle keyboard lighting', 'CALC': 'Calculator',
    'WWW': 'Web browser', 'HOMEPAGE': 'Browser home', 'MAIL': 'Email',
    'COMPUTER': 'My computer', 'FILE': 'File manager', 'SCREENLOCK': 'Lock screen',
    'COFFEE': 'Lock screen', 'PROG1': 'Program shortcut 1', 'PROG2': 'Program shortcut 2',
    'PROG3': 'Program shortcut 3', 'PROG4': 'Program shortcut 4',
    'MINUS': 'Minus (−)', 'EQUAL': 'Equals (=)', 'LEFTBRACE': 'Left bracket ([)',
    'RIGHTBRACE': 'Right bracket (])', 'SEMICOLON': 'Semicolon (;)',
    'APOSTROPHE': "Apostrophe (')", 'GRAVE': 'Backtick (`)',
    'BACKSLASH': 'Backslash (\\)', 'COMMA': 'Comma (,)', 'DOT': 'Period (.)',
    'SLASH': 'Slash (/)', '102ND': 'Extra ISO key (< >)',
    'KPENTER': 'Numpad Enter', 'KPDOT': 'Numpad decimal', 'KPCOMMA': 'Numpad comma',
    'KPPLUS': 'Numpad +', 'KPMINUS': 'Numpad −', 'KPASTERISK': 'Numpad ×',
    'KPSLASH': 'Numpad ÷', 'KPEQUAL': 'Numpad =', 'KPPLUSMINUS': 'Numpad ±',
}
MOUSE_LABELS = {
    e.BTN_LEFT: 'Left click', e.BTN_RIGHT: 'Right click', e.BTN_MIDDLE: 'Middle click / wheel press',
    e.BTN_SIDE: 'Mouse back / side button 1', e.BTN_EXTRA: 'Mouse forward / side button 2',
    e.BTN_FORWARD: 'Mouse forward (extra)', e.BTN_BACK: 'Mouse back (extra)',
    e.BTN_TASK: 'Mouse task button',
}


def friendly_name(type_, code, direction=None, device_name=''):
    """Human-readable names only; event codes and macro syntax stay unchanged."""
    if type_ == e.EV_REL:
        if code == e.REL_WHEEL:
            prefix = 'Dial / wheel' if 'BlackWidow' in device_name else 'Scroll wheel'
            return prefix + (' up' if direction and direction > 0 else ' down')
        if code == e.REL_HWHEEL:
            return 'Horizontal wheel / tilt ' + ('right' if direction and direction > 0 else 'left')
    if type_ == e.EV_ABS and code == e.ABS_VOLUME:
        return 'Volume dial — ' + ('increase' if direction and direction > 0 else 'decrease')
    if type_ == e.EV_KEY:
        if 'BlackWidow' in device_name:
            macros = {e.KEY_F13: 'Macro 1 (M1)', e.KEY_F14: 'Macro 2 (M2)',
                      e.KEY_F15: 'Macro 3 (M3)', e.KEY_F16: 'Macro 4 (M4)', e.KEY_F17: 'Macro 5 (M5)',
                      e.KEY_F18: 'Keyboard side button 1', e.KEY_F19: 'Keyboard side button 2',
                      e.KEY_F20: 'Keyboard side button 3', e.KEY_F24: 'Command dial press'}
            if code in macros: return macros[code]
        if code in MOUSE_LABELS: return MOUSE_LABELS[code]
        raw = event_name(type_, code)
        if raw.isdecimal(): return f'Unidentified extra key ({code})'
        raw = raw.removeprefix('KEY_').removeprefix('BTN_')
        if raw in KEY_LABELS: return KEY_LABELS[raw]
        if re.fullmatch(r'KP[0-9]', raw): return 'Numpad ' + raw[2:]
        if len(raw) == 1 or re.fullmatch(r'F[0-9]+', raw): return raw
        return raw.replace('_', ' ').capitalize()
    return event_name(type_, code).replace('_', ' ').capitalize()


def input_label(inputs, device_name=''):
    return ' + '.join(friendly_name(i['type'], i['code'], i.get('analog_threshold'), device_name)
                      for i in inputs)


def validated_mapping(inputs, output, name=''):
    if not inputs:
        raise ValueError('Capture or select an input first.')
    if not output.strip():
        raise ValueError('Choose an output key or enter a macro.')
    mapping = Mapping(input_combination=InputCombination(inputs),
                      target_uinput='keyboard + mouse', output_symbol=output.strip(), name=name,
                      mapping_type='key_macro')
    result = mapping.dict(exclude_defaults=True)
    result['input_combination'] = mapping.input_combination.to_config()
    return result


def discover():
    groups.refresh()
    return list(groups.filter(include_inputremapper=False))


def controls(group):
    """Read capabilities, never input events. Keep interface origin IDs distinct."""
    result = []
    for path in group.paths:
        try:
            dev = evdev.InputDevice(path)
        except OSError:
            continue
        try:
            origin = get_device_hash(dev)
            interface = dev.phys.rsplit('/', 1)[-1]
            caps = dev.capabilities(absinfo=False)
            for type_ in (e.EV_KEY, e.EV_REL, e.EV_ABS):
                for code in caps.get(type_, []):
                    if type_ == e.EV_REL and code not in (e.REL_WHEEL, e.REL_HWHEEL):
                        continue
                    if type_ == e.EV_ABS and code != e.ABS_VOLUME:
                        continue
                    for direction in ([None] if type_ == e.EV_KEY else [1, -1]):
                        inp = {'type': type_, 'code': code, 'origin_hash': origin}
                        if direction is not None:
                            inp['analog_threshold'] = direction
                        label = input_label([inp], group.name)
                        result.append((label, [inp], interface))
        finally:
            dev.close()
    # Keep distinct interfaces addressable without showing kernel names as labels.
    seen = {}
    named = []
    for label, inputs, interface in sorted(result, key=lambda r: (r[0], r[2])):
        count = seen.get(label, 0)
        seen[label] = count + 1
        suffix = f' (alternate input {count})' if count else ''
        named.append((label + suffix, inputs))
    def natural(row):
        return (row[0].startswith('Unidentified'),
                [int(part) if part.isdigit() else part.lower() for part in re.split(r'(\d+)', row[0])])
    return sorted(named, key=natural)


def _model_interface(group_name, event):
    event_type = event['type']
    code = event['code']
    if 'Mouse Dock Pro' in group_name or 'Basilisk V3 Pro' in group_name:
        # The receiver advertises pointer buttons twice. The dedicated
        # mouse report is on interface 0; interface 1 is a composite HID.
        if event_type == e.EV_REL or (event_type == e.EV_KEY and code in MOUSE_LABELS):
            return 'input0'
    if 'BlackWidow V4 Pro' in group_name:
        if event_type == e.EV_REL or code in (e.KEY_VOLUMEUP, e.KEY_VOLUMEDOWN):
            return 'input2'
        if event_type == e.EV_KEY:
            # Interface 1 carries the NKRO bitmap plus media and macro keys.
            return 'input1'
    return None


def resolve_origins(group, rows, calibration=None):
    """Assign stable evdev origins and repair earlier automatic interface guesses."""
    rows = copy.deepcopy(rows)
    if not rows or not group.paths:
        return rows
    calibration = calibration or {}
    interfaces = []
    for path in group.paths:
        try:
            dev = evdev.InputDevice(path)
            try:
                interfaces.append((get_device_hash(dev), dev.phys.rsplit('/', 1)[-1],
                                   dev.capabilities(absinfo=False)))
            finally:
                dev.close()
        except OSError:
            continue

    for row in rows:
        control = row.get('_control_id')
        identified = calibration.get(control, [])
        for event in row['input_combination']:
            candidates = {origin: interface for origin, interface, caps in interfaces
                          if event['code'] in caps.get(event['type'], ())}
            if not candidates:
                name = row.get('name') or input_label([event])
                raise ValueError(f'{name} is unavailable on {group.name}. Reconnect or identify this control.')
            # Identify records the actual key/axis, its direction and its
            # emitting interface. Captures take precedence over model defaults.
            captured = next((part.get('origin_hash') for part in identified
                             if part['type'] == event['type'] and part['code'] == event['code']
                             and part.get('analog_threshold') == event.get('analog_threshold')), None)
            if captured in candidates:
                event['origin_hash'] = captured
                continue
            current = event.get('origin_hash')
            if current in candidates and not control:
                # A row without a diagram ID may have been authored in the
                # native Input Remapper editor; keep its explicit source.
                continue
            main_key = ('BlackWidow V4 Pro' in group.name and event['type'] == e.EV_KEY
                        and event['code'] < e.KEY_F13 and event['code'] not in
                        (e.KEY_VOLUMEUP, e.KEY_VOLUMEDOWN, e.KEY_MUTE, e.KEY_PLAYPAUSE,
                         e.KEY_NEXTSONG, e.KEY_PREVIOUSSONG))
            keyboard_origin = calibration.get('_keyboard_origin_hash')
            if main_key and keyboard_origin in candidates:
                event['origin_hash'] = keyboard_origin
                continue
            preferred = _model_interface(group.name, event)
            chosen = next((origin for origin, interface in candidates.items() if interface == preferred), None)
            if chosen is None:
                chosen = current if current in candidates else next(iter(candidates))
            event['origin_hash'] = chosen
    return rows


class Store:
    def __init__(self, root=None):
        self.root = Path(root or PathUtils.get_config_path())

    def path(self, group_name, profile):
        if not re.fullmatch(r'[\w .-]{1,60}', profile) or profile in ('.', '..') or profile.endswith('.json'):
            raise ValueError('Use 1–60 letters, numbers, spaces, dots, hyphens or underscores for a profile name (without .json).')
        folder = PathUtils.sanitize_path_component(group_name)
        return self.root / 'presets' / folder / (PREFIX + profile + '.json')

    def profiles(self, group_name):
        folder = self.path(group_name, 'Default').parent
        return sorted(p.stem[len(PREFIX):] for p in folder.glob(PREFIX + '*.json')) or ['Default']

    def load(self, group_name, profile):
        path = self.path(group_name, profile)
        if not path.exists():
            return []
        value = json.loads(path.read_text())
        if not isinstance(value, list):
            raise ValueError('Profile must be a list of assignments.')
        metadata_path = self.metadata_path(group_name, profile)
        metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
        for row in value:
            row.update(metadata.get(self.mapping_key(row), {}))
        return value

    @staticmethod
    def mapping_key(row):
        return json.dumps(row['input_combination'], sort_keys=True)

    def metadata_path(self, group_name, profile):
        native = self.path(group_name, profile)
        return self.root / 'polychromatic' / 'profile-metadata' / native.parent.name / (profile + '.json')

    def save(self, group_name, profile, rows):
        from .macro_library import MacroLibrary
        checked = []
        for row in rows:
            output = MacroLibrary(self.root).resolve(row['_macro_id']) if row.get('_macro_id') else row['output_symbol']
            item = validated_mapping(row['input_combination'], output, row.get('name', ''))
            for key in ('_macro_id', '_control_id'):
                if row.get(key): item[key] = row[key]
            checked.append(item)
        keys = [json.dumps(sorted(r['input_combination'], key=lambda i: json.dumps(i, sort_keys=True)), sort_keys=True) for r in checked]
        if len(keys) != len(set(keys)):
            raise ValueError('An input is assigned twice. Edit its existing assignment instead.')
        metadata = {self.mapping_key(row): {k: row[k] for k in ('_macro_id', '_control_id') if k in row} for row in checked}
        native = [{k: v for k, v in row.items() if k not in ('_macro_id', '_control_id')} for row in checked]
        atomic_json(self.path(group_name, profile), native)
        atomic_json(self.metadata_path(group_name, profile), metadata)

    def autoloaded(self, key, profile):
        path = self.root / 'config.json'
        value = json.loads(path.read_text()) if path.exists() else {}
        return value.get('autoload', {}).get(key) == PREFIX + profile

    def set_autoload(self, key, profile, enabled):
        path = self.root / 'config.json'
        value = json.loads(path.read_text()) if path.exists() else {'version': '2.2.0'}
        auto = value.setdefault('autoload', {})
        if enabled:
            auto[key] = PREFIX + profile
        elif auto.get(key) == PREFIX + profile:
            auto.pop(key)
        atomic_json(path, value)

    def daemon(self):
        obj = dbus.SystemBus().get_object('inputremapper.Control', '/inputremapper/Control')
        proxy = dbus.Interface(obj, 'inputremapper.Control')
        proxy.set_config_dir(str(self.root), timeout=3)
        return proxy

    def save_for_device(self, group, profile, rows):
        calibration_path = self.root / 'polychromatic-controls.json'
        calibration = json.loads(calibration_path.read_text()) if calibration_path.exists() else {}
        rows = resolve_origins(group, rows, calibration.get(group.key))
        self.save(group.name, profile, rows)
        return rows

    def apply(self, group, profile):
        rows = self.load(group.name, profile)
        if not rows:
            raise ValueError('Add at least one assignment before applying this profile.')
        self.save_for_device(group, profile, rows)
        if not self.daemon().start_injecting(group.key, PREFIX + profile, timeout=5):
            raise RuntimeError('Input Remapper could not start this profile. Stop any other remapper and try again.')

    def stop(self, group):
        self.daemon().stop_injecting(group.key, timeout=3)

    def state(self, group):
        return str(self.daemon().get_state(group.key, timeout=2))
