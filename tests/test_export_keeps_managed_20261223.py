"""Looking at a project for an export leaves it on Studio's fast editing path (2026-12-23)."""
from twobyteasr.exports import export_timeline
from twobyteasr.exports.export_issues import export_issues
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.projects import save_ownership
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project


def _saved(tmp_path):
    evidence = {f's{i}': dict(id=f's{i}', text='你好', start_ms=i * 1000, end_ms=i * 1000 + 800, words=[
        dict(text='你', start_ms=i * 1000, end_ms=i * 1000 + 400), dict(text='好', start_ms=i * 1000 + 400, end_ms=i * 1000 + 800)])
        for i in range(80)}
    project = SubtitleProject(media=StudioMedia('film.mp4', duration_ms=90_000, width=1280, height=720), asr_evidence=evidence,
                              cues=[StudioCue(f'c{i}', i * 1000, i * 1000 + 800, '你好', evidence_refs=[f's{i}']) for i in range(80)])
    return save_project(project, tmp_path / 'film.2byteproj')


def test_the_export_page_s_checks_do_not_borrow_the_captions(tmp_path):
    project = load_project(_saved(tmp_path), defer_caption_index=True)
    save_ownership.bind_studio_reader(project)
    owner = vars(project)['_formal_owner']
    assert owner.studio_bound and not owner.legacy
    assert export_issues(project) == ()
    snapshot = export_timeline.export_project_snapshot(project, width=1920, height=1080)
    assert [cue.text for cue in snapshot.cues] == ['你好'] * 80
    capture_video_graph(project)
    assert not owner.legacy and 'cues' not in vars(project)


def test_marks_added_for_one_export_are_the_ones_studio_would_show(tmp_path):
    """The copy that is drawn has no recognition evidence; the marks still follow what was heard."""
    from twobyteasr.subtitle_rules.punctuation_style import MODE_ADD, NO_END_MARK_KEY, use_mode
    rows = [('这个角色我抽了', 0), ('三百次', 850), ('还是没有出', 1700), ('算了', 2550)]
    raw = '这个角色我抽了。三百次，还是没有出。算了。'
    text, parts, at = '这个角色我抽了三百次还是没有出算了', {}, 0
    cues = [StudioCue(f'c{i}', start, start + 800, words, evidence_refs=['segment:1']) for i, (words, start) in enumerate(rows)]
    for cue in cues:
        parts[cue.id] = dict(parts=[dict(source_id='1', char_start=at, char_end=at + len(cue.text), raw_text=cue.text)])
        at += len(cue.text)
    cues += [StudioCue(f'f{i}', 10_000 + i * 2000, 11_000 + i * 2000, '你好', evidence_refs=['segment:1']) for i in range(80)]
    project = SubtitleProject(media=StudioMedia('film.mp4', duration_ms=180_000, width=1280, height=720), cues=cues,
                              asr_evidence={'segment:1': dict(id='segment:1', text=text, start_ms=0, end_ms=3400,
                                                              caption_arbitration=dict(provider_source=dict(raw_sentence_text=raw)))},
                              generation_metadata=dict(language=dict(code='zh'), segmentation_source_spans=dict(cues=parts)))
    path = save_project(project, tmp_path / 'heard.2byteproj')
    expected = ['这个角色我抽了。', '三百次', '还是没有出。', '算了。']
    managed = load_project(path, defer_caption_index=True)
    save_ownership.bind_studio_reader(managed)
    for source in (load_project(path), managed):
        snapshot = export_timeline.export_project_snapshot(source, punctuation_mode=MODE_ADD)
        assert [cue.text for cue in snapshot.cues][:4] == expected
        part = export_timeline.export_project_snapshot(source, start_ms=800, end_ms=2400, punctuation_mode=MODE_ADD)
        assert [cue.text for cue in part.cues][0] == '三百次'
    assert not vars(managed)['_formal_owner'].legacy and 'cues' not in vars(managed)
    whole = load_project(path)
    use_mode(whole, MODE_ADD)       # the workbench's own switch reads the project itself
    assert [cue.appearance_override.get(NO_END_MARK_KEY) for cue in whole.cues[:4]].count(None) == 3
