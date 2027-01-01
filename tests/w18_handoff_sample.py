"""A reproducible two-editor return, used by pytest and the headed Studio check."""
from pathlib import Path

from twobyteasr.projects.semantic_merge import Manual
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.projects.team_handoff import Assignment, pack_handoff, unpack_handoff
from twobyteasr.subtitle_rules import subtitle_translation as tr
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.timeline.studio_edit_commands import ripple_trim_command
from twobyteasr.timeline.studio_edit_sequence import identity_sequence, sequence_of, store_sequence

WORDS = (
    ('江边的渡口', '江边的渡口还在', '江畔的渡口还在'),
    ('林舟回来了', '林舟今天回来了', '林舟刚刚回来'),
    ('天色暗了', '天已经暗了', '天快黑了'),
    ('再等一下', '在这儿再等一下', '在这里等一会儿'),
    ('那是最后一班', '那是末班车', '那是最后一班车'),
)


def sample(movie, count=200):
    cues = [StudioCue(f'cue-{i}', 2200 + 1200 * i, 3200 + 1200 * i,
                      WORDS[i][0] if i < len(WORDS) else f'原稿第 {i + 1} 句', 'person')
            for i in range(count)]
    duration = max(245000, 2500 + 1200 * count)
    p = SubtitleProject(StudioMedia(str(movie), '渡口', duration, width=640, height=360), cues=cues,
                        speakers=[StudioSpeaker('person', '林舟', color='#ABBCDD')],
                        generation_metadata={'translation_records': tr._empty_container('en')},
                        asr_evidence={'transcript': '现场记录' * 9000})
    seq = identity_sequence(p.media)
    seq.video_track_locked = False
    store_sequence(p, seq)
    p.validate()
    p.video_tracks[0].locked = False
    return p


def our_edit(p):
    ripple_trim_command(p, 'start', 2000).redo()
    assert sequence_of(p).segments[0].source_in_ms == 2000
    p.styles[0].primary_color = '#FFCC11'
    p.speakers[0].color = '#123456'
    for i, words in enumerate(WORDS):
        SetCueFieldsCommand(p, p.cues[i].id, {'text': words[1]}, '编辑字幕').redo()


def their_edit(p):
    for i, cue in enumerate(p.cues):
        value = WORDS[i][2] if i < len(WORDS) else f'同事校对第 {i + 1} 句'
        SetCueFieldsCommand(p, cue.id, {'text': value}, '编辑字幕').redo()
    _, after = tr.manual_batch_state(p, {cue.id: (f'Line {i + 1}', 'en') for i, cue in enumerate(p.cues)})
    tr.restore_snapshot(p, after)


def decisions(conflicts):
    choices = ('ours', 'theirs', Manual('夜幕降临了'), 'theirs', 'ours')
    assert [c.cue_id for c in conflicts] == [f'cue-{i}' for i in range(5)]
    assert all(c.field == 'text' for c in conflicts)
    return {item.key: choice for item, choice in zip(conflicts, choices)}


def check_result(p):
    assert len(p.cues) == 200
    assert [cue.text for cue in p.cues[:5]] == [WORDS[0][1], WORDS[1][2], '夜幕降临了', WORDS[3][2], WORDS[4][1]]
    assert all(cue.text == f'同事校对第 {i + 1} 句' for i, cue in enumerate(p.cues[5:], 5))
    from twobyteasr.timeline.studio_edit_sequence import source_cue_id_of
    assert [source_cue_id_of(c.id) for c in p.cues] == [f'cue-{i}' for i in range(200)]
    assert p.generation_metadata['translations'] == {c.id: f'Line {i + 1}' for i, c in enumerate(p.cues)}
    assert set(tr.records_of(p)) == {c.id for c in p.cues}
    assert all(row['origin'] == 'manual' for row in tr.records_of(p).values())
    for cue in p.cues:
        assert p.studio_state['manual_caption_text'][cue.id] == cue.text
        assert cue.appearance_override['text_alignment']['text'] == cue.text
    assert p.styles[0].primary_color == '#FFCC11' and p.speakers[0].color == '#123456'
    assert sequence_of(p).segments[0].source_in_ms == 2000


def exchange(root: Path, movie=None):
    if movie is None:
        movie = root / '渡口.mp4'
        movie.write_bytes(b'original' * 130000)
    project = sample(movie)
    path = save_project(project, root / '母版.2byteproj')
    out = pack_handoff(path, root / '发出.2bytehandoff', member='小岚',
                       assignments=[Assignment('阿明', 2000, 245000, ('人名', '末班车'), '校对原文和英文译文')])
    copy = unpack_handoff(out, root / '同事', media_roots=[movie], available_fonts=())
    colleague = load_project(copy.project_path)
    their_edit(colleague)
    save_project(colleague, copy.project_path)
    returned = pack_handoff(copy.project_path, root / '回传.2bytehandoff', member='阿明')
    ours = load_project(path)
    our_edit(ours)
    return path, ours, returned, out
