"""Finished render-cache blocks come back after an edit or a reopen without automatic rendering (2026-12-11).

「暂停时自动预渲染」 is off by default. It decides whether missing blocks are rendered by themselves; blocks
that 「渲染工作区」 already wrote stay usable either way."""
from copy import deepcopy
from types import SimpleNamespace as S

import pytest
from PySide6.QtTest import QTest

from .test_render_chunks import fixture
from .test_w2b_effects_render_and_drag import app, sample, studio, wait_for  # noqa: F401  (fixtures)


def block(first, key, media, **more):
    # The shared fixture yields (project path, ffmpeg path). A tuple string
    # cannot stand in for a watchable file when checking a missing block.
    if isinstance(media, tuple):
        media = media[0]
    return dict(dict(first=first, frames=60, key=key, path=str(media), fps='60', deps=[], stamps={},
                     editor_ids=['clip' + key], estimate=40.), **more)


@pytest.fixture
def area(studio, monkeypatch):
    """The page's own work area with the worker process replaced: ``area.requests`` and ``area.answer``."""
    from twobyteasr.playback import render_cache_settings
    from twobyteasr.studio import studio_prerender
    area = studio._render_work_area
    # Qt cannot watch files on a network share, where the source tree may be; such blocks are refused.
    area.watch = S(addPaths=lambda paths: [], addPath=lambda path: True, files=lambda: [], removePaths=lambda paths: [])
    area.requests, area.answer = [], lambda request: ([], True)

    def supervise(request, cancel, retire, leases, publish, finished):
        area.requests.append(request)
        rows, done = area.answer(request)
        for row in rows:
            publish(row)
        finished(done)
    monkeypatch.setattr(studio_prerender, 'supervise', supervise)
    render_cache_settings.configure({})
    idle(area, 1.6)                             # the checks after opening report clip states, which is an edit too
    area.requests.clear()
    area.find = ''
    yield area
    render_cache_settings.configure({})
    area.invalidate()


def settle(area, until, seconds=8):
    def step():
        area.input_until = area.last_busy = 0
        area.poll()
        return until()
    wait_for(step, seconds)


def idle(area, seconds=1.2):
    for _ in range(int(seconds / .04)):
        area.input_until = area.last_busy = 0
        area.poll()
        QTest.qWait(40)


def rendered(area, sample, keys=('a', 'b')):
    rows = [block(60 * n, key, sample) for n, key in enumerate(keys)]
    area.answer = lambda request: (deepcopy(rows), True)
    area.input_until = 0
    area.request()
    settle(area, lambda: area.complete and len(area.rows) == len(rows))
    assert all(row['path'] for row in area.rows.values())
    assert [r['lookup'] for r in area.requests] == [False]
    area.requests.clear()


def media_edit(area):
    from twobyteasr.projects.studio_runtime_state import MEDIA_DOMAINS
    area.edit(S(dirty=MEDIA_DOMAINS, affected_sequence_ids=()))


def test_untouched_blocks_return_after_an_edit_and_nothing_is_rendered(area, sample):
    rendered(area, sample)
    area.answer = lambda request: ([block(0, 'a', sample), block(60, 'new', sample, path='')], True)
    media_edit(area)
    assert not area.rows
    settle(area, lambda: area.complete and len(area.rows) == 2)
    assert [(r['lookup'], r['automatic']) for r in area.requests] == [(True, False)]
    assert area.rows[0]['path'] and not area.rows[60]['path']
    assert area.layer(100) and area.layer(1100) is None
    idle(area)                                  # one look per edit, however long the studio stays paused
    assert len(area.requests) == 1


def test_a_keyframe_edit_gets_its_joined_run_back(area, sample):
    from twobyteasr.projects.studio_runtime_state import DirtyDomain
    run = dict(run=True, path=str(sample[0]), first=60, end=180, key='joined', starts=[60, 120])
    rendered(area, sample, 'abc')
    area.answer = lambda request: ([block(0, 'new', sample, path=''), block(60, 'b', sample),
                                    block(120, 'c', sample), run], True)
    area.edit(S(dirty=DirtyDomain.VIDEO_KEYFRAMES | DirtyDomain.AUTOSAVE, affected_sequence_ids=('clipa',)))
    assert not area.rows[0]['path'] and area.rows[60]['path']
    settle(area, lambda: area.complete and area.rows[60].get('run'))
    assert [r['lookup'] for r in area.requests] == [True]
    assert area.layer(1500)['timeline_out_ms'] == 3000


def test_a_section_measured_slow_is_still_used_after_an_edit_elsewhere(area, sample):
    """Its estimate alone would call it fast; the measurement belongs to the same picture, so it stays."""
    rows = [block(0, 'a', sample, estimate=1.), block(60, 'b', sample, estimate=1.)]
    rendered(area, sample)
    area.rows[0]['estimate'] = area.rows[60]['estimate'] = 1.
    for n in range(0, 60):
        area.observed.frames[n] = True
    for n in range(60, 120):
        area.observed.frames[n] = False
    area.judge()
    assert area.layer(100) and area.layer(1100) is None
    area.answer = lambda request: (deepcopy(rows), True)
    media_edit(area)
    assert not area.observed.frames             # samples of the old picture are not read as the new one's
    settle(area, lambda: area.complete and len(area.rows) == 2)
    assert area.layer(100) and area.layer(1100) is None
    area.answer = lambda request: ([dict(rows[0], key='changed'), rows[1]], True)
    media_edit(area)
    settle(area, lambda: area.complete and len(area.rows) == 2)
    assert area.layer(100) is None              # another picture: judged from its own samples again


def test_a_reopened_project_looks_once_and_only_when_blocks_are_stored(area, sample):
    from twobyteasr.projects.studio_project import studio_data_root
    page = area.page
    page.project = deepcopy(page.project)
    idle(area)
    assert not area.requests                    # nothing was ever rendered here: no process

    folder = studio_data_root() / 'render-cache' / 'ab'
    folder.mkdir(parents=True)
    area.answer = lambda request: ([block(0, 'a', sample)], True)
    page.project = deepcopy(page.project)
    settle(area, lambda: area.complete and area.rows)
    idle(area)
    assert [(r['lookup'], r['automatic']) for r in area.requests] == [(True, False)]


def test_a_failed_look_is_quiet_and_not_repeated(area, sample):
    rendered(area, sample)
    area.answer = lambda request: ([dict(error='no decoder')], False)
    media_edit(area)
    settle(area, lambda: area.requests and not area.running)
    idle(area)
    assert len(area.requests) == 1 and not area.error and not area.action.toolTip() == 'no decoder'


def test_an_interrupted_look_starts_again(area, sample):
    rendered(area, sample)

    def interrupted_once(request):
        if len(area.requests) == 1:
            area.cancel.set()                   # what a key press in the studio does
            return [], False
        return [block(0, 'a', sample)], True
    area.answer = interrupted_once
    media_edit(area)
    settle(area, lambda: area.complete and area.rows)
    assert [r['lookup'] for r in area.requests] == [True, True]


def test_nothing_starts_before_an_older_projects_film_is_probed(area, sample):
    """The probe fills in what the block keys contain; earlier blocks would be lost at the next edit."""
    reading = [True]
    area.page._project_probe_thread = S(is_alive=lambda: reading[0])
    area.answer = lambda request: ([block(0, 'a', sample)], True)
    area.input_until = 0
    area.request()
    idle(area)
    assert not area.requests and area.manual
    reading[0] = False
    settle(area, lambda: area.complete and area.rows)
    assert [r['lookup'] for r in area.requests] == [False]


def test_automatic_rendering_keeps_its_own_route(area, sample):
    from twobyteasr.playback import render_cache_settings
    rendered(area, sample)
    render_cache_settings.configure({'render_cache_auto': True})
    settle(area, lambda: area.complete and area.requests)
    assert [(r['lookup'], r['automatic']) for r in area.requests] == [(False, True)]
    area.requests.clear()
    render_cache_settings.configure({})          # off again: the blocks are looked up, not rendered
    settle(area, lambda: area.complete and area.requests)
    assert [(r['lookup'], r['automatic']) for r in area.requests] == [(True, False)]


def test_the_worker_only_reads_when_looking(tmp_path, monkeypatch):
    from twobyteasr.exports import render_cache_worker as worker
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda: tmp_path / 'storage')
    request = dict(graph=fixture(tmp_path), range=(0, 400), position=0, disk_gib=1, profile='exact', lookup=True)
    monkeypatch.setattr(worker, 'write_chunk', lambda *a, **k: pytest.fail('a look must not render'))
    empty = []
    worker.run(deepcopy(request), empty.append, lambda: False)
    assert not [r for r in empty if 'first' in r]          # nothing stored: the bar stays as it was
    monkeypatch.undo()
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda: tmp_path / 'storage')
    worker.run(dict(deepcopy(request), lookup=False), [].append, lambda: False)
    changed = deepcopy(request)
    changed['graph']['video_tracks'][0]['clips'][0]['effects']['layer3d'] = {'enabled': True, 'position_z': .3}
    monkeypatch.setattr(worker, 'write_chunk', lambda *a, **k: pytest.fail('a look must not render'))
    found = []
    worker.run(changed, found.append, lambda: False)
    assert [bool(r['path']) for r in found if 'first' in r and not r.get('run')] == [False, True]
    again = []
    worker.run(deepcopy(request), again.append, lambda: False)
    assert again[-1]['run'] and len([r for r in again if r.get('path') and not r.get('run')]) == 2


def test_the_worker_takes_the_codec_the_studio_already_proved(tmp_path, monkeypatch):
    """Choosing one encodes a sample and starts two decoders; a look after every edit must not repeat that."""
    from twobyteasr.exports import render_cache_worker as worker
    from twobyteasr.exports.render_cache_codec import CANDIDATES, stated
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda: tmp_path / 'storage')
    monkeypatch.setattr(worker, 'select', lambda *_: pytest.fail('probed again'))
    proved = dict(profile='preview', encoder=CANDIDATES[0].encoder, hwdec='nvdec-copy')
    said = []
    worker.run(dict(graph=fixture(tmp_path), range=(0, 400), position=0, profile='preview', lookup=True, codec=proved),
               said.append, lambda: False)
    assert said[0]['codec_info'] == proved
    assert stated(proved).identity == [*CANDIDATES[0].identity[:3], 'nvdec-copy', CANDIDATES[0].identity[4]]
    assert stated(dict(proved, encoder='gone')) is None and stated(None) is None
