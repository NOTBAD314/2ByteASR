"""The same unmodified Adobe face must be shipped, indexed and drawn offline."""
import base64
import hashlib
import json
from pathlib import Path

from twobyteasr.caption_design import web_theme_fonts as fonts
from twobyteasr.caption_style.font_metadata import has_character, read_faces
from twobyteasr.rendering import caption_asset_identity

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets/fonts'
PUBLIC = ROOT / 'renderer/public/fonts'
FAMILY = 'Source Han Serif SC'
FACE = 'SourceHanSerifSC-Medium.otf'


def test_source_han_serif_provenance_and_packaging():
    record = json.loads((ASSETS/'SourceHanSerifSC-SOURCE.json').read_text('utf8'))
    assert record['repository'] == 'https://github.com/adobe-fonts/source-han-serif'
    assert record['license'] == 'OFL-1.1'
    for name,prefix in [(FACE,''),(record['license_file'],'license_')]:
        data = (ASSETS/name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == record[prefix+'sha256']
        assert hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest() == record[prefix+'git_blob']
        assert (PUBLIC/name).read_bytes() == data
        for script in ['renderer/service.mjs','renderer/populate-fonts.mjs']:
            assert name in (ROOT/script).read_text('utf8')
    assert 'Copyright 2017-2022 Adobe' in (PUBLIC/record['license_file']).read_text('utf8')
    assert record['license_file'] in (ROOT/'THIRD_PARTY_NOTICES.md').read_text('utf8')
    assert dict(file=FACE,sha256=record['sha256']) in json.loads((ROOT/'packaging/renderer_fonts.json').read_text('utf8'))['fonts']


def test_source_han_serif_chinese_and_offline_css():
    assert fonts.FONT_FILES[FAMILY] == (FACE,'opentype')
    assert caption_asset_identity._FONTS[FAMILY] == FACE
    assert f"'{FAMILY}':['{FACE}','opentype']" in (ROOT/'renderer/src/webThemeFonts.ts').read_text('utf8')
    face, = read_faces(str(ASSETS/FACE))
    assert (face.family,face.style,face.weight) == (FAMILY, 'Medium', 500)
    assert '思源宋体' in face.aliases
    assert all(has_character(face.file,0,c) for c in '云风山海風雲臺灣繁體，晚霞。')
    css = fonts.offline_font_css(FAMILY)
    assert bytes(base64.b64decode(css.split('base64,',1)[1].split(')',1)[0])) == (ASSETS/FACE).read_bytes()
    assert 'http' not in css.split('base64,',1)[0]
    assert 'font-weight:500;' in css
    fonts._offline_font_css.cache_clear()



def test_source_han_serif_draws_real_outlines_in_qt():
    from PySide6.QtGui import QRawFont, QFont
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    raw = QRawFont(str(ASSETS/FACE), 68., QFont.HintingPreference.PreferNoHinting)
    assert raw.isValid()
    # QRawFont(file) on the Windows offscreen backend reports Regular even
    # for Medium. Read the embedded weight from the face Qt actually opened.
    assert int.from_bytes(bytes(raw.fontTable('OS/2'))[4:6], 'big') == 500
    text = '云起風來'
    indices = raw.glyphIndexesForString(text)
    assert len(set(indices)) == len(text)
    assert all(glyph and not raw.pathForGlyph(glyph).isEmpty() for glyph in indices)
