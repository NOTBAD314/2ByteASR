"""The home page's colours are the ones the user approved (drafts, round 9, 2026-12-20)."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from twobyteasr.design.home_colours import OAT_FRAMES, home_colours, lch
from twobyteasr.design.ui_theme import THEMES, contrast_ratio, theme_definition

APPROVED = json.loads((Path(__file__).parent / 'fixtures' / 'home_colours_approved.json').read_text(encoding='utf-8'))
PAIRS = (('ink', 'card', 7), ('ink', 'window', 7), ('ink_soft', 'raised', 4.5), ('ink_window', 'window', 4.5), ('accent_text', 'card', 4.5),
         ('header_ink', 'header', 4.5), ('theme_ink', 'theme', 4.5), ('pale_ink', 'pale', 7), ('pale_accent', 'pale', 4.5),
         ('ready', 'pale', 4.5), ('problem', 'pale', 4.5))
FACES = ('nav', 'ask', 'main', 'enter', 'link', 'ai', 'chosen', 'script', 'pill')


@pytest.mark.parametrize('key', sorted(APPROVED))
def test_the_colours_are_the_approved_ones(key):
    assert json.loads(json.dumps(asdict(home_colours(theme_definition(key), decorated=True)))) == APPROVED[key]


def test_every_theme_is_covered():
    assert set(APPROVED) == set(THEMES) - {'photo'}


@pytest.mark.parametrize('decorated', (True, False))
@pytest.mark.parametrize('key', sorted(THEMES))
def test_everything_written_on_the_page_can_be_read(key, decorated):
    c = home_colours(theme_definition(key), decorated=decorated)
    # Cream / green keeps its own accent text (4.3 : 1 since 2026-10-14) without the decoration.
    slack = 0 if decorated else 0.3
    weak = [(a, b) for a, b, need in PAIRS if contrast_ratio(getattr(c, a), getattr(c, b)) < need - slack]
    weak += [name for name in FACES if contrast_ratio(getattr(c, name).ink, getattr(c, name).face) < 4.3]
    weak += [name for name in ('first', 'second', 'third') if contrast_ratio(*getattr(c, name)) < 4.5]
    for name in ('work', 'calm'):
        plate = getattr(c, name)
        weak += [f'{name}.{part}' for part in ('soft', 'link') if contrast_ratio(getattr(plate, part), plate.ground) < 4.4 - slack]
        weak += [f'{name}.{part}' for part in (plate.cell, plate.ground) if contrast_ratio(c.ink, part) < 4.5]
    assert not weak


@pytest.mark.parametrize('key', sorted(THEMES))
def test_a_pressable_thing_has_a_side_that_shows(key):
    for decorated in (True, False):
        c = home_colours(theme_definition(key), decorated=decorated)
        for name in FACES:
            assert contrast_ratio(getattr(c, name).side, getattr(c, name).face) >= 1.15, (key, decorated, name)


def test_pale_pages_have_no_near_white_frames():
    """User, round 9: the near-white frames stood out on pale pages; green and warm ones go oat."""
    for key, theme in THEMES.items():
        if not theme.is_light:
            continue
        c = home_colours(theme, decorated=True)
        assert c.work == c.calm, key
        if key in OAT_FRAMES:
            assert 75 <= lch(c.calm.ground)[2] <= 92, key


def test_the_dark_tubai_theme_wears_the_old_grape_and_wine():
    night = theme_definition('bunny_night')
    assert (night.app_background, night.surface, night.accent) == ('#211826', '#302337', '#a83e60')
    assert theme_definition('grape_red').accent == '#ff5a68'
