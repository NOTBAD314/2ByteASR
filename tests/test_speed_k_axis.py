"""Manual K boundaries are editorial times, independent of acoustic word timing."""
from copy import deepcopy

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.exports import studio_subtitle_export as export
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.subtitle_rules import karaoke_timing as kt
from twobyteasr.timeline.caption_source_receipts import initialize_recognition_receipts
from twobyteasr.timeline.clip_speed import clip_speed_command, clip_timing_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command


@pytest.fixture
def timeline(tmp_path, request):
    app = QApplication.instance() or QApplication([])
    stack = QUndoStack()
    start = getattr(request, 'param', 2400)
    cue = StudioCue('line', start, start + 1000, '甲乙', evidence_refs=['src'])
    p = SubtitleProject(StudioMedia(str(tmp_path/'offline.mp4'), duration_ms=6000,
                                   width=320, height=180), cues=[cue])
    p.validate()
    p.media_pool[0].video_metadata.update(has_video=True, width=320, height=180, fps=25)
    p.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=48000, channels=2)
    p.asr_evidence['src'] = dict(start_ms=start, end_ms=start+1000, primary_source='moss', moss_text=cue.text)
    initialize_recognition_receipts(p, deepcopy(p))
    p.render_settings['_cue_domain'] = 'timeline'
    words = [dict(text=char, char_start=i, char_end=i+1, start_ms=start+i*500,
                  end_ms=start+500+i*500, evidence_ref='src') for i,char in enumerate(cue.text)]
    receipt = p.studio_state['caption_timeline']['instances']['line']
    receipt.update(text=cue.text, words=words, word_alignment='exact_token_text',
                   word_base_words=deepcopy(words), word_base_interval=[start,start+1000],
                   word_base_alignment='exact_token_text', word_clock_offset_ms=0)
    for tick in (2000,4000):
        owner = next(c for c in p.video_tracks[0].clips if c.timeline_in_ms < tick < c.timeline_out_ms)
        stack.push(clip_edit_command(p,'V1','split',clip_id=owner.id,time_ms=tick))
    p.cues[0].transform['karaoke'] = kt.make_timing('甲乙',1000,'char',[(0,1),(1,2)],[0,500,1000],'words')
    yield p, stack, p.video_tracks[0].clips[1].id
    stack.clear()
    assert app is QApplication.instance()


def evidence(p):
    row = p.studio_state['caption_timeline']
    return deepcopy((p.asr_evidence, row['source_archive'], row['instances']['line'].get('source_spans')))


def test_duration_changed_replay(timeline,tmp_path):
    p, stack, key = timeline
    original = evidence(p)
    stack.push(clip_timing_command(p,[('V1',key)],rate=2))
    restored = load_project(save_project(p,tmp_path/'replay.2byteproj'))
    cue = restored.cues[0]
    words,_ = cue_words(restored,cue)
    print('range',cue.start_ms,cue.end_ms,'word',words[0].end_ms,'K',kt.timing_of(cue)['marks'],kt.status(cue))
    assert (cue.start_ms,cue.end_ms,words[0].end_ms)==(2200,2700,2450)
    assert evidence(restored)==original
    assert kt.status(cue)=='ok'
    assert kt.timing_of(cue)['marks']==[0,250,500]
    opts = export.SubtitleExportOptions(frozenset({'ass'}),'combined',karaoke_tag='kf')
    contents = export.export_subtitle_artifacts(restored,tmp_path,'replay',opts)[0].path.read_text('utf8')
    line = next(r for r in contents.splitlines() if r.startswith('Dialogue:'))
    assert kt.ass_karaoke_units(line.split(',',9)[-1])==[('kf',25,'甲'),('kf',25,'乙')]


def manual(p, marks):
    timing = p.cues[0].transform['karaoke']
    timing.update(source='manual', marks=marks, extra={'keep': True})
    return deepcopy(timing)


@pytest.mark.parametrize('legacy', [True, False])
@pytest.mark.parametrize('drag', [True, False])
def test_editorial_round_trip(timeline, tmp_path, legacy, drag):
    p, stack, key = timeline
    original = manual(p, [63, 371, 947])
    archive = evidence(p)

    def speed(project, rate):
        if legacy:
            return clip_speed_command(project, 'V1', key, rate)
        return clip_timing_command(project, [('V1', key)], rate=rate)

    stack.push(speed(p, 8))
    compressed = dict(original, marks=[8, 46, 118], duration_ms=125)
    assert kt.timing_of(p.cues[0]) == compressed
    stack.undo()
    assert kt.timing_of(p.cues[0]) == original
    stack.redo()
    assert kt.timing_of(p.cues[0]) == compressed
    restored = load_project(save_project(p, tmp_path/'axis.2byteproj'))
    if drag:
        restored.cues[0].transform['karaoke']['marks'][1] = 48
        original['marks'][1] = 384
    stack.push(speed(restored, 1))
    assert kt.timing_of(restored.cues[0]) == original
    assert evidence(restored) == archive


@pytest.mark.parametrize('timeline,interval,marks', [
    (1800, (1800, 2400), [0, 300, 600]),
    (3600, (2800, 3600), [0, 200, 800]),
], indirect=['timeline'])
def test_cross_seam(timeline, interval, marks):
    p, stack, key = timeline
    timing = manual(p, [0, 400, 1000])
    stack.push(clip_timing_command(p, [('V1', key)], duration_ms=1000))
    cue = p.cues[0]
    assert (cue.start_ms, cue.end_ms) == interval
    assert kt.timing_of(cue) == dict(timing, marks=marks, duration_ms=interval[1]-interval[0])
    stack.push(clip_timing_command(p, [('V1', key)], rate=1))
    assert kt.timing_of(p.cues[0]) == timing


def test_split_video_reopen(timeline, tmp_path):
    p, stack, key = timeline
    timing = manual(p, [61, 375, 943])
    stack.push(clip_timing_command(p, [('V1', key)], rate=2))
    stack.push(clip_edit_command(p, 'V1', 'split', clip_id=key, time_ms=2500))
    restored = load_project(save_project(p, tmp_path/'split.2byteproj'))
    assert kt.status(restored.cues[0]) == 'ok'
    children = [('V1', clip.id) for clip in restored.video_tracks[0].clips[1:-1]]
    assert len(children) == 2
    stack.push(clip_timing_command(restored, children, rate=1))
    assert kt.timing_of(restored.cues[0]) == timing


@pytest.mark.parametrize('case', ['locked', 'text', 'duration', 'short', 'span', 'animation'])
def test_reject_atomically(timeline, case):
    p, stack, key = timeline
    cue = p.cues[0]
    timing = cue.transform['karaoke']
    if case == 'locked':
        p.studio_state['locked_cue_ids'] = [cue.id]
    elif case == 'text':
        timing['text'] = '乙甲'
    elif case == 'duration':
        timing['duration_ms'] = 1001
    elif case == 'short':
        timing['marks'][1] = 12
    elif case == 'span':
        timing['spans'] = [[0, 0], [0, 2]]
    else:
        cue.transform['caption_keys'] = [{'time_ms': 300}]
    before = deepcopy(p.to_dict())
    with pytest.raises(ValueError):
        clip_timing_command(p, [('V1', key)], rate=2)
    assert p.to_dict() == before


def test_unlinked(timeline):
    p, stack, key = timeline
    timing = manual(p, [44, 313, 985])
    stack.push(clip_timing_command(p, [('V1', key)], rate=2, follow_captions=False))
    assert kt.timing_of(p.cues[0]) == timing
    assert kt.status(p.cues[0]) == 'ok'


def test_animation_uses_measured_words_not_manual_offsets(timeline):
    from twobyteasr.caption_style.word_animation import build_word_animation
    p, stack, key = timeline
    manual(p, [0, 300, 1000])
    stack.push(clip_timing_command(p, [('V1', key)], rate=2))
    cue = p.cues[0]
    plan = build_word_animation(p, cue, effect={'word_highlight': {'type': 'word_current'}})
    assert [(s['start_ms'], s['end_ms']) for s in plan['spans']] == [(0, 250), (250, 500)]
    assert kt.timing_of(cue)['marks'] == [0, 150, 500]


def test_submillisecond_padding_survives_round_trip(timeline, tmp_path):
    p, stack, key = timeline
    timing = manual(p, [1, 500, 999])
    stack.push(clip_timing_command(p, [('V1', key)], rate=8))
    p = load_project(save_project(p, tmp_path/'padding.2byteproj'))
    stack.push(clip_timing_command(p, [('V1', key)], rate=1))
    assert kt.timing_of(p.cues[0]) == timing
