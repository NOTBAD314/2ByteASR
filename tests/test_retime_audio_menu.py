"""A context-specific shortcut must preserve the normal loudness readout and first action."""
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QMenu


def test_audio_menu_shortcut_is_available_only_with_an_audio_instance(monkeypatch):
    from twobyteasr.studio import palette_places
    from twobyteasr.studio.toolbar_more_menu import fill_audio_menu
    app = QApplication.instance() or QApplication([])
    menu = QMenu()
    page = SimpleNamespace(timeline=SimpleNamespace(selected_audio_clip_ids=set()),
                           project_loudness_button=SimpleNamespace(readout=(-14., -1., -14.)))
    received = []
    monkeypatch.setattr(palette_places, 'open_clip_retime', received.append)
    def titles():
        fill_audio_menu(page, menu)
        return [action.text() for action in menu.actions() if action.text()]
    original = titles()
    assert len(original) == 4 and '响度' in original[0]
    page.timeline.selected_audio_clip_ids.add('solo')
    choices = titles()
    assert choices[:-1] == original and choices[-1] == '片段变速与音高…'
    menu.actions()[-1].trigger()
    assert received == [page]
    page.timeline.selected_audio_clip_ids.clear()
    assert titles() == original
    menu.close()
    app.processEvents()
