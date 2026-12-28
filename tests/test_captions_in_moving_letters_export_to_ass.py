"""A caption that is drawn letter by letter has one ASS event per letter, never its whole text in one.

The read-back looked for the whole text in one event, so one such caption stopped the whole export. It now
puts the caption together from its own pieces, and still notices when one of them is lost or wrong.
"""
import re

import pytest
from PySide6.QtGui import QPainterPath
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.effect_dsl import validate_effect
from twobyteasr.exports import studio_subtitle_export as export
from twobyteasr.exports.subtitle_export_task import SubtitleExportTask
from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.rendering import letter_motion_ass
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions

LETTERS = [('entry', kind) for kind in ('char_bounce', 'char_converge', 'char_defocus', 'char_flip', 'char_pop', 'char_rise',
                                        'char_scatter', 'char_stretch', 'char_wave', 'typewriter')]
LETTERS += [('exit', kind) for kind in ('char_drop_out', 'char_fade_out', 'char_pop_out', 'shatter_out', 'typewriter_out')]
LETTERS += [('loop', kind) for kind in ('loop_bounce', 'loop_wave')]
POP = ('entry', 'char_pop')
FAMILY = '\U0001f468\u200d\U0001f469\u200d\U0001f467'


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def project_of(*captions, duration=2000, first=500):
    """One caption after another; each is its text, or (text, motion, ...) with motions like ``POP``."""
    captions = [(row,) if isinstance(row, str) else row for row in captions]
    project = SubtitleProject(StudioMedia('', duration_ms=len(captions)*(duration+500)+first+500), cues=[
        StudioCue(f'c{i}', i*(duration+500)+first, i*(duration+500)+first+duration, row[0], speaker_id='S01')
        for i, row in enumerate(captions)])
    for cue, (_text, *motions) in zip(project.cues, captions):
        if motions:
            cue.effect_id = '+'.join(kind for _stage, kind in motions)
            project.effects[cue.effect_id] = validate_effect(
                {'entry': {'type': 'none'}, 'exit': {'type': 'none'}, **{stage: {'type': kind} for stage, kind in motions}})
    project.validate()
    ensure_independent_captions(project)
    return project


def exported(project, folder, **options):
    artifacts = export.export_subtitle_artifacts(project, folder, 'out',
                                                 export.SubtitleExportOptions(frozenset({'ass'}), **options))
    return artifacts[0].path


def by_worker(project, folder):
    """The export the app runs: its own process, without a Qt application."""
    task = SubtitleExportTask(SubtitleSnapshot.capture(project), folder, 'out', {'ass'}, (), 'combined', True,
                              export.export_subtitle_artifacts, export.export_language_layers)
    task.start()
    assert task.done.wait(60)
    assert task.error is None, f'{task.error}\n{task.details}'
    return task.artifacts[0].path


def shown_texts(path):
    return {export._ass_visible_text(line.split(',', 9)[-1])
            for line in path.read_text('utf8').splitlines() if line.startswith('Dialogue:')}


def verified(path, project):
    return export.verify_subtitle_artifact(export.SubtitleExportArtifact(path, 'ass', '', len(project.cues)), project)


@pytest.mark.parametrize('motion', LETTERS, ids=lambda motion: motion[1])
@pytest.mark.parametrize('ordinary', [(), ('我们去公园',)], ids=['alone', 'mixed'])
def test_every_letter_animation_exports(tmp_path, motion, ordinary):
    shown = shown_texts(exported(project_of(('今天 好', motion), *ordinary), tmp_path))
    assert {'今', '天', '好', *ordinary} <= shown and '今天 好' not in shown


@pytest.mark.parametrize('mixed', [False, True], ids=['alone', 'mixed'])
def test_every_letter_animation_exports_through_the_worker_process(tmp_path, mixed):
    captions = []
    for number, motion in enumerate(LETTERS):
        captions.append((f'第{number}条动画', motion))
        if mixed:
            captions.append(f'第{number}条普通字幕')
    shown = shown_texts(by_worker(project_of(*captions, duration=600), tmp_path))
    assert set('第条动画') <= shown
    assert not mixed or {f'第{number}条普通字幕' for number in range(len(LETTERS))} <= shown


@pytest.mark.parametrize('text', [
    '一二\n三四', '一\n\n二', '\n一二', '一二\n', '  前  后  ', '哈哈哈哈', r'a\N b\\ {c} \h', 'x\u2028y\r\nz', 'e\u0301 o\u3000k\u00a0!',
    '一条很长的字幕，自动换行以后每个字都还在文件里 and the English words keep their places. '*3,
    'abc \u05e9\u05dc\u05d5\u05dd def', '\u0645\u0631\u062d\u0628\u0627 \u0628\u0627\u0644\u0639\u0627\u0644\u0645',
    '好', '\U0001f1ef\U0001f1f5\U0001f44d\U0001f3fdx'])
@pytest.mark.parametrize('motion', [POP, ('loop', 'loop_breathe')], ids=lambda motion: motion[1])
def test_the_text_may_be_anything(tmp_path, text, motion):
    # A whole-line animation has one event per line, so it met the same check once a caption had two lines.
    exported(project_of((text, motion), '我们去公园'), tmp_path)


@pytest.mark.parametrize('motion', [POP, ('loop', 'loop_breathe')], ids=lambda motion: motion[1])
def test_a_joined_emoji_does_not_end_the_worker_process(tmp_path, motion):
    by_worker(project_of((f'全家 {FAMILY} 好', motion), '我们去公园'), tmp_path)


def test_letters_that_no_frame_shows_do_not_stop_the_export(tmp_path):
    # In 80 ms the last letter is typed and taken away again between two frames.
    text = '今天天气很好'
    path = exported(project_of((text, ('entry', 'typewriter'), ('exit', 'typewriter_out')), '我们去公园',
                               duration=80, first=1013), tmp_path)
    assert set(text) <= shown_texts(path)
    unseen = [line for line in path.read_text('utf8').splitlines() if line.endswith('}好')]
    assert unseen and all(r'\alpha&HFF&' in line for line in unseen)


# What a broken compiler could do to the events of one letter.
def without_events(lines, at, end):
    return lines[:at+1]+lines[end:]


def without_a_trace(lines, at, end):
    return lines[:at]+lines[end:]


def with_empty_events(lines, at, end):
    return lines[:at+1]+[re.sub(r'}[^{}]+$', '}', line) for line in lines[at+1:end]]+lines[end:]


def with_another_letter(lines, at, end):
    return lines[:at+1]+[re.sub(r'}[^{}]+$', '}错', line) for line in lines[at+1:end]]+lines[end:]


def with_another_letter_for_a_moment(lines, at, end):
    return lines[:at+1]+[re.sub(r'}[^{}]+$', '}错', lines[at+1])]+lines[at+2:]


def spoiled(lines, number, spoil):
    places = [i for i, line in enumerate(lines) if line.startswith(letter_motion_ass.PIECE_MARK)]
    at = places[number]
    end = next((i for i in range(at+1, len(lines)) if not lines[i].startswith('Dialogue:')), len(lines))
    assert end > at+1
    return spoil(lines, at, end)


@pytest.mark.parametrize('spoil', [without_events, without_a_trace, with_empty_events, with_another_letter,
                                   with_another_letter_for_a_moment])
@pytest.mark.parametrize('number', [0, 1, -1])
@pytest.mark.parametrize('text,other', [('今天很好', '我们去公园'), ('今天很好', '今天很好'), ('哈哈哈哈', '哈'), ('一二\n三四', '一二\n三四')])
def test_a_lost_or_wrong_letter_still_stops_the_export(tmp_path, monkeypatch, spoil, number, text, other):
    project = project_of((text, POP), other)
    target = tmp_path/'out.ass'
    target.write_text('earlier export', 'utf8')
    compiled = letter_motion_ass.compile_letter_events
    monkeypatch.setattr(letter_motion_ass, 'compile_letter_events',
                        lambda *args: spoiled(compiled(*args), number, spoil))
    with pytest.raises(export.SubtitleVerificationError) as caught:
        exported(project, tmp_path)
    assert caught.value.verification.first_mismatch['cue_id'] == 'c0'
    assert target.read_text('utf8') == 'earlier export'
    monkeypatch.undo()
    exported(project, tmp_path)


def test_the_letters_of_one_caption_prove_nothing_about_another(tmp_path):
    project = project_of(('今天很好', POP), '好', ('很好', POP))
    path = exported(project, tmp_path)
    content = path.read_text('utf8')
    assert verified(path, project).valid
    lines = content.splitlines(keepends=True)

    def block(cue_id):
        at = lines.index(f'; CollisionCue={cue_id}\n')
        return at, next((i for i in range(at+1, len(lines)) if lines[i].startswith('; CollisionCue=')), len(lines))

    at, end = block('c1')               # the ordinary caption 好 is gone, two others still show that letter
    path.write_text(''.join(lines[:at]+lines[end:]), 'utf8')
    assert verified(path, project).first_mismatch['cue_id'] == 'c1'
    at, end = block('c2')               # one caption in letters is gone, another one holds its letters
    path.write_text(''.join(lines[:at]+lines[end:]), 'utf8')
    assert verified(path, project).first_mismatch['cue_id'] == 'c2'


def outline(caption, start, end):
    from twobyteasr.caption_style.glyph_sheet import joined_emoji
    if not joined_emoji(caption.text[start:end]):
        return None
    path = QPainterPath()
    path.addRect(0, -700, 900, 700)
    return path


def test_an_emoji_drawn_as_an_outline_counts_and_its_loss_is_noticed(tmp_path, monkeypatch):
    # Where the emoji font has outlines (Windows) a family is a drawing, and its event has no text.
    from twobyteasr.caption_style import glyph_sheet
    monkeypatch.setattr(glyph_sheet, 'emoji_outline', outline)
    project = project_of((f'全家{FAMILY}好', POP), '我们去公园')
    path = exported(project, tmp_path)
    content = path.read_text('utf8')
    assert r'{\p4}m ' in content and FAMILY not in content
    path.write_text(''.join(line for line in content.splitlines(keepends=True) if r'{\p4}m ' not in line), 'utf8')
    assert verified(path, project).first_mismatch['cue_id'] == 'c0'


def test_an_outline_never_stands_for_a_letter(tmp_path, monkeypatch):
    from twobyteasr.caption_style import glyph_sheet
    monkeypatch.setattr(glyph_sheet, 'emoji_outline', lambda caption, start, end: (
        outline(type('Family', (), {'text': FAMILY}), 0, len(FAMILY)) if caption.text[start:end] == '好' else None))
    with pytest.raises(export.SubtitleVerificationError):
        exported(project_of(('今天很好', POP), '我们去公园'), tmp_path)
