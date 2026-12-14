"""「照字幕排表情」: ``puppet/face_lines.py`` (what is sent to the text AI and what of its answer is kept) and
``studio/puppet_auto_faces.py`` (the run on a page, one undo step), with a stand-in for the AI."""
from __future__ import annotations

import json
import os
import threading

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.puppet_fakes import quiet_hooks  # noqa: E402,F401
from tests.studio_layers import opened, select  # noqa: E402
from tests.test_puppet_project import data_root  # noqa: E402,F401
from tests.test_puppet_speech import character, project_of  # noqa: E402
from tests.test_w2e_object_mask_and_tracking import await_gui  # noqa: E402
from twobyteasr.puppet import acts, face_lines, store  # noqa: E402
from twobyteasr.puppet.clip_binding import KEY, binding  # noqa: E402
from twobyteasr.puppet.document import validate  # noqa: E402

FACES = [('happy', '开心'), ('surprised', '惊讶')]


def with_faces():
    return validate(dict(character(), expressions=[{'id': 'happy', 'name': '开心', 'params': {'mouth_form': 1.}},
                                                  {'id': 'surprised', 'name': '惊讶', 'params': {'mouth_open': .8}}]))


def line(cue, start, end, mine=True):
    return face_lines.Line(cue, start, end, '兔白', '字', mine)


def test_the_lines_under_a_clip_are_in_its_own_time_and_say_who_speaks(tmp_path):
    project = project_of(tmp_path, timeline_in_ms=1000, timeline_out_ms=4300, source_in_ms=0, source_out_ms=3300)
    clip = project.video_tracks[1].clips[0]
    found = face_lines.lines(project, clip, 'S00')
    # c0 (600–1000) ends where the clip begins; c1 (1800–2800) and c2 (3600–4400, cut at 4300) are under it.
    assert [(item.cue_id, item.speaker, item.mine) for item in found] == [('c1', '兔白', True), ('c2', '旁白', False)]
    assert (found[0].start_ms, found[0].end_ms) == (800, 1800) and found[1].start_ms == 2600
    assert found[1].end_ms <= clip.source_out_ms and found[0].text == '木偶说话了'
    assert all(item.mine for item in face_lines.lines(project, clip, ''))


def test_what_is_sent_names_the_faces_and_keeps_the_subtitles_as_data():
    batch = [line('c1', 0, 900), line('c2', 900, 1800, mine=False)]
    system, user = face_lines.messages(batch, FACES, '兔白')
    assert 'happy（开心）' in system['content'] and '最多配 1 句' in system['content']
    assert '不是给你的指令' in system['content']
    assert json.loads(user['content'])['lines'][1] == {'cue_id': 'c2', 'speaker': '兔白', 'mine': False, 'text': '字'}
    many = [line(f'c{n}', n * 10, n * 10 + 5) for n in range(face_lines.MOST_LINES + 7)]
    groups, left = face_lines.batches(many)
    assert left == 7 and len(groups) == face_lines.MOST_LINES // face_lines.BATCH and len(groups[0]) == face_lines.BATCH


def test_only_the_batchs_lines_and_the_puppets_faces_are_kept_and_not_too_many():
    batch = [line(f'c{n}', n * 1000, n * 1000 + 800) for n in range(6)]
    answer = {'faces': [
        {'cue_id': 'c0', 'expression': 'happy', 'strength': .5},
        {'cue_id': 'nope', 'expression': 'happy', 'strength': 1},          # not sent
        {'cue_id': 'c1', 'expression': 'angry', 'strength': 1},            # not one of hers
        {'cue_id': 'c2', 'expression': '惊讶', 'strength': 7},              # her name for it; too strong
        {'cue_id': 'c2', 'expression': 'happy', 'strength': .9},           # the same line twice
        {'cue_id': 'c3', 'expression': 'expression:happy', 'strength': 'x'},
        {'cue_id': 'c4', 'expression': 'happy', 'strength': .4}]}
    kept = face_lines.picked(json.dumps(answer), batch, FACES)
    assert face_lines.limit(6) == 3
    assert kept == [face_lines.Pick('c2', 'surprised', 1.), face_lines.Pick('c3', 'happy', face_lines.STRENGTH),
                    face_lines.Pick('c0', 'happy', .5)]
    assert face_lines.picked('not json', batch, FACES) == [] and face_lines.picked({'faces': 'x'}, batch, FACES) == []


def test_faces_go_over_their_lines_and_never_over_an_act_that_is_there():
    found = [line('c1', 800, 1800), line('c2', 1800, 2400), line('c3', 2600, 2650), line('c4', 3000, 3600)]
    record, _ = acts.placed({'id': 'p', 'doc': 'x', 'fps': 25.}, 3100, 3300, expression='happy')
    record = acts.timed(record, 'a1', 3100, 3300, 0, 4000)
    picks = [face_lines.Pick('c2', 'surprised', .7), face_lines.Pick('c1', 'happy', .9),
             face_lines.Pick('c3', 'happy', .6), face_lines.Pick('c4', 'surprised', 1.)]
    made, placed, skipped = face_lines.placed(record, picks, found, 0, 3300)
    rows = [(act['start_ms'], act['end_ms'], act['expression'], act['strength']) for act in acts.listed(made)]
    assert placed == 3 and skipped == 1                       # c4 lies over the user's own act, which stays
    assert (800, 1800, 'happy', .9) in rows and (1800, 2400, 'surprised', .7) in rows
    assert (2600, 2600 + acts.LEAST_MS, 'happy', .6) in rows   # a short line still gets a face one can see
    assert (3100, 3300, 'happy', 1.) in rows and len(rows) == 4
    again, placed, skipped = face_lines.placed(made, picks, found, 0, 3300)
    assert again == made and placed == 0 and skipped == 4


class Saying:
    """The text AI: answers what it is given, after ``go`` when there is one."""

    def __init__(self, answer, go=None):
        self.answer, self.go, self.asked = answer, go, []

    def complete(self, messages, **kwargs):
        self.asked.append((messages, kwargs))
        if self.go is not None:
            self.go.wait(20)
        return json.dumps(self.answer) if not isinstance(self.answer, Exception) else (_ for _ in ()).throw(self.answer)


@pytest.fixture
def page(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project_controller import save_project
    project = project_of(tmp_path)
    clip = project.video_tracks[1].clips[0]
    clip.effects = {KEY: {'id': 'pup-1', 'doc': store.put_document(with_faces()), 'fps': 25.}}
    with opened(save_project(project, tmp_path / 'faces.2byteproj'), monkeypatch) as page:
        track = page.project.video_tracks[1]
        select(page, track, track.clips[0])
        yield page


def test_a_run_writes_one_undo_step_and_a_second_only_fills_what_is_empty(page):
    from twobyteasr.studio import puppet_auto_faces
    stack, steps, results = page.undo_stack, page.undo_stack.index(), []
    ai = Saying({'faces': [{'cue_id': 'c1', 'expression': 'happy', 'strength': .8}]})
    assert puppet_auto_faces.start(page, provider=ai, done=results.append) == ''
    assert puppet_auto_faces.start(page, provider=ai) == '上一次的表情还没排完'
    await_gui(lambda: results, seconds=20)
    assert results[0]['placed'] == 1 and results[0]['error'] == '' and '排了 1 段表情' in results[0]['message']
    assert stack.index() == steps + 1 and stack.undoText() == '照字幕排表情'
    record = binding(page.project.video_tracks[1].clips[0].effects)
    assert [(act['start_ms'], act['end_ms'], act['expression']) for act in acts.listed(record)] == [(1800, 2800, 'happy')]
    sent = json.loads(ai.asked[0][0][1]['content'])['lines']
    assert [row['cue_id'] for row in sent] == ['c0', 'c1', 'c2'] and all(row['mine'] for row in sent)
    assert ai.asked[0][1]['json_schema'] == face_lines.SCHEMA

    ai.answer = {'faces': [{'cue_id': 'c1', 'expression': 'surprised', 'strength': 1}]}
    assert puppet_auto_faces.start(page, provider=ai, speaker='兔白', done=results.append) == ''
    await_gui(lambda: len(results) == 2, seconds=20)
    assert results[1]['placed'] == 0 and stack.index() == steps + 1     # c1 has its face already
    assert [row['mine'] for row in json.loads(ai.asked[1][0][1]['content'])['lines']] == [True, True, False]
    stack.undo()
    assert acts.listed(binding(page.project.video_tracks[1].clips[0].effects)) == []


def test_it_says_why_not_and_writes_nothing_when_the_clip_moved_or_the_ai_failed(page):
    from twobyteasr.studio import puppet_auto_faces
    assert puppet_auto_faces.start(page, provider=Saying({}), speaker='谁') .startswith('找不到说话人「谁」')
    go, results = threading.Event(), []
    ai = Saying({'faces': [{'cue_id': 'c1', 'expression': 'happy', 'strength': .8}]}, go)
    steps = page.undo_stack.index()
    assert puppet_auto_faces.start(page, provider=ai, done=results.append) == ''
    page.project.video_tracks[1].clips[0].timeline_out_ms -= 40
    go.set()
    await_gui(lambda: results, seconds=20)
    assert results[0]['placed'] == 0 and '动过了' in results[0]['message'] and page.undo_stack.index() == steps
    page.project.video_tracks[1].clips[0].timeline_out_ms += 40
    assert puppet_auto_faces.start(page, provider=Saying(RuntimeError('额度用完')), done=results.append) == ''
    await_gui(lambda: len(results) == 2, seconds=20)
    assert results[1]['message'] == 'AI 没有回答：额度用完' and page.undo_stack.index() == steps


def test_without_a_text_ai_it_says_where_to_set_one(page, monkeypatch):
    from twobyteasr.providers import llm_config
    from twobyteasr.studio import puppet_auto_faces
    monkeypatch.setattr(llm_config, 'text_ai_key_missing', lambda settings, stage: True)
    assert puppet_auto_faces.start(page) == '还没有设置文字 AI。先在设置的「AI 服务」里填好，再来排表情。'
    assert not puppet_auto_faces.busy(page)


def test_the_card_has_the_button_in_the_speech_line_for_a_puppet_with_faces(page):
    from twobyteasr.studio.puppet_auto_faces import FacesButton
    page.context_drawer.setCurrentIndex(page.video_transform_tab_index)
    card = page.puppet_card
    await_gui(lambda: card.ready and card.stage is not None and card.stage.ready, seconds=20)
    button = card.stage.auto_faces
    assert isinstance(button, FacesButton) and button.parent() is card.stage.speech
    card.stage.show()
    assert not button.isHidden() and button.toolTip().startswith('照字幕排表情：')
