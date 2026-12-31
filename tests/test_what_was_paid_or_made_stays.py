"""Translations, looks and word times that went missing or stayed behind (F65, F66, F67 and F69 of the QA platform, 2026-12-26).

Each was found in the running window. The project is on a workbench page, so every change also goes past the native writer
when there is one, and ``studio_layers.opened`` compares both at the end.
"""
import json
from types import SimpleNamespace

import pytest

from tests.studio_layers import opened
from tests.test_everyday_actions import film, pump
from tests.test_late_and_silent_changes import key
from tests.writer_desk import needs_writer

LOOK = {'original': {'style': {'font_size': 40.0}}}


def word(text, start, end):
    return dict(text=text, start_ms=start, end_ms=end)


def spoken(cue):
    half = (cue['start_ms'] + cue['end_ms']) // 2
    a, b = cue['text'].split(' ')
    return [word(a, cue['start_ms'], half), word(b, half, cue['end_ms'])]


def project(tmp_path, *, recognised=False):
    path = film(tmp_path)
    data = json.loads(path.read_text('utf-8'))
    rows = data['cues']
    data['generation_metadata']['translations'] = {cue['id']: f"译 {cue['id']}" for cue in rows}
    if recognised:
        # As recognition leaves it: the evidence of every word, and no caption list of the timeline's own yet.
        data['render_settings'].pop('_cue_domain', None)
        for cue in rows:
            cue['evidence_refs'] = [name] = [f"segment:{cue['id']}"]
            data.setdefault('asr_evidence', {})[name] = dict(
                id=name, text=cue['text'], start_ms=cue['start_ms'], end_ms=cue['end_ms'], speaker_id=cue['speaker_id'],
                provider='moss', words=spoken(cue))
        data['generation_metadata']['speaker_recovery'] = dict(
            version=1, roles={'S00': 'main', 'S01': 'main'}, cue_cache={}, retained_at_recognition=['S00', 'S01'], source='firered',
            confirmed_by='user', raw_segments=[dict(start=cue['start_ms'] / 1000, end=cue['end_ms'] / 1000, speaker=cue['speaker_id'],
                                                    text=cue['text']) for cue in rows])
    next(cue for cue in rows if cue['id'] == 'two')['appearance_override'] = LOOK
    path.write_text(json.dumps(data, ensure_ascii=False), 'utf-8', newline='\n')
    return path


@pytest.fixture
def page(tmp_path, monkeypatch):
    needs_writer()
    with opened(project(tmp_path), monkeypatch) as page:
        yield page


@pytest.fixture
def recognised(tmp_path, monkeypatch):
    needs_writer()
    with opened(project(tmp_path, recognised=True), monkeypatch) as page:
        yield page


def captions(page):
    return {cue.id.split('#')[0]: (cue.start_ms, cue.end_ms, cue.text) for cue in page.project.cues}


def translations(page):
    return dict(page.project.generation_metadata.get('translations') or {})


def test_the_same_script_keeps_translations_and_looks(page):
    """F65: replacing the captions by a script made every one anew, also those that already said the line."""
    from twobyteasr.recognition.script_match import MatchedLine
    from twobyteasr.studio.studio_script_match import apply_match
    lines = [MatchedLine(n, text, start, end, 10, 10, 10, speaker=who) for n, (text, start, end, who) in enumerate(
             [('first words', 0, 900, 'S00'), ('second words', 3000, 4900, 'S01'), ('other words', 7000, 7900, 'S00')])]
    before, said = captions(page), translations(page)
    apply_match(page, SimpleNamespace(lines=lines, language='en'))
    pump(.3)
    after = captions(page)
    assert {'one', 'two'} <= set(after) and 'three' not in after
    assert [after[key] for key in ('one', 'two')] == [before[key] for key in ('one', 'two')]
    assert {key: text for key, text in translations(page).items() if key in after} == {key: said[key] for key in ('one', 'two')}
    assert next(cue for cue in page.project.cues if cue.id == 'two').appearance_override == LOOK
    assert sorted(text for _start, _end, text in after.values()) == ['first words', 'other words', 'second words']
    page.undo_stack.undo()
    pump(.3)
    assert captions(page) == before and translations(page) == said


def heard(page):
    held = (page.project.studio_state.get('caption_timeline') or {}).get('instances') or {}
    return {cue.id.split('#')[0]: [(row['start_ms'], row['end_ms']) for row in held[cue.id].get('words') or ()]
            for cue in page.project.cues if cue.id in held}


def test_word_times_follow_another_speed(recognised):
    """F66: a caption track on another frame rate left the time of every word where it was."""
    from twobyteasr.studio import subtitle_sync_ui as ui
    from twobyteasr.subtitle_rules import subtitle_sync as ss
    page = recognised
    key(page, 'ripple_start', 200)
    before, words = captions(page), heard(page)
    assert words and all(words.values()), 'the captions have word times to begin with'
    given = {}

    class Dialog:
        def __init__(self, _page, **values):
            given.update(values)

        def __getattr__(self, name):
            return lambda *a, **k: None

        def mapping(self):
            return ss.LinearMap(1.1, 0)
    real, ui.SubtitleSyncDialog = ui.SubtitleSyncDialog, Dialog
    try:
        ui.open_subtitle_sync(page)
    finally:
        ui.SubtitleSyncDialog = real
    import copy
    moved = copy.deepcopy(list(page.project.cues))
    for cue in moved:
        cue.start_ms, cue.end_ms = round(cue.start_ms * 1.1), round(cue.end_ms * 1.1)
    given['apply'](moved, 'another speed')
    pump(.3)
    for name, rows in heard(page).items():
        assert all(abs(new - old * 1.1) <= 1 for was, now in zip(words[name], rows) for old, new in zip(was, now)), name
        start, end, _text = captions(page)[name]
        assert start - 2 <= rows[0][0] and rows[-1][1] <= end + 2, name
    page.undo_stack.undo()
    pump(.3)
    assert captions(page) == before and heard(page) == words


def role(page, label, chosen):
    from twobyteasr.recognition.speaker_recovery import apply_candidate_role
    from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand
    snapshot = page.project.generation_metadata['speaker_recovery']
    result = apply_candidate_role(page.project, snapshot, label, chosen)
    command = SetCandidateRoleCommand(page.project, result, page._speaker_structure_changed)
    page.undo_stack.push(command)
    assert not command.error, command.error
    pump(.3)


def test_captions_put_aside_follow_the_film(recognised):
    """F67: ignore a speaker, cut the film, take the speaker back: the captions came back where they were before the cut."""
    page = recognised
    first = captions(page)
    key(page, 'ripple_start', 1000)
    right, words = captions(page), heard(page)
    assert right['two'][:2] == (first['two'][0] - 1000, first['two'][1] - 1000) and words['two']
    page.undo_stack.undo()
    pump(.3)
    role(page, 'S01', 'ignore')
    assert 'two' not in captions(page)
    key(page, 'ripple_start', 1000)
    role(page, 'S01', 'main')
    assert captions(page)['two'] == right['two']
    assert heard(page).get('two') == words['two']
    for _ in range(3):
        page.undo_stack.undo()
        pump(.3)
    assert captions(page) == first


def old_and_cut(tmp_path):
    """A film in pieces, with its captions as they were before each piece gave them a number of its own."""
    from twobyteasr.projects.studio_project import load_project
    path = project(tmp_path, recognised=True)
    data = json.loads(path.read_text('utf-8'))
    for rows in (data['edit_sequence']['segments'], data['video_tracks'][0]['clips']):        # 1 to 2 s is cut away
        rows.append(dict(rows[0], id='second', source_in_ms=2000, timeline_in_ms=1000, timeline_out_ms=9000))
        rows[0].update(source_out_ms=1000, timeline_out_ms=1000)
    path.write_text(json.dumps(data, ensure_ascii=False), 'utf-8', newline='\n')
    old = load_project(path)
    assert old.render_settings.get('_cue_domain') != 'timeline'
    return old


def said_by(old):
    return {cue.id: old.generation_metadata['translations'].get(cue.id) for cue in old.cues}


def test_an_old_cut_project_keeps_its_translations_under_the_new_numbers(tmp_path):
    """F69: opening a project from before 2026-10 gives every caption a new number; the translation stayed under the old one."""
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    old = old_and_cut(tmp_path)
    old.generation_metadata['translation_records'] = {'records': {'one': {'source': 'x'}}}
    assert ensure_independent_captions(old)
    assert old.cues and all('#' in cue.id for cue in old.cues), 'the film is not cut'
    assert said_by(old) == {cue.id: f"译 {cue.id.split('#')[0]}" for cue in old.cues}
    first = next(cue.id for cue in old.cues if cue.id.startswith('one#'))
    assert old.generation_metadata['translation_records']['records'][first] == {'source': 'x'}


def test_a_project_that_was_converted_before_gets_its_translations_too(tmp_path):
    """The same project, opened and saved once by a version that did not know: exports called every line untranslated."""
    from twobyteasr.projects.project_open_preparation import _give_captions_their_translations as give
    from twobyteasr.subtitle_rules import subtitle_translation as st
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    old = old_and_cut(tmp_path)
    kept = old.generation_metadata.pop('translations')
    ensure_independent_captions(old)
    old.generation_metadata['translations'] = kept                      # as that version left it
    st.migrate(old)
    assert set(said_by(old).values()) == {None}
    second = next(cue.id for cue in old.cues if cue.id.startswith('two#'))
    old.generation_metadata['translations'][second] = 'written since'
    assert give(old)
    assert said_by(old) == {cue.id: 'written since' if cue.id == second else f"译 {cue.id.split('#')[0]}" for cue in old.cues}
    assert not give(old), 'only once'
