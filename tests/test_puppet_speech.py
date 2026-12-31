"""A puppet that speaks with the subtitles: ``puppet/speech_motion.py`` on a small project with a voice, and the
section 「跟着说话」 of the card (``studio/puppet_speech.py``) on a page."""
from __future__ import annotations

import os
from fractions import Fraction

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.layer_parity import FPS, SIZE, pattern  # noqa: E402
from tests.puppet_fakes import quiet_hooks  # noqa: E402,F401
from tests.studio_layers import planted, opened, select  # noqa: E402
from tests.test_puppet_engine_parity import pack  # noqa: E402,F401
from tests.test_puppet_project import _png, data_root  # noqa: E402,F401
from tests.test_w2e_object_mask_and_tracking import await_gui  # noqa: E402
from twobyteasr.puppet import rig, speech_motion, store  # noqa: E402
from twobyteasr.puppet.clip_binding import KEY, binding  # noqa: E402
from twobyteasr.puppet.document import new_document, validate  # noqa: E402
from twobyteasr.timeline.video_keyframes import sample  # noqa: E402

RATE = 16000
LASTS = 5000
# (speaker, text, when it is heard, how loud). 「啊」 alone, a pause, a sentence, a pause, somebody else.
SAID = (('S00', '啊', [(600, 1000)], .8), ('S00', '木偶说话了', [(1800, 2000), (2000, 2200), (2200, 2400), (2400, 2600), (2600, 2800)], .5),
        ('S01', '我是别人', [(3600, 3800), (3800, 4000), (4000, 4200), (4200, 4400)], .6))


def voice():
    """A hum where somebody speaks, silence elsewhere."""
    t = np.arange(LASTS * RATE // 1000) / RATE
    loud = np.zeros_like(t)
    for _speaker, _text, times, level in SAID:
        loud[(t >= times[0][0] / 1000) & (t < times[-1][1] / 1000)] = level
    return (np.sin(2 * np.pi * 180 * t) * loud * 32000).astype(np.int16)


def talking_film(path):
    import av
    with av.open(str(path), 'w') as output:
        video = output.add_stream('ffv1', rate=FPS)
        first = pattern(0)
        video.width, video.height, video.pix_fmt = first.shape[1], first.shape[0], 'bgr0'
        sound = output.add_stream('pcm_s16le', rate=RATE, layout='mono')
        for index in range(LASTS * FPS // 1000):
            output.mux(video.encode(av.VideoFrame.from_ndarray(first, format='rgb24')))
        frame = av.AudioFrame.from_ndarray(voice()[None], format='s16', layout='mono')
        frame.sample_rate, frame.pts, frame.time_base = RATE, 0, Fraction(1, RATE)
        output.mux(sound.encode(frame))
        output.mux(video.encode())
        output.mux(sound.encode())
    return path


def project_of(tmp_path, **clip):
    """The film on V1, its subtitles with the time of every character, and the puppet's clip above it."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, VideoTrack
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.timeline.studio_media_pool import add_video_clip
    film = talking_film(tmp_path / 'film.mkv')
    cues, evidence = [], {}
    for index, (speaker, text, times, _level) in enumerate(SAID):
        evidence[f'e{index}'] = {'text': text, 'words': [{'text': char, 'start_ms': start, 'end_ms': end}
                                                        for char, (start, end) in zip(text, times)]}
        cues.append(StudioCue(f'c{index}', times[0][0], times[-1][1], text, speaker_id=speaker, evidence_refs=[f'e{index}']))
    project = SubtitleProject(media=StudioMedia(str(film), film.name, LASTS, 'voice', width=SIZE[0], height=SIZE[1]), cues=cues,
                              speakers=[StudioSpeaker('S00', '兔白'), StudioSpeaker('S01', '旁白')], asr_evidence=evidence)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    project.media_pool[0].audio_metadata.update(has_audio=True)
    ensure_independent_captions(project)
    project.video_tracks.append(VideoTrack('V2', 'V2', [], z_index=1))
    add_video_clip(project, 'V2', project.media_pool[0].asset_id, timeline_in_ms=0, audio_enabled=False)
    above = project.video_tracks[1].clips[0]
    for name, value in clip.items():
        setattr(above, name, value)
    project.validate()
    return project


def parameter(name, low, default=0.):
    return {'id': name, 'name': name, 'min': low, 'max': 1., 'default': default, 'group': '', 'auto': None}


def character():
    """A document with the agreed parameters, the mouth's opening something that can be seen."""
    document = new_document(puppet_id='pup-1', name='兔白', width=64, height=48, texture_sha=store.put_texture(_png('speech')))
    return validate(dict(document, parameters=[parameter('mouth_open', 0.), parameter('mouth_form', -1.), parameter('head_y', -1.),
                                               parameter('head_tilt', -1.), parameter('body_x', -1.)]))


def picture():
    document = new_document(puppet_id='pup-1', name='照片', width=64, height=48, texture_sha=store.put_texture(_png('photo')))
    return rig.add_pin(document, 'bend', (30, 20), name='头')[0]


def spoken(record, channel, ms):
    return sample(record['keys'][channel], ms, None)


def test_shapes_of_a_mouth():
    """Wide for 啊, flat for i, round for u and o; b, p and m begin closed; kana and Latin letters by their vowels."""
    shapes = speech_motion.mouth_shapes
    (a, _form, shut), = shapes('啊')
    assert a == 1 and not shut
    (narrow, flat, _), (mouth, round_, _) = shapes('你路')
    assert narrow < .5 and flat > .8 and mouth < .5 and round_ < -.8
    assert shapes('妈')[0][2] and shapes('八')[0][2] and not shapes('他')[0][2]
    assert len(shapes('きゃー、ハロー')) == 5 and shapes('ま') == [(1., .1, True)]
    assert len(shapes('hello')) == 2 and shapes('，。？ ') == []


def test_the_mouth_opens_on_a_word_and_closes_in_the_pause(tmp_path):
    project = project_of(tmp_path)
    clip, document = project.video_tracks[1].clips[0], character()
    others = {'param:eye_open': [[0, 1., 'linear'], [3000, 0., 'linear']], 'param:mouth_open': [[700, .123, 'linear']]}
    record = {'id': 'pup-1', 'doc': store.put_document(document), 'fps': 25., 'keys': others}
    made = speech_motion.bind(project, clip, document, record, 'S00', {'strength': .6})
    assert made['speech']['channels'] == ['param:body_x', 'param:head_tilt', 'param:head_y', 'param:mouth_form', 'param:mouth_open']
    assert made['keys']['param:eye_open'] == others['param:eye_open']          # nobody else's channel
    assert record['keys'] == others and 'speech' not in record                  # and what it was given is as it was
    assert spoken(made, 'param:mouth_open', 780) > .7                           # 「啊」
    for pause in (300, 1300, 1600, 3100):
        assert spoken(made, 'param:mouth_open', pause) == 0, pause
    assert max(spoken(made, 'param:mouth_open', ms) for ms in range(3500, 4500, 10)) == 0       # the other speaker
    assert 0 < max(spoken(made, 'param:mouth_open', ms) for ms in range(1800, 2000, 10)) < spoken(made, 'param:mouth_open', 780)
    rows = made['keys']['param:mouth_open']
    assert all(b[0] - a[0] >= 80 for a, b in zip(rows, rows[1:]) if a[1] != b[1])               # no flicker
    tops = [ms for ms, value, _curve in made['keys']['param:head_y'] if value > 0]
    assert tops and all(b - a >= 600 for a, b in zip(tops, tops[1:]))
    assert speech_motion.bind(project, clip, document, record, 'S00', {'strength': .6}) == made  # the same again

    both = speech_motion.bind(project, clip, document, made, '')                # everybody, in place of it
    assert spoken(both, 'param:mouth_open', 4100) > .1 or spoken(both, 'param:mouth_open', 4050) > .1
    without_head = speech_motion.bind(project, clip, document, made, 'S00', {'head': False})
    assert 'param:head_y' not in without_head['keys'] and 'param:mouth_open' in without_head['keys']
    cleared = speech_motion.without_speech(made, clip)
    assert cleared == {**{name: value for name, value in record.items() if name != 'keys'},
                       'keys': {'param:eye_open': others['param:eye_open']}}


def test_a_clip_that_was_moved_cut_and_slowed(tmp_path):
    """Keys stand in the clip's source time; it tells when the subtitles are others, and is not fooled by a cut."""
    project = project_of(tmp_path, timeline_in_ms=500, timeline_out_ms=4500, source_in_ms=1000, source_out_ms=3000, playback_rate=.5)
    clip, document = project.video_tracks[1].clips[0], character()
    record = {'id': 'pup-1', 'doc': store.put_document(document), 'keys': {'param:mouth_open': [[100, .5, 'linear']]}}
    made = speech_motion.bind(project, clip, document, record, 'S00')
    assert spoken(made, 'param:mouth_open', 1000 + (780 - 500) / 2) > .7
    assert spoken(made, 'param:mouth_open', 1000 + (1300 - 500) / 2) == 0
    assert [100, .5, 'linear'] in made['keys']['param:mouth_open']             # before the clip begins: not the clip's
    assert all(1000 <= row[0] <= 3000 for row in made['keys']['param:head_y'])
    assert not speech_motion.changed(project, clip, made) and not speech_motion.changed(project, clip, record)
    clip.source_out_ms, clip.timeline_out_ms = 2000, 2500
    assert not speech_motion.changed(project, clip, made)                       # only shorter
    project.cues[0].text = '哦'
    assert speech_motion.changed(project, clip, made)
    with pytest.raises(speech_motion.SpeechError) as none:
        speech_motion.bind(project, clip, document, record, 'S01')
    assert none.value.code == 'no_words'


def test_words_without_times_go_by_the_voice(tmp_path):
    project = project_of(tmp_path)
    project.asr_evidence.clear()
    for receipt in project.studio_state['caption_timeline']['instances'].values():
        receipt.update(words=[], word_alignment='missing_word_timestamps', evidence_refs=[])
    for cue in project.cues:
        cue.evidence_refs, cue.end_ms = [], cue.end_ms + 600                    # it stays on after the voice
    clip, document = project.video_tracks[1].clips[0], character()
    record = {'id': 'pup-1', 'doc': store.put_document(document)}
    assert not any(word.timed for word in speech_motion.snapshot(project, clip).words)
    made = speech_motion.bind(project, clip, document, record)
    assert max(spoken(made, 'param:mouth_open', ms) for ms in range(600, 1000, 10)) > .5
    for pause in (300, 1300, 3100, 4800):
        assert spoken(made, 'param:mouth_open', pause) == 0, pause


def test_a_single_picture_hops_and_the_users_own_keys_stay(tmp_path):
    project = project_of(tmp_path)
    clip, document = project.video_tracks[1].clips[0], picture()
    record = {'id': 'pup-1', 'doc': store.put_document(document)}
    (head, name), = speech_motion.head_parts(document)
    assert name == '头'
    made = speech_motion.bind(project, clip, document, record, 'S00', {'head_part': head})
    assert set(made['keys']) == {'root.y', 'root.scale', f'{head}.rotation'}
    assert min(row[1] for row in made['keys']['root.y']) < 0 and max(row[1] for row in made['keys']['root.scale']) > 1
    own = {'root.y': [[0, 0, 'linear'], [4000, 200, 'linear']]}
    kept = speech_motion.bind(project, clip, document, dict(record, keys=own), 'S00', {'head': False})
    assert kept['keys']['root.y'] == own['root.y'] and 'root.scale' in kept['keys']


# ---------------------------------------------------------------- on the card

class Card:
    def __init__(self, page):
        from twobyteasr.studio import puppet_session
        self.page, self.session = page, puppet_session.of(page)


@pytest.fixture
def page(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project_controller import save_project
    project = project_of(tmp_path)
    clip = project.video_tracks[1].clips[0]
    clip.effects = {KEY: {'id': 'pup-1', 'doc': store.put_document(character()), 'fps': 25.}}
    with opened(save_project(project, tmp_path / 'speech.2byteproj'), monkeypatch) as page:
        page.said = []
        monkeypatch.setattr(page, '_show_studio_hint', page.said.append)
        track = page.project.video_tracks[1]
        select(page, track, track.clips[0])
        yield page


def test_the_section_writes_one_undo_step_and_sees_changed_subtitles(page):
    from twobyteasr.studio import puppet_speech
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    section = puppet_speech.section(Card(page))
    stack, steps = page.undo_stack, page.undo_stack.index()

    def record():
        return binding(page.project.video_tracks[1].clips[0].effects)
    assert section.make.isEnabled() and not section.clear.isEnabled() and section.warning.isHidden()
    assert [action.text() for action in section.speaker_menu().actions()] == ['所有人', '兔白（2）', '旁白（1）']
    section._take('S00')
    section._choose(body=False)
    section.make.click()
    assert not section.make.isEnabled()                         # one at a time
    await_gui(lambda: 'speech' in record(), lambda: page.said, seconds=30)
    assert stack.index() == steps + 1 and stack.undoText() == '木偶跟着说话' and page.said == []
    assert record()['speech']['speaker'] == 'S00' and 'param:body_x' not in record()['keys']
    assert spoken(record(), 'param:mouth_open', 780) > .7
    await_gui(lambda: section.make.isEnabled() and section.clear.isEnabled(), seconds=5)
    assert section.make.words == '重新生成' and section.warning.isHidden()

    cue = page.project.cues[0]
    stack.push(SetCueFieldsCommand(page.project, cue.id, {'text': '哦哦'}, '改字'))
    await_gui(lambda: not section.warning.isHidden(), seconds=5)
    stack.undo()
    await_gui(lambda: section.warning.isHidden(), seconds=5)
    section.clear.click()
    assert 'speech' not in record() and 'keys' not in record() and section.speaker == ''
    stack.undo()
    await_gui(lambda: section.speaker == 'S00', seconds=5)
    assert not section.settings['body']
    stack.undo()
    await_gui(lambda: section.make.words == '生成', seconds=5)
    assert 'speech' not in record()


def test_one_switch_turns_it_on_and_off_and_remembers_how(page):
    from twobyteasr.studio import puppet_session, puppet_speech
    session, stack = puppet_session.of(page), page.undo_stack
    steps, told = stack.index(), []
    session.changed.connect(lambda: told.append(puppet_speech.busy(page)))
    assert puppet_speech.spoken(session) is None and puppet_speech.chosen(session) == ('', speech_motion.DEFAULTS)
    assert puppet_speech.toggle(page) and puppet_speech.busy(page) and told[-1]
    assert not puppet_speech.toggle(page)                       # one at a time
    await_gui(lambda: puppet_speech.spoken(session) is not None, lambda: page.said, seconds=30)
    assert stack.index() == steps + 1 and not puppet_speech.busy(page) and not told[-1]
    assert puppet_speech.toggle(page) and puppet_speech.spoken(session) is None
    assert stack.index() == steps + 2 and 'keys' not in session.record()
    assert puppet_speech.generate(session, 'S00', {**speech_motion.DEFAULTS, 'strength': .9})
    await_gui(lambda: puppet_speech.spoken(session) is not None, lambda: page.said, seconds=30)
    assert puppet_speech.toggle(page) and puppet_speech.spoken(session) is None
    assert puppet_speech.chosen(session) == ('S00', {**speech_motion.DEFAULTS, 'strength': .9})
    assert puppet_speech.toggle(page)
    await_gui(lambda: puppet_speech.spoken(session) is not None, lambda: page.said, seconds=30)
    assert puppet_speech.spoken(session)['speaker'] == 'S00' and puppet_speech.spoken(session)['settings']['strength'] == .9


def test_a_clip_moved_meanwhile_is_not_written_to(page, monkeypatch):
    import threading
    from twobyteasr.studio import puppet_speech
    section, go = puppet_speech.section(Card(page)), threading.Event()
    real = speech_motion.loudness
    monkeypatch.setattr(speech_motion, 'loudness', lambda heard, cancelled=None: go.wait(20) and real(heard, cancelled))
    section.generate()
    page.project.video_tracks[1].clips[0].timeline_out_ms -= 40
    go.set()
    await_gui(lambda: page.said, seconds=20)
    assert page.said == ['片段在这期间改动过，请再生成一次']
    assert 'speech' not in binding(page.project.video_tracks[1].clips[0].effects)
    planted(page)


# ---------------------------------------------------------------- the picture, drawn by the real engine

def test_a_character_has_one_line_of_it(page):
    """A switch; what is chosen while she speaks is made at once, and a dot says when the subtitles are others."""
    from twobyteasr.studio import puppet_speech
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    card, stack = page.puppet_card, page.undo_stack
    await_gui(lambda: card.ready and card.stage.ready, seconds=20)
    line, steps = card.stage.speech, stack.index()

    def speech():
        return binding(page.project.video_tracks[1].clips[0].effects).get('speech')
    assert not line.switch.isChecked() and line.who.words == '所有人' and not line.make.isEnabled()
    line.switch.click()
    assert line.switch.isChecked() and not line.switch.isEnabled()
    await_gui(lambda: speech() is not None and line.switch.isEnabled(), lambda: page.said, seconds=30)
    assert stack.index() == steps + 1 and line.switch.isChecked() and not line.make.dot
    [small, _middle, large, *_rest] = line.strength_menu().actions()
    large.trigger()
    line._take('S00')                                           # while the one before is being made
    await_gui(lambda: speech()['speaker'] == 'S00' and not puppet_speech.busy(page), lambda: page.said, seconds=30)
    assert speech()['settings']['strength'] == puppet_speech.LEVELS['大'] and line.who.words == '兔白'
    body = next(action for action in line.more_menu().actions() if action.text() == '身体')
    body.trigger()
    await_gui(lambda: not speech()['settings']['body'], lambda: page.said, seconds=30)
    stack.push(SetCueFieldsCommand(page.project, page.project.cues[0].id, {'text': '哦哦'}, '改字'))
    await_gui(lambda: line.make.dot, seconds=5)
    line.make.click()
    await_gui(lambda: not line.make.dot and not puppet_speech.busy(page), lambda: page.said, seconds=30)
    line.switch.click()
    assert speech() is None and 'keys' not in binding(page.project.video_tracks[1].clips[0].effects)
    assert not line.switch.isChecked() and line.who.words == '兔白'         # how it was is kept for the next time
    stack.undo()
    await_gui(lambda: line.switch.isChecked(), seconds=5)


def test_the_card_offers_it_for_one_picture_and_for_a_rig(page):
    from twobyteasr.studio.puppet_commands import set_puppet_command
    card, stack, track = page.puppet_card, page.undo_stack, page.project.video_tracks[1]
    await_gui(lambda: card.ready and card.stage.ready, seconds=20)
    assert card.speech is None and not card.stage.widget.isHidden()             # a character: one line on her page
    picture_only = {'id': 'pup-1', 'doc': store.put_document(picture())}
    stack.push(set_puppet_command(page.project, track.id, track.clips[0].id, picture_only, '换成单张图'))
    await_gui(lambda: card.speech is not None and not card.speech.isHidden() and card.stage.widget.isHidden(), seconds=10)
    steps = stack.index()
    card.speech.make.click()
    await_gui(lambda: stack.index() == steps + 1, lambda: page.said, seconds=30)
    assert {'root.y', 'root.scale'} <= binding(track.clips[0].effects)['keys'].keys()
    stack.undo(), stack.undo()
    await_gui(lambda: card.speech.isHidden() and not card.stage.widget.isHidden(), seconds=10)


def faced():
    """A pale face whose dark mouth is a layer of its own: ``mouth_open`` pulls it open from a thin line."""
    import io
    from PIL import Image

    def png(size, colour):
        data = io.BytesIO()
        Image.new('RGBA', size, colour).save(data, 'PNG')
        return store.put_texture(data.getvalue())
    face, mouth = png((200, 200), (240, 220, 200, 255)), png((80, 60), (90, 10, 20, 255))
    document = new_document(puppet_id='pup-1', name='脸', width=200, height=200, texture_sha=face)
    document['textures'].append({'id': 't1', 'file': f'textures/{mouth}.png', 'sha256': mouth, 'width': 80, 'height': 60})
    document['parts'].append({'id': 'mouth', 'name': '嘴', 'texture': 't1', 'rect': [60, 110, 80, 60], 'origin': [100, 140], 'order': 1,
                              'visible': True, 'tags': ['mouth']})
    document['parameters'] = [parameter('mouth_open', 0.)]
    document['keyforms'] = [{'param': 'mouth_open', 'target': 'part:mouth', 'at': [{'value': 0, 'scale_y': .06}, {'value': 1, 'scale_y': 1}]}]
    return validate(document)


def test_the_real_engine_draws_an_open_mouth_on_the_word_and_a_closed_one_in_the_pause(tmp_path, pack):  # noqa: F811
    from tests.test_puppet_engine_parity import _wait_for
    from twobyteasr.puppet import picture as pictures
    project, document = project_of(tmp_path), faced()
    record = {'id': 'pup-1', 'doc': store.put_document(document), 'fps': 25.}
    effects = {KEY: speech_motion.bind(project, project.video_tracks[1].clips[0], document, record, 'S00')}
    source = np.zeros((200, 200, 4), np.uint8)

    def mouth(ms):
        """How many pixels of the picture are the mouth's."""
        got = []
        assert _wait_for(lambda: got.append(pictures.puppet_picture(source, effects, ms)) or got[-1] is not source, 60), ms
        drawn = got[-1].astype(int)
        return int(((drawn[..., 3] > 200) & (drawn[..., 2] < 140)).sum())
    closed, spoken_, pause, over = mouth(300), mouth(780), mouth(1320), mouth(3100)
    assert closed > 0 and closed == pause == over
    assert spoken_ > 8 * closed
