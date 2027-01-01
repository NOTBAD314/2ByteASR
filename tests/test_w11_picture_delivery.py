from twobyteasr.projects.studio_project import (PROJECT_SUFFIX, StudioCue, StudioMedia, SubtitleProject,
                                                 create_studio_outputs, load_project)
from twobyteasr.recognition import nextgen_picture
from twobyteasr.recognition.recognition_result import media_identity_for_task
from twobyteasr.recognition.visual_glossary_bridge import analyze_project
from twobyteasr.recognition.transcript_data import SubtitleCue
from tests.test_w11_multimodal_context import make_clip
from tests.test_w11_visual_glossary import Replay


def test_actual_project_receives_scoped_layout_and_spelling_not_replacement(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    movie = make_clip(tmp_path / "episode.mp4")
    monkeypatch.setattr(nextgen_picture, "analyze_project",
                        lambda project, **kwargs: analyze_project(project, ocr=True, backend=Replay()))
    original = "拿到月影箭了"
    target = tmp_path / "result" / ("episode" + PROJECT_SUFFIX)
    result = create_studio_outputs(movie, [
        SubtitleCue(1, .40, .96, original),
        SubtitleCue(2, 1.04, 1.9, original),
    ], txt_path="", target_project_path=target, decoded_audio_seconds=3.,
        generation_metadata={"job_id": "w11-picture", "media_identity": media_identity_for_task(movie)})
    project = load_project(result["project"])
    assert [c.text for c in project.cues] == [original, original]
    assert project.cues[0].end_ms == 960
    assert not project.glossary_ids
    info = project.generation_metadata["asr_nextgen"]
    assert "picture" in info, info
    picture = info["picture"]
    assert picture["cuts_ms"] == [1000, 2000] and picture["ocr_calls"] == 4
    left, right = picture["suggestions"]
    assert left["spelling"] == "拿到月影剑了" and not right["spelling"]
    assert left["end_ms"] == right["start_ms"] == 1000
    assert .20 < left["bottom_ratio"] < .36
    assert left["terms"] == ["月影剑"] and right["terms"] == ["白雪港"]


def test_protected_captions_receive_no_mutating_proposal(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    movie = make_clip(tmp_path / "episode.mp4")
    project = SubtitleProject(StudioMedia(str(movie), duration_ms=3000),
                              cues=[StudioCue("owned", 550, 960, "拿到月影箭了")])
    project.validate()
    context, glossary = analyze_project(project, ocr=True, backend=Replay())
    assert nextgen_picture.picture_suggestions(project, context, glossary, protected=["owned"]) == ()
