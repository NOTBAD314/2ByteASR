"""Replay the reported API row without requiring the user or a network credential."""
import wave

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest


def test_stage_five_then_delivery_and_window(tmp_path):
    import moss_firered_pipeline as pipeline
    import subtitle_core as core
    from twobyteasr.projects.studio_project import create_studio_outputs, load_project
    from twobyteasr.recognition.pipeline_runtime import finalize_cues
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules.language_rules import language_scope
    from twobyteasr.subtitle_rules.timing import finish_display_handoffs
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    path = tmp_path / 'timeline.wav'
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 2, 16000, 0, 'NONE', ''))
        stream.writeframes(bytes(811*32000))
    rows = [dict(start=8*i+.1, end=8*i+1.8, text=f'到这里了{i}', speaker='S00') for i in range(97)]
    rows.append(dict(start=809.658, end=809.677, text='看', speaker='S00',
                     tokens=[dict(start=809.658, end=809.677, text='看')]))
    context = RuntimeContext(task_language='zh', dialogue_coverage_mode='all_dialogue')
    with language_scope('zh'), activate_runtime_context(context, legacy=core):
        segments = core.run_timed_stage(5, 7, '建立统一主稿', 'CPU',
            lambda: pipeline.build_alternate_primary_segments(rows, [], core, 'api'))
        segments = core.deserialize_segments(core.serialize_segments(segments))
        accepted = pipeline.apply_alternate_dialogue_coverage(segments, rows, [], [], 811., core, 'api', context)
        assert (accepted[97].start, accepted[97].end) == (809.658, 809.677)
        cues = core.run_timed_stage(6, 7, '本地规则断句', 'CPU',
            lambda: core.group_subtitles(accepted, use_ai=False))
        final = core.run_timed_stage(7, 7, '最终时间轴', 'CPU',
            lambda: finalize_cues(cues, accepted, [], [], 811., 60, core))
        finish_display_handoffs(final, stage='delivery')
        assert core.final_text_conservation_differences(final, accepted) == []
        result = create_studio_outputs(path, final, txt_path='', segments=accepted,
            target_project_path=tmp_path/'result.2byteproj', decoded_audio_seconds=811.)
    assert load_project(result['project']).cues[-1].text == '看'
    page = SubtitleStudioPage()
    page.resize(1350, 860)
    page.show()
    try:
        page.open_project(str(result['project']), skip_dirty_guard=True)
        for _ in range(100):
            QTest.qWait(50)
            if page.project is not None and page.project.cues:
                break
        assert page.isVisible() and page.project.cues[-1].text == '看'
        page.select_cue(page.project.cues[-1].id)
        QTest.qWait(240)
        assert page.project.cues[-1].id in page.selected_cue_ids()
        assert not page.grab().isNull()
    finally:
        page.close_page()
        page.close()
        app.processEvents()
