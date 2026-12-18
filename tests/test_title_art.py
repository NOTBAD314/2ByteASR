import pytest

from twobyteasr.caption_design.atelier_direction import palette, build_score
from twobyteasr.caption_design.precision_score import compile_scene
from twobyteasr.caption_design.title_art import shape_type, read_skill


def test_role_and_full_coverage(monkeypatch):
    from twobyteasr.caption_design import title_fonts
    monkeypatch.setattr(title_fonts, 'family_for', lambda key,text: 'ZCOOL XiaoWei')
    result = shape_type(palette({}, 'ornamental', '琉璃'), dict(titleFace='zhuque', stress=2),
                        '琉璃', 'ornamental')
    assert result['face']=='xiaowei'
    assert result['stress']==2
    assert 'zhuque' in read_skill()


def test_real_lettering_is_shared_by_all_word_plates():
    look=shape_type(palette({},'digital','FAST NOW'),dict(titleFace='oxanium',stress=1),
                    'FAST NOW','digital')
    layers=[dict(kind='path',role='focus',d='M0 -90L64 44L-64 44Z')]
    doc=compile_scene(dict(name='快',design='负形的引导'),layers,look,build_score(layers,{}))
    assert doc.appearance['fontFamily']=='Oxanium'
    assert '.mg-type .wt-w:nth-child(1)' in doc.cue_css
    assert 'font-weight' in doc.cue_css
    assert shape_type(look,dict(titleFace='not-a-font',stress=999),'FAST NOW','digital')['stress']<=8
