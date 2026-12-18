"""Abridged, synthetic replays of reported MAI seam and delivery failures."""
import pytest

from twobyteasr.recognition import mai_boundaries as mai
from twobyteasr.recognition.transcript_data import SubtitleCue
from twobyteasr.subtitle_rules import timing
from twobyteasr.subtitle_rules.ai_boundary_policy import break_candidates, inspect, select_model_boundary_domain
from twobyteasr.subtitle_rules.grouping_quality import BoundaryQuality, SourceIndex
from twobyteasr.subtitle_rules.grouping_quality_request import QualityRetryBudget, correction_regression


def test_mai_finalizes_reported_display_gaps_without_shortening_natural_pause(monkeypatch):
    events = {}
    monkeypatch.setattr(timing, 'record_run_event', lambda event, **row: events.update({event:row}))
    pairs = [(62.4, 64.633, 65.200), (75., 76., 76.016),
             (82., 83., 83.017), (88., 89., 89.084), (95., 96., 96.117)]
    rows = [c for i, (a,b,c) in enumerate(pairs) for c in (
        SubtitleCue(2*i+1, a, b, '这一句', speaker='A'),
        SubtitleCue(2*i+2, c, c+1., '接下一句', speaker='B'))]
    protected = SubtitleCue(11, 100., 101., '这一条锁住', speaker='A')
    protected.timing_locked = True
    rows.extend([protected, SubtitleCue(12,101.1,102.,'锁后对白',speaker='B')])
    rows.extend([SubtitleCue(13,104.,105.,'切镜头',speaker='A'),
                 SubtitleCue(14,105.1,106.,'另一场景',speaker='B')])
    mai.finish_delivery_display(rows, [], 108., {105_050}, 60.)
    assert round((rows[1].start - rows[0].end)*1000) == 567
    assert all(rows[i].end == rows[i+1].start for i in (2,4,6,8))
    assert rows[10].end == 101.
    assert rows[12].end <= 105.05 and rows[12].end < rows[13].start
    assert events['display_frame_relock']['stage'] == 'delivery'
    assert events['short_display_gap_bridge']['changed'] >= 4
    assert events['display_frame_relock']['moved_to_frame_grid'] > 0
    first = [(c.start,c.end) for c in rows]
    mai.finish_delivery_display(rows, [], 108., {105_050}, 60.)
    assert [(c.start,c.end) for c in rows] == first


def test_mai_emits_short_gap_audit_at_delivery(monkeypatch):
    events = {}
    monkeypatch.setattr(timing, 'record_run_event', lambda event, **row: events.update({event:row}))
    rows = [SubtitleCue(1,0.,1.,'一条'), SubtitleCue(2,1.1,2.,'二条')]
    mai.finish_delivery_display(rows, [], 2., [], 60.)
    assert rows[0].end == rows[1].start
    assert events['short_display_gap_bridge']['changed'] == 1
    assert events['display_frame_relock']['short_gaps_unresolved'] == 0


@pytest.mark.parametrize('left,right', [
    ('有点可以当做一','环的抽卡宣传了呢'),
    ('那现在我们就是相当于','是40抽抽了两个'),
    ('我看一下 他这个','六共鸣是什么效果啊'),
    ('我花了180抽 我抽了','5个了 我平均下来36抽一个'),
    ('好吧 后面两个就是很正常 首先呢','我们拥抱一下吧'),
    ('这不是通行区域啊 来','学会了什么'),
])
def test_mai_rejects_reported_bad_seams_even_with_pause(left,right):
    split = len(SourceIndex.build(left).content)
    q = BoundaryQuality(left+' '+right)
    q.mai_pause_aware = q.commercial_rules = True
    q.measured_edges, q.acoustic_starts, q.acoustic_ends = {}, {}, {}
    q.pauses[split] = .72
    select_model_boundary_domain(q)
    assert split not in break_candidates(q)
    assert any(row['start']==row['end']==split and row['kind']=='semantic_boundary'
               for row in inspect(q,[split,q.total]))
    assert correction_regression(q,[q.total],[split,q.total],0,q.total)


def test_mai_budget_siblings_do_not_starve_round_one_and_task_limit_holds():
    b = QualityRetryBudget(requests=7, tokens=4096)
    b.register_batches([2,3])
    assert b.take(640, batch_index='2.2', windows=2, child_round=1)
    reserved = [b.take(640, batch_index='2.1', windows=n, child_round=1) for n in [6,6,1]]
    assert [item[0] for item in reserved] == [352,352,256]
    assert not b.take(640, batch_index='2.1', windows=1, child_round=1)
    assert b.refusal_reason('2.1', child_round=1) == 'child_round_limit'
    assert all(b.take(640, batch_index='2.1', windows=6, child_round=2) for _ in range(3))
    assert not b.take(640, batch_index='3', windows=1, child_round=1)
    assert b.refusal_reason('3', child_round=1) == 'task_request_limit'



def test_complete_media_run_saves_mai_handoffs_in_project_export_and_report(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    import shutil
    import time
    import wave
    import subtitle_core as core
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE, MediaMetadataSnapshot
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.projects.subtitle_import import read_subtitles
    from twobyteasr.providers.mai_transcribe import GATEWAY_25, OPENROUTER_PROTOCOL
    from twobyteasr.recognition.pipeline_runtime import complete_media_run
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules.language_rules import language_scope

    source, target = tmp_path/'fixture.wav', tmp_path/'结果.2byteproj'
    with wave.open(str(source), 'wb') as stream:
        stream.setparams((1,2,16000,0,'NONE',''))
        stream.writeframes(bytes(4*16000*2))
    if not GLOBAL_MEDIA_SERVICE.ffprobe_path.is_file():
        if probe := shutil.which('ffprobe'):
            monkeypatch.setattr(GLOBAL_MEDIA_SERVICE, 'ffprobe_path', Path(probe))
        else:
            stat = source.stat()
            metadata = MediaMetadataSnapshot(str(source), stat.st_size, stat.st_mtime_ns,
                4000, False, True, audio_codec='pcm_s16le', sample_rate=16000, channels=1)
            monkeypatch.setattr(GLOBAL_MEDIA_SERVICE, 'metadata', lambda *_a, **_kw: metadata)
    context = RuntimeContext(task_language='zh', media_path=str(source), studio_project_path=str(target),
        asr_endpoint_snapshot=dict(model=GATEWAY_25,protocol=OPENROUTER_PROTOCOL),
        asr_settings_snapshot=dict(switches=dict(home_export_format='srt')))
    rows = [SubtitleCue(1,0,1.,'第一句'), SubtitleCue(2,1.084,2.,'再说第二句')]
    with language_scope('zh'), activate_runtime_context(context,legacy=core):
        from twobyteasr.recognition.recognition_result import media_identity_for_task
        monkeypatch.setattr(core, 'PRIMARY_ASR_BACKEND', 'api')
        context.media_identity = media_identity_for_task(source, context)
        core.begin_media_report(source,{})
        _, srt_path, _ = complete_media_run(cues=rows, segments=[], file_index=1, file_total=1,
            started=time.perf_counter(), audio_seconds=4., timeline_fps=60.,
            txt_path='', srt_path='', stage_index=1, stage_total=1, legacy=core,
            runtime_context=context, background_lyrics={})
    project = load_project(target)
    actual_srt = read_subtitles(srt_path).rows
    assert project.cues[0].end_ms == project.cues[1].start_ms == 1100
    assert actual_srt[0].end_ms == actual_srt[1].start_ms == 1100
    report_path, _ = core.task_reporting.report_paths_for_media(source)
    with open(report_path, encoding='utf-8') as stream:
        events = {e['event']: e for e in json.load(stream)['events']}
    assert events['display_frame_relock']['short_gaps_unresolved'] == 0
    assert events['short_display_gap_bridge']['changed'] == 1
