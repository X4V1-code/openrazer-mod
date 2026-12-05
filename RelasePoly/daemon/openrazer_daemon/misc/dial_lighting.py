# SPDX-License-Identifier: GPL-2.0-or-later
"""BlackWidow host-rendered effects for a matrix with a reserved dial LED."""
import colorsys
import math
import random
from datetime import datetime


# ANSI BlackWidow V4 Pro coordinates differing from the generic matrix.
_SPECIAL_KEYS = {'M1': (5, 1), 'M2': (4, 1), 'M3': (3, 1),
                 'M4': (2, 1), 'M5': (1, 1),
                 'POUNDSIGN': (2, 15), 'M6': (6, 2), 'M7': (6, 4),
                 'M8': (6, 6), 'M12': (0, 1), 'MEDIA_BACK': (0, 19),
                 'MEDIA_PLAY': (0, 20), 'MEDIA_FORWARD': (0, 21),
                 'MUTE': (0, 22), 'VOL_UP': (0, 22), 'VOL_DOWN': (0, 22)}


def key_position(name, generic):
    if name in _SPECIAL_KEYS:
        return _SPECIAL_KEYS[name]
    if generic is not None:
        row, col = generic
        return row, col + 1


def physical_position(row, col):
    """Map the two perimeter strips to key-pitch coordinates on the V4 Pro."""
    if row == 6 and col < 18:
        # Each keyboard side has nine segments, wired in opposite directions.
        index = (0, 1, 2, 3, 5, 4, 6, 7, 8)[col] if col < 9 else 17 - col
        return index * 5.5 / 8, 0 if col < 9 else 22
    if row == 7 and col < 20:
        # The wrist rest continues down the left, across the front, then up.
        if col <= 3:
            return 6 + col * 1.25, 0
        if col >= 16:
            return 6 + (19 - col) * 1.25, 22
        return 9.75, (col - 3) * 22 / 13
    return row, col


def render(zone, dims, elapsed, presses=()):
    rows, cols = dims
    effect = zone['effect']
    colors = zone['colors']
    speed = max(1, int(zone['speed']))
    direction = 1 if zone['wave_dir'] == 1 else -1
    frame = bytearray()
    hits = {}
    if effect in ('reactive', 'reactiveRandomColour'):
        now = datetime.now()
        for expiry, position, press_color in presses:
            age = 2 - (expiry - now).total_seconds()
            hits[tuple(position)] = (press_color if effect == 'reactiveRandomColour' else colors[:3],
                                     min(1, max(0, 1 - age / (speed * .5))))
    for y in range(rows):
        frame.extend((y, 0, cols - 1))
        for x in range(cols):
            py, px = physical_position(y, x)
            rgb = colors[:3]
            intensity = 1
            if effect == 'none':
                intensity = 0
            elif effect in ('spectrum', 'wave', 'wheel'):
                hue = elapsed / 7
                if effect == 'wave':
                    hue += direction * px / cols
                if effect == 'wheel':
                    hue += direction * math.atan2(py - rows/2, px - cols/2) / math.tau
                rgb = [255*v for v in colorsys.hsv_to_rgb(hue % 1, 1, 1)]
            elif effect.startswith('breath'):
                cycle = elapsed / 2.4
                intensity = math.sin(math.pi * (cycle % 1)) ** 2
                if effect == 'breathRandom':
                    rgb = [255*v for v in colorsys.hsv_to_rgb((int(cycle)*.618) % 1, 1, 1)]
                elif effect == 'breathDual' and int(cycle) % 2:
                    rgb = colors[3:6]
            elif effect.startswith('starlight'):
                phase = elapsed / (.35 * speed) + x*.173 + y*.683
                seed = (int(phase)*257 + y*cols + x)*2654435761
                rng = random.Random(seed)
                intensity = math.sin(math.pi * (phase % 1)) ** 2 if rng.random() < .22 else 0
                if effect == 'starlightRandom':
                    rgb = [255*v for v in colorsys.hsv_to_rgb(rng.random(), 1, 1)]
                elif effect == 'starlightDual' and rng.randrange(2):
                    rgb = colors[3:6]
            elif effect in ('reactive', 'reactiveRandomColour'):
                rgb, intensity = hits.get((y, x), (rgb, 0))
            frame.extend(int(v * intensity) for v in rgb)
    return bytes(frame)
