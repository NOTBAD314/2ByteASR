import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QPaintDevice
from PySide6.QtWidgets import QApplication, QWidget

import twobyteasr.studio_ui as studio_ui
from twobyteasr.studio_hub import StudioHubMixin
from twobyteasr.studio_review_ui import StudioReviewMixin
from twobyteasr.studio_ui import SubtitleStudioPage


REVIEW_METHODS = (
    "_set_cue_filter",
    "_toggle_review_dock",
    "_show_filter_menu",
    "_activate_filter",
    "_jump_to_row",
    "_step_cue",
    "_refresh_safe_fix_preview",
    "_focus_review_editor",
    "_refresh_current_review_context",
    "_set_check_state",
)

HUB_METHODS = (
    "_apply_hub_paper_texture",
    "_refresh_studio_empty_state",
    "_project_library_records",
    "_open_recent_project_card",
    "_remove_recent_project_metadata",
    "_set_hub_toolbar_mode",
    "_show_hub_preferences",
    "_choose_hub_project_root",
    "_save_hub_preferences",
    "_clear_recent_project_metadata",
    "_recent_project_menu",
)

STUDIO_SIGNALS = {
    "return_requested",
    "cover_ready_signal",
    "waveform_ready_signal",
    "waveform_failed_signal",
    "ai_ready_signal",
    "ai_failed_signal",
    "reasr_ready_signal",
    "reasr_failed_signal",
    "ass_ready_signal",
    "ass_failed_signal",
    "autosave_ready_signal",
    "autosave_failed_signal",
    "advanced_preview_ready_signal",
    "advanced_preview_failed_signal",
}

STUDIO_SIGNAL_SIGNATURES = {
    "return_requested()",
    "cover_ready_signal(QString,QString)",
    "waveform_ready_signal(int,PyObject)",
    "waveform_failed_signal(int,QString)",
    "ai_ready_signal(PyObject)",
    "ai_failed_signal(QString)",
    "reasr_ready_signal(PyObject)",
    "reasr_failed_signal(QString)",
    "ass_ready_signal(int,QString)",
    "ass_failed_signal(int,QString)",
    "autosave_ready_signal(int)",
    "autosave_failed_signal(int,QString)",
    "advanced_preview_ready_signal(PyObject,int,QString,bool)",
    "advanced_preview_failed_signal(PyObject,int,QString)",
}


def test_review_behavior_mixin_structure_resolution_and_qobject_contract():
    assert not issubclass(StudioReviewMixin, QObject)
    assert "__init__" not in StudioReviewMixin.__dict__
    assert not any(
        isinstance(value, Signal) for value in StudioReviewMixin.__dict__.values()
    )
    assert not {
        name
        for name in StudioReviewMixin.__dict__
        if not name.startswith("__") and name not in REVIEW_METHODS
    }
    assert set(REVIEW_METHODS) <= set(StudioReviewMixin.__dict__)
    assert isinstance(StudioReviewMixin.__dict__["_set_check_state"], staticmethod)

    assert SubtitleStudioPage.__mro__[:6] == (
        SubtitleStudioPage,
        StudioHubMixin,
        StudioReviewMixin,
        QWidget,
        QObject,
        QPaintDevice,
    )
    assert not (set(REVIEW_METHODS) & set(StudioHubMixin.__dict__))
    assert not (set(REVIEW_METHODS) & set(SubtitleStudioPage.__dict__))
    assert not (set(REVIEW_METHODS) & set(dir(QWidget)))
    for name in REVIEW_METHODS:
        assert getattr(SubtitleStudioPage, name) is getattr(StudioReviewMixin, name)
    for name in HUB_METHODS:
        assert getattr(SubtitleStudioPage, name) is getattr(StudioHubMixin, name)
    for name in ("eventFilter", "keyPressEvent", "resizeEvent"):
        assert name in SubtitleStudioPage.__dict__

    assert {
        name
        for name, value in SubtitleStudioPage.__dict__.items()
        if isinstance(value, Signal)
    } == STUDIO_SIGNALS
    app = studio_ui.QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        meta = page.metaObject()
        assert meta.className() == "SubtitleStudioPage"
        assert {
            signature
            for signature in STUDIO_SIGNAL_SIGNATURES
            if meta.indexOfSignal(signature) >= 0
        } == STUDIO_SIGNAL_SIGNATURES
    finally:
        page.close_page()
