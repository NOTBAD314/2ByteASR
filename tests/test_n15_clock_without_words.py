"""An evidence clock on disk does not by itself authorize restoring deleted words."""
from copy import deepcopy
import pytest
from tests.writer_desk import spoken
from twobyteasr.projects.studio_project import SubtitleProject, save_project, load_project
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.timeline.studio_caption_timeline import KEY, CLOCK, recover_caption_words
from twobyteasr.recognition.cue_word_alignment import cue_words


@pytest.mark.parametrize("mode", ["complete", "deleted", "cut", "edited"])
def test_old_measured_project_keeps_its_own_clock(tmp_path, mode):
    movie = tmp_path / "sample.mp4"
    movie.write_bytes(b"synthetic")
    data = spoken(movie, [("c", 1600, 2600, [("响", 1600, 1880), ("声", 2030, 2600)])])
    row = data["studio_state"][KEY]["instances"]["c"]
    row.update(words=[], word_base_words=[], word_alignment="missing_word_timestamps")
    row[CLOCK] = 0
    if mode == "deleted":
        row.update(word_alignment="no_complete_surviving_token", needs_review="ripple_boundary_requires_manual_text_review:no_complete_surviving_token")
    elif mode == "cut":
        row["evidence_clock_spliced"] = True
        row["word_base_interval"] = [1900, 2000]
    elif mode == "edited":
        data["cues"][0]["text"] = "人工稿"
    original = SubtitleProject.from_dict(data)
    source = tmp_path / "legacy.2byteproj"
    save_project(original, source)
    stamp = source.read_bytes()
    loaded = load_project(source)
    before = deepcopy(loaded.asr_evidence)
    item = prepare(loaded)
    words, reason = cue_words(item, item.cues[0], allow_realign=False)
    receipt = item.studio_state[KEY]["instances"]["c"]
    if mode == "complete":
        assert [(w.text, w.start_ms, w.end_ms) for w in words] == [("响", 1600, 1880), ("声", 2030, 2600)]
        assert receipt[CLOCK] == 0 and receipt["word_recovery"]["source"] == "project_asr_evidence"
    else:
        assert words == () and not receipt["words"]
        assert recover_caption_words(item, allow_realign=False) == 0
        if mode == "edited":
            assert item.cues[0].text == "人工稿"
    assert item.asr_evidence == before and source.read_bytes() == stamp
