"""One question asked everywhere: what does this caption say, in both languages?

Asked of the caption list on screen, the project in Python, the Rust writer, the file, its automatic save, the project
opened again, the compatible JSON copy and the exported subtitles. The answers must be equal after every step.
"""
import json
import time
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtWidgets import QApplication

from scripts.fixed_ai_service import FixedAIService
from tests.layer_parity import FPS, SIZE, write_movie
from tests import studio_layers

LINES = {'c0': 'Good morning everyone', 'c1': 'Today we open the gate', 'c2': 'Watch the left side', 'c3': 'He is behind you',
         'c4': 'I need more arrows', 'c5': 'That was very close', 'c6': 'Let us rest here', 'c7': 'See you next time'}
SAID = {'Good morning everyone': '大家早上好', 'Today we open the gate': '今天我们去打开大门', 'Watch the left side': '注意左边',
        'He is behind you': '他在你后面', 'I need more arrows': '我还需要箭', 'That was very close': '刚才好险',
        'Let us rest here': '在这里休息一下吧', 'See you next time': '下次再见'}


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QApplication.processEvents()
        time.sleep(.004)
    return bool(until())


def film(folder, lines=LINES, name='p'):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    QApplication.instance() or QApplication([])
    movie = write_movie(folder/f'{name}.mkv', frames=250)
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 10_000, '', width=SIZE[0], height=SIZE[1]),
                              speakers=[StudioSpeaker('S00', 'A'), StudioSpeaker('S01', 'B')],
                              cues=[StudioCue(key, i * 1200, i * 1200 + 1000, text, speaker_id=f'S0{i % 2}')
                                    for i, (key, text) in enumerate(lines.items())])
    project.validate()
    project.generation_metadata['language'] = {'code': 'en'}
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    project.media_pool[0].audio_metadata.update(has_audio=False)
    return save_project(project, folder/f'{name}.2byteproj')


def use(service, monkeypatch):
    """This service is the text service of the program, over a real connection."""
    from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.storage.settings import project_settings_path
    path = Path(project_settings_path())
    assert 'pytest' in str(path).lower(), path             # never the settings of a person
    service.configure(path)
    for name, value in service.environment().items():
        monkeypatch.setenv(name, value)
    from twobyteasr.storage.settings import load_runtime_settings
    GLOBAL_PROVIDER_REGISTRY.bind(load_runtime_settings()[0])
    from twobyteasr.subtitle_rules.recognition_translation import cache_path
    cache_path().unlink(missing_ok=True)


@contextmanager
def opened(path, monkeypatch):
    """The workbench on this project. Its own settings are the ones on disk now, not those of the first import."""
    from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.storage.settings import load_runtime_settings
    with studio_layers.opened(path, monkeypatch) as page:
        page.runtime_settings = GLOBAL_PROVIDER_REGISTRY.bind(load_runtime_settings()[0])
        yield page
        closed(page)


# -- the layers ------------------------------------------------------------------------------------------------------

def _facts(cues, metadata):
    records = (metadata.get('translation_records') or {}).get('records') or {}
    shown = metadata.get('translations') or {}
    facts = {}
    for cue in cues:
        cue = cue if isinstance(cue, dict) else vars(cue) if hasattr(cue, '__dict__') else cue.to_dict()
        record = records.get(cue['id']) or {}
        facts[cue['id']] = dict(text=cue['text'], translation=str(shown.get(cue['id']) or ''), record=str(record.get('text') or ''),
                                origin=record.get('origin') if record.get('text') else None,
                                status=record.get('status') if record.get('status') == 'failed' else None)
    return facts


def in_python(page):
    from twobyteasr.projects.document_read import read_cues, read_fields
    return _facts([dict(id=cue.id, text=cue.text) for cue in read_cues(page.project)],
                  _metadata(read_fields(page.project, 'generation_metadata')))


def _metadata(view):
    # Key by key, all the way down: json would write a field that nobody opened yet as an empty one.
    def opened_up(value):
        if hasattr(value, 'keys'):
            return {key: opened_up(value[key]) for key in value.keys()}
        return [opened_up(item) for item in value] if isinstance(value, (list, tuple)) else value
    return {key: opened_up(view.get(key)) for key in ('translations', 'translation_records')}


def _plain(value):
    return value.to_dict() if hasattr(value, 'to_dict') else dict(value) if hasattr(value, 'keys') else list(value)


def in_rust(page):
    from twobyteasr.projects.unified_document import attached
    data = attached(page.project).client.request('studio_subset', fields=['cues', 'generation_metadata'])
    data = json.loads(json.dumps(data, default=_plain))
    return _facts(data['cues'], data['generation_metadata'])


def on_screen(page):
    """The caption list, read row by row."""
    model, rows = page.cue_model, {}
    for row in range(model.rowCount()):
        cue = model.cue_at(row)
        rows[cue.id] = dict(text=model.original_text(cue, styled=False), translation=model.translation_text(cue, styled=False))
    return rows


def in_file(path):
    from twobyteasr.projects.studio_project import load_project
    project = load_project(path)
    return _facts([dict(id=cue.id, text=cue.text) for cue in project.cues], _metadata(project.generation_metadata))


def exported(source, folder):
    """The words of the three subtitle files."""
    from twobyteasr.exports.srt_codec import parse_srt
    from twobyteasr.exports.studio_subtitle_export import export_language_layers
    from twobyteasr.projects.studio_project import load_project
    project = load_project(source)
    layers = ('original', 'translation', 'bilingual') if any(project.generation_metadata.get('translations', {}).values()) else ('original',)
    done = export_language_layers(project, folder, 'subs', layers)
    return {item.layer: [row.text for row in parse_srt(Path(item.path).read_text('utf-8-sig'))[0]] for item in done.artifacts}


def same(a, b, note):
    if a != b:
        rows = [f'  {key}: {a.get(key)} -> {b.get(key)}' for key in dict.fromkeys([*a, *b]) if a.get(key) != b.get(key)]
        raise AssertionError('\n'.join([note, *rows[:12]]))


def agree(page, note):
    """Screen, Python and Rust say the same; returns it."""
    pump(.3)
    python = in_python(page)
    same(in_rust(page), python, f'{note}: Rust -> Python')
    shown = on_screen(page)
    same({key: dict(text=row['text'], translation=row['translation']) for key, row in python.items()}, shown, f'{note}: Python -> screen')
    for key, row in python.items():
        assert row['translation'] == ('' if row['status'] == 'failed' else row['record']), f'{note}: {key} shows other words than its record: {row}'
    return python


def save(page, note):
    done = []
    page.project_controller.save(on_finished=lambda path, error: done.append((path, error)))
    assert pump(40, lambda: done), f'{note}: saving never ended'
    if done[0][1] is not None:
        raise AssertionError(f'{note}: saving failed: {done[0][1]}')
    assert page.undo_stack.isClean(), f'{note}: saved, and still shown as unsaved'
    return Path(page.session.project_path)


def recovery_point(page, note):
    """What closing without a save leaves behind."""
    path = page.flush_autosave()
    assert path, f'{note}: no recovery point'
    return Path(path)


def window(page, scope, ids=None):
    page._open_translation_dialog(scope=scope, cue_ids=ids)
    QApplication.processEvents()
    return page._translation_dialog


def settle(dialog, seconds=40):
    assert pump(seconds, lambda: dialog._thread is None), 'the translation never ended'
    pump(.2)


def translated(page, scope='all', ids=None):
    """The translation window, from opening it to its last word."""
    dialog = window(page, scope, ids)
    assert dialog.start_button.isEnabled(), dialog.status.text()
    dialog.start_button.click()
    settle(dialog)
    return dialog


def closed(page):
    dialog = getattr(page, '_translation_dialog', None)
    if dialog is not None:
        dialog.close()
    pump(.1)


def back_and_forth(page, before, after, note, steps=1):
    for _ in range(steps):
        page.undo_stack.undo()
    same(agree(page, f'{note}, undone'), before, f'{note}: undo -> before')
    for _ in range(steps):
        page.undo_stack.redo()
    same(agree(page, f'{note}, redone'), after, f'{note}: redo -> after')


def everywhere(page, note, folder, monkeypatch=None):
    """All layers after a step, through a save, a reopening and the exports."""
    from twobyteasr.projects.unified_storage import save_compatible_copy
    said = agree(page, note)
    path = save(page, note)
    same(agree(page, f'{note}, saved'), said, f'{note}: saving changed something')
    same(in_file(path), said, f'{note}: file -> window')
    kind = path.read_bytes()[:8]
    copy = folder/f'copy-{time.monotonic_ns()}.2byteproj'
    save_compatible_copy(path, copy)
    json.loads(copy.read_text('utf-8'))
    same(in_file(copy), said, f'{note}: compatible JSON -> window')
    out = folder/f'srt-{time.monotonic_ns()}'
    words = exported(path, out)
    assert words['original'] == [row['text'] for row in said.values()], f'{note}: original subtitles'
    expected = [row['translation'] for row in said.values() if row['translation']]
    if expected:
        assert words['translation'] == expected, f'{note}: translated subtitles'
        assert words['bilingual'] == ['\n'.join(part for part in (row['translation'], row['text']) if part) for row in said.values()], \
            f'{note}: subtitles in two languages'
    return said, path, kind


def needs_writer():
    import os
    import pytest
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('Use unified_sandbox with Rust worker')
