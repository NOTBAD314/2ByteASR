"""Windows acceptance. Real Home → Studio, private profile, matching Rust writer.

python -X utf8 -m tests.w17_director_headed --worker <twobyte-document.exe> --output <new tmp folder>
Only the 8-hour test card is shared between runs. Every project and batch is newly staged.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import time
import traceback
from uuid import uuid4

TREE = Path(__file__).resolve().parents[1]
TMP = TREE.parent
CLOCK = time.perf_counter


def launch(args):
    from scripts.isolated_windows_desktop import run_on_desktop
    from tests.story_director_fixture import recording
    out = args.output.resolve()
    if not out.is_relative_to(TMP) or out.is_relative_to(TREE):
        raise ValueError("Use a new folder in the checkout's tmp directory outside the worktree")
    out.mkdir(parents=True, exist_ok=False)
    sample = args.sample.resolve() if args.sample else out / "eight-hours.mp4"
    if not args.sample:
        recording(sample, 28800)
    if not sample.is_file() or not sample.is_relative_to(TMP) or sample.name != "eight-hours.mp4":
        raise ValueError("Expected the eight-hours.mp4 test card under tmp")
    home = TMP / "rust7" / ("w17-" + uuid4().hex)
    home.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("TWOBYTE", "2BYTEASR", "TUBAI"))}
    env.update(TWOBYTEASR_TEST_ROOT=str(home), TWOBYTE_UNIFIED_HOME=str(home),
               TWOBYTE_DOCUMENT_EXE=str(args.worker.resolve()), TWOBYTE_UNIFIED_STUDIO="1",
               TUBAI_JOURNAL_MODE="native", TWOBYTEASR_MPV=str(TREE / "tools/mpv/mpv.exe"),
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD="1", TWOBYTEASR_DISABLE_UPDATE_CHECK="1",
               TWOBYTEASR_INVOKER_CWD=str(TREE), PYTHONPATH=str(TREE), PYTHONFAULTHANDLER="1",
               LOCALAPPDATA=str(home / "local"), APPDATA=str(home / "roaming"), QT_QPA_PLATFORM="windows",
               PYTHONDONTWRITEBYTECODE="1", **{"2BYTEASR_USER_DATA_ROOT": str(home / "local"),
                                                "2BYTEASR_DISABLE_DRIVE_SCAN": "1"})
    cmd = [sys.executable, "-B", "-X", "utf8", "-u", "-m", "tests.w17_director_headed",
           "--child", "--output", str(home), "--sample", str(sample)]
    print("isolated", home, flush=True)
    try:
        code = run_on_desktop(cmd, cwd=TREE, env=env, output=out, timeout=410)
    finally:
        for file in [*home.glob("*.png"), home / "check.json", home / "denied.log"]:
            if file.is_file():
                shutil.copyfile(file, out / file.name)
    if (out / "check.json").is_file():
        result = json.loads((out / "check.json").read_text("utf8"))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("passed") and code == 0 and not (home / "denied.log").exists():
            return 0
    if (out / "stderr.log").is_file():
        print((out / "stderr.log").read_text("utf8", errors="replace")[-2000:])
    return code or 1


def child(out, sample):
    from scripts import unified_sandbox
    unified_sandbox.install(out)
    import quick_start
    # Source mode otherwise writes 2byteasr-startup.log alongside quick_start.py.
    quick_start._log_path = lambda: str(out / "2byteasr-startup.log")
    from unittest.mock import patch
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from tests.story_director_fixture import episode, measurements, plans
    from twobyteasr.automation.director_cli import read_project
    from twobyteasr.local_mcp.director_harness_tools import Director, encode
    from twobyteasr.projects.document_read import read_records_only, read_value
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.studio.studio_readiness import player_surface_ready
    from twobyteasr.timeline.studio_edit_sequence import sequence_of, timeline_duration_ms

    sys.argv = [str(TREE / "quick_start.py")]
    app = QApplication.instance() or QApplication(sys.argv)
    assert app.platformName() == "windows"
    result = dict(platform=app.platformName(), shots=[], passed=False, steps=[])
    profile = out / "episode"
    profile.mkdir()

    def write(stage):
        result["steps"].append(stage)
        print(stage, flush=True)
        (out / "check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf8")

    def wait(predicate, name, seconds=35):
        until = CLOCK() + seconds
        while not predicate():
            if CLOCK() > until:
                raise TimeoutError(name)
            QTest.qWait(30)
            time.sleep(.008)

    def click(widget):
        assert widget.isVisible() and widget.isEnabled(), widget.objectName()
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
        QTest.qWait(65)

    def shot(widget, name):
        QTest.qWait(300)
        assert widget.isVisible() and widget.windowHandle().isExposed()
        frame = widget.screen().grabWindow(int(widget.winId()))
        assert not frame.isNull() and frame.save(str(out / (name + ".png")))
        result["shots"].append([name, frame.width(), frame.height()])
        write(name)

    def marks(p):
        return (deepcopy(p.video_tracks), deepcopy(p.audio_tracks), deepcopy(p.av_track_groups),
                [(r.id, r.start_ms, r.end_ms, r.text, r.speaker_id) for r in read_records_only(p)],
                deepcopy(sequence_of(p).segments),
                deepcopy(read_value(p, "generation_metadata", "translations") or {}),
                deepcopy(read_value(p, "generation_metadata", "translation_records") or {}),
                deepcopy(read_value(p, "studio_state", "clip_transitions") or []),
                timeline_duration_ms(p))

    def inputs(project):
        from dataclasses import asdict
        from twobyteasr.studio.harness_dossier import _snapshot
        view, assets, spans, locks, stamps, rows, duration, base = _snapshot(project)
        sequence = sequence_of(view)
        return dict(stamps=stamps, rows=rows, locks=locks, spans=spans, duration=duration, base=base,
                    video=[asdict(c) for c in view.video_tracks], audio=[asdict(c) for c in view.audio_tracks],
                    groups=[asdict(c) for c in view.av_track_groups], media=[asdict(c) for c in view.media_pool],
                    speakers=[asdict(c) for c in view.speakers], markers=[asdict(c) for c in sequence.markers],
                    candidates=[asdict(c) for c in sequence.clip_candidates],
                    state={key: view.studio_state.get(key) for key in ("primary_video_track_id", "caption_bound_clip_ids",
                           "locked_cue_ids", "subtitle_track_locks", "locked_speakers", "caption_ripple_disabled_speakers",
                           "clip_transitions", "chapter_bar")})

    def prepare():
        # Copy the timestamped fixture under the isolated writer root. No real projects are read.
        clip = profile / "eight-hours.mp4"
        shutil.copyfile(sample, clip)
        target = episode(clip)
        p = read_project(target)
        measurements(p, target, include_frame=True)
        # Reproduce a real cold open when the codec probe finishes after the
        # sidecar is made. Only the fixture builder saves this test input.
        from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
        from twobyteasr.projects.studio_project import hydrate_media_contract, save_project
        from twobyteasr.studio.harness_dossier import project_revision
        sparse = project_revision(p)
        hydrate_media_contract(p, GLOBAL_MEDIA_SERVICE.metadata(clip).to_dict(), source_path=str(clip))
        assert p.media_pool[0].audio_metadata["streams"]
        save_project(p, target)
        p = read_project(target)
        result["hydration_matched"] = project_revision(p) == sparse
        assert result["hydration_matched"]
        director = Director(p, target)
        start = CLOCK()
        book = director.dossier
        result["index_seconds"] = CLOCK() - start
        l0 = len(encode(book.overview).encode())
        l1 = len(book.inspect("L1", format="jsonl")["jsonl"].encode())
        start = CLOCK()
        for event in book.events:
            assert book.inspect("L2", event_id=event["event_id"])["cues"]
        result.update(all_l2_seconds=CLOCK() - start, l0_bytes=l0, l1_bytes=l1,
                      duration_ms=p.media.duration_ms, events=len(book.events), cues=len(p.cues))
        assert 80 <= len(book.events) <= 250 and l0 <= 4096 and l1 <= 128 * 1024
        assert p.media.duration_ms == 28800000 and len(p.cues) == 10000
        before = sha256(target.read_bytes()).hexdigest()
        start = CLOCK()
        versions = plans(book)
        times, audit = [], []
        for plan in versions:
            tick = CLOCK()
            trial = director.validate(plan)
            times.append(CLOCK() - tick)
            assert trial["ok"] and trial["error_percent"] <= 1 and times[-1] < 5, trial.get("errors")
            keys = [cut["event_id"] for cut in trial["cuts"]]
            assert len(keys) == len(set(keys)) and set(plan["must_keep"]) <= set(keys) <= book.by_id.keys()
            for cut in trial["cuts"]:
                assert 0 <= cut["source_in_ms"] < cut["source_out_ms"] <= p.media.duration_ms
                assert cut["source_in_ms"] == cut["start_ms"] and cut["source_out_ms"] == cut["end_ms"]
                assert cut["start_ms"] in book.cut_points and cut["end_ms"] in book.cut_points
            transitions = [c["transition"] for c in trial["cuts"]]
            assert "J" in transitions and "L" in transitions
            audit.append([trial["title"], len(keys), trial["duration_ms"], trial["error_percent"], transitions[:3]])
        apply_start = CLOCK()
        receipt = director.apply(versions)
        result.update(solve_seconds=times, apply_seconds=CLOCK() - apply_start, three_seconds=CLOCK() - start,
                      audit=audit, source_sha256=before)
        assert receipt["ok"] and len(receipt["drafts"]) == 3 and result["three_seconds"] < 60
        assert sha256(target.read_bytes()).hexdigest() == before
        write("three drafts on disk, project identical")
        return target, inputs(p)

    target, disk_inputs = prepare()

    def work():
        window = dialog = None
        try:
            wait(lambda: any(w.isVisible() and hasattr(w, "task_center_button")
                             for w in QApplication.topLevelWidgets()), "Home", 45)
            window = next(w for w in QApplication.topLevelWidgets()
                          if w.isVisible() and hasattr(w, "task_center_button"))
            QTest.qWait(650)
            window.open_studio_project(str(target), mode="edit", source="w17-director")
            wait(lambda: window.built_page("studio") and window.studio_page.isVisible()
                 and window.studio_page.project is not None, "Studio", 55)
            page = window.studio_page
            wait(lambda: page._readiness.ready and player_surface_ready(page)
                 and page.video._startup_state == "READY" and page.video._media_has_video
                 and not page.video._clock_only, "actual video", 45)
            QTest.qWait(750)
            p = page.project
            before = marks(p)
            stack = page.undo_stack
            initial_index = stack.index()
            result["writer"] = bool(attached(p))
            assert result["writer"] and len(before[3]) == 10000
            locked_track = next(t for t in before[1] if t.id == "A2")
            assert locked_track.locked
            page._toggle_playback()
            wait(lambda: not page.video.playback_position_snapshot().paused, "main film playing")
            click(page.cue_ai_button)
            actions = page.ai_actions_page
            wait(actions.isVisible, "AI actions")
            row = actions.rows["story_drafts"]
            actions.scroll.ensureWidgetVisible(row)
            shot(window, "01-entry")
            click(row)
            dialog = page._story_drafts_dialog

            def loaded(n):
                wait(lambda: dialog.job is None, "draft view")
                if not dialog.draft:
                    from twobyteasr.projects.project_snapshot import pin_edit
                    live = inputs(pin_edit(page.project)())
                    result["difference"] = {k: [str(disk_inputs[k])[:2200], str(v)[:2200]] for k,v in live.items()
                                            if encode(v) != encode(disk_inputs[k])}
                    raise AssertionError(dialog.empty.text())
                assert dialog.tabs.count() == n, dialog.tabs.count()
                wait(lambda: dialog.still is None and not dialog.picture.pixmap().isNull(), "original frame")

            loaded(3)
            assert page.video.playback_position_snapshot().paused
            result["main_paused"] = True
            switches = []
            for i in (1, 0, 2):
                start = CLOCK()
                QTest.mouseClick(dialog.tabs, Qt.LeftButton, pos=dialog.tabs.tabRect(i).center())
                wait(lambda: dialog.tabs.currentIndex() == i and dialog.still is None, "tab")
                assert dialog.draft["solution"]["title"] == result["audit"][i][0]
                assert not dialog.picture.pixmap().isNull()
                switches.append(CLOCK() - start)
                shot(dialog, f"0{i+2}-draft")
            result["switch_seconds"] = switches
            assert marks(p) == before and stack.index() == initial_index
            chosen = dialog.list.topLevelItem(1)
            QTest.mouseClick(dialog.list.viewport(), Qt.LeftButton, pos=dialog.list.visualItemRect(chosen).center())
            assert dialog.row == 1 and dialog.cuts[1]["why"] in dialog.audit.toPlainText()
            for i in (1, 5, 9):
                item = dialog.list.topLevelItem(i)
                dialog.list.scrollToItem(item)
                QTest.mouseClick(dialog.list.viewport(), Qt.LeftButton, pos=dialog.list.visualItemRect(item).center())
                QTest.keyClick(dialog.list, Qt.Key_Space)
                assert item.checkState(0) == Qt.Checked
            assert len(dialog.draft["locks"]) == 3 and marks(p) == before
            sent = []
            # Exercise the real copy button, intercept only the OS clipboard to preserve its contents.
            with patch.object(app.clipboard(), "setText", side_effect=sent.append):
                click(dialog.copy)
            context = json.loads(sent.pop())
            assert len(context["locked"]) == 3 and len(context["slots_ms"]) == 4
            shot(dialog, "05-locked")
            original_batch = dialog.batch["batch_id"]
            plan = context["plan"]
            plan["title"] = "互动版 · 保留三段"
            plan["beats"][6], plan["beats"][7] = plan["beats"][7], plan["beats"][6]
            director = Director(read_project(target), target)
            response = director.apply([plan])
            assert response["ok"], response
            again = director.context(response["drafts"][0]["draft_id"])
            for a, b in zip(context["locked"], again["locked"], strict=True):
                assert all(a[k] == b[k] for k in a if k != "removal_impact"), (a, b)
            result["locked_ids"] = [c["event_id"] for c in again["locked"]]
            click(dialog.refresh)
            loaded(1)
            assert dialog.cuts[6]["event_id"] == plan["beats"][6]["event_id"]
            assert dialog.batch["batch_id"] != original_batch and marks(p) == before
            shot(dialog, "06-redraft")
            item = dialog.list.topLevelItem(1)
            QTest.mouseClick(dialog.list.viewport(), Qt.LeftButton, pos=dialog.list.visualItemRect(item).center())
            start = CLOCK()
            click(dialog.preview)
            wait(lambda: dialog.rendered_frames >= 3, "composed video", 65)
            result["to_third_frame_seconds"] = CLOCK() - start
            shot(dialog, "07-composed")
            wait(lambda: dialog.player is None, "end of composed video", 21)
            result["rendered_frames"] = dialog.rendered_frames
            assert dialog.rendered_frames == 48, dialog.rendered_frames
            assert dialog.row == 1
            result["preview_frames"] = [dialog.rendered_frames]
            for i in (0, 6):
                dialog.seek(dialog.cuts[i]["timeline_in_ms"])
                baseline = dialog.rendered_frames
                click(dialog.preview)
                wait(lambda: dialog.rendered_frames >= baseline + 3, "additional preview", 70)
                wait(lambda: dialog.player is None, "additional preview ends", 24)
                result["preview_frames"].append(dialog.rendered_frames - baseline)
                assert result["preview_frames"][-1] == 48, result["preview_frames"]
            write("opening and middle preview")
            # Cross a real 30-second preview boundary, then end at the last frame.
            dialog.seek(dialog.draft["solution"]["duration_ms"] - 32000)
            baseline = dialog.rendered_frames
            click(dialog.play_all)
            wait(lambda: dialog.rendered_frames >= baseline + 3, "continuous preview", 90)
            click(dialog.play_all)
            stopped = dialog.strip.at
            QTest.qWait(330)
            assert dialog.player.paused and dialog.strip.at == stopped
            click(dialog.play_all)
            wait(lambda: dialog.row == 11 and dialog.strip.at > stopped, "following the last shot", 26)
            assert dialog.cuts[11]["event_id"] in dialog.audit.toPlainText()
            shot(dialog, "07b-last")
            wait(lambda: dialog.player is None and dialog.prefetch is None, "cross-window playback", 80)
            result["continuous_frames"] = dialog.rendered_frames - baseline
            assert result["continuous_frames"] == 128, result["continuous_frames"]
            write("continuous preview pause resume and end")
            click(dialog.undo)
            loaded(3)
            assert dialog.batch["batch_id"] == original_batch
            assert len(dialog.batch["drafts"][2]["locks"]) == 3
            assert marks(p) == before and stack.index() == initial_index
            assert sha256(target.read_bytes()).hexdigest() == result["source_sha256"]
            QTest.mouseClick(dialog.tabs, Qt.LeftButton, pos=dialog.tabs.tabRect(2).center())
            wait(lambda: dialog.tabs.currentIndex() == 2 and dialog.still is None, "locked draft")
            shot(dialog, "08-reverted-batch")
            from twobyteasr.i18n import save_language, translate
            for language in ("en", "ja", "zh-Hant", "zh"):
                dialog.close()
                dialog = None
                QTest.qWait(180)
                save_language(language)
                QTest.qWait(180)
                if not actions.isVisible():
                    click(page.cue_ai_button)
                actions.scroll.ensureWidgetVisible(row)
                click(row)
                dialog = page._story_drafts_dialog
                loaded(3)
                assert dialog.adopt.text() == translate("采纳为主时间轴", language)
                assert dialog.play_all.text() == translate("播放草案", language)
                QTest.mouseClick(dialog.tabs, Qt.LeftButton, pos=dialog.tabs.tabRect(2).center())
                wait(lambda: dialog.tabs.currentIndex() == 2 and dialog.still is None, "restored tab")
                if language != "zh":
                    shot(dialog, f"08-{language}")
            expected = dialog.cuts
            assert [c["event_id"] for c in expected if c["event_id"] in dialog.draft["locks"]] == result["locked_ids"]
            start = CLOCK()
            click(dialog.adopt)
            wait(lambda: page._story_drafts_dialog is None and stack.index() > initial_index, "adopt", 55)
            dialog = None
            result["adopt_seconds"] = CLOCK() - start
            assert stack.index() == initial_index + 1 and p is page.project
            assert timeline_duration_ms(p) == expected[-1]["timeline_out_ms"]
            assert next(t for t in p.audio_tracks if t.id == "A2") == locked_track
            assert [(s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms)
                    for s in sequence_of(p).segments] == [
                        (c["source_in_ms"], c["source_out_ms"], c["timeline_in_ms"], c["timeline_out_ms"])
                        for c in expected]
            assert [(s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms)
                    for s in p.audio_tracks[0].clips] == [
                        (c["audio_in_ms"], c["audio_out_ms"], c["audio_timeline_in_ms"], c["audio_timeline_out_ms"])
                        for c in expected]
            # A window grab immediately after a long-distance seek can still
            # show the loading plate. Verify mpv's actual source clock and
            # decoded pixels before crediting the adopted timeline.
            def picture(at, source, name):
                from PySide6.QtGui import QImage
                page._seek(at / 1000)
                controller = page.video.controller

                def settled():
                    if (page.video.playback_position_snapshot().exact_seek_pending
                            or controller.observed_property("seeking", True)):
                        return False
                    value = controller.observed_property("time-pos", None)
                    if value is None:
                        return False
                    goal = at if page._playback_mode == "cut_preview" else source
                    return abs(1000 * float(value) - goal) <= 251

                wait(settled, f"player at {name}", 18)
                actual = round(float(controller.get_property("time-pos", -1)) * 1000)
                goal = at if page._playback_mode == "cut_preview" else source
                assert abs(actual - goal) <= 251, (at, source, actual, page._playback_mode)
                target_frame = out / f"player-{name}.png"
                controller.screenshot_to_file(str(target_frame), mode="video")
                wait(lambda: target_frame.is_file() and target_frame.stat().st_size > 128, name)
                image = QImage(str(target_frame))
                assert not image.isNull()
                # The timestamped fixture has saturated colour bars in every frame.
                colors = [image.pixelColor(image.width() * i // 20, image.height() // 5)
                          for i in range(1, 20)]
                assert sum(c.saturation() > 140 and c.value() > 110 for c in colors) >= 6
                result.setdefault("player", []).append([name, at, source, actual, page._playback_mode])

            for i in (0, 1, 6, 11):
                c = expected[i]
                picture(c["timeline_in_ms"] + 1500, c["source_in_ms"] + 1500, str(i + 1))
                if i == 1:
                    shot(window, "09-adopted")
            write("adopted player clocks and pixels")
            stack.undo()
            wait(lambda: stack.index() == initial_index and timeline_duration_ms(p) == before[-1], "undo")
            assert marks(p) == before
            picture(1500, 1500, "original")
            shot(window, "10-original")
            result.update(passed=True, timeline_ms=timeline_duration_ms(p), preserved_track=locked_track.id,
                          original_cues=len(before[3]))
            write("all checks passed")
        except BaseException:
            result["error"] = traceback.format_exc()
            if dialog is not None:
                try:
                    result["status"] = [dialog.status.text(), dialog.empty.text()]
                except RuntimeError:
                    pass
            for i, widget in enumerate(app.topLevelWidgets()):
                if widget.isVisible() and widget.windowHandle():
                    widget.screen().grabWindow(int(widget.winId())).save(str(out / f"error-{i}.png"))
            write("failed")
        finally:
            if dialog is not None:
                try:
                    dialog.close()
                except RuntimeError:
                    pass
            if window:
                window.close()
            QTimer.singleShot(650, app.quit)

    QTimer.singleShot(1400, work)
    return quick_start.main()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sample", type=Path)
    parser.add_argument("--child", action="store_true")
    options = parser.parse_args()
    if options.child:
        assert Path(os.environ["TWOBYTE_UNIFIED_HOME"]) == options.output
        raise SystemExit(child(options.output, options.sample))
    if not options.worker or not options.worker.is_file():
        parser.error("matching --worker executable required")
    raise SystemExit(launch(options))
