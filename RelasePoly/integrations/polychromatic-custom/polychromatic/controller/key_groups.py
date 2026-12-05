"""Shared grouping for assignment and macro key pickers."""
import re
from PyQt6.QtGui import QBrush, QColor
from .macro_library import SHIFT_SYMBOLS

ORDER = ('Letters', 'Numbers', 'Punctuation and symbols', 'Editing and modifiers',
         'Navigation', 'Function keys', 'Numpad', 'Mouse buttons', 'Macro controls',
         'Media and volume', 'System and other')


def category(label, symbol):
    key = symbol.removeprefix('KEY_')
    if symbol.startswith('BTN_'):
        return 'Mouse buttons'
    if key.startswith('KP') or key == 'NUMLOCK':
        return 'Numpad'
    if re.fullmatch('[A-Z]', key):
        return 'Letters'
    if re.fullmatch('[0-9]', key):
        return 'Numbers'
    if re.fullmatch(r'M[1-5]', label) or label.startswith(('Macro ', 'Side Macro', 'Razer Command Dial')):
        return 'Macro controls'
    if re.fullmatch('F[0-9]+', key):
        return 'Function keys'
    if key in 'HOME END PAGEUP PAGEDOWN UP DOWN LEFT RIGHT INSERT DELETE'.split():
        return 'Navigation'
    if key in 'ESC SPACE ENTER TAB BACKSPACE CAPSLOCK COMPOSE LEFTMETA RIGHTMETA LEFTALT RIGHTALT LEFTSHIFT RIGHTSHIFT LEFTCTRL RIGHTCTRL'.split():
        return 'Editing and modifiers'
    if label in SHIFT_SYMBOLS or symbol in SHIFT_SYMBOLS.values():
        return 'Punctuation and symbols'
    if key in 'PLAY PAUSECD PLAYPAUSE PREVIOUSSONG NEXTSONG REWIND FASTFORWARD STOPCD MUTE MICMUTE VOLUMEUP VOLUMEDOWN MEDIA RECORD'.split():
        return 'Media and volume'
    return 'System and other'


def populate_keys(combo, choices):
    groups = {name: [] for name in ORDER}
    for label, symbol in choices:
        groups[category(label, symbol)].append((label, symbol))
    populate_groups(combo, groups)
    combo.setCurrentIndex(combo.findData('KEY_A'))


def populate_groups(combo, groups):
    for name, entries in groups.items():
        if not entries:
            continue
        combo.addItem(name)
        heading = combo.model().item(combo.count()-1)
        heading.setEnabled(False)
        heading.setSelectable(False)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        heading.setForeground(QBrush(QColor('#63e88b')))
        for label, symbol in sorted(entries, key=lambda p: [int(s) if s.isdigit() else s.casefold() for s in re.split(r'(\d+)', p[0])]):
            combo.addItem(label, symbol)
