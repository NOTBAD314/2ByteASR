"""Exercise the panel callbacks without loading a media engine or a user project."""
from types import SimpleNamespace as NS


def test_idle_save_waits_for_first_paint_but_never_extends_hard_deadline(monkeypatch):
    from twobyteasr.projects import persistence_queue
    from twobyteasr.projects.autosave_deadline import AutosaveDeadline
    from twobyteasr.studio import studio_ui

    deadline = AutosaveDeadline(interval_seconds=10, idle_seconds=3)
    deadline.mark_dirty(10)
    clock = NS(now=13.)
    monkeypatch.setattr(studio_ui, 'time', NS(monotonic=lambda: clock.now))
    monkeypatch.setattr(studio_ui, 'perf_counter', lambda: clock.now)
    monkeypatch.setattr(persistence_queue, 'queue_for', lambda page: NS(busy=False))
    monkeypatch.setattr(studio_ui, 'bind_text', lambda *a: None)
    starts, captures = [], []
    page = NS(project=object(), undo_stack=NS(isClean=lambda: False),
              save_state=NS(setToolTip=lambda text: None), _studio_preferences=lambda: {},
              _autosave_worker_running=False, _autosave_generation=4,
              _autosave_deadline=deadline, _autosave_timer=NS(start=starts.append),
              _capture_studio_state=lambda: captures.append('capture'), _live_view_fields=dict,
              _start_autosave_worker=captures.append)
    for clock.now in (13., 19.95):
        studio_ui.SubtitleStudioPage._remember_context_tab(page, 2)
        studio_ui.SubtitleStudioPage._autosave(page)
    assert starts == [200, 50] and not captures
    assert deadline.dirty_since == deadline.last_edit_at == 10
    clock.now = 20.
    studio_ui.SubtitleStudioPage._autosave(page)
    assert captures == ['capture', 4] and deadline.saving


def test_qc_deferral_bounded_explicit_review_and_project_change(monkeypatch):
    from twobyteasr.studio import studio_review_ui as review

    starts, calls = [], []
    clock = NS(now=1.)
    monkeypatch.setattr(review, 'perf_counter', lambda: clock.now)
    page = NS(project=object(), video=NS(_paused=True),
              _review_publish_timer=NS(start=starts.append),
              _start_chunked_qc_scan=lambda: calls.append(clock.now))
    queue = review.StudioReviewMixin._queue_review_publication
    publish = review.StudioReviewMixin._publish_review_when_idle
    queue(page)
    clock.now = page._last_editor_input = 1.35
    publish(page)
    assert starts == [350, 200] and not calls
    queue(page)
    clock.now = page._last_editor_input = 2.6
    publish(page)
    assert calls == [2.6]
    queue(page)
    page._pending_review_start = (id(page.project), 1)
    publish(page)
    assert calls == [2.6, 2.6]
    queue(page)
    page.project = object()
    publish(page)
    assert len(calls) == 2


def test_trial_matches_full_command_without_copying_project_or_scanning_rows():
    from copy import deepcopy
    from PySide6.QtWidgets import QApplication
    from twobyteasr.caption_style.caption_layer_transform import displayed_layer
    from twobyteasr.caption_style.motion_application import motion_command
    from twobyteasr.caption_style.motion_controls_ui import MotionWorkflow
    from twobyteasr.caption_style.motion_inspector_ui import demo_project
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot

    app = QApplication.instance() or QApplication([])
    project = demo_project({'type': 'soft_pop'})
    project.generation_metadata['translations'] = {'card': 'Translation'}
    cue = project.cues[0]
    project.effects['prior'] = {'entry': {'type': 'none'}, 'exit': {'type': 'fade', 'duration': 420}}
    cue.transform['language_motion'] = {'translation_effect_id': 'prior', 'linked': False}
    original = deepcopy(project)
    workflow = MotionWorkflow.__new__(MotionWorkflow)
    snapshots = []
    sample = NS(set_snapshot=snapshots.append)
    workflow.page = NS(session=NS(_cue_lookup={'card': cue}), project=project,
                       selected_cue_id='card', motion_sample=sample,
                       motion_language=NS(currentData=lambda: language))
    motion = {'entry': {'type': 'float_up'}, 'exit': {'type': 'fade'},
              'loop': {'type': 'loop_breathe'}}
    words = {'type': 'word_reveal'}
    class NoScan(list):
        def __iter__(self):
            raise AssertionError('stage trial should not iterate captions')

    project.cues = NoScan([cue])
    for language, requested in (('original', motion), ('linked', motion),
                                ('translation', motion), ('translation', None)):
        expected = deepcopy(original)
        command = motion_command(expected, [cue.id], motion=requested, words=words, language=language)
        command.redo()
        rendered = expected.cues[0]
        if language == 'translation':
            assert rendered.effect_id == 'card'
            rendered = displayed_layer(expected, rendered, language)
            assert rendered is not None and rendered.text == 'Translation'
            translated = expected.effects[rendered.effect_id]
            assert 'word_highlight' not in translated
            if requested is None:
                assert translated['entry']['type'] == 'fade' and translated['entry']['duration'] == 250
                assert translated['exit']['duration'] == 420
            else:
                assert translated['entry']['type'] == 'float_up'
        else:
            assert expected.effects[rendered.effect_id]['word_highlight']['type'] == 'word_reveal'
        committed = build_visual_cue_snapshot(expected, rendered.id, resolved_cue=rendered)
        workflow.preview(trial=(requested, words))
        assert snapshots[-1].stable_hash() == committed.stable_hash()
        assert cue == original.cues[0] and project.effects == original.effects
        command.undo()
        assert expected.cues[0].effect_id == 'card' and expected.cues[0].transform == cue.transform
    assert app is QApplication.instance()


def test_visible_motion_tiles_resume_and_prioritize_search(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication, QComboBox, QSpinBox
    from twobyteasr.caption_style import motion_card_prefs, motion_inspector_ui as motion

    app = QApplication.instance() or QApplication([])
    prefs = motion_card_prefs.CardPrefs(tmp_path)
    monkeypatch.setattr(motion_card_prefs, 'prefs', lambda: prefs)
    page = NS(effect_preset=QComboBox(), effect_exit=QComboBox(), effect_loop=QComboBox(),
              effect_strength=QComboBox(), effect_duration=QSpinBox(), effect_out_duration=QSpinBox(),
              motion_word_color=QComboBox(), motion_word_mode=QComboBox())
    inspector = motion.MotionInspector(NS(page=page, begin_gesture=lambda: None, end_gesture=lambda: None,
                                          stop_trying=lambda: None))
    try:
        inspector.resize(430, 650)
        inspector.show()
        app.processEvents()
        first = dict(inspector._cards)
        assert 0 < len(first) < len(motion.CHOICES['entry'])
        assert inspector._tile_timer.isActive()
        inspector.hide()
        assert not inspector._tile_timer.isActive()
        inspector._continue_tiles()
        assert inspector._cards == first
        last = motion.CHOICES['entry'][-1][0]
        inspector.show_only({f'motion:entry:{last}'})
        inspector.show()
        app.processEvents()
        assert inspector._tile_timer.isActive()
        inspector._continue_tiles()
        assert inspector._cards['entry', last].isVisible()
        inspector.show_only(None)
        assert all(inspector._cards[k] is tile and tile.isVisible() for k, tile in first.items())
    finally:
        inspector.close()
        inspector.deleteLater()
