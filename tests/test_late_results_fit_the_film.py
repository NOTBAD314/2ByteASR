"""A result made for the film before a cut is made again for the film after it (QA F83, 2026-12-26)."""
import pytest

from tests.test_dubbing import FakePage as DubPage, make_project as spoken_film, media_with_tone, qapp, tone  # noqa: F401
from tests.test_onscreen_text import FakePage as TextPage, make_project as text_film
from twobyteasr.media import dubbing
from twobyteasr.providers import tts_providers as tts
from twobyteasr.recognition import onscreen_text as ot
from twobyteasr.timeline.studio_edit_sequence import sequence_of


def finish(dialog, qapp):  # noqa: F811
    for _ in range(4):
        if dialog.job is None:
            return
        dialog.job.wait(5000)
        qapp.processEvents()


def test_a_dub_is_mixed_again_after_a_cut(qapp, tmp_path, monkeypatch):  # noqa: F811
    from twobyteasr.studio import dubbing_ui as ui
    monkeypatch.setattr(ui, '_settings_file', lambda: tmp_path / 'studio.json')
    monkeypatch.setattr(tts, 'store_key', lambda *a: None)
    monkeypatch.setattr(tts, 'stored_key', lambda *a: '')
    page = DubPage(spoken_film(media_with_tone(tmp_path / 'v.mp4', 6), 6000))
    dub, made = tone(tmp_path / 'dub.wav', 6.0), []

    def runner(project, voices, settings, folder, **options):
        made.append([(line.cue_id, line.start_ms) for line in dubbing.collect_lines(project)])
        if len(made) == 1:                                      # Q pressed in the window while the voices are made
            for cue in project.cues:
                cue.start_ms, cue.end_ms = max(0, cue.start_ms - 500), cue.end_ms - 500
        return dubbing.DubResult(dub, 6000, None, dubbing.DubSummary(lines=3), [], [], {})
    dialog = ui.DubbingDialog(page, runner=runner, folder=tmp_path / 'work')
    dialog.engine.setCurrentIndex(dialog.engine.findData('elevenlabs'))
    dialog.key.setText('xi-test')
    dialog.bed.setCurrentIndex(dialog.bed.findData('none'))
    dialog._generate()
    finish(dialog, qapp)
    assert page.undo_stack.count() == 1, dialog.status.text()
    assert made[-1] == [(line.cue_id, line.start_ms) for line in dubbing.collect_lines(page.project)]
    assert len(made) == 2


def test_a_cut_does_not_speak_the_lines_of_a_cloned_voice_again(qapp, tmp_path, monkeypatch):  # noqa: F811
    """The reference is taken from the film; taken again after a cut it is another file, and every line would be made anew."""
    from twobyteasr.studio import dubbing_ui as ui
    monkeypatch.setattr(ui, '_settings_file', lambda: tmp_path / 'studio.json')
    page = DubPage(spoken_film(media_with_tone(tmp_path / 'v.mp4', 6), 6000))
    spoken, wanted, runs = [], len(dubbing.collect_lines(page.project)), []

    def synth(settings, text, voice, target):
        if not spoken:                                          # the cut comes while the first line is made
            for cue in page.project.cues:
                cue.start_ms, cue.end_ms = max(0, cue.start_ms - 500), cue.end_ms - 500
        spoken.append((text, voice.reference_audio))
        return tone(target, .4)

    def sound(lane, duration, work, control, bed_mode, separate):
        runs.append(duration)
        return None, tone(work / f'voice-{len(runs)}.wav', 6., frequency=300. * len(runs))      # the film sounds different now
    dialog = ui.DubbingDialog(page, folder=tmp_path / 'work', runner=lambda *a, **k: dubbing.run(*a, synth=synth, sound=sound, **k))
    dialog.engine.setCurrentIndex(dialog.engine.findData('cosyvoice'))
    for row in range(dialog.table.rowCount()):
        dialog.table.item(row, ui.CLONE).setCheckState(ui.Qt.CheckState.Checked)
    dialog.bed.setCurrentIndex(dialog.bed.findData('none'))
    dialog._generate()
    finish(dialog, qapp)
    assert page.undo_stack.count() == 1, dialog.status.text()
    assert len(runs) == 2 and all(reference for _text, reference in spoken)
    assert len(spoken) == wanted, spoken


@pytest.fixture
def texts(qapp, tmp_path):  # noqa: F811
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio import onscreen_text_ui as ui
    host = QWidget()
    host.show()
    page, meanwhile, read = TextPage(text_film(tmp_path), host), [], []

    def scanner(project, start, end, cancel, progress, **_):
        shift = sequence_of(project).segments[0].source_in_ms
        read.append(shift)
        while meanwhile:
            meanwhile.pop()()
        return [ot.OnscreenItem('BOSS', 5000 - shift, 6000 - shift, (.6, .6, .2, .1), 5000 - shift, '')]
    dialog = ui.OnscreenTextDialog(page, scanner=scanner)
    dialog.plate_segments.buttons[dialog.plate.findData('none')].click()
    yield page, dialog, meanwhile, read
    dialog.close()


def test_picture_texts_are_placed_in_the_film_after_the_cut(texts, qapp):  # noqa: F811
    page, dialog, meanwhile, read = texts

    def cut():
        first = sequence_of(page.project).segments[0]
        first.source_in_ms, first.timeline_out_ms = 2000, first.timeline_out_ms - 2000
    meanwhile.append(cut)
    dialog._generate()
    finish(dialog, qapp)
    assert [cue.start_ms for cue in page.project.cues if cue.text == 'BOSS'] == [3000], read


def test_picture_texts_do_not_go_into_a_closed_project(texts, qapp, tmp_path):  # noqa: F811
    page, dialog, meanwhile, _read = texts
    old, other = page.project, text_film(tmp_path)
    meanwhile.append(lambda: setattr(page, 'project', other))
    dialog._generate()
    finish(dialog, qapp)
    assert not [cue for cue in (*old.cues, *other.cues) if cue.text == 'BOSS']
