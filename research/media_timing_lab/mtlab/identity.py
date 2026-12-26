"""Pictures that say who they are, and a reader that works after lossy coding and scaling.

Each picture carries two copies of a 48-cell code: source key (8 bits), frame number (20 bits),
a 12-bit check and 8 calibration cells. A damaged or blended picture fails the check instead
of giving a wrong number. The lower fifth is flat grey, reserved for burnt-in captions.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

WIDTH, HEIGHT = 320, 180
COLUMNS, ROWS = 16, 3
LEFT, CELL_W, CELL_H = 16, 18, 16
COPIES = (6, 94)                         # top of each copy of the code
DIGITS = (60, 88)
CAPTIONS = (146, 180)
BLACK, WHITE, GREY = 40, 210, 118
NONE = -1                                # no readable identity
_CALIBRATION = {0: 1, 7: 0, 8: 1, 15: 0, 32: 0, 39: 1, 40: 0, 47: 1}
_PAYLOAD = [i for i in range(COLUMNS * ROWS) if i not in _CALIBRATION]
_SEGMENTS = {'0': 'abcdef', '1': 'bc', '2': 'abged', '3': 'abgcd', '4': 'fgbc', '5': 'afgcd', '6': 'afgedc',
             '7': 'abc', '8': 'abcdefg', '9': 'abcdfg'}


def _check(value: int) -> int:
    """CRC-12 over the 28 payload bits."""
    crc = 0xFFF
    for bit in range(27, -1, -1):
        crc = (crc << 1) ^ (0x80F if ((crc >> 11) & 1) ^ ((value >> bit) & 1) else 0)
        crc &= 0xFFF
    return crc


def cells(key: int, frame: int) -> np.ndarray:
    if not (0 <= key < 256 and 0 <= frame < 1 << 20):
        raise ValueError('identity out of range')
    value = key << 20 | frame
    word = value << 12 | _check(value)
    out = np.zeros(COLUMNS * ROWS, np.uint8)
    for cell, state in _CALIBRATION.items():
        out[cell] = state
    for position, cell in enumerate(_PAYLOAD):
        out[cell] = word >> (39 - position) & 1
    return out


@lru_cache(maxsize=256)
def _background(key: int):
    luma = np.full((HEIGHT, WIDTH), GREY, np.uint8)
    luma[2:COPIES[0] + ROWS * CELL_H + 4] = 70 + key % 5 * 8
    return luma


def _digit(luma, char, left, top, bottom):
    width, thick, middle = 12, 3, (top + bottom) // 2
    box = {'a': (top, top + thick, left, left + width), 'g': (middle - 1, middle + 2, left, left + width),
           'd': (bottom - thick, bottom, left, left + width), 'f': (top, middle, left, left + thick),
           'b': (top, middle, left + width - thick, left + width), 'e': (middle, bottom, left, left + thick),
           'c': (middle, bottom, left + width - thick, left + width)}
    for segment in _SEGMENTS[char]:
        a, b, c, d = box[segment]
        luma[a:b, c:d] = WHITE


def picture(key: int, frame: int) -> bytes:
    """One yuv420p picture: code, large digits, a moving bar and a colour block that both change every frame."""
    luma = _background(key).copy()
    code = np.where(cells(key, frame).reshape(ROWS, COLUMNS), WHITE, BLACK).astype(np.uint8)
    block = code.repeat(CELL_H, 0).repeat(CELL_W, 1)
    for top in COPIES:
        luma[top:top + ROWS * CELL_H, LEFT:LEFT + COLUMNS * CELL_W] = block
    luma[DIGITS[0] - 2:DIGITS[1] + 2] = 50
    for i, char in enumerate(f'{key:03d}'):
        _digit(luma, char, 16 + 16 * i, *DIGITS)
    for i, char in enumerate(f'{frame:06d}'):
        _digit(luma, char, 80 + 16 * i, *DIGITS)
    bar = 190 + frame * 7 % 110
    luma[DIGITS[0]:DIGITS[1], bar:bar + 8] = WHITE
    angle = 2 * np.pi * ((frame * 0.381966 + key * 0.13) % 1)
    chroma = np.full((2, HEIGHT // 2, WIDTH // 2), 128, np.uint8)
    chroma[0, 29:46, 88:] = int(128 + 60 * np.cos(angle))
    chroma[1, 29:46, 88:] = int(128 + 60 * np.sin(angle))
    return luma.tobytes() + chroma.tobytes()


def black() -> bytes:
    return bytes([16]) * (WIDTH * HEIGHT) + bytes([128]) * (WIDTH * HEIGHT // 2)


_SAMPLE = [(slice(top + r * CELL_H + 4, top + (r + 1) * CELL_H - 4),
            slice(LEFT + c * CELL_W + 5, LEFT + (c + 1) * CELL_W - 5))
           for top in COPIES for r in range(ROWS) for c in range(COLUMNS)]
_CHECKS = {}


def read(batch: np.ndarray):
    """Identities of a ``(n, 180, 320)`` luma batch.

    Returns ``key, frame, margin, mean``. ``margin`` is the weakest cell's distance from the
    threshold (1 = as clear as drawn); ``key`` and ``frame`` are ``NONE`` where no copy passes.
    """
    values = np.stack([batch[:, a, b].mean((1, 2)) for a, b in _SAMPLE], 1).reshape(len(batch), 2, -1)
    high = [c for c, s in _CALIBRATION.items() if s]
    low = [c for c, s in _CALIBRATION.items() if not s]
    top, bottom = values[:, :, high].mean(2), values[:, :, low].mean(2)
    middle, half = (top + bottom) / 2, np.maximum((top - bottom) / 2, 1e-3)
    score = (values - middle[:, :, None]) / half[:, :, None]
    keys, frames = np.full(len(batch), NONE), np.full(len(batch), NONE)
    margin = np.zeros(len(batch))
    for i in range(len(batch)):
        for copy in np.argsort([-np.abs(score[i, c]).min() for c in (0, 1)]):
            if half[i, copy] < 12:                          # no contrast: black, flat or faded
                continue
            bits = score[i, copy, _PAYLOAD] > 0
            word = int(''.join('1' if b else '0' for b in bits), 2)
            value = word >> 12
            if value not in _CHECKS:
                _CHECKS[value] = _check(value)
            weakest = float(np.abs(score[i, copy]).min())
            if _CHECKS[value] == word & 0xFFF and weakest > .15:
                keys[i], frames[i], margin[i] = value >> 20, value & 0xFFFFF, min(weakest, 1.)
                break
    return keys, frames, margin, batch.mean((1, 2))


def captions(batch: np.ndarray):
    """``(present, width)`` of burnt-in text in the reserved strip, width as a share of the picture."""
    strip = batch[:, CAPTIONS[0] + 4:CAPTIONS[1] - 2].astype(np.int16)
    base = np.median(strip.reshape(len(batch), -1), 1)[:, None, None]
    marked = np.abs(strip - base) > 45
    columns = marked.any(1)
    present = marked.sum((1, 2)) > 12
    width = np.zeros(len(batch))
    for i in np.flatnonzero(present):
        found = np.flatnonzero(columns[i])
        width[i] = (found[-1] - found[0] + 1) / batch.shape[2]
    return present, width
