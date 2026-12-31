"""2026-12-25: one half of an emoji in one AI answer threw a paid run away, or left a project that never saved again."""
import json

import pytest

from tests.test_subtitle_translation import make_project
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.providers.ai_providers import _extract_json_object
from twobyteasr.storage import kept_copy
from twobyteasr.storage.atomic_files import whole_characters, write_text_atomic
from twobyteasr.subtitle_rules import subtitle_translation as st

HALF = '好耶\ud83d'


def test_the_halves_of_an_answer_are_joined_and_a_single_half_is_marked():
    assert _extract_json_object('{"a": "\\ud83d\\ude00", "b": "x\\uD83D", "c": ["\\ude00"]}') == {'a': '😀', 'b': 'x\ufffd', 'c': ['\ufffd']}
    assert _extract_json_object('{"a": "\ud83d\ude00"}') == {'a': '😀'}               # two pieces of a stream
    assert _extract_json_object('{"a": "C:\\\\udir", "n": 1.5}') == {'a': 'C:\\udir', 'n': 1.5}
    assert whole_characters('好😀') == '好😀'


@pytest.mark.parametrize('options', [{}, {'compact': True}, {'compact': True, 'cooperative': False}])
def test_a_project_with_half_an_emoji_still_saves(tmp_path, options):
    project = SubtitleProject(media=StudioMedia(path='x.mp4', duration_ms=9000),
                              cues=[StudioCue('a', 0, 900, '第一句'), StudioCue('b', 1000, 2000, HALF)])
    path = save_project(project, tmp_path / 'film.2byteproj', **options)
    assert [c.text for c in load_project(path).cues] == ['第一句', '好耶\ufffd']


def test_the_autosave_writer_takes_it_too(tmp_path):
    from twobyteasr.projects.studio_project import _atomic_json_blob_write
    _atomic_json_blob_write(tmp_path / 'auto.json', iter(['{"text": "', HALF, '"}']))
    assert json.loads((tmp_path / 'auto.json').read_text('utf-8')) == {'text': '好耶\ufffd'}


def test_the_users_other_files_take_it_too(tmp_path):
    kept_copy.write_json(tmp_path / 'a.json', {'name': HALF})
    write_text_atomic(tmp_path / 'b.txt', HALF)
    assert kept_copy.load(tmp_path / 'a.json') == {'name': '好耶\ufffd'}
    assert (tmp_path / 'b.txt').read_text('utf-8') == '好耶\ufffd'


def test_one_odd_answer_does_not_cost_the_other_lines(tmp_path):
    class Service:
        provider_id = model = 'stand-in'

        def structured_complete(self, messages, _schema=None, **_options):
            rows = json.loads(messages[-1]['content'])['output_ids']
            answer = json.dumps({'items': [{'id': k, 'translation': '你好' + '呀' * (k == 'c1')} for k in rows]}, ensure_ascii=False)
            return _extract_json_object(answer.replace('呀', '\\ud83d'))
    project = make_project(['Hello there', 'Do not go', 'Come here'], language='en')
    result = st.translate(project, None, Service(), target='zh-Hans', cache={})
    st.apply_translation_result(project, result)
    save_project(project, tmp_path / 'film.2byteproj')
    assert load_project(tmp_path / 'film.2byteproj').generation_metadata['translations'] == {
        'c0': '你好', 'c1': '你好', 'c2': '你好'}          # a translation drops what cannot be shown


def test_the_open_session_exports_what_the_file_will_hold(tmp_path):
    from tests.test_subtitle_translation import make_project
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    project = make_project(['一', '二'], language='zh')
    command = SetCueFieldsCommand(project, project.cues[0].id, {'text': '太好笑了\ud83d'}, 'edit')
    command.redo()
    assert project.cues[0].text == '太好笑了\ufffd'
    made = export_subtitle_artifacts(project, tmp_path, 'film', SubtitleExportOptions(formats=frozenset({'srt', 'ass'})))
    assert any('太好笑了' in item.path.read_text('utf-8-sig') for item in made if item.path.suffix == '.srt')
    command.undo()
    assert project.cues[0].text == '一'
