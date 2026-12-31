"""Delayed tutorial results must not mark a real task, a chat success, or an extension event."""
from queue import Queue
from types import SimpleNamespace as NS

import pytest
from PySide6.QtWidgets import QApplication


@pytest.mark.parametrize("invalidated", (False, True))
def test_delayed_result_marks_only_the_real_task(tmp_path, monkeypatch, invalidated):
    from twobyteasr.app import completion_loader, extension_events, onboarding, sample_project
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.projects import studio_project
    from twobyteasr.exports import studio_subtitle_export
    from dataclasses import replace

    app = QApplication.instance() or QApplication([])
    calls, queue = [], Queue()
    media = tmp_path / '教学影片.mp4'
    media.write_bytes(b'')
    monkeypatch.setattr(sample_project, 'ensure_tutorial_project', lambda: tmp_path / 'training.2byteproj')
    monkeypatch.setattr(sample_project, 'tutorial_root', lambda: tmp_path)
    monkeypatch.setattr(studio_project, 'load_project', lambda _path: NS(cues=[]))
    monkeypatch.setattr(studio_subtitle_export, 'compile_srt', lambda _cues: '')
    monkeypatch.setattr(completion_loader, 'prepare', lambda *args: ())
    monkeypatch.setattr(onboarding, 'mark_first_task_done', lambda: calls.append('first'))
    monkeypatch.setattr(extension_events, 'emit', lambda name, **kw: calls.append(name))

    class EndOfNotificationChecks(Exception):
        pass

    def stop_here():
        raise EndOfNotificationChecks()

    def noop(*args, **kwargs):
        pass

    window = NS(_completion_loaded=NS(emit=queue.put), _tutorial_demo_media=lambda: media,
                pages=NS(count=lambda: 0, currentWidget=lambda: None, widget=lambda i: i),
                _text_ai_ready=lambda: False, _release_run_state=noop,
                _finish_background_queue=noop, _progress_timer=NS(stop=noop),
                _bunny_chat=NS(task_finished=lambda n: calls.append('chat')),
                _active_stages=set(), _refresh_progress_cards=stop_here)
    window._handle_result = lambda *a: MainWindow._handle_result(window, *a)
    MainWindow._tutorial_demo_completion(window)
    assert window._tutorial_demo_result is False
    demonstration = queue.get(timeout=5)
    assert not calls
    real = replace(demonstration[0])
    assert real == demonstration[0] and real is not demonstration[0]
    if invalidated:
        window._handle_result(real)
        MainWindow._completion_received(window, demonstration)
    else:
        with pytest.raises(EndOfNotificationChecks):
            MainWindow._completion_received(window, demonstration)
        window._handle_result(real)
    assert not calls
    with pytest.raises(EndOfNotificationChecks):
        MainWindow._completion_received(window, queue.get(timeout=5))
    assert calls == ["first", "chat", "recognition_finished"]
