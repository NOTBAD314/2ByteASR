"""The data contract of the long-video understanding: its JSON, its checks, its inputs and its borders."""
import ast
import json
from pathlib import Path

import jsonschema
import pytest

from tests.understanding_samples import ALL, analysed, stream
from twobyteasr.media.understanding import contract, sources
from twobyteasr.media.understanding.contract import ContractError, Cue, Source, Understanding

PACKAGE = Path(contract.__file__).parent


@pytest.mark.parametrize('name', ALL)
def test_every_result_keeps_the_contract_and_survives_json(name):
    result = analysed(name)
    payload = json.loads(json.dumps(result.to_dict(), ensure_ascii=False))
    jsonschema.Draft202012Validator(contract.schema()).validate(payload)
    assert contract.problems(result) == []
    assert Understanding.from_dict(payload) == result


def test_all_levels_are_there():
    result = analysed('demo-evening')
    assert result.mentions and result.cues and result.turns and result.events and result.topics and result.rounds
    assert list(result.chapters) == list(contract.DETAILS)
    counts = [len(result.chapters[detail]) for detail in contract.DETAILS]
    assert counts == sorted(counts) and counts[0] < counts[-1]


def test_every_chapter_carries_what_was_asked_for():
    for rows in analysed('demo-evening').chapters.values():
        for row in rows:
            assert row.title and row.summary and row.cue_ids and row.content_type in contract.CONTENT_TYPES
            assert all(sentence.cue_ids for sentence in row.summary), '简介的每一句都要有字幕依据'
            assert row.clips and all(clip.needs_visual_check for clip in row.clips)
        assert all(row.previous for row in rows[1:]) and all(row.next for row in rows[:-1])


def test_problems_finds_broken_references_order_and_coverage():
    def broken(change):
        result = Understanding.from_dict(analysed('demo-evening').to_dict())
        change(result)
        return contract.problems(result)
    assert any('不存在的字幕' in line for line in broken(lambda r: r.events[0].cue_ids.append('nope')))
    assert any('覆盖' in line for line in broken(lambda r: r.chapters['fine'][0].cue_ids.pop()))
    assert any('不相接' in line for line in broken(lambda r: setattr(r.chapters['fine'][1], 'start_ms', 1)))
    assert any('不存在的事件' in line for line in broken(lambda r: setattr(r.arcs[0].steps[0], 'event_id', 'nope')))
    assert any('结束早于开始' in line for line in broken(lambda r: setattr(r.events[3], 'end_ms', 0)))


def test_other_versions_and_other_data_are_refused():
    payload = analysed('demo-evening').to_dict()
    with pytest.raises(ContractError, match='版本'):
        Understanding.from_dict({**payload, 'version': '2.0'})
    with pytest.raises(ContractError, match='不是内容理解结果'):
        Understanding.from_dict({'cues': []})
    with pytest.raises(ContractError, match='缺少或多出字段'):
        Understanding.from_dict({**payload, 'video': {}})
    with pytest.raises(ContractError, match='缺少或多出字段'):
        Understanding.from_dict({**payload, 'surprise': 1})


@pytest.mark.parametrize('cues, reason', [
    ([Cue('a', 0, 10, '一'), Cue('a', 20, 30, '二')], '重复'), ([Cue('', 0, 10, '一')], '为空'),
    ([Cue('a', 10, 10, '一')], '时间无效'), ([Cue('a', -5, 10, '一')], '时间无效')])
def test_unusable_captions_are_refused_with_the_reason(cues, reason):
    with pytest.raises(ContractError, match=reason):
        Source.build('p', cues)


def test_srt_with_speakers_and_stable_ids():
    text = '\ufeff1\r\n00:00:01,000 --> 00:00:02,500\r\n小雨：先看图鉴\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\n<i>小雨：好的</i>\r\n\r\n3\r\n01:00:00.5 --> 01:00:01,000\r\n比分：三比二\r\n'
    source = sources.from_srt(text, 'p')
    assert [(cue.speaker, cue.text) for cue in source.cues] == [('小雨', '先看图鉴'), ('小雨', '好的'), ('', '比分：三比二')]
    assert source.cues[2].start_ms == 3_600_500
    inserted = sources.from_srt('1\n00:00:00,000 --> 00:00:00,900\n开头多一句\n\n' + text.lstrip('\ufeff').replace('\r\n', '\n'), 'p')
    assert [cue.id for cue in inserted.cues][1:] == [cue.id for cue in source.cues]


def test_json_input_round_trip_and_errors(tmp_path):
    source = stream('demo-evening').source
    payload = {'project_id': source.project_id, 'title': source.title, 'game': source.game, 'genre': source.genre, 'duration_ms': source.duration_ms,
               'terms': [{'text': term.text, 'category': term.category} for term in source.terms],
               'cues': [{'id': cue.id, 'start_ms': cue.start_ms, 'end_ms': cue.end_ms, 'text': cue.text, 'speaker': cue.speaker} for cue in source.cues]}
    path = tmp_path / 'a.json'
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    assert sources.load(path) == source
    with pytest.raises(ContractError, match='字段'):
        sources.from_json({'cues': [{'id': 'a'}]})
    with pytest.raises(ContractError, match='不支持'):
        sources.load(tmp_path / 'a.mp4')


def test_an_open_project_is_read_on_its_timeline_and_left_alone(tmp_path):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    rows = [StudioCue(cue.id, cue.start_ms, cue.end_ms, cue.text, speaker_id='s1') for cue in stream('a-souls').source.cues[:60]]
    project = SubtitleProject(media=StudioMedia(path='D:/video/公爵.mp4', duration_ms=900_000), cues=rows, speakers=[StudioSpeaker(id='s1', name='主播')])
    before = json.dumps(project.to_dict(), ensure_ascii=False, sort_keys=True)
    source = sources.from_project(project, terms=stream('a-souls').source.terms)
    assert [cue.text for cue in source.cues] == [row.text for row in rows]
    assert {cue.speaker for cue in source.cues} == {'主播'} and source.clock == 'timeline' and source.title == '公爵'
    assert json.dumps(project.to_dict(), ensure_ascii=False, sort_keys=True) == before
    path = tmp_path / 'a.2byteproj'
    save_project(project, path)
    assert [cue.text for cue in sources.load(path).cues] == [row.text for row in rows]


@pytest.mark.parametrize('path, title', [('D:\\直播\\私人\\公爵.mp4', '公爵'), ('D:/直播/公爵.第2场.mp4', '公爵.第2场'), ('/home/me/公爵.mp4', '公爵'), ('', '')])
def test_the_title_of_a_project_is_the_name_of_its_file_on_every_system(path, title):
    """It is part of what a model reads. The consent names the file, so the folders above it have to stay here."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    project = SubtitleProject(media=StudioMedia(path=path, duration_ms=9_000), cues=[StudioCue('a', 0, 2_000, '今天打公爵')])
    assert sources.from_project(project).title == title


def test_the_package_stays_apart_from_the_highlight_and_search_engines():
    """It neither imports them nor the screen; they read its contract, never the other way round."""
    for path in PACKAGE.glob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            names = [node.module or ''] if isinstance(node, ast.ImportFrom) else [row.name for row in node.names] if isinstance(node, ast.Import) else []
            for name in names:
                assert not name.startswith(('PySide6', 'studio', 'app', 'twobyteasr')), f'{path.name}: {name}'
                assert 'highlight' not in name and 'search' not in name and 'ai_rough_cut' not in name, f'{path.name}: {name}'


def test_the_contract_module_needs_only_the_standard_library():
    tree = ast.parse((PACKAGE / 'contract.py').read_text(encoding='utf-8'))
    assert not [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level]
