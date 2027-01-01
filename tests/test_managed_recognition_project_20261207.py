"""A recognised, bilingual project keeps the fast caption path and gives the ordinary result."""
import copy
import json
import os
import random
import re

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.document_read import read_fields, read_selected, root_of
from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
                                                save_project)
from twobyteasr.projects.studio_revisions import freeze_json
from twobyteasr.subtitle_rules.punctuation_style import manual_translation_epochs
from twobyteasr.subtitle_rules.subtitle_translation import migrate
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of

STEP = 2400


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def recognised(seed, count=90):
    """Two speakers, word evidence, short overlaps between them, translation records."""
    rng, cues, evidence = random.Random(seed), [], {}
    for i in range(count):
        start, speech = i*STEP + rng.randint(0, 60), 1700 + rng.randint(0, 200)
        end = start + speech + rng.randint(0, 200)
        if i % 5 == 1:
            end = start + STEP + rng.randint(40, 190)           # reaches into the next speaker
        words = [dict(text=word, start_ms=start + k*speech//6, end_ms=start + (k+1)*speech//6)
                 for k, word in enumerate(('今天', '我们', '来看', '这个', '游戏', '真的'))]
        text = ''.join(word['text'] for word in words)
        ref, speaker = f'segment:{i}', 'S01' if i % 3 == 2 else 'S00'
        evidence[ref] = dict(start_ms=start, end_ms=start+speech, text=text, speaker_id=speaker, primary_source='moss',
                             moss_text=text, moss_start=start/1000, moss_end=(start+speech)/1000,
                             firered_text=text, firered_start=start/1000, firered_end=(start+speech)/1000, words=words)
        cues.append(StudioCue(f'c{i}', start, end, text, speaker, evidence_refs=[ref]))
    project = SubtitleProject(StudioMedia('sample.mp4', duration_ms=count*STEP+60_000, width=1280, height=720),
                              speakers=[StudioSpeaker('S00', 'A'), StudioSpeaker('S01', 'B')],
                              cues=cues, asr_evidence=evidence)
    project.generation_metadata['translations'] = {cue.id: f'line {i}' for i, cue in enumerate(cues)}
    migrate(project)
    for i, record in enumerate(project.generation_metadata['translation_records']['records'].values()):
        record.update(origin='manual' if i % 4 == 0 else 'ai', legacy=False)
    project.validate()
    if project.video_tracks:
        project.video_tracks[0].locked = False
    sequence_of(project).video_track_locked = False
    return project


def opened(path, managed=True):
    project = load_project(path)
    bind_studio_reader(project)
    if not managed:
        vars(project)['_formal_owner'].retire()
    return project


def giving_way(path):
    """The saved project with its short overlaps shortened: opening no longer does that by itself."""
    from twobyteasr.subtitle_rules.display_timing import apply_project_editorial_handoffs
    project = opened(path, managed=False)
    apply_project_editorial_handoffs(project)
    return save_project(project, path)


def document(project):
    view = copy.copy(project)
    value = dict(cues=sorted((dict(vars(cue)) for cue in view.cues), key=lambda c: (c['start_ms'], c['end_ms'], c['text'])),
                 state={k: v for k, v in dict(view.studio_state).items() if k != 'current_issue_legacy_inputs'},
                 meta=dict(view.generation_metadata))
    names = {}
    text = re.sub(r'-part-[0-9a-f]{10}', lambda m: names.setdefault(m[0], f'-part-{len(names)}'),
                  json.dumps(value, sort_keys=True, ensure_ascii=False, default=str))
    return re.sub(r'"(at|updated_at)": "[^"]*"', r'"\1": ""', text)


def ranges_around(project, kind):
    """Cuts at a caption that another one gave way to: the rule has to look again there."""
    rows = {cue.id: cue for cue in copy.copy(project).cues}
    cue = [c for c in rows.values() if c.transform.get('display_handoff')][3]
    after = rows[cue.transform['display_handoff']['successor_id']]
    return [{'whole': (after.start_ms, after.end_ms), 'head': (after.start_ms - 20, after.start_ms + 300),
             'tail': (after.start_ms + 100, after.end_ms), 'both': (cue.end_ms - 30, after.end_ms + 3000)}[kind]]


@pytest.mark.parametrize('locked', ((), ('S01',)))
@pytest.mark.parametrize('kind', ('whole', 'head', 'tail', 'both'))
def test_ripple_at_a_handoff_equals_the_ordinary_transaction(tmp_path, kind, locked):
    path = giving_way(save_project(recognised(7), tmp_path/'p.2byteproj'))
    fast, plain = opened(path), opened(path, managed=False)
    assert root_of(fast) is not None
    start, ranges = document(fast), ranges_around(fast, kind)
    commands = [ripple_ranges_command(p, ranges, locked_speakers=locked) for p in (fast, plain)]
    assert commands[0].caption_roots is not None
    for command in commands:
        command.redo()
    assert not vars(fast)['_formal_owner'].legacy          # before the check itself reads the whole document
    assert document(fast) == document(plain)
    commands[0].undo()
    assert document(fast) == start


def test_manual_translation_epochs_follow_every_edit(tmp_path):
    project = opened(save_project(recognised(3), tmp_path/'p.2byteproj'))
    for start in (90_300, 12_000, 51_700):
        ripple_ranges_command(project, [(start, start + 2_600)]).redo()
        root = root_of(project)
        assert root.manual_epochs() == freeze_json(manual_translation_epochs(root.field('generation_metadata')))


def test_reading_rows_for_the_table_and_the_inspector_lends_nothing(tmp_path):
    from twobyteasr.caption_style.layer_geometry import LayerGeometry
    from twobyteasr.caption_style.scoped_style import effective_layer_style
    from twobyteasr.studio.highlight_evidence import source_project
    from twobyteasr.studio.studio_cue_table import CueTableModel
    path = save_project(recognised(5), tmp_path/'p.2byteproj')
    project, plain = opened(path), opened(path, managed=False)
    cue = read_selected(project, ['c9', 'c4'])
    assert [row.id for row in cue] == ['c4', 'c9']
    model = CueTableModel.__new__(CueTableModel)
    model.project, model.text_layer = project, 'bilingual'
    assert model.original_text(cue[0]) and model.translation_text(cue[0]) == 'line 4' and model.editing_translation(cue[0])
    geometry = LayerGeometry()
    geometry.summary(project, ['c4', 'c9'], 'original')
    geometry.missing(project, ['c4'])
    effective_layer_style(project, cue[0], 'translation')
    assert source_project(project).cues == source_project(plain).cues
    assert read_fields(project, 'generation_metadata')['translations'].get('c4') == 'line 4'
    assert not vars(project)['_formal_owner'].legacy


def test_replaced_recognition_row_is_noticed(tmp_path):
    from twobyteasr.timeline.caption_revision import available
    project = opened(save_project(recognised(5), tmp_path/'p.2byteproj'))
    evidence, owner = project.asr_evidence, vars(project)['_formal_owner']
    before = owner.pin(project, deep=False)
    assert available(project) is not None
    evidence['segment:4'] = dict(evidence['segment:4'], text='changed')
    assert owner.pin(project, deep=False) is not before
    assert available(project) is None and owner.legacy


def test_legacy_epoch_lookup_does_not_build_the_whole_translation_history(monkeypatch):
    import marshal
    from twobyteasr.timeline import caption_revision
    from twobyteasr.timeline.managed_caption_fields import with_rows
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    p = SubtitleProject(StudioMedia("", duration_ms=200000),
                        cues=[StudioCue(str(i), i*1000, i*1000+900, "原文") for i in range(100)])
    p.generation_metadata["translations"] = {str(i): f"old {i}" for i in range(100)}
    p.generation_metadata["translations"]["4"] = " "
    p.validate()
    ensure_independent_captions(p)
    root = caption_revision.CaptionRevision.capture(p)
    updates = {"1": "new", "2": "robot", "3": None}
    records = {"1": {"origin": "manual", "manual_punctuation_epoch": 7},
               "2": {"origin": "machine"}, "3": None}
    step = with_rows(root, [p.cues[1]], translations=marshal.dumps((updates, records, {"version": 1})))
    expected = manual_translation_epochs(step.field("generation_metadata"))
    assert expected["1"] == 7 and not {"2", "3", "4"}.intersection(expected)
    calls = []
    original = caption_revision._legacy_record
    def counted(change, key, text):
        calls.append(key)
        return original(change, key, text)
    monkeypatch.setattr(caption_revision, "_legacy_record", counted)
    assert step.manual_epochs() == freeze_json(expected)
    assert calls == []
