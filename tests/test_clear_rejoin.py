"""An explicitly cleared translation survives re-splitting a rejoined caption."""
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.studio.studio_bilingual import set_manual_translation
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.timeline.studio_commands import merge_cues_command, split_cue_command

APP = QApplication.instance() or QApplication([])


def desk():
    p = SubtitleProject(StudioMedia('', duration_ms=20000), speakers=[StudioSpeaker('S00')],
                        cues=[StudioCue('a', 0, 1800, '甲乙丙丁'), StudioCue('b', 2100, 3500, '戊己')])
    p.validate()
    p.render_settings['_cue_domain'] = 'timeline'
    return SimpleNamespace(project=p, session=SimpleNamespace(project=p, undo_stack=QUndoStack()))


def machine(p):
    """Supply a deterministic result through production's ordinary reconciliation."""
    src = st.translation_source(p)
    texts = {cue.id: cue.text for cue in p.cues}
    result = st.TranslationResult(
        src.target_at_start, 'lab', 'lab', project_instance=src.project_instance,
        project_id=src.project_id, revisions=dict(src.revisions), baseline_records=dict(src.records),
        target_at_start=src.target_at_start, requested=tuple(texts), sources=texts)
    for key, text in texts.items():
        result.translations[key] = st.TranslatedItem(key, 'machine', text, st.source_sha(text), '')
    st.apply_translation_result(p, result)
    return [p.generation_metadata.get('translations', {}).get(c.id, '') for c in p.cues]


def clear(page, key):
    assert set_manual_translation(page, key, 'first')
    assert set_manual_translation(page, key, '')


@pytest.mark.parametrize('reopen', [False, True])
def test_split_join_split_again(tmp_path, reopen):
    page, untouched = desk(), desk()
    p, stack = page.project, page.session.undo_stack
    clear(page, 'a')
    stack.push(split_cue_command(p, 'a', 900, '甲乙', '丙丁'))
    stack.push(merge_cues_command(p, [c.id for c in p.cues[:2]]))
    stack.undo()
    assert all(p.generation_metadata[st.RECORDS_KEY]['records'][c.id]['cleared'] for c in p.cues[:2])
    stack.redo()
    if reopen:
        p = load_project(save_project(p, tmp_path / 'merged.2byteproj'))
        stack = QUndoStack()
    stack.push(split_cue_command(p, 'a', 900, '甲乙', '丙丁'))
    stack.undo()
    assert len(p.cues) == 2
    stack.redo()
    assert len(p.cues) == 3
    again = load_project(save_project(p, tmp_path / 'again.2byteproj'))
    assert machine(p) == ['', '', 'machine']
    assert machine(again) == ['', '', 'machine']
    assert machine(untouched.project) == ['machine', 'machine']


@pytest.mark.parametrize('second', ['absent', 'translated', 'cleared'])
def test_clear_requires_every_parent(second):
    page = desk()
    p = page.project
    clear(page, 'a')
    if second == 'translated':
        assert set_manual_translation(page, 'b', 'kept')
    elif second == 'cleared':
        clear(page, 'b')
    page.session.undo_stack.push(merge_cues_command(p, ['a', 'b']))
    record = p.generation_metadata[st.RECORDS_KEY]['records']['a']
    assert bool(record.get('cleared')) == (second == 'cleared')
    assert record['text'] == ('kept' if second == 'translated' else '')
