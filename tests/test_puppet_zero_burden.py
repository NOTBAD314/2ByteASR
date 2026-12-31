"""Users who never install the puppet core pack pay nothing for it (2026-12-10).

Starting the app imports nothing of ``twobyteasr.puppet``, nor the components page or the puppet
entry module. Building the workbench and both menus starts no process at all, opens no connection,
does not load the engine module and reads the component registry once, however often the menus
are built: with nothing offered (spelled out in tests/optional_component_locks.py) and with the core
pack offered but not installed (today's builds), until the user picks an entry and says 下载.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
# What quick_start.py loads before the main window shows, plus the two menus' own modules.
STARTUP_MODULES = ('twobyteasr.app.ui', 'twobyteasr.app.recognition_entry', 'twobyteasr.studio.studio_ui',
                   'twobyteasr.studio.timeline_add_track', 'twobyteasr.studio.studio_video_flow',
                   'twobyteasr.local_models.model_workshop')
PUPPET_UI = ('twobyteasr.local_models.optional_components_ui', 'twobyteasr.studio.puppet_entry',
             'twobyteasr.studio.puppet_make', 'twobyteasr.studio.timeline_puppet_rows',
             'twobyteasr.studio.timeline_puppet_acts')


def _puppet_modules(names) -> list[str]:
    return sorted(name for name in names if name.startswith('twobyteasr.puppet') or name in PUPPET_UI)


def test_startup_imports_nothing_of_puppet():
    code = ('import json, sys; sys.path.insert(0, sys.argv[1]); '
            'from twobyteasr.test_isolation import install; install(); '
            'import importlib; [importlib.import_module(name) for name in sys.argv[2:]]; '
            'print(json.dumps(sorted(sys.modules)))')
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(ROOT), *STARTUP_MODULES], cwd=ROOT,
                          env=dict(os.environ, QT_QPA_PLATFORM='offscreen'), capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=180, creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stderr[-4000:]
    loaded = json.loads(done.stdout.strip().splitlines()[-1])
    assert set(STARTUP_MODULES) <= set(loaded)
    assert _puppet_modules(loaded) == []


def _page(tmp_path, monkeypatch):
    """A Studio page on a short film (V1) with a still picture above it (V2)."""
    from PIL import Image
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    from .layer_parity import FPS, SIZE, write_movie
    from .studio_layers import opened
    QApplication.instance() or QApplication([])
    movie = write_movie(tmp_path / 'film.mkv')
    picture = tmp_path / 'portrait.png'
    Image.new('RGBA', (120, 160), (220, 120, 60, 255)).save(picture)
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 1000, 'zero', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue('cue', 0, 900, '没装木偶')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    still = pool.add_media_asset(project, picture, fingerprint='portrait', duration_ms=5000,
                                 video_metadata=dict(has_video=True, width=120, height=160, fps=30.),
                                 audio_metadata=dict(has_audio=False), materialize_audio=False)
    SourceInsertCommand(project, SourceSelection(still.asset_id, 0, 5000, 'video'), 0, 'new').redo()
    project.validate()
    return opened(save_project(project, tmp_path / 'zero.2byteproj'), monkeypatch)


def test_the_shipped_lock_offers_the_core_pack_only():
    """The core pack is published since 2026-12-15; the two AI components are not. Publishing one of them
    changes this test; the guards below spell out the states they check and stay as they are."""
    section = json.loads((ROOT / 'dependencies.lock.json').read_text(encoding='utf-8'))['optional_components']
    assert sorted(section) == sorted(['puppet-core-pack', 'puppet-ai-decompose', 'puppet-ai-autorig'])
    assert [key for key, entry in section.items() if 'archive' in entry] == ['puppet-core-pack']


def _without_media_probes(commands) -> list:
    """Process starts other than ffprobe. The page reads its own video with ffprobe on a worker, whenever
    that gets its turn and with or without this feature; nothing of the puppet feature starts ffprobe."""
    def program(command):
        first = command[0] if isinstance(command, (list, tuple)) else command
        return str(first).replace('\\', '/').rsplit('/', 1)[-1].lower()
    return [command for command in commands if program(command) not in ('ffprobe.exe', 'ffprobe')]


@pytest.mark.parametrize('offered', [False, True], ids=['nothing-offered', 'offered-not-installed'])
def test_building_menus_starts_loads_and_connects_nothing(tmp_path, monkeypatch, offered):
    """Nothing offered: no entry. The core pack offered but not installed: 「做成木偶」 is there, yet
    building the menus (twice), and even picking the entry and answering 以后再说, imports nothing
    of twobyteasr.puppet, starts no process, opens no connection and reads the registry once."""
    from twobyteasr import runtime_paths
    from twobyteasr.app import candy_message
    from twobyteasr.local_models import optional_components as oc
    from twobyteasr.studio import studio_video_flow
    from twobyteasr.playback import render_cache_settings
    from .optional_component_locks import NOTHING_OFFERED, core_offered, count_processes_and_connections, write_lock
    # The Studio's pre-render is switched off for this page through its own switch: it may start its
    # render_cache_worker on a timer whenever it judges frames slow, with or without the puppet feature
    # (on 2026-12-10 that worker was the process this test counted). This test proves that the puppet
    # feature starts nothing; another feature's worker is not its subject. render_cache_settings.options()
    # reads the variable on every call, so it is in effect before the page is built.
    monkeypatch.setenv('TWOBYTEASR_RENDER_CACHE', '0')
    assert render_cache_settings.options()[0] is False
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(tmp_path / 'models'))
    entries = core_offered(tmp_path / 'pack') if offered else NOTHING_OFFERED
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(write_lock(tmp_path / 'lock.json', entries)))
    runtime_paths.reset_runtime_paths()
    assert oc.status('puppet-core-pack') == ('missing' if offered else 'unavailable')
    monkeypatch.delitem(sys.modules, 'twobyteasr.puppet.engine_process', raising=False)
    reads = []
    lock_entries = oc._lock_entries
    monkeypatch.setattr(oc, '_lock_entries', lambda: reads.append(1) or lock_entries())
    shown = []

    class Shown(QMenu):
        def exec(self, *_args):
            shown.append({action.text(): action for action in self.actions()})
    monkeypatch.setattr(studio_video_flow, 'create_studio_menu', lambda parent=None, **_options: Shown(parent))
    asked = []
    monkeypatch.setattr(candy_message, 'ask_candy', lambda parent, **options: asked.append(options) or 'later')
    before = _puppet_modules(sys.modules)
    with _page(tmp_path, monkeypatch) as page:
        if 'twobyteasr.studio.puppet_entry' in sys.modules:
            sys.modules['twobyteasr.studio.puppet_entry'].forget_entry_visibility()
        QApplication.processEvents()
        started, connected = count_processes_and_connections(monkeypatch)   # from here: the menus only
        reads.clear()
        button = page.timeline_add_track_button
        plus = []
        for _round in range(2):
            QTest.mouseClick(button, Qt.LeftButton)
            QTest.qWait(60)
            plus.append({action.text(): action for action in button.menu().actions()})
            button.menu().close()
            for track in page.project.video_tracks:
                for clip in track.clips:
                    page._show_video_track_menu(track.id, clip.id, page.mapToGlobal(page.rect().center()))
        QApplication.processEvents()
        menus_started, menus_connected, menus_reads = _without_media_probes(started), list(connected), len(reads)
        loaded_by_menus = [name for name in _puppet_modules(sys.modules)
                           if name != 'twobyteasr.studio.puppet_entry' and name not in before]
        if offered:
            next(texts for texts in reversed(shown) if '做成木偶' in texts)['做成木偶'].trigger()   # picked, and answered 以后再说
            QApplication.processEvents()
            QTest.qWait(200)
        picked_started, picked_connected = _without_media_probes(started), list(connected)
        puppet_core = sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet'))
    assert all('新建摄像机' in texts for texts in plus), plus
    assert len(shown) == 4 and all('3D 图层' in texts for texts in shown), shown
    assert sum('做成木偶' in texts for texts in shown) == (4 if offered else 0)   # the picture's and the movie's, twice
    assert menus_started == [] and menus_connected == []
    assert loaded_by_menus == []
    assert menus_reads == 1                                  # one registry read, then the cached answer
    assert len(asked) == int(offered)
    assert picked_started == [] and picked_connected == []
    assert puppet_core == sorted(name for name in before if name.startswith('twobyteasr.puppet'))
    assert oc.status('puppet-core-pack') == ('missing' if offered else 'unavailable')


def test_the_timeline_without_a_puppet_asks_once_whether_one_is_open(tmp_path, monkeypatch):
    """Painting, pointing, the wheel and Delete: the rows' module stays away, and whoever asks for the room of the
    rows looks whether a dictionary is empty and does no more with it."""
    class Empty(dict):
        """Says that it is empty; whatever else is asked of it is a failure."""
        asked = 0

        def __len__(self):
            type(self).asked += 1
            return 0

        def _more(self, *_):
            raise AssertionError('more than whether it is empty was asked')
        __iter__ = __getitem__ = __contains__ = __setitem__ = get = items = keys = values = pop = _more
    before = _puppet_modules(sys.modules)
    with _page(tmp_path, monkeypatch) as page:
        timeline = page.timeline
        timeline._puppets_open = Empty()
        timeline._static_timeline_cache = None
        timeline.grab()
        lane = timeline._video_track_rects()['V2']
        x = round(timeline._time_to_x(500))
        for place in (QPoint(x, round(lane.bottom()) + 3), QPoint(40, round(lane.center().y())), QPoint(x, round(lane.center().y()))):
            QTest.mouseMove(timeline, place)
            QTest.mouseClick(timeline, Qt.LeftButton, Qt.NoModifier, place)
            QApplication.processEvents()
        assert timeline.selected_video_clip_id and Empty.asked
        page.timeline.setFocus()
        assert timeline._puppet_room() == {} and timeline._lanes_with_rows() == timeline._video_track_rects()
        page._delete_current()
        timeline.grab()
        assert timeline.puppet_rows is None
        timeline._puppets_open = {}
    assert _puppet_modules(sys.modules) == before


# M1.1 (2026-12-10): the four picture outputs carry the puppet hooks; a project without puppets goes
# through them untouched.

PAINTED = ('exported', 'exported_film', 'paused', 'playing', 'snapshot')
_PAINT_WITHOUT_PUPPET = '''
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from twobyteasr.test_isolation import install
install()
from tests.layer_parity import FILM_PAINTERS, all_painters, clip, graph_of, write_movie, write_picture
from twobyteasr.exports import nested_render
from twobyteasr.exports.effect_stream import has_video_effects
with tempfile.TemporaryDirectory(prefix='zero-burden-', ignore_cleanup_errors=True) as folder:
    movie, picture = write_movie(Path(folder)/'film.mkv'), write_picture(Path(folder)/'picture.png')
    graph = graph_of(movie, [clip('v'), clip('p', json.loads(sys.argv[2]), dict(scale_x=.5, scale_y=.5), asset_id='p')],
                     pictures={'p': picture})
    painted = sorted(all_painters(graph, 400, FILM_PAINTERS))
    found = dict(painted=painted, effects=has_video_effects(graph), digest=nested_render._digest(graph))
print(json.dumps(dict(found, modules=sorted(sys.modules))))
'''


def _cropped_and_keyed() -> dict:
    """Effects of the picture layer: a crop and a chroma key, no puppet."""
    from twobyteasr.playback.layer_crop import DEFAULT
    return {'crop': dict(DEFAULT, left=10., right=20.),
            'chromaKey': dict(enabled=True, color='#00ff00', similarity=.32, smoothness=.1, spillSuppression=True)}


def test_painting_a_project_without_puppets_imports_nothing_of_puppet():
    """All five painters, the export's effect check and the nested cache's digest on a film and a picture
    (cropped and keyed) load the hooks module but nothing of twobyteasr.puppet."""
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', _PAINT_WITHOUT_PUPPET, str(ROOT), json.dumps(_cropped_and_keyed())],
                          cwd=ROOT, env=dict(os.environ, QT_QPA_PLATFORM='offscreen'), capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=180, creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stderr[-4000:]
    found = json.loads(done.stdout.strip().splitlines()[-1])
    assert found['painted'] == list(PAINTED)
    assert found['effects'] is True and len(found['digest']) == 64
    assert 'twobyteasr.playback.puppet_layer' in found['modules'], 'the painters went past the hooks'
    assert _puppet_modules(found['modules']) == []


def test_hooks_hand_back_the_same_picture_without_puppet(tmp_path, monkeypatch):
    """Each call of the hooks on that project returns the very object it was given."""
    from twobyteasr.playback import puppet_layer
    from .layer_parity import FILM_PAINTERS, all_painters, clip, graph_of, write_movie, write_picture
    QApplication.instance() or QApplication([])
    movie, picture = write_movie(tmp_path/'film.mkv'), write_picture(tmp_path/'picture.png')
    graph = graph_of(movie, [clip('v'), clip('p', _cropped_and_keyed(), dict(scale_x=.5, scale_y=.5), asset_id='p')],
                     pictures={'p': picture})
    same = {'layer_picture': [], 'frame_bytes': []}
    for name in same:
        def noted(given, *arguments, _name=name, _original=getattr(puppet_layer, name), **named):
            answer = _original(given, *arguments, **named)
            same[_name].append(answer is given)
            return answer
        monkeypatch.setattr(puppet_layer, name, noted)
    assert sorted(all_painters(graph, 400, FILM_PAINTERS)) == list(PAINTED)
    assert same['layer_picture'] and same['frame_bytes'], same
    assert all(same['layer_picture']) and all(same['frame_bytes']), same
