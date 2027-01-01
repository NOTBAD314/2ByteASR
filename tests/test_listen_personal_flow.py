"""Personal listen settings through the Studio and SQLite boundaries; no remote models or real user data."""
from types import SimpleNamespace
import pytest
from PySide6.QtWidgets import QApplication
from tests.test_listen_check_ui import FakePlayer, enter, go, sample, settle, studio, text
from tests.test_listen_candidates import project, entry
from tests.test_listen_learning_ui import decide
from twobyteasr.glossary import adaptive_memory, listen_learning as learning, listen_samples
from twobyteasr.glossary.listen_learning_ui import PersonalPanel
from twobyteasr.studio import listen_check_ui as ui
from twobyteasr.subtitle_rules import listen_candidates
from twobyteasr.recognition import tail_evidence


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    learning.shutdown()
    path = tmp_path / 'personal' / 'samples.sqlite3'
    for module in (listen_samples, learning):
        monkeypatch.setattr(module, 'path_for_samples', lambda: path)
    monkeypatch.setattr(adaptive_memory, 'path_for_memory', lambda: tmp_path / 'memory.sqlite3')
    yield
    learning.shutdown()


def correction_project():
    p = project(['今天去白银之成', '我们回去吧'], final_words=[
        entry(1.5, '成', '今天去白银之成'), entry(5.0, '吧', '我们回去吧')])
    p.generation_metadata['models']['qwen_asr_api_model'] = 'qwen-x'
    return p


def teach(n, replacement='城'):
    return decide(None, n, 'correct', 'ASR_SUBSTITUTION', '去白银之成看看', f'去白银之{replacement}看看', 3.5)


def test_only_unambiguous_locally_confirmed_writings_are_eligible():
    p = correction_project()
    question = next(row for row in listen_candidates.build(p).items if row['cue_id'] == 'c0')

    def trusted(**kwargs):
        return learning.reader(listen_candidates.context(p)).trusted_correction(question, **kwargs)

    teach(1)
    teach(2)
    teach(2)    # same recording does not count twice
    learning.configure(dict(auto_apply=True, suggestions_only=False))
    assert not trusted()
    teach(3)
    assert trusted()['line'] == '今天去白银之城'
    assert not trusted(terms=['白银之成'])
    reader = learning.reader(listen_candidates.context(p))
    assert reader.trusted_correction(dict(question, span=[5, 6])) is None  # 之 is context, not the changed 成
    assert reader.trusted_correction(dict(question, text=question['text'] + '，之成'), terms=['之成']) is None
    assert reader.trusted_correction(question, terms=['白银之'])
    learning.configure(dict(suggestions_only=True))
    assert not trusted()
    learning.configure(dict(suggestions_only=False, auto_apply=False))
    assert not trusted()
    learning.configure(dict(auto_apply=True))
    teach(4, '诚')
    assert not trusted()
    learning.undo_recent()
    assert trusted()
    learning.configure(dict(enabled=False))
    assert not trusted()


def test_streamer_is_a_bound_name_not_a_speaker_tag_or_the_next_recording():
    p = correction_project()
    with adaptive_memory.Store() as db:
        cfg = db.configure(dict(mode='observe', streamer='下一位'))
        assert db.bind(p.project_id, dict(streamer='北方'), expected=cfg)
    assert 'streamer' not in listen_candidates.context(p)
    teach(1)
    learning.configure(dict(use_streamer=True))
    assert listen_candidates.context(p)['streamer'] == '北方'
    assert 'streamer' not in listen_candidates.context(correction_project())
    job = SimpleNamespace(task_language='zh')
    assert learning.reader(job).context['streamer'] == '下一位'
    job.recognition_snapshot = {'project_id': p.project_id}
    assert learning.reader(job).context['streamer'] == '北方'
    with adaptive_memory.Store() as db:
        with pytest.raises(ValueError, match='临时编号'):
            db.bind(p.project_id, dict(streamer='S00'), expected=db.settings())
        assert db.bind(p.project_id, dict(streamer=''), expected=db.settings())
    assert 'streamer' not in listen_candidates.context(p)


class VerifiedPlayer(FakePlayer):
    verified = True

    def play(self, project, item, *, scope=None):
        self.reach = False
        self.last_request = {'plan_request': str(len(self.plays)), 'item_id': item['id']}
        return super().play(project, item, scope=scope)

    def sound_verified(self, project, item):
        return self.verified

    def evidence_clip(self, project, item):
        return b'\0\1' * 1600, .1


def test_listen_then_apply_is_single_use_cancelable_undoable_and_not_training(studio, monkeypatch):
    monkeypatch.setattr(ui, 'make_player', VerifiedPlayer)
    for n in range(1, 4):
        teach(n)
    page = studio(correction_project(), learning)
    control, _ = enter(page)
    control.set_option('auto_next', False)
    control.set_option('auto_play', False)
    item = go(control, 'c0', heard=False)
    button = control.strip.apply_after_play
    assert button.isHidden()
    panel = PersonalPanel()
    monkeypatch.setattr(panel, '_ask', lambda message: True)
    panel.switches['auto_apply'].click()
    panel.save.click()
    item = go(control, 'c0', heard=False)
    assert not button.isHidden() and '银之城' in button.text()

    def finish():
        control.player.passed.emit(item['id'])
        settle()

    old = text(page, 'c0')
    control.play()                         # automatic and ordinary plays never grant consent
    finish()
    assert text(page, 'c0') == old
    button.click()
    control.player.verified = False
    finish()
    assert text(page, 'c0') == old
    control.player.verified = True
    button.click()
    control.toggle_play()
    finish()
    assert text(page, 'c0') == old
    button.click()
    go(control, 'c1', heard=False)
    finish()
    go(control, 'c0', heard=False)
    assert text(page, 'c0') == old
    button.click()
    page.project.studio_state['locked_speakers'] = [page.project.cues[0].speaker_id]
    finish()
    assert text(page, 'c0') == old
    page.project.studio_state.pop('locked_speakers')
    button.click()
    page.project.generation_metadata['canonical_terms'] = ['白银之成']
    finish()
    assert text(page, 'c0') == old
    page.project.generation_metadata.pop('canonical_terms')
    button.click()
    learning.configure(dict(auto_apply=False))
    finish()
    assert text(page, 'c0') == old
    learning.configure(dict(auto_apply=True))
    before = page.undo_stack.count()
    button.click()
    assert text(page, 'c0') == old
    finish()
    assert text(page, 'c0') == '今天去白银之城'
    assert page.undo_stack.count() == before + 1 and len(learning.samples()) == 3
    page.undo_stack.undo()
    settle()
    assert text(page, 'c0') == old and len(learning.samples()) == 3
    panel.close()


def test_personal_panel_updates_the_open_list_filters_and_clips_without_editing_project(studio, monkeypatch):
    monkeypatch.setattr(ui, 'make_player', VerifiedPlayer)
    monkeypatch.setattr(tail_evidence, 'second_listener', lambda: None)
    learning.configure(dict(keep_audio=True))
    page = studio(sample(), learning)
    control, _ = enter(page)
    assert 'SenseVoiceSmall' in control.panel.listener_notice.text()
    assert control.panel.listener_notice.isVisible()
    control.set_option('auto_next', False)
    control.set_option('auto_play', False)
    item = go(control, 'c0', heard=False)
    control.play()
    control.player.passed.emit(item['id'])
    assert control.decide('keep_spoken')
    saved = dict(page.project.studio_state[listen_candidates.DECISIONS][item['id']])
    panel = PersonalPanel()
    monkeypatch.setattr(panel, '_ask', lambda message: True)
    assert control.items.counts()['learned'] == 1 and len(panel.samples) == 1
    with listen_samples.Store() as store:
        assert store.audio(panel.samples[0]['id'])
    panel.switches['keep_audio'].click()
    panel.save.click()
    with listen_samples.Store() as store:
        assert not store.audio(panel.samples[0]['id'])
    control.set_filter('learned')
    panel.table.selectRow(0)
    panel.disable.click()
    assert control.items.counts()['learned'] == 0 and not control.items.select('learned')
    panel.table.selectRow(0)
    panel.enable.click()
    assert control.items.counts()['learned'] == 1
    panel.undo.click()
    assert not control.items.select('learned') and control.items.select('unlearned')
    assert page.project.studio_state[listen_candidates.DECISIONS][item['id']] == saved
    control.set_filter('done')
    item = go(control, 'c0')
    assert control.decide('keep_spoken')
    panel.reload()
    assert control.items.counts()['learned'] == 1
    panel.table.selectRow(0)
    panel.delete.click()
    assert control.items.counts()['learned'] == 0 and control.items.by_id[item['id']]['learn'] == 'excluded'
    page._set_listen_mode(False)
    monkeypatch.setattr(tail_evidence, 'second_listener', lambda: object())
    control, _ = enter(page)
    assert not control.items.select('learned') and control.panel.listener_notice.isHidden()
    panel.close()


def test_edit_offer_needs_opt_in_and_an_explicit_mark(studio, monkeypatch):
    page = studio(sample(), learning)
    page.cue_controller.set_text('c1', '我先砍砍这个')
    page.cue_controller.commit_manual_term_learning('c1')
    assert getattr(page, '_listen_offer', None) is None
    learning.configure(dict(recommend_from_edits=True))
    page.cue_controller.set_text('c1', '我先看看这个')
    page.cue_controller.commit_manual_term_learning('c1')
    QApplication.processEvents()
    offer = page._listen_offer
    assert offer.isVisible() and not learning.samples()
    asked = []
    monkeypatch.setattr(ui, 'open_recognition_fix', lambda page, cue_id, original: asked.append((cue_id, original)))
    offer.click()
    assert asked == [('c1', '我先砍砍这个')] and not learning.samples()
    assert not offer.isVisible()
    page.cue_controller.set_text('c1', '我先砍砍这个')
    page.cue_controller.commit_manual_term_learning('c1')
    page.undo_stack.undo()  # stale option cannot mark a different text
    offer.click()
    assert len(asked) == 1


def test_missing_model_explains_the_fallback_only_when_enabled(monkeypatch, capsys):
    from twobyteasr.recognition import recording_foreground
    monkeypatch.setattr(tail_evidence, 'second_listener', lambda: None)
    legacy = SimpleNamespace(USE_SECOND_SOUND_LISTENER=False)
    assert recording_foreground._second_listener(legacy) is None
    assert not capsys.readouterr().out
    legacy.USE_SECOND_SOUND_LISTENER = True
    assert recording_foreground._second_listener(legacy) is None
    assert '模型工坊' in capsys.readouterr().out
