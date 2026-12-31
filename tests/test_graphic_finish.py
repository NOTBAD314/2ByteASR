import pytest

from twobyteasr.caption_design.art_medium import drawing, timing
from tests.old_drafts import materials
from twobyteasr.caption_design.print_score import compile_print


@pytest.mark.parametrize('medium,kind', [
    ('ink', 'edge'), ('ink', 'swash'), ('ink', 'ensō'),
    ('pop', 'tube'), ('pop', 'cassette'), ('pop', 'bolt'),
])
def test_poster_and_brush_prints(medium, kind):
    row = drawing(dict(kind=kind, seed=73), medium)
    style = materials({}, medium, '无题', 48, row)
    doc = compile_print(dict(name='试片', design='试片'), row, style, timing({}, row))
    html = doc.cue_html
    if medium == 'pop':
        assert 'ax-cut' in html and '<circle' not in html
        assert 'ax-tape' in html and 'ax-raster' in html
    else:
        assert 'ax-wash' in html and 'ax-bristle' in html
        assert '<polygon' not in html
    assert len(doc.motion_spec['tracks']) <= 128


def test_finish_rejects_unwanted_noise_and_has_local_motion():
    for mode,kind,local in [('ink','edge','ax-wick'), ('pop','tube','ax-counter')]:
        row = drawing(dict(kind=kind, seed=39), mode)
        look = materials({}, mode, '长风', 0, row)
        doc = compile_print(dict(name='试片',design='试片'), row,look,timing({},row))
        assert 'class="'+local+'"' in doc.cue_html
        assert '.'+local in [t['selector'] for t in doc.motion_spec['tracks']]
        assert '#eee8d57a' not in doc.cue_css
        if mode=='pop':
            assert '#EAFF19' not in doc.cue_html
