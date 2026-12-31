"""Measure Studio cue changes without media playback, on synthetic rows in an isolated test root."""
import cProfile
import os
from pathlib import Path
import pstats
import statistics
import time


def main():
    root = Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve()
    assert os.environ["QT_QPA_PLATFORM"] == "offscreen"
    assert Path(os.environ["2BYTEASR_USER_DATA_ROOT"]).resolve() == root
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(root))
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    project = SubtitleProject(media=StudioMedia(path=str(root / "missing.mp4"), duration_ms=4_050_000,
                                                width=1920, height=1080),
                              cues=[StudioCue(str(i), i*3000, i*3000+2600, f"第{i}次快速选择不同的字幕")
                                    for i in range(1350)])
    try:
        page.project = project
        page.project_path = root / "probe.2byteproj"
        page._cue_lookup = {cue.id: cue for cue in project.cues}
        page._manual_text_baselines = {cue.id: cue.text for cue in project.cues}
        page.cue_model.set_project(project)
        page.timeline.set_project(project)
        page._populate_speakers()
        page.resize(1800, 770)
        page.workspace_layers.setCurrentWidget(page.workspace_splitter)
        page.show()
        page.select_cue("450")
        page.timeline.set_visible_window(1_350_000, 11_000)
        QTest.qWait(175)
        print("DPR", page.devicePixelRatioF(), page.size(), page.timeline.size())
        assert page.timeline.isVisible()
        baseline = page.undo_stack.count()
        profiler = cProfile.Profile()
        for run in range(3):
            timings = []
            if run == 2:
                profiler.enable()
            for i in range(1, 13):
                key = str(450 + i % 4)
                start = time.perf_counter()
                page.select_cue(key)
                middle = time.perf_counter()
                app.processEvents()
                end = time.perf_counter()
                assert page.selected_cue_id == page.timeline.selected_id == key
                assert page.cue_text.toPlainText() == page._cue_lookup[key].text
                timings.append(((middle-start)*1000, (end-start)*1000))
            profiler.disable()
            print("run", run, "median handler/full (ms)", [round(statistics.median(v), 3) for v in zip(*timings)])
        assert page.undo_stack.count() == baseline
        pstats.Stats(profiler).strip_dirs().sort_stats("cumtime").print_stats(50)
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    main()
