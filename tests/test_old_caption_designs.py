"""Captions saved before the general design must keep looking and moving as they did.

The fixture was taken from the program of 2026-12-31 just before that change: 130 saved designs (the five fixed media
with every object and composition, both genres, the built-in themes and the assembled ones) and what each became."""
import hashlib
import json
from pathlib import Path

import pytest

from twobyteasr.caption_design.caption_components import compose
from twobyteasr.caption_design.motion_ownership import motion_schedule
from twobyteasr.caption_design.precision_score import compile_scene
from twobyteasr.caption_design.web_theme import WEB_THEME_SCHEMA, WEB_THEME_VERSION, WebThemeDocument, builtin_web_themes

SAVED = json.loads((Path(__file__).parent/'fixtures/caption_designs_before_20261231.json').read_text('utf8'))


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf8')).hexdigest()


def theme_of(row):
    if row['kind'] == 'scene':
        return compile_scene(dict(name='旧稿', design='开新版前存下的设计稿'), row['layers'], row['style'], row['score'])
    if row['kind'] == 'parts':
        return WebThemeDocument.from_dict(dict(schema=WEB_THEME_SCHEMA, version=WEB_THEME_VERSION, name='旧组件', concept='旧组件', **compose(row['spec'])))
    return builtin_web_themes()[row['key']]


@pytest.mark.parametrize('row', SAVED, ids=[row['name'] for row in SAVED])
def test_an_old_design_looks_and_moves_as_it_did(row):
    data = theme_of(row).to_dict()
    data.pop('id', None)
    assert digest(data) == row['picture']
    plan = [motion_schedule(data['motionSpec'], ms) for ms in (500, 800, 1500, 3000, 6000)] if data.get('motionSpec') else []
    assert digest(plan) == row['playback']
