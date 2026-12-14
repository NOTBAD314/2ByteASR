"""「导出木偶…」 (studio/puppet_export.py): transparent videos, a PNG sequence and a Spine project of a puppet clip.

The frames are drawn by the engine built from this tree and the videos are read back by the app's own ffmpeg: what is
compared is the picture a person sees in the file, its transparency and how long it is.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2
import numpy as np
import pytest
from PIL import Image
from PySide6.QtWidgets import QFileDialog

from tests import puppet_skeleton_files as files
from tests.puppet_fakes import installed, quiet_hooks  # noqa: F401
from tests.studio_layers import opened
from tests.test_puppet_engine_parity import pack  # noqa: F401
from tests.test_puppet_entry import _busy_dialogs, _clip_action, _notices, _wait
from tests.test_puppet_make import Still, staged
from tests.test_puppet_spine import record_of
from tests.layer_parity import write_movie
from twobyteasr.playback.audio_engine import studio_ffmpeg_path
from twobyteasr.projects import studio_project
from twobyteasr.projects.studio_project_controller import save_project
from twobyteasr.puppet import spine_import
from twobyteasr.studio import puppet_entry, puppet_export
from twobyteasr.studio.puppet_export import Job

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
FPS = Fraction(30000, 1001)


@pytest.fixture(scope='module')
def arm(pack, tmp_path_factory):  # noqa: F811
    """The figure of the Spine tests, moving its arm: (what came in, the clip's record)."""
    imported = spine_import.load_any(files.spine(tmp_path_factory.mktemp('arm')))
    return imported, record_of(imported)


@pytest.fixture
def job(arm, tmp_path):
    stage = arm[0].document['stage']
    return Job('png', tmp_path / 'out' / '兔 白', '兔 白', arm[1], 200., 700., 1., FPS,
               puppet_export.frame_size(stage, stage['height'] * 2, True))


def pngs(folder) -> list[np.ndarray]:
    return [cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED) for path in sorted(folder.iterdir())]


def film(path) -> tuple[list[np.ndarray], str]:
    """(the frames as BGRA, what ffprobe says of the stream). ffmpeg's own VP9 reader leaves the transparency out."""
    ffmpeg = studio_ffmpeg_path()
    probe = subprocess.run([str(ffmpeg), '-hide_banner', '-i', str(path)], capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=60, creationflags=NO_WINDOW).stderr
    line = next(line for line in probe.splitlines() if 'Video:' in line)
    reader = ['-c:v', 'libvpx-vp9'] if path.suffix == '.webm' else []
    raw = subprocess.run([str(ffmpeg), '-v', 'error', *reader, '-i', str(path), '-vf', 'scale=in_color_matrix=bt709', '-f', 'rawvideo',
                          '-pix_fmt', 'bgra', '-'], capture_output=True, timeout=60, creationflags=NO_WINDOW)
    assert raw.returncode == 0, raw.stderr
    return np.frombuffer(raw.stdout, np.uint8), line


def test_the_films_have_the_frames_of_the_sequence_and_their_transparency(job, tmp_path):
    shares = []
    assert puppet_export.write(job, progress=shares.append) == []
    assert [path.name for path in sorted(job.target.iterdir())][:2] == ['兔 白_0001.png', '兔 白_0002.png']
    frames = pngs(job.target)
    width, height = job.size
    assert len(frames) == round(.7 * FPS) == 21 and all(frame.shape == (height, width, 4) for frame in frames)
    assert shares == sorted(shares) and shares[-1] == 1
    assert np.abs(frames[0].astype(int) - frames[12]).mean() > 1, 'it moves'
    clear, solid = (np.mean([(frame[..., 3] == value).mean() for frame in frames]) for value in (0, 255))
    assert clear > .3 and solid > .1
    for kind, alpha_off, colour_off in (('mov', .6, 2.), ('webm', 2., 4.)):
        target = job.target.parent / f'film.{kind}'
        puppet_export.write(replace(job, kind=kind, target=target))
        raw, line = film(target)
        shown = raw.reshape(-1, height, width, 4).astype(float)
        assert len(shown) == 21 and '29.97 fps' in line and f'{width}x{height}' in line, line
        assert 'bt709,' in line, line           # the matrix, the primaries and the curve alike
        assert 'ap4h' in line if kind == 'mov' else 'vp9' in line
        wanted = np.stack(frames).astype(float)
        inside = (wanted[..., 3] == 255) & (shown[..., 3] > 250)
        worst = [np.abs(shown[..., 3] - wanted[..., 3]).mean(), np.abs(shown[..., :3] - wanted[..., :3])[inside].mean()]
        # Over white, where dark colours carried in from under the clear pixels would be seen as a rim.
        over = [picture[..., :3] * picture[..., 3:] / 255 + 255 - picture[..., 3:] for picture in (shown, wanted)]
        edge = (wanted[..., 3] > 0) & (wanted[..., 3] < 255)
        rim = (over[0] - over[1])[edge].mean()
        print(kind, line.strip(), 'alpha', round(worst[0], 3), 'colour', round(worst[1], 3), 'rim', round(rim, 2))
        assert worst[0] < alpha_off and worst[1] < colour_off and rim > -4
    assert sorted(path.name for path in job.target.parent.iterdir()) == ['film.mov', 'film.webm', '兔 白']


def test_the_clip_is_shown_from_its_own_place_at_its_own_speed(job, arm):
    fast = replace(job, source_in=100., length=200., rate=2.)
    puppet_export.write(fast)
    slow = replace(job, target=job.target.with_name('slow'), source_in=100., length=400.)
    puppet_export.write(slow)
    quick, whole = pngs(fast.target), pngs(slow.target)
    assert len(quick) == 6 and len(whole) == 12
    for n, frame in enumerate(quick):
        assert np.abs(frame.astype(int) - whole[2 * n]).mean() < .7


def test_a_spine_project_is_written_into_a_folder_of_its_own(job, arm):
    puppet_export.write(replace(job, kind='spine', size=None))
    assert {path.name for path in job.target.iterdir()} >= {'兔 白.json', '兔 白.atlas', '兔 白.png', 'images'}
    back = spine_import.load_any(job.target / '兔 白.json')
    assert {item['name'] for item in back.document['animations']} == {'clip', 'idle', 'walk'}
    assert next(item['duration_ms'] for item in back.document['animations'] if item['name'] == 'clip') == pytest.approx(700, abs=35)
    assert len(back.document['bones']) >= len(arm[0].document['bones'])


@pytest.mark.parametrize('kind', ['mov', 'webm', 'png', 'spine'])
def test_a_cancelled_or_failed_export_leaves_nothing(kind, job, monkeypatch):
    target = job.target.with_suffix(f'.{kind}') if kind in puppet_export.CODECS else job.target
    target.parent.mkdir(parents=True)
    if kind == 'mov':
        target.write_bytes(b'an older film')
    looked = []
    with pytest.raises(puppet_export.Stopped):
        puppet_export.write(replace(job, kind=kind, target=target), lambda: looked.append(1) or len(looked) > 6)
    assert [path.read_bytes() for path in target.parent.iterdir()] == ([b'an older film'] if kind == 'mov' else [])
    if kind in puppet_export.CODECS:
        monkeypatch.setitem(puppet_export.CODECS, kind, ['-c:v', 'no_such_encoder'])
        with pytest.raises(puppet_export.Failed, match='视频没有写成'):
            puppet_export.write(replace(job, kind=kind, target=target))
        assert len(list(target.parent.iterdir())) == (kind == 'mov')


def test_sizes_are_the_puppets_own_or_smaller_and_even_for_films():
    stage = {'width': 901, 'height': 1401}
    assert puppet_export.frame_size(stage, None, False) == (901, 1401)
    assert puppet_export.frame_size(stage, None, True) == (902, 1402)
    assert puppet_export.frame_size(stage, 720, True) == (464, 720)
    wide, high = puppet_export.frame_size({'width': 16384, 'height': 16384}, None, True)
    assert wide * high <= puppet_export.MAX_PIXELS and wide == high


def test_the_menu_asks_exports_and_says_where(arm, tmp_path, monkeypatch, pack):  # noqa: F811
    stills = tmp_path / 'stills'
    stills.mkdir()
    Image.new('RGBA', (160, 120), (200, 90, 40, 255)).save(stills / 'portrait.png')
    project = staged(write_movie(stills / 'film.mkv', frames=25), stills / 'portrait.png', effects={'puppet': arm[1]})
    track = next(track for track in project.video_tracks if track.id == 'V2')
    track.clips[0].timeline_out_ms, track.clips[0].source_out_ms = 600, 600
    path = save_project(project, tmp_path / 'puppet.2byteproj')
    data = studio_project.studio_data_root()
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda base=None: data)
    puppet_entry.forget_entry_visibility()
    out = tmp_path / 'out'
    (out / 'portrait').mkdir(parents=True)
    with installed(lambda _purpose: Still()), opened(path, monkeypatch) as page:
        told, asked = _notices(monkeypatch, page), []

        def answer(dialog):
            asked.append(SimpleNamespace(sizes=dialog.sizes.count(), film=dialog.words.text()))
            dialog.grab().save(str(tmp_path / 'dialog-film.png'))
            dialog.buttons['spine'].setChecked(True)
            asked[-1].spine = dialog.words.text()
            assert not dialog.sizes.isEnabled() and dialog.chosen() == ('spine', None)
            dialog.grab().save(str(tmp_path / 'dialog-spine.png'))
            dialog.buttons['png'].setChecked(True)
            return dialog.DialogCode.Accepted
        monkeypatch.setattr(puppet_export.ExportDialog, 'exec', answer)
        monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *_args, **_options: str(out))
        track = next(track for track in page.project.video_tracks if track.id == 'V2')
        before = page.project.to_dict()['video_tracks']
        _clip_action(page, monkeypatch, track, track.clips[0], '导出木偶…').trigger()
        _wait(lambda: told)
        assert told[0]['heading'] == '木偶已导出' and str(out / 'portrait 2') in told[0]['detail'] and not _busy_dialogs(page)
        assert '许可证' in asked[0].spine and '0.6 秒' in asked[0].film and '25 帧' in asked[0].film
        frames = pngs(out / 'portrait 2')
        stage = arm[0].document['stage']
        assert len(frames) == 15 and frames[0].shape == (stage['height'], stage['width'], 4)
        assert page.project.to_dict()['video_tracks'] == before and page.undo_stack.count() == 0
        # Cancelled in its window: nothing more than was there.
        monkeypatch.setattr(puppet_export, '_LOOK_MS', 5)
        _clip_action(page, monkeypatch, track, track.clips[0], '导出木偶…').trigger()
        page.findChildren(puppet_export._Exporting)[-1].progress.cancel()
        _wait(lambda: page.save_state.text() == '已取消导出')
        assert sorted(path.name for path in out.iterdir()) == ['portrait', 'portrait 2'] and len(told) == 1
