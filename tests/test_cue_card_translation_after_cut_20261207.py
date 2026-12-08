"""After a cut a caption has its own id; its card must show its own translation, not the source's."""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from twobyteasr.studio.studio_cue_table import cue_translation_needs_update, cue_translation_text
from twobyteasr.subtitle_rules.subtitle_translation import _record
from twobyteasr.timeline.studio_edit_sequence import source_cue_id_of

PIECE = 'c43#seg-23b7c43b88'


def project(*ids):
    texts = {'c43': 'Old', PIECE: 'Edited'}
    sources = {'c43': '原来的字幕', PIECE: '改过的字幕'}
    records = {key: _record(texts[key], sources[key], origin='manual') for key in ids}
    return SimpleNamespace(generation_metadata={'translations': {key: texts[key] for key in ids},
                                                'translation_records': {'records': records}}, studio_state={})


def test_the_piece_shows_its_own_translation():
    assert source_cue_id_of(PIECE) == 'c43'
    cue = SimpleNamespace(id=PIECE, text='改过的字幕', original_text='原来的字幕')
    both = project('c43', PIECE)
    assert cue_translation_text(both, cue) == 'Edited'
    assert not cue_translation_needs_update(both, cue)


def test_a_piece_without_its_own_uses_the_source():
    cue = SimpleNamespace(id=PIECE, text='改过的字幕', original_text='原来的字幕')
    only = project('c43')
    assert cue_translation_text(only, cue) == 'Old'
    assert cue_translation_needs_update(only, cue)
