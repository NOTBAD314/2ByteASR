"""2026-12-04 user feedback: the empty subtitle card sat low in the list, and
closing the model picker flashed the bare editor before the sheet came back."""
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.projects.studio_project import save_project
from twobyteasr.studio import studio_video_canvas
from twobyteasr.studio.studio_ui import SubtitleStudioPage


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def empty_page(tmp_path, monkeypatch):
    (tmp_path / "main.mp4").write_bytes(b"x")
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "main.mp4"), display_name="main.mp4",
                                                duration_ms=30_000, fingerprint="main", width=1920, height=1080))
    project.validate()
    path = save_project(project, tmp_path / "empty.2byteproj")
    monkeypatch.setattr(studio_video_canvas.MpvCanvas, "load", lambda self, *_a, **_k: None)
    studio = SubtitleStudioPage()
    monkeypatch.setattr(studio, "_generate_waveform", lambda *_args, **_kwargs: None)
    studio.resize(1600, 1000)
    # The app opens a project while the editor is still behind the loading card.
    studio.open_project(path)
    studio.show()
    QApplication.processEvents()
    yield studio
    studio.close_page()


def test_empty_subtitle_card_is_centred_in_the_list(empty_page):
    page = empty_page
    zero, meter = page.cue_zero_state, page.live_audio_meter
    assert zero.isVisible() and page.cue_table.isHidden()
    assert meter.isHidden(), "the loudness strip kept the hidden list's half of the panel"
    # The card owns the list's place: its own stretches centre the buttons in it.
    row = page.cue_table_row.geometry()
    assert row.height() == 0 and zero.geometry().top() - row.top() <= 10, (row, zero.geometry())
    button = page.cue_recognize_button
    middle = button.mapTo(zero, button.rect().center()).y()
    assert abs(middle - zero.height() / 2) < 40, (middle, zero.height())


class _HideCounter(QWidget):
    def __init__(self):
        super().__init__()
        self.hidden = 0

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Hide:
            self.hidden += 1
        return False


def test_closing_a_picker_hands_the_dim_back_to_the_sheet_without_a_bare_frame():
    from twobyteasr.app.modal_host_widgets import ModalHost
    window = QWidget(); window.resize(1200, 800); window.show()
    host = ModalHost(window)
    sheet, picker = QLabel("sheet"), QLabel("picker")
    host.show_content(sheet, title="识别字幕", size=(800, 400), retain_content=True)

    def restore():
        host.show_content(sheet, title="识别字幕", size=(800, 400), retain_content=True)

    host.show_content(picker, size=(700, 500), on_closed=restore, retain_content=True, handoff=True)
    counter = _HideCounter(); host.installEventFilter(counter); host.backdrop.installEventFilter(counter)
    host._request_close()
    QApplication.processEvents()
    assert counter.hidden == 0, "the dim went away between the picker and the sheet"
    assert host.isVisible() and host.card.isVisible() and sheet.isVisible() and not picker.isVisible()
    assert host._current_content is sheet and host.backdrop.alpha > 0

    # Without a handoff, and when the callback shows nothing, the host closes as before.
    host.show_content(picker, size=(700, 500), on_closed=lambda: None, retain_content=True, handoff=True)
    host._request_close()
    assert not host.isVisible() and host._current_content is None
    window.close()


MAI_PLAN = {'models': {'primary_asr_backend': 'api', 'qwen_asr_api_provider': 'openrouter_word',
                       'qwen_asr_api_model': 'microsoft/mai-transcribe-2.5',
                       'qwen_asr_api_url': 'https://openrouter.ai/api/v1',
                       'firered_asr_backend': 'local', 'qwen_asr_backend': 'off'},
            'switches': {'enable_ai_polish': True, 'use_ai_grouping': True}}


def test_upload_card_lists_the_run_as_stops_with_what_leaves_the_computer():
    """2026-12-04 (user picked draft A): the Windows box of six lines became a card of stops."""
    from twobyteasr.app import upload_confirm_card as card
    from twobyteasr.recognition.recognition_choices import run_disclosure
    info = run_disclosure(MAI_PLAN)
    rows = card.stops(info)
    assert [(row['role'], row['kind'], row['tag']) for row in rows] == [
        ('primary', 'up', '上传音频'), ('timeline', 'local', '留在本机'), ('text', 'text', '只上传文字')]
    assert 'openrouter.ai' in rows[0]['detail'] and rows[0]['tip'].startswith('说话人')
    cost = card.cost_summary(info, 123_000)
    assert cost['big'] == '$0.10' and '2 分 03 秒' in cost['note'] and '不到 $0.01' in cost['note']
    assert '5.5%' in cost['tip']                          # the whole sentence stays one hover away
    assert '$0.20' in card.cost_summary(info, 7_200_000)['note']
    assert card.hourly_rate(['MOSI 转写 ¥2.00 / 小时音频（40 积分 / 小时）。']) == ('¥', 2.0)
    assert card.hourly_rate(['按量计费，见服务商价格页']) is None
    # A run without AI text steps or a cloud model has no upload rows.
    local = run_disclosure({'models': {'primary_asr_backend': 'moss', 'firered_asr_backend': 'local'}, 'switches': {}})
    assert [(row['kind'], row['tag']) for row in card.stops(local)] == [('local', '留在本机'), ('local', '留在本机')]
    assert card.cost_summary(local)['big'] == '' and card.cost_summary(local)['note'] == '不产生云端费用'
    models = card.plan_models(MAI_PLAN)
    assert models['primary'].name == 'MAI-Transcribe 2.5' and models['timeline'] is not None


def test_upload_card_answers_in_the_window_and_remembers_the_choice():
    from PySide6.QtCore import QTimer
    from twobyteasr.app import upload_confirm_card as card
    from twobyteasr.app.modal_host_widgets import ModalHost
    from twobyteasr.recognition.recognition_choices import run_disclosure
    window = QWidget(); window.resize(1200, 800); window.show()
    window._modal_host = ModalHost(window)
    info = run_disclosure(MAI_PLAN)

    def press(name, untick=False):
        shown = window._upload_confirm_card
        assert window._modal_host.isVisible() and shown.isVisible()
        assert [tag.text() for _, tag in shown.stop_rows] == ['上传音频', '留在本机', '只上传文字']
        if untick:
            shown.remember.setChecked(False)
        getattr(shown, name).click()

    QTimer.singleShot(50, lambda: press('cancel_button'))
    assert card.confirm_upload(window, info, settings=MAI_PLAN) == (False, True)
    assert not window._modal_host.isVisible()
    QTimer.singleShot(50, lambda: press('start_button', untick=True))
    assert card.confirm_upload(window, info, settings=MAI_PLAN) == (True, False)
    QTimer.singleShot(50, window._modal_host._request_close)        # Esc / a click outside
    assert card.confirm_upload(window, info, settings=MAI_PLAN) == (False, True)
    assert card.confirm_upload(QWidget(), info) is None             # no modal host: the caller's box
    window.close()
