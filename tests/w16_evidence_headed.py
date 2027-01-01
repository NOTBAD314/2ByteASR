"""Offline acceptance on an isolated Windows desktop. Run as a module with a fresh tmp directory.

Set TWOBYTEASR_W11_MODEL_ROOT to exercise SepFormer, ECAPA and SenseVoice.
With no models, keep the synthetic Windows voices as known stems instead.
"""
from __future__ import annotations

import hashlib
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
               TWOBYTEASR_EVIDENCE_PROOFREAD="1", LOCALAPPDATA=str(data / "local"), APPDATA=str(data / "roaming"),
               PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", CUDA_VISIBLE_DEVICES="",
               MODELSCOPE_CACHE=str(data / "models-cache"), **{"2BYTEASR_USER_DATA_ROOT": str(data / "local")})
    if env.get("TWOBYTEASR_W11_MODEL_ROOT"):
        folder = Path(env["TWOBYTEASR_W11_MODEL_ROOT"])
        env["2BYTEASR_MODEL_ROOT"] = str(folder)
        env["2BYTEASR_SENSEVOICE_DIR"] = str(folder / "SenseVoiceSmall")
    code = run_on_desktop([sys.executable, "-X", "utf8", "-u", "-m", "tests.w16_evidence_headed",
                           "--child", str(out)], cwd=ROOT, env=env, output=out, timeout=360)
    if (out / "check.json").is_file():
        result = json.loads((out / "check.json").read_text("utf8"))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code or int(not result.get("passed"))
    print((out / "stderr.log").read_text("utf8", errors="replace")[-2000:])
    return code or 1


def speech(folder, name, phrase):
    from win32com.client import Dispatch
    import numpy as np
    import soundfile as sf

    voice = Dispatch("SAPI.SpVoice")
    voice.Voice = next(v for v in voice.GetVoices() if name in v.GetDescription())
    path = folder / (name + ".wav")
    stream = Dispatch("SAPI.SpFileStream")
    stream.Open(str(path), 3)
    try:
        voice.AudioOutputStream = stream
        voice.Speak(phrase)
    finally:
        stream.Close()
    signal, rate = sf.read(path, dtype="float32")
    output = np.zeros(48000, "float32")
    n = min(len(output), round(len(signal) * 16000 / rate))
    output[:n] = np.interp(np.arange(n) * rate / 16000, np.arange(len(signal)), signal)
    return output * (.45 / max(.01, float(abs(output).max())))


def make_episode(out, result):
    import subprocess
    import numpy as np
    import soundfile as sf
    from tests.test_w11_multimodal_context import scene, encode
    from tests.test_w16_evidence_ui import film
    from twobyteasr.projects.studio_project import PROJECT_SUFFIX, StudioSpeaker, save_project
    from twobyteasr.projects.speaker_names import initialize_speaker_names
    from twobyteasr.recognition.nextgen_delivery import voice_bank
    from twobyteasr.recognition.speaker_vault import VoiceProfile
    from twobyteasr.recognition.overlap_separation import OverlapWindow, WindowEvidence
    from twobyteasr.recognition.visual_glossary_bridge import analyze_with_glossary
    from twobyteasr.system.platform_media import ffmpeg_tool

    zh = speech(out, "Huihui", "终于拿到月影剑了！")
    en = speech(out, "Zira", "Where did you find it?")
    mix = zh + en
    audio = np.concatenate([mix, zh, zh, zh, en, zh])
    sf.write(out / "talk.wav", audio, 16000)
    image = scene("#1c4270", "装备：月影剑", bar=True)
    video = encode(out / "hud.mp4", [image] * 300 + [scene("#2b4b38")] * 150)
    path = out / "连麦样片.mkv"
    subprocess.run([str(ffmpeg_tool()), "-y", "-nostdin", "-loglevel", "error", "-i", str(video),
                    "-i", str(out / "talk.wav"), "-c", "copy", str(path)], timeout=25, check=True)
    project = film(path, ["终于拿到月影箭了！", "Where did you find it?", "拿到月影箭了！", "月影箭", "月影箭了！",
                          "Where did you find it?", "拿到月影箭！"], duration_ms=18000)
    project.media.width, project.media.height = 640, 360
    project.speakers.append(StudioSpeaker("B"))
    for cue, t, speaker in zip(project.cues, (0, 0, 3, 6, 9, 12, 15), "ABAAABA", strict=True):
        cue.start_ms, cue.end_ms, cue.speaker_id = t*1000, (t+3)*1000, speaker
    project.studio_state["manual_caption_text"] = {"4": project.cues[4].text}
    project.studio_state["locked_cue_ids"] = ["6"]
    window = OverlapWindow(0., 3., ("A", "B"), 1., float(np.sqrt(np.mean(mix**2))))
    archive = WindowEvidence(window, (), speakers=("B", "A"), _samples=(mix, en, zh))
    if os.getenv("TWOBYTEASR_W11_MODEL_ROOT"):
        from unittest.mock import patch
        from twobyteasr.recognition.evidence_graph import build_graph
        from twobyteasr.recognition.overlap_separation import SepFormer
        from twobyteasr.recognition.speaker_vault_audio import EcapaEmbedder
        from twobyteasr.recognition.service import CancellationToken
        from twobyteasr.studio.evidence_proofread_media import split

        models = Path(os.environ["TWOBYTEASR_W11_MODEL_ROOT"])
        ecapa = EcapaEmbedder(sys.executable, str(ROOT / "speaker_embed_worker.py"),
                              str(models / "spkrec-ecapa-voxceleb"))
        worker = SepFormer(sys.executable, models / "sepformer-whamr16k", embedder=ecapa)
        project.validate()
        card = build_graph(project, cue_ids=("0",), listen_items=()).cards[0]
        started = time.monotonic()
        # Only point discovery to the known local files in this disposable profile.
        with patch.object(SepFormer, "local", return_value=worker):
            archive = split(project, card, CancellationToken())
        predicted = archive.audio()[1+archive.speakers.index("A")]
        result["separator"] = dict(backend="SepFormer + ECAPA", speakers=list(archive.speakers),
                                   seconds=time.monotonic()-started,
                                   chinese_correlations=np.corrcoef([zh, mix, predicted])[0, 1:].tolist())
    archive.archive(out / "audio", 16000, "SepFormer" if "separator" in result else "known-synthetic-stems")
    for index, cue in enumerate(project.cues[:2]):
        ref = f"segment:{index+1}"
        cue.evidence_refs = [ref]
        channel = archive.speakers.index(cue.speaker_id)
        project.asr_evidence[ref] = dict(speaker_id=cue.speaker_id, text=cue.text, start_ms=0, end_ms=3000,
                                         caption_arbitration={"overlap": dict(archive=archive.path, channel=channel,
                                                                                start=0., end=3.)})
    voice_bank().enroll(VoiceProfile("host", "小慧", role="host"), [[1., 0.]])
    from dataclasses import asdict
    _, visual = analyze_with_glossary(path, start_ms=0, end_ms=3000, keyframe_ms=400)
    assert any(t.text == "月影剑" for t in visual.terms), visual
    project.generation_metadata["asr_nextgen"] = dict(picture=dict(terms=[asdict(t) for t in visual.terms]),
                                                       voices={"A": dict(key="host", status="confirmed", score=.98)})
    project.generation_metadata["glossary_review_jobs"] = [dict(
        kind="project_entity_confirmation", source="user_confirmed", project_id=project.project_id,
        media_path=str(path), alias="月影箭", canonical="月影剑",
        confirmed_occurrences=[dict(cue_id="archived", text="找到月影箭")])]
    initialize_speaker_names(project)
    project.validate()
    return save_project(project, out / "episode" / ("连麦" + PROJECT_SUFFIX))


def child(out):
    import quick_start
    from twobyteasr.test_isolation import install_pytest_network_guard
    install_pytest_network_guard()
    from PySide6.QtCore import QPoint, Qt, QTimer, QSettings
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPlainTextEdit
    from PySide6.QtMultimedia import QMediaDevices
    from twobyteasr.design.theme_manager import apply_theme
    from twobyteasr.studio import evidence_proofread_media as media
    from twobyteasr.studio.studio_readiness import player_surface_ready
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.recognition import asr

    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, os.environ["APPDATA"])
    sys.argv = [str(ROOT / "quick_start.py")]
    app = QApplication.instance() or QApplication(sys.argv)
    assert app.platformName() == "windows"
    result = dict(platform=app.platformName(), shots=[], audio=[], asr=[], driver="QTest, SAPI voices, "
                  "real local OCR, replayed voice profile, isolated Windows desktop")
    target = make_episode(out, result)
    if "separator" not in result:
        result["separator"] = dict(backend="known synthetic stems", speakers=["B", "A"])
    observed = media.audio

    def audio(ref, token):
        signal = observed(ref, token)
        result["audio"].append(dict(channel=ref.channel, n=len(signal), sha256=hashlib.sha256(signal).hexdigest()))
        write()
        return signal

    media.audio = audio
    real_asr = asr.transcribe_primary_reference

    def transcribe(backend, path, spans, data, seconds):
        result["asr"].append(dict(backend=backend, spans=spans, samples=len(data)))
        assert backend == "sensevoice" and len(data) == 48000
        write()
        return real_asr(backend, path, spans, data, seconds)

    asr.transcribe_primary_reference = transcribe

    def write():
        (out / "check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")

    def wait(check, why, seconds=20):
        limit = time.monotonic() + seconds
        while not check():
            if time.monotonic() > limit:
                raise TimeoutError(why)
            QTest.qWait(40)
            time.sleep(.01)

    def shot(widget, name):
        QTest.qWait(400)
        assert widget.isVisible() and widget.windowHandle().isExposed()
        frame = widget.screen().grabWindow(int(widget.winId()))
        assert not frame.isNull() and frame.save(str(out / (name + ".png")))
        result["shots"].append([name, int(widget.winId()), frame.width(), frame.height()])
        write()

    def click(widget):
        assert widget.isVisible() and widget.isEnabled(), widget.objectName()
        QTest.mouseClick(widget, Qt.LeftButton)
        QTest.qWait(120)

    def work():
        owner = box = None
        try:
            wait(lambda: any(w.isVisible() and hasattr(w, "task_center_button")
                             for w in QApplication.topLevelWidgets()), "Home", 50)
            owner = next(w for w in QApplication.topLevelWidgets()
                         if w.isVisible() and hasattr(w, "task_center_button"))
            QTest.qWait(700)
            owner.open_studio_project(str(target), mode="edit", source="w16-evidence")
            wait(lambda: owner.built_page("studio") is not None and owner.studio_page.isVisible()
                 and owner.studio_page.project is not None, "Studio", 50)
            page = owner.studio_page
            wait(lambda: page._readiness.ready and player_surface_ready(page)
                 and page.video._startup_state == "READY" and page.video._media_has_video
                 and not page.video._clock_only, "native player", 45)
            QTest.qWait(900)
            page.volume_slider.setValue(3)
            page.select_cue("0")
            click(page.listen_entry_chip)
            control = page._listen_check()
            shot(owner, "studio-listen")

            def texts():
                return {c.id: c.text for c in read_cues(page.project)}

            before = texts()
            assert len(before) == 7 and all(str(i) in before for i in range(7)), before
            index = page.undo_stack.index()
            for key, name in (("midnight", "dark"), ("warm", "light")):
                apply_theme(key, app)
                QTest.qWait(550)
                click(control.panel.evidence)
                box = page._evidence_proofread
                wait(lambda: box.token is None, "evidence")
                assert box.card, box.status.text()
                n = next(i for i, c in enumerate(box.cards) if c.cue_id == "0" and c.after == "月影剑")
                box.queue.setCurrentIndex(n)
                wait(lambda: box.token is None, "thumbnail")
                assert box.card.separated and box.card.mix and not box.frame.icon().isNull(), box.card
                assert box.card.history_count == 1 and box.card.libraries and len(box.others) == 2, box.card
                assert box.colours.light == (name == "light")
                shot(box, name + "-card")
                if name == "dark":
                    click(box.all_sources)
                    details = app.activeModalWidget()
                    assert details and details is not box and "OCR" in details.findChild(QPlainTextEdit).toPlainText()
                    shot(details, "sources")
                    details.reject()
                    QTest.qWait(150)
                    for player in (box.original, box.stem):
                        click(player)
                        wait(lambda: box.token is None, "PCM")
                        wait(lambda: box.sink is not None and box.sink.processedUSecs() > 120000, "device")
                        result["audio"][-1].update(processed_us=box.sink.processedUSecs(),
                                                   device=QMediaDevices.defaultAudioOutput().description())
                        click(box.stop)
                        assert box.sink is None
                    assert [a["channel"] for a in result["audio"]] == [0, 1+result["separator"]["speakers"].index("A")]
                    assert len({a["sha256"] for a in result["audio"]}) == 2
                    write()
                    click(box.ocr)
                    wait(lambda: box.token is None, "on-demand OCR", 35)
                    assert box.extra["visual"].terms and box.card.after == "月影剑"
                    if os.getenv("TWOBYTEASR_W11_MODEL_ROOT"):
                        box.scope.setCurrentIndex(2)
                        box.model.setCurrentIndex(box.model.findData("sensevoice"))
                        click(box.retry)
                        wait(lambda: box.token is None, "SenseVoice", 130)
                        assert box.transcript.isVisible(), box.status.text()
                        assert result["audio"][-1]["sha256"] == result["audio"][1]["sha256"]
                        result["recognized"] = box.transcript.text()
                        shot(box, "local-asr")
                    assert before == texts() and page.undo_stack.index() == index
                    click(box.batch)
                    assert box.diffs.rowCount() == 3
                    shot(box, "batch-preview")
                    click(box.accept_all)
                    wait(lambda: box.token is None, "refresh after adoption")
                    assert page.undo_stack.index() == index + 1, box.status.text()
                    assert texts() == {k: v.replace("月影箭", "月影剑") if k in ("0", "2", "3") else v
                                       for k, v in before.items()}
                    result.update(before=before, batch=texts(), steps=1)
                    click(box.undo)
                    wait(lambda: box.token is None, "refresh after undo")
                    assert page.undo_stack.index() == index and before == texts()
                    result.update(undo=texts())
                else:
                    click(box.ignore)
                    wait(lambda: box.token is None, "ignore")
                    assert box.ignored and not box.single.isEnabled() and before == texts()
                    click(box.ignore)
                    wait(lambda: box.token is None, "remove from list")
                    assert not box.ignored
                    click(box.single)
                    wait(lambda: box.token is None, "single")
                    assert texts() == {**before, "0": before["0"].replace("月影箭", "月影剑")}
                    result.update(single=texts())
                    click(box.undo)
                    wait(lambda: box.token is None, "undo single")
                    assert before == texts()
                click(box.close_button)
                box = None
            # The regular caption menu works without either feature flag.
            click(control.panel.back_button)
            os.environ.pop("TWOBYTEASR_EVIDENCE_PROOFREAD", None)
            os.environ.pop("TWOBYTEASR_ASR_NEXTGEN", None)

            def choose():
                menu = app.activePopupWidget()
                if menu is None:
                    return
                action = next((a for a in menu.actions() if a.objectName() == "evidenceProofreadEntry"), None)
                if action is None:
                    menu.close()
                    return
                QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())

            from twobyteasr.i18n import save_language, translate
            result["languages"] = {}
            for language in ("en", "ja", "zh-Hant", "ko", "de", "es", "fr", "it", "pt", "ru"):
                save_language(language)
                QTest.qWait(400)
                # Neither timer may survive this menu and accidentally close the next language's popup.
                click_timer, timeout = QTimer(), QTimer()
                click_timer.timeout.connect(choose)
                timeout.timeout.connect(lambda: app.activePopupWidget() and app.activePopupWidget().close())
                click_timer.start(200)
                timeout.start(4000)
                try:
                    page._show_timeline_menu("0", page.timeline.mapToGlobal(QPoint(20, 20)))
                finally:
                    click_timer.stop()
                    timeout.stop()
                wait(lambda: page._evidence_proofread is not None, "open regular menu", 4)
                box = page._evidence_proofread
                wait(lambda: box.token is None, "localized regular menu")
                assert box.card and box.card.after == "月影剑" and box.stem.isEnabled(), box.status.text()
                assert box.single.text() == translate("仅改此处", language)
                assert box.retry.text() == translate("仅此区间重新识别", language)
                result["languages"][language] = box.single.text()
                shot(box, language)
                click(box.close_button)
                box = None
            assert before == texts() and page.undo_stack.index() == index
            result["passed"] = True
        except BaseException:
            result.update(passed=False, error=traceback.format_exc())
            if box:
                result.update(status=box.status.text())
            for i, widget in enumerate(app.topLevelWidgets()):
                if widget.isVisible() and widget.windowHandle():
                    widget.screen().grabWindow(int(widget.winId())).save(str(out / f"error-{i}.png"))
        finally:
            write()
            if box:
                box.close()
            if owner:
                owner.close()
            QTimer.singleShot(700, app.quit)
    QTimer.singleShot(1400, work)
    return quick_start.main()


if __name__ == "__main__":
    folder = Path(sys.argv[-1]).resolve()
    if "tmp" not in folder.parts:
        raise SystemExit("Use a fresh directory in tmp")
    if "--child" in sys.argv:
        if Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() != folder / "sandbox":
            raise SystemExit("Missing isolated desktop")
        raise SystemExit(child(folder))
    raise SystemExit(launch(folder))
