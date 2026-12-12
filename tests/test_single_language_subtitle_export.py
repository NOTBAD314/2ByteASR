"""Single-language subtitle files from a bilingual project (2026-12-10 feedback).

The language choice (原文 / 译文 / 双语) applies to every format, not only SRT,
and a line drawn alone sits where a one-line caption sits even after the
bilingual pair was moved (no separate repositioning of a translation-only file).
"""
import json
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.bilingual_layout import project_display_cues
from twobyteasr.caption_style.caption_layer_transform import resolved_values
from twobyteasr.caption_style.scoped_transform import transform_command
from twobyteasr.exports.studio_subtitle_export import (
    SubtitleExportOptions, export_language_layers, export_subtitle_artifacts, planned_subtitle_files)
from twobyteasr.exports.subtitle_export_task import SubtitleExportTask
from twobyteasr.exports.subtitle_snapshot import SubtitleSnapshot
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject

ORIGINAL = {"one": "ALPHA", "two": "BRAVO", "three": "CHARLIE"}
TRANSLATED = {"one": "第一句", "two": "第二句"}            # "three" has no translation


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def bilingual_project(order="translation_first", alignment=None):
    project = SubtitleProject(media=StudioMedia("source.mp4", duration_ms=9000, width=1920, height=1080),
        speakers=[StudioSpeaker("S01", "First")],
        cues=[StudioCue(cue_id, 1000 + 2000 * index, 2900 + 2000 * index, text, speaker_id="S01")
              for index, (cue_id, text) in enumerate(ORIGINAL.items())],
        generation_metadata={"language": {"code": "en"}, "translations": dict(TRANSLATED)},
        studio_state={"bilingual": {"mode": "bilingual", "order": order, "layout": "ink_v1", "gap_ratio": 0.13}})
    project.validate()
    if alignment is not None:
        for style in project.styles:
            style.alignment = alignment
    return project


def run_task(project, directory, formats, layers, translation_first=True, **options):
    task = SubtitleExportTask(SubtitleSnapshot.capture(project), directory, "demo", set(formats), tuple(layers),
                              "combined", translation_first, export_subtitle_artifacts, export_language_layers,
                              **options)
    task._run()
    assert task.error is None, task.details
    return {artifact.path.relative_to(directory).as_posix(): artifact for artifact in task.artifacts}


def texts(path):
    return path.read_text(encoding="utf-8")


def ass_positions(path):
    """Visible text -> (x, y) of every Dialogue row."""
    rows = {}
    for line in texts(path).splitlines():
        if line.startswith("Dialogue:"):
            body = line.split(",", 9)[9]
            match = re.search(r"\\pos\(([-\d.]+),([-\d.]+)\)", body)
            rows[re.sub(r"\{[^}]*\}", "", body)] = (float(match[1]), float(match[2])) if match else None
    return rows


def move_pair(project, dy):
    """The canvas gesture on a selected bilingual pair: both lines move together."""
    cue = project.cues[0]
    reference = resolved_values(project, cue, "original")
    command = transform_command(project, [c.id for c in project.cues], "linked",
                                {"position_x": reference["position_x"], "position_y": reference["position_y"] + dy},
                                mode="delta", reference_id=cue.id)
    command.redo()


def test_language_choice_applies_to_every_format(tmp_path):
    written = run_task(bilingual_project(), tmp_path,
                       {"srt", "ass", "txt", "vtt", "bcc", "fcpxml", "jianying", "json"},
                       ("original", "translation", "bilingual"))
    expected = {f"demo.{suffix}.{ext}" for suffix in ("en", "zh", "bilingual")
                for ext in ("srt", "ass", "txt", "vtt", "bcc", "fcpxml")}
    expected |= {f"demo.{suffix}_剪映草稿/draft_content.json" for suffix in ("en", "zh", "bilingual")}
    assert set(written) == expected | {"demo.json"}
    for name, artifact in written.items():
        body = texts(artifact.path)
        if name == "demo.json":
            assert "ALPHA" in body and "第一句" in body
            continue
        layer = name.split(".")[1].split("_")[0]
        assert ("ALPHA" in body) == (layer != "zh"), name
        assert ("第一句" in body) == (layer != "en"), name
        # The 译文 file leaves the untranslated line out, as the SRT layer always did.
        assert ("CHARLIE" in body) == (layer != "zh"), name
    bcc = json.loads(texts(written["demo.zh.bcc"].path))
    assert bcc["lang"] == "zh" and [row["content"] for row in bcc["body"]] == ["第一句", "第二句"]
    assert json.loads(texts(written["demo.en.bcc"].path))["lang"] == "en"


def test_single_language_files_follow_the_choice_not_the_display_mode(tmp_path):
    project = bilingual_project()
    project.studio_state["bilingual"]["mode"] = "original"
    written = run_task(project, tmp_path, {"ass", "vtt"}, ("translation",))
    assert set(written) == {"demo.zh.ass", "demo.zh.vtt"}
    for artifact in written.values():
        body = texts(artifact.path)
        assert "第一句" in body and "第二句" in body and "ALPHA" not in body and "CHARLIE" not in body
    assert list(ass_positions(written["demo.zh.ass"].path)) == ["第一句", "第二句"]


def test_without_a_language_choice_files_follow_the_display_mode(tmp_path):
    written = run_task(bilingual_project(), tmp_path, {"ass", "vtt"}, ())
    assert set(written) == {"demo.ass", "demo.vtt"}
    assert all("ALPHA" in texts(a.path) and "第一句" in texts(a.path) for a in written.values())


def test_bilingual_layer_order_follows_the_checkbox(tmp_path):
    project = bilingual_project()
    written = run_task(project, tmp_path, {"vtt", "ass"}, ("bilingual",), translation_first=False)
    assert "ALPHA\n第一句" in texts(written["demo.bilingual.vtt"].path)
    rows = ass_positions(written["demo.bilingual.ass"].path)
    assert rows["ALPHA"][1] < rows["第一句"][1]           # original above the translation
    first = run_task(project, tmp_path / "first", {"ass"}, ("bilingual",), translation_first=True)
    rows = ass_positions(first["demo.bilingual.ass"].path)
    assert rows["第一句"][1] < rows["ALPHA"][1]


def test_jianying_language_tracks_stay_one_draft(tmp_path):
    written = run_task(bilingual_project(), tmp_path, {"jianying", "vtt"}, ("original", "translation"),
                       jianying_mode="bilingual")
    assert set(written) == {"demo_剪映草稿/draft_content.json", "demo.en.vtt", "demo.zh.vtt"}


def test_translation_layer_without_translations_is_refused(tmp_path):
    project = bilingual_project()
    project.generation_metadata["translations"] = {}
    with pytest.raises(ValueError, match="没有可导出的译文"):
        export_subtitle_artifacts(project, tmp_path, "demo",
                                  SubtitleExportOptions(frozenset({"ass"}), language_layers=("translation",)))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("mode", ["combined", "both"])
def test_planned_names_match_the_written_files(tmp_path, mode):
    project = bilingual_project()
    project.speakers.append(StudioSpeaker("S02", "Second"))
    project.cues.append(StudioCue("four", 7000, 8000, "DELTA", speaker_id="S02"))   # S02: no translation
    project.validate()
    formats = {"srt", "ass", "vtt", "json", "jianying"}
    layers = ("original", "translation", "bilingual")
    planned = planned_subtitle_files(project, tmp_path, "demo", SubtitleExportOptions(frozenset(formats), mode), layers)
    task = SubtitleExportTask(SubtitleSnapshot.capture(project), tmp_path, "demo", formats, layers, mode, True,
                              export_subtitle_artifacts, export_language_layers)
    task._run()
    # Per speaker, the SRT 译文 layer refuses a speaker without translations (existing rule);
    # the other formats simply have no 译文 file for that speaker.
    if mode == "both":
        assert task.error is not None and "没有可导出的译文" in str(task.error)
        formats.discard("srt")
        planned = planned_subtitle_files(project, tmp_path, "demo",
                                         SubtitleExportOptions(frozenset(formats), mode), layers)
        task = SubtitleExportTask(SubtitleSnapshot.capture(project), tmp_path, "demo", formats, layers, mode, True,
                                  export_subtitle_artifacts, export_language_layers)
        task._run()
    assert task.error is None, task.details
    written = [artifact.path.relative_to(tmp_path).as_posix() for artifact in task.artifacts]
    assert [item.name for item in planned] == written
    if mode == "both":
        assert "demo_Second.zh.ass" not in written and "demo_Second.en.ass" in written


@pytest.mark.parametrize("order", ["translation_first", "original_first"])
@pytest.mark.parametrize("alignment", [2, 8])
def test_a_line_shown_alone_sits_at_the_single_line_position_after_the_pair_moved(tmp_path, order, alignment):
    project = bilingual_project(order, alignment)
    before = {layer: ass_positions(run_task(project, tmp_path / f"before-{layer}", {"ass"}, (layer,),
                                            translation_first=order == "translation_first")[
        f"demo.{'en' if layer == 'original' else 'zh'}.ass"].path)
        for layer in ("original", "translation")}
    pair_before = ass_positions(run_task(project, tmp_path / "pair-before", {"ass"}, ("bilingual",),
                                         translation_first=order == "translation_first")["demo.bilingual.ass"].path)
    dy = -100 if alignment == 2 else 100           # stay inside the frame
    move_pair(project, dy)
    for layer, text in (("original", "ALPHA"), ("translation", "第一句")):
        written = run_task(project, tmp_path / f"after-{layer}", {"ass"}, (layer,),
                           translation_first=order == "translation_first")
        moved = ass_positions(next(iter(written.values())).path)
        assert moved[text][0] == pytest.approx(before[layer][text][0], abs=1)
        assert moved[text][1] == pytest.approx(before[layer][text][1] + dy, abs=1), (layer, moved, before)
    # The pair itself keeps its arrangement: both lines moved by the same amount.
    pair = ass_positions(run_task(project, tmp_path / "pair", {"ass"}, ("bilingual",),
                                  translation_first=order == "translation_first")["demo.bilingual.ass"].path)
    for text in ("ALPHA", "第一句"):
        assert pair[text][1] == pytest.approx(pair_before[text][1] + dy, abs=1)


def test_display_mode_translation_draws_the_same_single_line_position():
    """Preview, burn-in and ASS share project_display_cues; moving the pair keeps the alone position."""
    project = bilingual_project()
    project.studio_state["bilingual"]["mode"] = "translation"

    def translation_y():
        row = next(row for row in project_display_cues(project) if row.text == "第一句")
        return row.transform.get("position_y")
    assert translation_y() is None                         # automatic: the style's own bottom anchor
    alone = project.render_settings.get("play_res_y", 1080) - project.styles[0].margin_v
    move_pair(project, -100)
    assert translation_y() == pytest.approx(alone - 100, abs=1)


def test_moving_the_translation_alone_moves_it_by_exactly_that_amount():
    """Dragging in 显示译文 used to jump the line onto the upper slot of the pair first."""
    project = bilingual_project()
    project.studio_state["bilingual"]["mode"] = "translation"
    cue = project.cues[0]
    reference = resolved_values(project, cue, "translation")
    transform_command(project, [cue.id], "translation",
                      {"position_x": reference["position_x"], "position_y": reference["position_y"] - 10},
                      mode="delta", reference_id=cue.id).redo()
    row = next(row for row in project_display_cues(project, [cue]) if row.text == "第一句")
    alone = project.render_settings.get("play_res_y", 1080) - project.styles[0].margin_v
    assert row.transform["position_y"] == pytest.approx(alone - 10, abs=1)


def _forget_language_choice():
    from PySide6.QtCore import QSettings
    from twobyteasr.exports.studio_subtitle_export import LANGUAGE_CHOICE_SETTING, TRANSLATION_FIRST_SETTING
    settings = QSettings("2ByteASR", "2ByteASR")
    settings.remove(LANGUAGE_CHOICE_SETTING)
    settings.remove(TRANSLATION_FIRST_SETTING)
    settings.sync()


def test_the_language_choice_is_remembered_by_both_export_entries(tmp_path):
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace, SubtitleExportDialog
    _forget_language_choice()
    project = bilingual_project()
    project.media.path = str(tmp_path / "source.mp4")
    first = SubtitleExportDialog(project, export_on_accept=False)
    assert all(chip.isChecked() for chip in first.language_checks.values()) and first.translation_first.isChecked()
    first.destination_modes["source"].click()
    for layer, chip in first.language_checks.items():
        chip.setChecked(layer == "translation")
    first.translation_first.setChecked(False)
    first._accept()
    again = SubtitleExportDialog(project)
    assert [layer for layer, chip in again.language_checks.items() if chip.isChecked()] == ["translation"]
    assert not again.translation_first.isChecked()
    page = StudioExportWorkspace(project, str(tmp_path / "preview.ass"), tmp_path / "demo.2byteproj")
    assert [layer for layer, check in page.subtitle_language_checks.items() if check.isChecked()] == ["translation"]
    assert not page.subtitle_translation_first.isChecked()
    for widget in (first, again, page):
        widget.deleteLater()
    _forget_language_choice()


def test_the_missing_translation_note_counts_every_format_exported_by_language(tmp_path):
    from twobyteasr.exports.studio_subtitle_export import missing_translation_count
    for formats, folder in (({"ass", "vtt"}, "no-srt"), ({"ass", "srt"}, "with-srt")):
        task = SubtitleExportTask(SubtitleSnapshot.capture(bilingual_project()), tmp_path / folder, "demo", formats,
                                  ("translation", "bilingual"), "combined", True,
                                  export_subtitle_artifacts, export_language_layers)
        task._run()
        assert task.error is None, task.details
        assert missing_translation_count(task) == 1, folder        # CHARLIE, counted once


def test_the_dialog_preview_lists_one_jianying_draft_for_language_tracks(tmp_path):
    from twobyteasr.exports.studio_export_ui import SubtitleExportDialog
    _forget_language_choice()
    project = bilingual_project()
    project.media.path = str(tmp_path / "source.mp4")
    dialog = SubtitleExportDialog(project, export_on_accept=True)
    dialog.show()
    dialog.destination_modes["source"].click()
    for name, card in dialog.format_checks.items():
        card.setChecked(name in {"jianying", "vtt"})
    dialog.text_options.jianying.buttons["bilingual"].click()
    dialog._refresh_preview()
    names = dialog.file_list.names()
    assert len([name for name in names if "剪映" in name]) == 1, names
    assert len([name for name in names if name.endswith(".vtt")]) == 3, names
    dialog.deleteLater()


def test_cached_stacking_follows_every_change_that_moves_the_pair():
    """Offsets are reused across edits (persistent preview compiler), never stale."""
    from twobyteasr.caption_style import bilingual_layout
    project = bilingual_project()
    project.studio_state["bilingual"]["mode"] = "translation"
    move_pair(project, -100)

    def drawn():
        return [(row.id, row.transform.get("position_x"), row.transform.get("position_y"))
                for row in project_display_cues(project)]

    def fresh():
        bilingual_layout._STACKING.clear()
        return drawn()
    assert drawn() == fresh()
    default = next(style for style in project.styles if style.id == "default")
    changes = {
        "original font": lambda: setattr(default, "font_size", default.font_size + 30),
        "original text": lambda: setattr(project.cues[0], "text", "ALPHA\nA SECOND LINE"),
        "translation text": lambda: project.generation_metadata["translations"].__setitem__("two", "第二句\n两行"),
        "gap": lambda: project.studio_state["bilingual"].__setitem__("gap_ratio", 0.6),
        "order": lambda: project.studio_state["bilingual"].__setitem__("order", "original_first"),
    }
    for name, change in changes.items():
        before = drawn()                       # warm cache
        change()
        after = drawn()
        assert after == fresh(), name
        # The upper line's anchor sits above the lower line's ink, so its own text does not move it.
        assert (after != before) == (name != "translation text"), name


def test_lines_with_their_own_alignment_are_corrected_like_alone():
    """The anchored-line shortcut is shared per call; a cue aligned to the top keeps its own answer."""
    from twobyteasr.caption_style import bilingual_layout
    project = bilingual_project()
    project.cues[1].transform["alignment"] = 8
    move_pair(project, -40)
    for mode in ("original", "translation"):
        project.studio_state["bilingual"]["mode"] = mode
        bilingual_layout._STACKING.clear()
        together = {row.id: row.transform.get("position_y") for row in project_display_cues(project)}
        for cue in project.cues:
            bilingual_layout._STACKING.clear()
            alone = {row.id: row.transform.get("position_y") for row in project_display_cues(project, [cue])}
            assert all(together[key] == value for key, value in alone.items()), (mode, cue.id)
