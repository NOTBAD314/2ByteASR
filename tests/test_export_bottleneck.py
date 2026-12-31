"""What the log and the finished page say about where the time of an export went."""
import json
from pathlib import Path

import pytest

from twobyteasr.exports import export_bottleneck as bottleneck


def lanes(count=4, frames=100., **waits):
    names = dict(encode='encode_seconds', decode='decode_wait', paint='qt_wait_upload_seconds', caption='caption_wait_upload_seconds', card='card_wait')
    return dict(lanes=count, independent=1, frames_seconds=frames, **{names[key]: value * frames * count for key, value in waits.items()})


@pytest.mark.parametrize('waits,stage', [
    (dict(encode=.9, card=.8), 'encode'), (dict(encode=.5, decode=.6, card=.2), 'decode'), (dict(encode=.4, paint=.7), 'paint'),
    (dict(encode=.2, caption=.5), 'caption'), (dict(encode=.6, card=.4, decode=.3), 'codec'), (dict(encode=.6, card=.2, decode=.2), 'codec'), (dict(encode=.5, decode=.1), 'encode'),
    (dict(encode=.2, decode=.1, card=.1), 'even')])
def test_the_stage_a_lane_waited_for_is_named(waits, stage):
    found = bottleneck.of_lanes(lanes(**waits), ['memory'])
    assert found['stage'] == stage and found['lanes'] == 4 and found['limited'] == ['memory']
    json.dumps(found)


@pytest.mark.parametrize('stats,stage', [
    (dict(compose_seconds=95, decode_wait=20, encode_seconds=60), 'card'), (dict(compose_seconds=95, decode_wait=80, encode_seconds=60), 'decode'),
    (dict(compose_seconds=95, decode_wait=10, qt_wait_upload_seconds=70, encode_seconds=60), 'paint'), (dict(compose_seconds=40, encode_seconds=180), 'encode')])
def test_the_loop_that_serves_all_lanes_with_one_thread_is_judged_by_its_own_time(stats, stage):
    assert bottleneck.of_lanes(dict(stats, lanes=2, frames_seconds=100.))['stage'] == stage


def test_no_counters_mean_no_claim():
    assert bottleneck.of_lanes({}) is None and bottleneck.of_painter({}) is None and bottleneck.text(None) is None


@pytest.mark.parametrize('timings,stage', [
    (dict(wall_seconds=10, decoder_read_seconds=2, canvas_and_paint_seconds=7, producer_wait_seconds=.2), 'paint'),
    (dict(wall_seconds=10, decoder_read_seconds=6, canvas_and_paint_seconds=3), 'decode'),
    (dict(wall_seconds=10, decoder_read_seconds=3, canvas_and_paint_seconds=3.5, producer_wait_seconds=3.5), 'encode')])
def test_the_processors_compositor_is_judged_as_well(timings, stage):
    assert bottleneck.of_painter(timings)['stage'] == stage


@pytest.mark.parametrize('allowed,lanes_,names', [
    (dict(card=4, memory=1, load=4, film=4, processor=4), 1, ['memory']),
    (dict(card=2, memory=2, load=3, film=4, processor=4), 2, ['memory', 'card']),
    (dict(card=4, memory=4, load=2, film=4, processor=4), 2, ['load']),
    (dict(card=2, memory=4, load=4, film=2, processor=4), 2, []),       # a third lane would not have made this film faster
    (dict(card=4, memory=4, load=4, film=4, processor=4), 4, []), ({}, 4, [])])
def test_only_what_really_held_the_film_back_is_named(allowed, lanes_, names):
    assert bottleneck.limits(allowed, lanes_) == names


def test_the_sentences():
    one = lambda **more: bottleneck.text(dict(dict(stage='encode', lanes=2, limited=[]), **more))
    assert one() == '最花时间的一步：视频编码'
    assert one(limited=['memory', 'card']) == '最花时间的一步：视频编码\n可用内存较少，这次开 2 路。关掉其他软件再导出会更快。'
    assert one(stage='card', limited=['card']).endswith('可用显存较少，这次开 2 路。')
    assert one(limited=['load']).endswith('显卡正被其他软件使用，这次开 2 路。')
    assert one(limited=['card'], retried=1).endswith('中途出错，后来改用 2 路完成。')
    assert one(stage='even') == '解码、合成和编码花的时间差不多'


def test_every_sentence_is_in_the_other_languages():
    import re
    source = Path(bottleneck.__file__).read_text(encoding='utf-8')
    said = set(re.findall(r"tr\('([^']+)'", source))
    assert len(said) == 11
    for name in ('en', 'ja', 'zh-Hant'):
        catalog = json.loads((Path(bottleneck.__file__).parents[1] / f'locales/{name}.json').read_text(encoding='utf-8'))
        assert said <= set(catalog)


def test_the_finished_page_says_it(tmp_path):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    app = QApplication.instance() or QApplication([])
    ass, film = tmp_path / 'a.ass', tmp_path / 'film.mp4'
    ass.write_text('', encoding='utf-8')
    film.write_bytes(b'film')
    page = StudioExportWorkspace(SubtitleProject(StudioMedia(str(film), duration_ms=1000, width=64, height=64)), str(ass))
    try:
        page._last_job = SimpleNamespace(completion_preview_path='', export_context={}, settings=None, completion_metadata=dict(
            output_path=str(film.resolve()), elapsed_seconds=83.2, caption_route=dict(route='card', static=True, segments=2),
            export_bottleneck=dict(stage='encode', lanes=2, limited=['memory'])))
        page.show()
        page._show_success(str(film))
        app.processEvents()
        text = page.success_meta.text()
        assert '最花时间的一步：视频编码' in text and '可用内存较少，这次开 2 路' in text and page.success_meta.isVisibleTo(page)
    finally:
        page.close()
