"""字幕体检: what is reported, what is not, and that a repair leaves nothing to report."""
import os
from dataclasses import replace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style import caption_check as engine
from twobyteasr.projects.studio_project import (MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle,
                                                VideoClip, VideoTrack)

TWO = {'bilingual': {'mode': 'bilingual'}}


@pytest.fixture(scope='module', autouse=True)
def app():
    from twobyteasr.design.font_warmup import register_bundled_fonts
    app = QApplication.instance() or QApplication([])
    register_bundled_fonts()
    yield app


class Picture:
    """A film of one picture: a colour, or the left half white and the right half black."""

    def __init__(self, project, colour):
        size = project.media.width, project.media.height
        scale = min(1., engine.WIDTH/max(size))
        self.width, self.height = (round(n*scale) for n in size)
        self.colour, self.asked = colour, 0

    def at(self, ms):
        self.asked += 1
        if not self.colour:
            return None
        image = QImage(self.width, self.height, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor('black' if self.colour == 'half' else self.colour))
        if self.colour == 'half':
            with QPainter(image) as painter:
                painter.fillRect(0, 0, self.width//2, self.height, QColor('white'))
        return image

    def close(self):
        pass


def cue(text='今天天氣真好我們去海邊', name='a', start=0, end=2000, **values):
    return StudioCue(name, start, end, text, 'A', **values)


def film(*cues, size=(1920, 1080), state=None, translations=None, domain='timeline', **style):
    project = SubtitleProject(
        media=StudioMedia('synthetic.mp4', duration_ms=60000, width=size[0], height=size[1]),
        styles=[SubtitleStyle('default', 'Ink', **{'font_family': 'Source Han Sans SC', 'font_size': 64, 'shadow': 0,
                                                   'outline_width': 3, **style})],
        speakers=[StudioSpeaker('A')], cues=list(cues), studio_state=state or {},
        render_settings={'play_res_x': size[0], 'play_res_y': size[1], **({'_cue_domain': domain} if domain else {})},
        generation_metadata={'translations': translations} if translations else {})
    project.validate()
    return project


def check(project, colour='black', **values):
    return engine.check(project, film=Picture(project, colour), **values)


def at(**values):
    return {'language_layers': {'original': values}}


def mended(project, report):
    for problem in report.problems:
        fix = problem.fix
        n = next(n for n, c in enumerate(project.cues) if c.id == problem.id)
        old = project.cues[n]
        project.cues[n] = replace(old, text=old.text if fix.text is None else fix.text,
                                  appearance_override=old.appearance_override if fix.appearance is None else fix.appearance,
                                  transform=old.transform if fix.transform is None else fix.transform)
        if fix.translation is not None:
            project.generation_metadata['translations'][problem.id] = fix.translation
    return project


@pytest.mark.parametrize('style, colour', [
    ({}, 'white'),                                                       # white letters, black outline
    ({'outline_width': 1.5}, 'white'),
    ({'outline_width': 0}, 'black'),
    ({'outline_width': 0}, '#808080'),
    ({'outline_width': 0, 'shadow': 3}, 'white'),
    ({'primary_color': '#FF99CC', 'outline_color': '#FFFFFF'}, 'white'),
    ({'outline_width': 0, 'border_style': 3, 'back_color': '#000000'}, 'white'),       # its own plate behind it
])
def test_a_caption_that_can_be_read_is_not_reported(style, colour):
    report = check(film(cue(), **style), colour)
    assert (report.total, report.checked, report.unseen, report.problems) == (1, 1, 0, [])


@pytest.mark.parametrize('style, colour, label', [
    ({'outline_width': 0}, 'white', '加上描边'),
    ({'outline_width': 0}, 'half', '加上描边'),                           # half of it is lost: still not readable
    ({'outline_width': 0}, '#D8D8D8', '加上描边'),
    ({'outline_width': 0, 'primary_color': '#FFFF66'}, 'white', '加上描边'),
    ({'outline_color': '#FFFFFF'}, 'white', '换描边颜色'),
    ({'primary_color': '#101040'}, 'black', '换描边颜色'),
])
def test_letters_the_picture_swallows(style, colour, label):
    project = film(cue(), **style)
    report = check(project, colour)
    problem, = report.problems
    assert problem.kinds == ['dim'] and problem.reasons == ['字和背景的颜色太接近']
    assert problem.fix.labels == [label] and problem.fix.transform is None and problem.fix.text is None
    assert QImage.fromData(problem.picture).width() == 256
    assert not check(mended(project, report), colour).problems


@pytest.mark.parametrize('values, reason, label', [
    ({'position_y': 1110.}, '下边超出画面', '移回画面里'),
    ({'position_y': 10.}, '上边超出画面', '移回画面里'),
    ({'position_x': 1900.}, '右边超出画面', '移回画面里'),
    ({'position_x': 20.}, '左边超出画面', '移回画面里'),
    ({'font_size': 420.}, '太长，画面里放不下', '缩小到放得下'),
])
def test_a_caption_outside_the_picture(values, reason, label):
    project = film(cue(transform=at(**values)))
    report = check(project)
    problem, = report.problems
    assert problem.kinds == ['out'] and problem.reasons == [reason] and problem.fix.labels == [label]
    assert not check(mended(project, report)).problems


def test_an_upright_film_is_measured_by_its_own_size():
    assert not check(film(cue('今天天氣真好'), size=(1080, 1920))).problems
    low = film(cue('今天天氣真好', transform=at(position_y=1960.)), size=(1080, 1920))
    report = check(low)
    assert report.problems[0].reasons == ['下边超出画面'] and not check(mended(low, report)).problems


def test_a_moving_caption_is_reported_and_left_to_the_user():
    path = [[0, 1300., 'linear'], [2000, 1300., 'linear']]
    problem, = check(film(cue(transform=at(keyframes={'position_y': path})))).problems
    assert problem.kinds == ['out'] and problem.fix is None


def test_characters_no_font_has():
    project = film(cue('你好\U0010fffd嗎'), cue('走吧\u200b', 'b', 3000, 5000), cue('\U0010fffd', 'c', 6000, 8000))
    report = check(project)
    first, last = report.problems
    assert (first.id, first.kinds, first.unknown, first.fix.text) == ('a', ['missing'], '\U0010fffd', '你好嗎')
    assert last.id == 'c' and last.fix is None                           # nothing would be left of it


def test_every_fault_is_mended_or_none():
    project = film(cue('你好\U0010fffd我們走吧', transform=at(position_y=1100.)), outline_width=0)
    report = check(project, 'white')
    problem, = report.problems
    assert problem.kinds == ['missing', 'out', 'dim'] and problem.fix.labels == ['删掉这个字', '移回画面里', '加上描边']
    assert not check(mended(project, report), 'white').problems
    alone = film(cue('\U0010fffd', transform=at(position_y=1130.)))
    assert check(alone).problems[0].fix is None


def test_the_repair_goes_to_the_line_that_needs_it():
    project = film(cue(appearance_override={'outline_width': 4, 'translation': {'style': {'outline_width': 0}}}),
                   state=TWO, translations={'a': 'What a lovely day'})
    report = check(project, 'white')
    fix = report.problems[0].fix
    assert fix.appearance['outline_width'] == 4 and fix.appearance['translation']['style']['outline_width'] > 0
    assert not check(mended(project, report), 'white').problems
    project = film(cue(), state=TWO, translations={'a': 'What \U0010fffda day'})
    fix = check(project).problems[0].fix
    assert fix.text is None and fix.translation == 'What a day'


def test_the_older_caption_clock_is_read_too():
    report = check(film(cue(transform=at(position_y=1110.)), domain=''))
    assert report.checked == 1 and report.problems[0].id == 'a' and report.problems[0].fix


def test_stopping_keeps_what_was_seen_and_no_picture_is_said():
    project = film(*(cue(name=f'c{n}', start=n*2000, end=n*2000 + 1500) for n in range(9)), outline_width=0)
    seen = []
    report = check(project, 'white', cancelled=lambda: len(seen) >= 4, progress=lambda *row: seen.append(row))
    assert (report.total, report.checked, len(report.problems)) == (9, 4, 4) and seen[-1] == (4, 9, 4)
    report = check(project, '')
    assert (report.checked, report.unseen, report.problems) == (9, 9, [])


def test_the_picture_comes_from_the_film(tmp_path):
    """Every clip carries the empty effect keys; only a real effect needs the slower painter."""
    av = pytest.importorskip('av')
    import numpy as np
    path = tmp_path / 'film.mp4'
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('mpeg4', rate=10)
        stream.width, stream.height, stream.pix_fmt = 320, 180, 'yuv420p'
        for n in range(60):
            for packet in stream.encode(av.VideoFrame.from_ndarray(
                    np.full((180, 320, 3), 255 if n < 30 else 0, np.uint8), format='rgb24')):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    project = film(cue(end=1000), cue(name='b', start=4000, end=5000), cue(name='c', start=8000, end=9000), outline_width=0)
    project.media.path = str(path)
    project.media_pool = [MediaAsset('m', str(path), video_metadata={'width': 320, 'height': 180, 'has_video': True})]
    project.video_tracks = [VideoTrack('V1', 'V1', clips=[VideoClip('k', 'm', 0, 6000, 0, 6000)])]
    project.validate()
    whole = []
    reader = engine.Film(project, 960, 540)
    reader._whole = lambda ms: whole.append(ms)
    report = engine.check(project, film=reader)
    assert [p.id for p in report.problems] == ['a'] and report.unseen == 1 and not whole
