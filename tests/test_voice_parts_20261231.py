"""2026-12-31 A film recognized in two parts: the streamer was S00 in one and S05 in the other.

The comparison heard them (.73 whole, .52 for the weakest halves), did not join them, and the window did not
offer them either. The numbers below are the ones of that film.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from tests.test_speaker_manager_cards import _page
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.recognition import scoped_voiceprint as voiceprint
from twobyteasr.recognition.speaker_recovery import candidate_snapshot
from twobyteasr.recognition.voiceprint_clustering import cluster_anchors
from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog

APP = QApplication.instance() or QApplication([])
FIRST, SECOND, GUEST = "R001_S00", "R002_S00", "R002_S01"
SCOPES = {FIRST: 1, SECOND: 2, GUEST: 2}


def turns(label, start, count, length=5., step=8.):
    return [dict(speaker=label, start=start + n * step, end=start + n * step + length, text=f"{label} {n}")
            for n in range(count)]


def film():
    """Two parts of a quarter of an hour, the streamer in both, a guest who says less in the second."""
    return turns(FIRST, 0, 110) + turns(SECOND, 1000, 110) + turns(GUEST, 1005.2, 60, length=2.4)


def heard(rows, voice):
    """What the worker gives back: one voiceprint per piece, or two halves and a whole of a short label."""
    found = {}
    for sample in voiceprint.sample_windows(rows):
        keys = [f"#p{sample['id']}"] if sample.get("piece") else [f"#{sample['part']}", "#w"]
        for key in keys:
            value = np.asarray(voice(sample), dtype=float)
            found["0|" + sample["label"] + key] = (value / np.linalg.norm(value)).tolist()
    return found


def compare(rows, voice):
    return voiceprint.proposals(rows, voiceprint.sample_windows(rows), heard(rows, voice))


def near(similarity, axis):
    """A voice this similar to ``[1, 0, 0, 0]``."""
    value = np.zeros(4)
    value[0], value[axis] = similarity, np.sqrt(1 - similarity ** 2)
    return value


# ---------------------------------------------------------------- what is listened to
def test_a_voice_that_talks_for_minutes_is_heard_all_through_the_recording():
    rows = turns(FIRST, 0, 110, length=7.)
    for part in (0, 1):
        places = [sample["start"] / 880 for sample in voiceprint.sample_windows(rows) if sample["part"] == part]
        assert min(places) < .15 and max(places) > .85, places      # the first turns only, before


def test_a_song_inside_a_long_voice_is_left_out_of_it():
    def voice(sample):
        return [0, 0, 0, 1.] if sample["label"] == FIRST and sample["start"] < 120 else [1., .2, 0, 0]
    report = compare(film(), voice)
    assert report["across"][FIRST]["agreeing"] < report["across"][FIRST]["pieces"]
    assert any({FIRST, SECOND} <= set(group) for group in report["automatic_groups"])


def test_a_label_that_holds_two_voices_is_not_joined_and_says_so():
    def voice(sample):
        n = int(sample["start"]) // 8
        return np.eye(5)[n % 4 if sample["label"] == FIRST else 4]
    report = compare(film(), voice)
    assert not any(FIRST in group for group in (*report["groups"], *report["automatic_groups"]))
    assert ([FIRST, SECOND], "mixed") in voiceprint.left_out(report, [])


def test_every_piece_of_the_film_comes_back_in_its_place(tmp_path):
    import wave
    from twobyteasr.system.platform_media import ffmpeg_tool
    ffmpeg = ffmpeg_tool()
    if not ffmpeg.is_file():
        pytest.skip("no ffmpeg in this checkout")
    second = np.arange(16000)
    sound = np.concatenate([np.full(16000, 100 * (n + 1)) + second % 7 for n in range(40)]).astype("<i2")
    with wave.open(str(tmp_path / "film.wav"), "wb") as target:
        target.setparams((1, 2, 16000, 0, "NONE", ""))
        target.writeframes(sound.tobytes())
    samples = [dict(start=n + .1, end=n + .1 + (.7 if n % 2 else .8)) for n in range(0, 39)]
    parts = voiceprint.decode_sample_windows(tmp_path / "film.wav", samples, ffmpeg=ffmpeg)
    assert [len(part) for part in parts] == [round((item["end"] - item["start"]) * 16000) for item in samples]
    assert [round(float(np.median(part)) * 32768 / 100) for part in parts] == [n + 1 for n in range(0, 39)]


# ---------------------------------------------------------------- joining two parts
def joined(whole, lowest, rival=.2, seconds=30.):
    vectors = {FIRST: near(1, 1), SECOND: near(whole, 1), GUEST: near(rival, 2)}
    pairs = {tuple(sorted(pair)): dict(whole=round(float(vectors[pair[0]] @ vectors[pair[1]]), 4), lowest=lowest,
                                       half_median=lowest) for pair in ((FIRST, SECOND), (FIRST, GUEST), (SECOND, GUEST))}
    scored = {pair: dict(whole=item["whole"], lowest=item["lowest"], same_request=SCOPES[pair[0]] == SCOPES[pair[1]],
                         half_scores=[item["lowest"]] * 4) for pair, item in pairs.items()}
    groups, _steps = cluster_anchors(vectors, scored, set(), SCOPES, dict.fromkeys(SCOPES, seconds))
    return any({FIRST, SECOND} == set(group) for group in groups)


def test_the_two_parts_of_that_film_are_joined():
    assert joined(.7345, .5183)


@pytest.mark.parametrize("case", [dict(whole=.66, lowest=.5183), dict(whole=.7345, lowest=.42),
                                  dict(whole=.7345, lowest=.5183, rival=.62), dict(whole=.7345, lowest=.5183, seconds=9.)])
def test_weaker_evidence_does_not_join_two_people_unasked(case):
    assert not joined(**case)


def test_two_different_people_stay_apart_and_the_window_can_say_why():
    report = compare(film(), lambda sample: near(.3, 1) if sample["label"] == SECOND else near(1, 1)
                     if sample["label"] == FIRST else near(.1, 2))
    assert report["groups"] == [] == report["automatic_groups"]
    assert voiceprint.left_out(report, []) == [([FIRST, SECOND], "different")]


def test_a_doubtful_streamer_is_offered_not_joined():
    report = compare(film(), lambda sample: near(.42, 1) if sample["label"] == SECOND else near(1, 1)
                     if sample["label"] == FIRST else near(.1, 2))
    assert report["automatic_groups"] == []
    assert voiceprint.offers(report)[0] == [FIRST, SECOND]


@pytest.mark.parametrize("seconds,offered", [(.6, True), (30., False)])
def test_talking_at_once_is_never_joined_and_only_a_brush_at_the_seam_is_still_offered(seconds, offered):
    rows = film()
    rows.append(dict(speaker=SECOND, start=876.5, end=876.5 + seconds, text="接缝"))
    rows.append(dict(speaker=FIRST, start=876.2, end=876.2 + seconds, text="接缝"))
    report = compare(rows, lambda sample: near(.1, 2) if sample["label"] == GUEST else near(1, 1))
    assert report["automatic_groups"] == []
    assert any({FIRST, SECOND} <= set(group) for group in voiceprint.offers(report)) is offered
    if not offered:
        assert ([FIRST, SECOND], "overlap") in voiceprint.left_out(report, [])


# ---------------------------------------------------------------- 说话人管理
def project(rows, report=None, **processing):
    cues = [StudioCue(f"c{n}", round(row["start"] * 1000), round(row["end"] * 1000), row["text"], speaker_id=row["speaker"])
            for n, row in enumerate(sorted(rows, key=lambda row: row["start"]))]
    labels = list(dict.fromkeys(cue.speaker_id for cue in cues))
    result = SubtitleProject(media=StudioMedia("film.mp4", duration_ms=2_000_000), cues=cues,
                             speakers=[StudioSpeaker(label) for label in labels])
    result.generation_metadata["speaker_recovery"] = candidate_snapshot(rows, labels, source="native")
    result.generation_metadata["speaker_recovery"]["processing"] = dict(
        mode="native", primary_backend="api", voiceprint_review=report or processing)
    return result


def of_that_film(rows):
    """The report 1.3.x saved for that film: a candidate, joined to nobody."""
    report = compare(rows, lambda sample: near(.1, 2) if sample["label"] == GUEST else near(1, 1))
    score = next(item for item in report["pair_scores"] if set(item["labels"]) == {FIRST, SECOND})
    return dict(report, version="scoped-ecapa-review-v7-request-local-evidence", groups=[[FIRST, SECOND]],
                automatic_groups=[], automatic_support=[], leading=[], across={},
                pair_scores=[dict(score, whole=.7345, lowest=.5183, tier="review")])


@pytest.fixture
def manager():
    opened = []

    def make(film_project):
        dialog = SpeakerManagerDialog(_page(film_project))
        dialog.show()
        APP.processEvents()
        opened.append(dialog)
        return dialog
    yield make
    for dialog in opened:
        dialog.close()
        dialog.page.deleteLater()


def bridged(rows):
    """That film after recognition closed the short gaps between its captions."""
    result = project(rows, of_that_film(rows))
    for cue in result.cues[::3]:
        cue.end_ms += 120
    return result


def captions(film_project):
    return [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in film_project.cues]


def test_an_existing_project_offers_what_its_recognition_heard(manager):
    dialog = manager(bridged(film()))
    assert dialog.voiceprint_button.text() == "查看声纹候选"
    assert dialog._voiceprint_report["groups"][0] == [FIRST, SECOND]


def test_two_main_speakers_are_still_offered_and_two_names_are_not(manager):
    film_project = bridged(film())
    film_project.generation_metadata["speaker_recovery"]["roles"].update({FIRST: "main", SECOND: "main"})
    dialog = manager(film_project)
    assert dialog._voiceprint_report["groups"] == [[FIRST, SECOND]]
    film_project = bridged(film())
    film_project.speakers[0].name, film_project.speakers[1].name = "洛克", "兔白"
    assert manager(film_project)._voiceprint_report is None


def test_joining_is_one_undo_step_and_keeps_words_and_times(manager):
    dialog = manager(bridged(film()))
    before, count = captions(dialog.page.project), len(dialog.page.project.speakers)
    dialog.voiceprint_button.click()
    window = dialog._voiceprint_dialog
    assert "很像" in window.ticks[0].text() and "73%" in window.ticks[0].text() and window.ticks[0].isChecked()
    window.merge_tile.click()
    assert len(dialog.page.project.speakers) == count - 1 and captions(dialog.page.project) == before
    assert {cue.speaker_id for cue in dialog.page.project.cues} == {FIRST, GUEST}
    assert dialog.page.undo_stack.count() == 1
    dialog.page.undo_stack.undo()
    assert len(dialog.page.project.speakers) == count and captions(dialog.page.project) == before
    assert SECOND in {cue.speaker_id for cue in dialog.page.project.cues}


def test_a_row_that_is_not_ticked_stays_as_it_was(manager):
    dialog = manager(bridged(film()))
    dialog.voiceprint_button.click()
    window = dialog._voiceprint_dialog
    window.ticks[0].setChecked(False)
    assert not window.merge_tile.isEnabled()
    window.close_tile.click()
    assert dialog.page.undo_stack.count() == 0 and dialog.voiceprint_button.text() == "查看声纹候选"


def test_captions_given_to_somebody_else_since_are_not_offered(manager):
    film_project = bridged(film())
    for cue in film_project.cues:
        if cue.speaker_id == SECOND:
            cue.speaker_id = GUEST
    assert manager(film_project)._voiceprint_report is None


def test_a_comparison_that_never_ran_is_said_and_the_missing_model_has_a_way(manager, monkeypatch, tmp_path):
    media = tmp_path / "film.mp4"
    media.write_bytes(b"0")
    film_project = project(film(), status="unavailable", reason="model missing")
    film_project.media.path = str(media)
    dialog = manager(film_project)
    assert "没能比对声纹" in dialog.banner_text.text()
    asked = []
    monkeypatch.setattr("twobyteasr.timeline.studio_edit_sequence.sequence_of",
                        lambda _project: SimpleNamespace(is_identity=lambda: True, source_path=str(media)))
    monkeypatch.setattr("twobyteasr.runtime_paths.resolve_model_dir", lambda *_a, **_k: tmp_path / "nothing")
    monkeypatch.setattr("twobyteasr.app.candy_message.open_candy", lambda _parent, chosen, **said: asked.append(said))
    dialog.page.project.video_tracks = [SimpleNamespace(clips=[1])]
    dialog._voiceprint_clicked()
    assert "声纹模型" in asked[0]["heading"] and "模型工坊" in asked[0]["detail"]
