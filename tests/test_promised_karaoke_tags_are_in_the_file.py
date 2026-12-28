"""Every caption the export window counts as karaoke has its tags in the ASS file, with its letters and times."""
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.effect_dsl import validate_effect
from twobyteasr.exports import ass_projection_batch as batch
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.exports.subtitle_text_options import SubtitleTextOptions
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules import karaoke_timing as kt
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions

TEXT = "今天一起唱歌"
MARKS = [100, 300, 500, 700, 900, 1100, 1500]
RED = dict(start=2, end=4, color="#FF0000")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def project_of(count=1, text=TEXT, marks=MARKS, speakers=("S00",), effects=None):
    cues = []
    for index in range(count):
        cue = StudioCue(f"c{index}", index * 2000, index * 2000 + 1500, text,
                        speaker_id=speakers[index % len(speakers)], effect_id="none")
        cue.transform = dict(cue.transform, karaoke=kt.make_timing(
            text, 1500, "char", kt.split_units(text, "char"), marks, "manual"))
        cues.append(cue)
    project = SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=count * 2000 + 1000), cues=cues,
                              speakers=[StudioSpeaker(sid, "歌手" + sid) for sid in speakers])
    for name, effect in (effects or {}).items():
        project.effects[name] = validate_effect(effect)
    project.validate()
    ensure_independent_captions(project)
    return project


def mark(project, index, *marks):
    cue = project.cues[index]
    cue.appearance_override = dict(cue.appearance_override, text_marks=[dict(item) for item in marks])


def written(project, folder, tag="kf", **options):
    """{speaker of the file: its Dialogue rows}."""
    made = export_subtitle_artifacts(project, folder, "歌", SubtitleExportOptions(
        formats=frozenset({"ass"}), karaoke_tag=tag, **options))
    return {item.speaker_id: [line for line in item.path.read_text("utf-8").splitlines()
                              if line.startswith("Dialogue:")] for item in made}


def milliseconds(clock):
    hours, minutes, seconds = clock.split(":")
    return round((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 1000)


def sung(row, tag="kf"):
    """[(letters, start, end)] of one event in project time; other tag blocks may stand between the letters."""
    fields = row.split(",", 9)
    at, units = milliseconds(fields[1]), []
    for block, letters in re.findall(r"\{([^}]*)\}([^{]*)", fields[9]):
        found = re.search(r"\\(kf|ko|k)(\d+)", block)
        if found:
            start, at = at, at + int(found[2]) * 10
            if letters:
                assert found[1] == tag
                units.append((letters, start, at))
        elif letters:
            units[-1] = (units[-1][0] + letters, *units[-1][1:])
    return units


def on_the_k_axis(cue):
    timing = kt.timing_of(cue)
    return [(timing["text"][a:b], cue.start_ms + start, cue.start_ms + end) for (a, b), start, end in
            zip(timing["spans"], timing["marks"], timing["marks"][1:])]


def tagged(rows):
    return sum(bool(re.search(r"\\k[fo]?\d", row)) for row in rows)


@pytest.fixture
def helpers(monkeypatch):
    """How many captions the helper processes handed back, per large export (None: they did not run)."""
    answers, real = [], batch.prepare_large_scope

    def watched(*args, **kwargs):
        rows = real(*args, **kwargs)
        answers.append(None if rows is None else len(rows))
        return rows
    monkeypatch.setattr(batch, "prepare_large_scope", watched)
    return answers


# ---- large exports ---------------------------------------------------------------------

@pytest.mark.skipif((os.cpu_count() or 1) < 2, reason="the helper processes need two processors")
@pytest.mark.parametrize("tag", ["kf", "k", "ko"])
def test_a_large_export_has_every_tag_and_still_uses_the_helpers(tmp_path, helpers, tag):
    project = project_of(3300)
    for index, cue in enumerate(project.cues):         # no two lines are sung alike
        shift = index % 90
        cue.transform["karaoke"]["marks"] = [at + shift - shift % 10 for at in MARKS[:-1]] + [1500]
    mark(project, 7, RED)
    rows = written(project, tmp_path, tag)[""]
    assert helpers == [3300]
    assert len(rows) == 3300
    for row, cue in zip(rows, project.cues):
        assert sung(row, tag) == on_the_k_axis(cue)
    assert r"\2c&H0000FF&" in rows[7]


@pytest.mark.skipif((os.cpu_count() or 1) < 2, reason="the helper processes need two processors")
def test_a_large_export_without_the_choice_has_no_tags(tmp_path, helpers):
    rows = written(project_of(3300), tmp_path, "")[""]
    assert helpers == [3300] and tagged(rows) == 0


# ---- marked words ----------------------------------------------------------------------

@pytest.mark.parametrize("tag", ["kf", "k", "ko"])
def test_a_coloured_word_is_written_with_its_colour_and_the_tags(tmp_path, tag):
    project = project_of()
    mark(project, 0, RED)
    row, = written(project, tmp_path, tag)[""]
    assert sung(row, tag) == on_the_k_axis(project.cues[0])
    # 今天 white, 一起 red, 唱歌 white until they are sung; the sung colour is set once and stays.
    assert re.findall(r"\\2c&H(\w{6})&", row) == ["FFFFFF", "0000FF", "FFFFFF"]
    before, after = row.split("一")
    assert before.endswith(r"\2c&H0000FF&}{\%s20}" % tag) and r"\2c&HFFFFFF&}{\%s20}唱" % tag in after
    assert len(re.findall(r"\\1c", row)) == 1


@pytest.mark.parametrize("attrs, tags", [
    (dict(bold=True), r"\\b\d+"), (dict(italic=True), r"\\i1"), (dict(strike=True), r"\\s1"),
    (dict(heading=1), r"\\fs1\d\d"), (dict(highlight=True), r"\\2c&H66D1FF&")])
def test_every_kind_of_mark_keeps_its_look_beside_the_tags(tmp_path, attrs, tags):
    project = project_of()
    mark(project, 0, dict(start=2, end=4, **attrs))
    row, = written(project, tmp_path)[""]
    assert sung(row) == on_the_k_axis(project.cues[0])
    assert re.search(r"\{[^}]*" + tags + r"[^}]*\}\{\\kf20\}一", row)


@pytest.mark.parametrize("tag, first, second, space", [("kf", 16, 16, 8), ("k", 1, 1, 38), ("ko", 1, 1, 38)])
def test_a_mark_that_begins_inside_a_sung_word_shares_its_time(tag, first, second, space):
    """A renderer fills a unit only up to a change of look: "ve" stayed red until "love" was over."""
    timing = kt.make_timing("I love you", 1200, "char", [(0, 2), (2, 7), (7, 10)], [0, 400, 800, 1200], "manual")
    text = kt.karaoke_ass_text(timing, tag, looks={0: "{A}", 4: "{B}", 6: "{C}"})
    assert text == (f"{{A}}{{\\{tag}40}}I {{\\{tag}{first}}}lo{{B}}{{\\{tag}{second}}}ve"
                    f"{{C}}{{\\{tag}{space}}} {{\\{tag}40}}you")


# ---- times -----------------------------------------------------------------------------

@pytest.mark.parametrize("entrance", ["float_up", "drop_in", "slide_soft"])
def test_an_entrance_that_moves_does_not_start_the_song_again(tmp_path, entrance):
    """The entrance was cut into five events, each with all the tags from the start: up to 180 ms late."""
    project = project_of(effects={"in": {"entry": {"type": entrance}, "exit": {"type": "soft_fade"}}})
    project.cues[0].effect_id = "in"
    rows = written(project, tmp_path)[""]
    assert [sung(row) for row in rows] == [on_the_k_axis(project.cues[0])]
    assert r"\move(" in rows[0] and r"\alpha&HFF&" in rows[0]


def test_an_entrance_without_tags_is_still_eased(tmp_path):
    project = project_of(effects={"in": {"entry": {"type": "float_up"}, "exit": {"type": "none"}}})
    project.cues[0].effect_id = "in"
    assert len(written(project, tmp_path, "")[""]) == 5


@pytest.mark.parametrize("mode", ["both", "per_speaker"])
def test_a_line_held_over_a_gap_keeps_its_tags_in_the_file_of_its_speaker(tmp_path, mode):
    """That file shows the caption without the time added until the other singer begins."""
    project = project_of(2, speakers=("S00", "S01"))
    first = project.cues[0]
    first.transform = dict(first.transform, display_handoff=dict(
        successor_id=project.cues[1].id, successor_speaker="S01", speech_evidence_changed=False,
        display_interval_ms=[0, 1500], base_display_interval_ms=[0, 1300]))
    files = written(project, tmp_path, speaker_mode=mode)
    axis = on_the_k_axis(first)
    assert sung(files["S00"][0]) == [*axis[:-1], ("歌", 1100, 1300)]
    assert sung(files["S01"][0]) == on_the_k_axis(project.cues[1])
    if mode == "both":
        assert sung(files[""][0]) == axis


@pytest.mark.parametrize("line_break", ["\n", "\r\n", "\u2028"])
def test_every_kind_of_line_break_carries_the_tags(tmp_path, line_break):
    project = project_of(text=f"今天{line_break}一起唱歌")
    row, = written(project, tmp_path)[""]
    assert [(letters.replace("\\N", ""), start, end) for letters, start, end in sung(row)] == [
        (letter, start, end) for letter, start, end in zip(TEXT, MARKS, MARKS[1:])]
    assert "天\\N" in row


# ---- what the window says --------------------------------------------------------------

EFFECTS = {"words": {"entry": {"type": "word_reveal"}, "exit": {"type": "none"}},
           "sway": {"entry": {"type": "none"}, "exit": {"type": "none"}, "loop": {"type": "loop_sway"}},
           "doors": {"entry": {"type": "doors_in"}, "exit": {"type": "none"}},
           "stress": {"entry": {"type": "emphasis", "terms": ["唱"]}, "exit": {"type": "none"}},
           "in": {"entry": {"type": "float_up"}, "exit": {"type": "none"}}}


def _marked(project):
    mark(project, 1, RED)


def _animated(project):
    for cue, effect in zip(project.cues, EFFECTS):
        cue.effect_id = effect


def _stale(project):
    project.cues[0].text += "啦"


def _hidden_track(project):
    project.studio_state["subtitle_track_visibility"] = {"S01": False}


def _hidden_caption(project):
    project.cues[2].transform = dict(project.cues[2].transform, hidden=True)


def _translated(mode, *ids):
    def change(project):
        project.generation_metadata["translations"] = {f"c{index}": f"line {index}" for index in ids}
        project.studio_state["bilingual"] = {"mode": mode, "order": "translation_first"}
    return change


@pytest.mark.parametrize("change, layers, ready", [
    (None, (), 6), (_marked, (), 6), (_animated, (), 2), (_stale, (), 5), (_hidden_track, (), 3), (_hidden_caption, (), 5),
    (_translated("original", 0, 1), (), 6), (_translated("bilingual", 0, 1), (), 6),
    (_translated("translation", 0, 1), (), 4), (_translated("original", 0, 1), ("translation",), 0),
    (_translated("translation", 0, 1), ("bilingual",), 6)])
def test_the_window_counts_the_lines_that_get_tags(app, tmp_path, change, layers, ready):
    project = project_of(6, speakers=("S00", "S01"), effects=EFFECTS)
    if change:
        change(project)
    window = SubtitleTextOptions(project)
    window.refresh(project, {"ass"}, "combined", **({"layers": layers} if layers else {}))
    assert window._karaoke_ready == ready
    rows, = written(project, tmp_path, language_layers=layers).values()
    assert tagged(rows) == ready


def test_the_window_names_the_lines_whose_animation_leaves_no_room(app):
    project = project_of(6, effects=EFFECTS)
    _animated(project)
    window = SubtitleTextOptions(project)
    window.refresh(project, {"ass"}, "combined")
    assert [number for number, _cue in window._karaoke_animated] == [1, 2, 3, 4]
    ready, animated = window.karaoke_hint.text().split("\n")
    assert ready.startswith("2 ") and animated.startswith("4 ") and "1、2、3、4" in animated
    assert window.karaoke_hint.toolTip().split("\n")[1] == "2  00:00:02  " + TEXT


def test_only_animated_lines_still_show_the_row_and_ask_for_no_tags(app):
    project = project_of(1, effects=EFFECTS)
    project.cues[0].effect_id = "words"
    window = SubtitleTextOptions(project)
    window.refresh(project, {"ass"}, "combined")
    assert not window.karaoke_row.isHidden()
    assert window.options(project, {"ass"}, "combined").karaoke_tag == ""


def test_the_count_follows_an_edit_and_the_chosen_speakers(app):
    from twobyteasr.exports.completion_export import selected_result
    project = project_of(4, speakers=("S00", "S01"))
    window = SubtitleTextOptions(project)
    window.refresh(selected_result(project, {"S01"}), {"ass"}, "combined", selection=frozenset({"S01"}))
    assert window._karaoke_ready == 2
    project.cues[0].text += "啦"
    window.refresh(project, {"ass"}, "combined")
    assert (window._karaoke_ready, window._karaoke_stale) == (3, 1)
