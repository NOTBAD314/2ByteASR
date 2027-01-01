"""Windows acceptance via Home → Studio → visible AI page, with an offline AI reply."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]


def launch(out):
    from scripts.isolated_windows_desktop import run_on_desktop
    out.mkdir(parents=True, exist_ok=False)
    data = out / "sandbox"
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(data), QT_QPA_PLATFORM="windows",
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD="1", TWOBYTEASR_DISABLE_UPDATE_CHECK="1",
               PYTHONPATH=str(ROOT), TWOBYTEASR_INVOKER_CWD=str(ROOT), TWOBYTEASR_ASR_NEXTGEN="1",
               LOCALAPPDATA=str(data / "local"), APPDATA=str(data / "roaming"),
               PYTHONDONTWRITEBYTECODE="1", **{"2BYTEASR_USER_DATA_ROOT": str(data / "local")})
    code = run_on_desktop([sys.executable, "-X", "utf8", "-u", "-m", "tests.w11_director_headed",
                           "--child", str(out)], cwd=ROOT, env=env, output=out, timeout=260)
    if (out / "check.json").is_file():
        data = json.loads((out / "check.json").read_text("utf8"))
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return code or int(not data.get("passed"))
    print((out / "stderr.log").read_text("utf8", errors="replace")[-1800:])
    return code or 1


def make_episode(out):
    import subprocess
    import wave
    import numpy as np
    from tests.test_w11_multimodal_context import scene, encode
    from twobyteasr.projects.studio_project import (PROJECT_SUFFIX, StudioCue, StudioMedia, StudioSpeaker,
                                                     SubtitleProject, save_project)
    from twobyteasr.projects.speaker_names import initialize_speaker_names
    from twobyteasr.system.platform_media import ffmpeg_tool

    picture = encode(out / "picture.mp4", [scene("#153157")] * 10 +
                     [scene("#153157", "装备：月影剑", bar=True)] * 65 +
                     [scene("#a83d26", "地点：白雪港")] * 62 +
                     [scene("#23715a", "获得：星辉石", bar=True)] * 63)
    timebase = np.arange(16000 * 8) / 16000
    first = .12 * np.sin(2 * np.pi * 240 * timebase)
    second = .1 * np.sin(2 * np.pi * 1600 * timebase)
    pcm = np.where(timebase < 3, first, np.where(timebase < 5.48, second, first + second))
    pcm[(timebase > 2.2) & (timebase < 2.7)] *= 4
    pcm[(timebase > 6.25) & (timebase < 6.8)] *= 2.6
    with wave.open(str(out / "talk.wav"), "wb") as wav:
        wav.setparams((1, 2, 16000, len(pcm), "NONE", ""))
        wav.writeframes((pcm * 32767).astype("<i2").tobytes())
    path = out / "连麦样片.mkv"
    subprocess.run([str(ffmpeg_tool()), "-y", "-hide_banner", "-loglevel", "error", "-i", str(picture),
                    "-i", str(out / "talk.wav"), "-map", "0:v", "-map", "1:a", "-c", "copy", str(path)],
                   check=True, timeout=20)
    project = SubtitleProject(
        media=StudioMedia(str(path), duration_ms=8000, width=640, height=360),
        cues=[StudioCue("a", 400, 2960, "拿到月影箭了！", "S00"),
              StudioCue("b", 3040, 5450, "先到白雪港集合。", "S01"),
              StudioCue("c", 5560, 7840, "找到了！", "S00"),
              StudioCue("d", 5560, 7840, "在哪里？", "S01")],
        speakers=[StudioSpeaker("S00"), StudioSpeaker("S01")])
    initialize_speaker_names(project)
    project.validate()
    return save_project(project, out / "episode" / ("连麦" + PROJECT_SUFFIX))


def child(out):
    import quick_start
    from twobyteasr.test_isolation import install_pytest_network_guard
    install_pytest_network_guard()
    from types import SimpleNamespace
    import numpy as np
    from PySide6.QtCore import QTimer, Qt, QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox
    from tests.test_w11_director import replay
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.video_keyframes import MOTION
    from twobyteasr.studio.director_scan import project_key
    from twobyteasr.studio import director_voice_actions as voice, director_panel
    from twobyteasr.providers.provider_registry import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.recognition.overlap_separation import SpectralSeparator
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.studio.studio_readiness import player_surface_ready
    sys.argv = [str(ROOT / "quick_start.py")]
    app = QApplication.instance() or QApplication(sys.argv)
    assert app.platformName() == "windows"
    target = make_episode(out)
    result = dict(platform=app.platformName(), shots=[], driver="QTest, no cloud, real WinRT OCR, "
                  "two tones, spectral separation, replayed ECAPA/ASR and AI sender")
    calls = []

    def write():
        (out / "check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")

    def wait(check, why, seconds=28):
        until = time.monotonic() + seconds
        while not check():
            if time.monotonic() > until:
                raise TimeoutError(why)
            QTest.qWait(40)
            time.sleep(.005)

    def shot(widget, name):
        QTest.qWait(430)
        assert widget.isVisible() and widget.windowHandle().isExposed()
        frame = widget.screen().grabWindow(int(widget.winId()))
        assert not frame.isNull() and frame.save(str(out / f"{name}.png"))
        result["shots"].append([name, int(widget.winId()), frame.width(), frame.height()])
        write()

    def click(button):
        assert button.isVisible() and button.isEnabled(), button.objectName()
        QTest.mouseClick(button, Qt.LeftButton)
        QTest.qWait(180)

    def check_all(table):
        for n in range(table.topLevelItemCount()):
            item = table.topLevelItem(n)
            table.scrollToItem(item)
            table.setCurrentItem(item)
            rect = table.visualItemRect(item)
            QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=QPoint(rect.x()+12, rect.center().y()))
            if item.checkState(0) != Qt.Checked:
                QTest.keyClick(table, Qt.Key_Space)
            assert item.checkState(0) == Qt.Checked
        QTest.qWait(150)

    def accept():
        box = app.activeModalWidget()
        if isinstance(box, QMessageBox):
            click(box.button(QMessageBox.Yes))

    def work():
        owner = dialog = None
        try:
            wait(lambda: any(w.isVisible() and hasattr(w, "task_center_button")
                             for w in QApplication.topLevelWidgets()), "Home", 50)
            owner = next(w for w in QApplication.topLevelWidgets()
                         if w.isVisible() and hasattr(w, "task_center_button"))
            QTest.qWait(700)
            owner.open_studio_project(str(target), mode="edit", source="w11-director")
            wait(lambda: owner.built_page("studio") is not None and owner.studio_page.isVisible()
                 and owner.studio_page.project is not None, "Studio", 50)
            studio = owner.studio_page
            wait(lambda: studio._readiness.ready and player_surface_ready(studio)
                 and studio.video._startup_state == "READY" and studio.video._media_has_video
                 and not studio.video._clock_only, "native player", 40)
            QTest.qWait(900)
            click(studio.cue_ai_button)
            actions = studio.ai_actions_page
            wait(actions.isVisible, "visible AI page")
            row = actions.rows["director"]
            actions.scroll.ensureWidgetVisible(row)
            shot(owner, "01-ai-actions")
            click(row)
            dialog = studio._director_dialog
            assert dialog.isVisible()
            project = studio.project
            original = project_key(project)
            before = studio.undo_stack.index()
            start = time.monotonic()
            click(dialog.analyze)
            wait(lambda: not dialog.token, "scan", 40)
            assert dialog.scan and dialog.plan, dialog.status.text()
            scan = dialog.scan
            book = scan.dossier
            result.update(analysis_s=round(time.monotonic()-start, 3), frames=scan.context.frame_count,
                          cuts=list(scan.context.cuts_ms), words=[t.text for t in scan.glossary.terms],
                          ocr=scan.glossary.status, ocr_calls=scan.glossary.ocr_calls,
                          audio=scan.sound, previews=list(scan.previews),
                          dossier_bytes=len(book.wire().encode("utf8")))
            (out / "dossier.json").write_text(book.wire(), encoding="utf8")
            shot(dialog, "02-local-plan")
            assert len(scan.context.cuts_ms) == 2 and scan.sound and book.scenes[0].covers_ms
            assert scan.glossary.status == "ok" and result["words"] == ["月影剑", "白雪港", "星辉石"]
            previous = GLOBAL_PROVIDER_REGISTRY.selection
            GLOBAL_PROVIDER_REGISTRY.selection = lambda *a, **kw: SimpleNamespace(
                model="离线剧本回放", credential_ready=True)
            director_panel.configured_provider = lambda _settings: replay(book, calls)
            QTimer.singleShot(450, accept)
            click(dialog.ai)
            GLOBAL_PROVIDER_REGISTRY.selection = previous
            wait(lambda: not dialog.token, "replay")
            assert dialog.plan.origin == "ai" and len(calls) == 1, dialog.status.text()
            assert dialog.table.topLevelItemCount() == 4
            assert project_key(project) == original
            check_all(dialog.table)
            dialog.table.setCurrentItem(dialog.table.topLevelItem(2))
            shot(dialog, "03-checked")
            click(dialog.apply)
            wait(dialog.undo.isEnabled, "history commit", 8)
            result.update(candidates=len(sequence_of(project).clip_candidates),
                          markers=len(sequence_of(project).markers),
                          motion=len(project.video_tracks[0].clips[0].effects.get(MOTION, {}).get("scale_x", [])),
                          undo_steps=studio.undo_stack.index()-before)
            shot(dialog, "04-applied")
            assert result["candidates"] == 1 and result["motion"] >= 3 and result["markers"] >= 2
            assert result["undo_steps"] == 1
            click(dialog.undo)
            assert studio.undo_stack.index() == before and project_key(project) == original
            shot(dialog, "05-undone")
            dialog.tabs.setCurrentIndex(1)
            image = dialog.picture
            assert image.table.topLevelItemCount() > 0
            class Vote:
                def structured_complete(self, messages, schema, **opts):
                    payload = messages[-1]["content"]
                    result["spelling_evidence"] = json.loads(payload)
                    assert "月影剑" in payload and "白雪港" not in payload
                    return {"votes": [{"id": 0, "choice": "screen", "reason": "同一时刻装备栏显示月影剑"}]}
            GLOBAL_PROVIDER_REGISTRY.selection = lambda *a, **kw: SimpleNamespace(
                model="离线校对回放", credential_ready=True)
            director_panel.configured_provider = lambda _settings: Vote()
            QTimer.singleShot(450, accept)
            click(dialog.ai)
            GLOBAL_PROVIDER_REGISTRY.selection = previous
            wait(lambda: not dialog.token, "OCR review")
            assert "spelling_evidence" in result and not tuple(image._checked())
            assert project.cues[0].text == "拿到月影箭了！"
            assert not image.apply_button.isEnabled() and studio.undo_stack.index() == before
            check_all(image.table)
            shot(dialog, "06-picture")
            click(image.apply_button)
            assert image.undo_button.isEnabled(), image.status.text()
            assert project.cues[0].text == "拿到月影剑了！"
            result["timing"] = [project.cues[0].end_ms, project.cues[1].start_ms]
            from twobyteasr.caption_style.caption_layer_transform import GeometryBatch
            result["position"] = round(GeometryBatch(project).values(project.cues[0], "original")["position_y"])
            assert result["position"] <= 760 and result["timing"] == [3000, 3000]
            shot(dialog, "07-picture-applied")
            click(image.undo_button)
            assert project.cues[0].text == "拿到月影箭了！" and studio.undo_stack.index() == before
            dialog.tabs.setCurrentIndex(2)
            control = dialog.voice

            def tone(pcm, rate):
                return np.argmax(abs(np.fft.rfft(pcm))) * rate / len(pcm)

            def transcribe(pcm, rate):
                text = "终于找到了！" if tone(pcm, rate) < 900 else "你在哪里？"
                return [SpeechSegment(1, 0, len(pcm)/rate, text, .95, [])]

            voice.EcapaEmbedder.local = lambda **kw: lambda pcm, rate: [1, 0] if tone(pcm, rate) < 900 else [0, 1]
            voice.SepFormer.local = lambda **kw: SpectralSeparator(low_speaker="S00")
            voice.PrimaryASR = lambda *a, **kw: transcribe
            click(control.analyze)
            wait(lambda: not control.is_busy(), "voices")
            assert control.window.count() == 1
            click(control.split)
            wait(lambda: not control.is_busy(), "separation")
            assert control.preview and len(control.preview.lanes) == 2, control.status.text()
            for toggle in control.checks:
                if not toggle.isChecked():
                    QTest.mouseClick(toggle, Qt.LeftButton, pos=QPoint(9, toggle.height()//2))
                    assert toggle.isChecked()
            shot(dialog, "08-voices")
            result["lanes"] = [lane.after for lane in control.preview.lanes]
            click(control.apply)
            assert studio.undo_stack.index() == before + 1
            assert [c.text for c in project.cues[-2:]] == result["lanes"]
            studio.undo_stack.undo()
            assert studio.undo_stack.index() == before
            assert [c.text for c in project.cues[-2:]] == ["找到了！", "在哪里？"]
            # Reopen the actual catalog row after each in-app locale change.
            # All preferences here belong to the disposable desktop profile.
            from twobyteasr.i18n import save_language, translate
            result["languages"] = {}
            dialog.close()
            dialog = None
            for language in ("en", "ja", "zh-Hant"):
                save_language(language)
                QTest.qWait(200)
                actions.scroll.ensureWidgetVisible(row)
                click(row)
                dialog = studio._director_dialog
                QTest.qWait(200)
                translations = [dialog.tabs.tabText(i) for i in range(3)]
                assert translations == [translate(key, language) for key in ("导演方案", "画面校对", "声纹与叠话")], translations
                assert dialog.voice.split.text() == translate("分离并转写", language)
                assert dialog.picture.save_term.text() == translate("收入系列词库", language)
                dialog.tabs.setCurrentIndex(2)
                result["languages"][language] = translations
                shot(dialog, "09-" + language)
                dialog.close()
                dialog = None
            result.update(passed=True)
        except BaseException:
            result.update(passed=False, error=traceback.format_exc())
            if dialog:
                result.update(status=dialog.status.text(), picture=dialog.picture.status.text(),
                              voice=dialog.voice.status.text())
            for index, widget in enumerate(app.topLevelWidgets()):
                if widget.isVisible() and widget.windowHandle():
                    widget.screen().grabWindow(int(widget.winId())).save(str(out / f"error-{index}.png"))
        finally:
            write()
            if dialog:
                dialog.close()
            if owner:
                owner.close()
            QTimer.singleShot(700, app.quit)
    QTimer.singleShot(1400, work)
    return quick_start.main()


if __name__ == "__main__":
    folder = Path(sys.argv[-1]).resolve()
    if "tmp" not in folder.parts:
        raise SystemExit("Use a fresh temporary directory")
    if "--child" in sys.argv:
        if Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() != folder / "sandbox":
            raise SystemExit("Missing isolated desktop")
        raise SystemExit(child(folder))
    raise SystemExit(launch(folder))
