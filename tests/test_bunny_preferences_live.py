"""Immediate options stay separate from the rest of the settings form."""
from PySide6.QtWidgets import QApplication
from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
from twobyteasr.app import bunny_events, onboarding


def test_live_bunny_display_sound_and_discard_other_edits(tmp_path):
    app = QApplication.instance() or QApplication([])
    previous = onboarding.load_state()
    def opened():
        dialog = ApplicationSettingsDialog(None, {}, tmp_path / 'projects', browse=lambda *a: None,
                                            clear_recent=lambda: None, reset_layout=lambda: None)
        labels = [dialog.navigation.item(i).text() for i in range(dialog.navigation.count())]
        dialog.navigation.setCurrentRow(labels.index('兔白权限'))
        app.processEvents()
        return dialog
    try:
        onboarding.save_state({'unrelated': 'retained'})
        dialog = opened()
        assert dialog.bunny_hide_in_studio.isChecked()
        assert dialog.bunny_animate.isChecked()
        dialog.bunny_resident.setChecked(False)
        assert not bunny_events.load()['resident']
        dialog.bunny_animate.setChecked(False)
        dialog.bunny_mute_effects.setChecked(True)
        dialog.bunny_voice_volume.setValue(43)
        dialog.bunny_effects_volume.setValue(64)
        dialog.bunny_sound_style.setCurrentIndex(dialog.bunny_sound_style.findData('cat'))
        assert not dialog._values()
        dialog.bunny_hint_mode.setCurrentIndex(dialog.bunny_hint_mode.findData('errors'))
        assert dialog._values()
        dialog.done(0)
        dialog.deleteLater()
        again = opened()
        assert not again.bunny_animate.isChecked()
        assert not again.bunny_resident.isChecked()
        assert again.bunny_mute_effects.isChecked() and not again.bunny_mute_voice.isChecked()
        assert (again.bunny_effects_volume.value(), again.bunny_voice_volume.value()) == (64, 43)
        assert again.bunny_hint_mode.currentData() == 'all'
        assert again.bunny_sound_style.currentData() == 'cat'
        assert onboarding.load_state()['unrelated'] == 'retained'
        again.done(0)
        again.deleteLater()
    finally:
        onboarding.save_state(previous)
