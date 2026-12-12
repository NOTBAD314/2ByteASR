"""Built-in looks, the search, and the user's own library (favourites, recent, saved looks)."""
import json

import numpy as np
import pytest

from twobyteasr.playback import looks_catalog as catalog, looks_engine as looks

from .test_looks_engine import scene


def test_there_are_enough_looks_in_every_category():
    assert len(catalog.LOOKS) >= 30 and len({look.id for look in catalog.LOOKS}) == len(catalog.LOOKS)
    assert len({look.name for look in catalog.LOOKS}) == len(catalog.LOOKS)
    for key, name in catalog.CATEGORIES:
        assert name and len([look for look in catalog.LOOKS if look.category == key]) >= 3, key


@pytest.mark.parametrize('look', catalog.LOOKS, ids=lambda look: look.id)
def test_each_look_is_valid_visible_and_keeps_the_picture_readable(look):
    spec = catalog.spec_of(look.id)
    assert looks.look_spec(spec) == spec and spec['preset'] == look.id and looks.active(spec)
    frame = scene((480, 270))
    out = looks.render(frame, spec, 500, backend='numpy').astype(int)
    assert np.abs(out-frame).mean() > 1.5
    light = out @ np.array([.2126, .7152, .0722])
    assert 35 < light.mean() < 200 and light.std() > 18, (light.mean(), light.std())
    assert (light > 254).mean() < .06 and (light < 1).mean() < .12, 'neither burnt out nor drowned'


def test_black_and_white_looks_have_no_strong_colour():
    for look in catalog.LOOKS:
        if look.category == 'mono':
            out = looks.render(scene(), catalog.spec_of(look.id), 500, backend='numpy').astype(int)
            assert np.ptp(out, axis=-1).max() < 45, look.id


def test_the_seven_looks_of_the_old_grid_are_still_there():
    names = {look.id: look.name for look in catalog.LOOKS}
    assert {key: names[key] for key in catalog._OLD} == {
        'film-warm': '胶片暖调', 'teal-orange': '青橙电影', 'faded-vintage': '褪色复古', 'cold-blue': '冷峻蓝调',
        'mono-punch': '黑白高反', 'fresh-japan': '日系清新', 'cyber-neon': '赛博霓虹'}


@pytest.mark.parametrize('query, look_id', [('青橙', 'teal-orange'), ('teal', 'teal-orange'), ('qingcheng', 'teal-orange'), ('qcdy', 'teal-orange'),
                                            ('TEAL ora', 'teal-orange'), ('日系', 'fresh-japan')])
def test_search_takes_chinese_english_and_pinyin(query, look_id):
    assert look_id in [look.id for look in catalog.search(query)]


def test_search_respects_the_category_and_finds_nothing_for_nonsense():
    assert {look.category for look in catalog.search('', 'mono')} == {'mono'}
    assert catalog.search('zzqqxx') == []
    assert len(catalog.search('')) == len(catalog.LOOKS)


# ---- the user's library

@pytest.fixture
def library(tmp_path):
    return catalog.Library(tmp_path/'custom_looks.json')


def test_favourites_and_recent_survive_a_restart(library):
    assert library.toggle_favourite('teal-orange') is True
    for look_id in ('mono-punch', 'film-warm', 'mono-punch'):
        library.used(look_id)
    again = catalog.Library(library.path)
    assert again.favourites == ['teal-orange'] and again.recent == ['mono-punch', 'film-warm']
    assert [look.id for look in again.looks('recent')] == ['mono-punch', 'film-warm']
    assert again.toggle_favourite('teal-orange') is False and catalog.Library(library.path).favourites == []


def test_recent_is_short(library):
    for look in catalog.LOOKS[:20]:
        library.used(look.id)
    assert len(library.recent) == catalog.RECENT and library.recent[0] == catalog.LOOKS[19].id


def test_a_saved_look_can_be_found_applied_renamed_and_deleted(library):
    spec = looks.look_spec(dict(strength=.8, tools=dict(vignette=dict(amount=.5), grain=dict(amount=.2))))
    saved = library.save('我的夜景', spec)
    again = catalog.Library(library.path)
    assert [look.id for look in again.looks('custom')] == [saved.id] and again.get(saved.id).name == '我的夜景'
    assert again.spec_of(saved.id) == dict(spec, preset=saved.id)
    assert [look.id for look in again.looks('', 'yejing')] == [saved.id]
    assert again.rename(saved.id, '夜景二').name == '夜景二'
    again.toggle_favourite(saved.id)
    again.used(saved.id)
    again.delete(saved.id)
    final = catalog.Library(library.path)
    assert final.looks('custom') == [] and final.favourites == [] and final.recent == []
    assert final.get(saved.id) is None


def test_two_saved_looks_never_share_a_name(library):
    first, second = (library.save('夜景', dict(tools=dict(fade={}))) for _ in range(2))
    assert first.id != second.id and first.name == '夜景' and second.name == '夜景 2'
    with pytest.raises(ValueError):
        library.save('空的', dict(tools={}))
    with pytest.raises(ValueError):
        library.save('  ', dict(tools=dict(fade={})))


def test_a_damaged_file_is_kept_aside_and_one_bad_entry_does_not_hide_the_others(library):
    good = library.save('好的', dict(tools=dict(fade={})))
    data = json.loads(library.path.read_text('utf-8'))
    data['looks'].append(dict(id='x', name='未来的', spec=dict(version=9, tools={})))
    data['favourites'] = ['gone', good.id]
    library.path.write_text(json.dumps(data), 'utf-8')
    again = catalog.Library(library.path)
    assert [look.name for look in again.looks('custom')] == ['好的'] and [look.id for look in again.looks('favourites')] == [good.id]
    again.used('film-warm')
    assert '未来的' in library.path.read_text('utf-8'), 'a look of a newer version is kept in the file'
    library.path.write_text('{broken', 'utf-8')
    empty = catalog.Library(library.path)
    assert empty.looks('custom') == []
    empty.used('film-warm')
    assert [path.read_text('utf-8') for path in library.path.parent.glob('custom_looks.json.*')] == ['{broken']
    assert catalog.Library(library.path).recent == ['film-warm']


def test_two_open_windows_do_not_lose_each_others_looks(library):
    other = catalog.Library(library.path)
    library.save('甲', dict(tools=dict(fade={})))
    other.save('乙', dict(tools=dict(fade={})))
    assert {look.name for look in catalog.Library(library.path).looks('custom')} == {'甲', '乙'}


def test_a_saved_look_does_not_point_at_one_clips_object(tmp_path):
    """The same look on another clip works on that clip's objects."""
    library = catalog.Library(tmp_path/'custom_looks.json')
    saved = library.save('人物', dict(version=1, tools=dict(object=dict(mask_id='abc', side='subject', exposure=1.))))
    assert saved.tools == dict(object=dict(side='subject', exposure=1.))
    assert 'abc' not in (tmp_path/'custom_looks.json').read_text('utf-8')
