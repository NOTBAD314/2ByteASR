"""What other modules and other sites get: time stamps, the index, comparisons, rough-cut protection, the offline page."""
import csv
from dataclasses import replace
import io
import json
import re

import pytest

from tests.understanding_samples import ALL, analysed, stream
from twobyteasr.media.understanding import engine, exports, library, navigator, rough_cut, versions
from twobyteasr.media.understanding.__main__ import main
from twobyteasr.media.understanding.contract import Cue, Source, Understanding


def seconds(text):
    total = 0
    for part in text.split(':'):
        total = total * 60 + int(part)
    return total


# ---------------------------------------------------------------- exports

@pytest.mark.parametrize('name', ALL)
@pytest.mark.parametrize('detail', ['standard', 'fine'])
def test_youtube_text_keeps_the_rules_of_youtube(name, detail):
    text, problems = exports.youtube(analysed(name), detail)
    rows = [re.fullmatch(r'(\d+(?::\d\d){1,2}) (\S.*)', line) for line in text.splitlines()]
    assert all(rows) and problems == []
    at = [seconds(row[1]) for row in rows]
    assert at[0] == 0 and len(at) >= 3 and all(b - a >= 10 for a, b in zip(at, at[1:]))


def test_youtube_says_when_there_are_too_few_chapters():
    text, problems = exports.youtube(engine.analyze(Source.build('p', [Cue('a', 0, 900, '你好')])))
    assert text.startswith('0:00 ') and '至少需要 3 个' in problems[0]


def test_stamps_after_an_hour():
    assert [exports.stamp(ms) for ms in (0, 59_999, 600_000, 3_661_000)] == ['0:00', '0:59', '10:00', '1:01:01']


def test_the_table_opens_in_a_spreadsheet_and_cannot_be_a_formula():
    result = Understanding.from_dict(analysed('demo-evening').to_dict())
    result.chapters['standard'][0].title = '=HYPERLINK("http://x")'
    text = exports.table(result)
    rows = list(csv.DictReader(io.StringIO(text.lstrip('\ufeff'))))
    assert text.startswith('\ufeff') and len(rows) == len(result.chapters['standard'])
    assert rows[0]['标题'].startswith("'=")


def test_chapter_bar_rows_pass_the_check_of_the_chapter_bar():
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.studio.chapter_actions import propose_chapters
    result = analysed('a-moba')
    project = SubtitleProject(media=StudioMedia(path='a.mp4', duration_ms=result.video.duration_ms),
                              cues=[StudioCue(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in result.cues])
    rows = propose_chapters(project, exports.chapter_bar(result))
    assert [row['title'] for row in rows] == [row.title for row in result.chapters['standard']]
    with pytest.raises(ValueError, match='时间轴'):
        exports.chapter_bar(engine.analyze(replace(stream('a-moba').source, clock='source')))


# ---------------------------------------------------------------- index

@pytest.fixture
def index():
    with library.Library() as value:
        for name in ('demo-evening', 'a-creature', 'a-moba', 'a-souls'):
            value.add(analysed(name))
        yield value


def test_search_across_projects_by_text_name_event_and_type(index):
    assert {hit.project for hit in index.search('道馆')} == {'demo-evening', 'a-creature'}
    assert {hit.project for hit in index.where_is('潮骨公爵')} == {'a-souls'}
    won = index.search('公爵', event='success')
    assert [(hit.project, hit.tag) for hit in won] == [('a-souls', 'success')]
    waits = index.search(content_type='waiting')
    assert {hit.project for hit in waits} == {'demo-evening', 'a-moba'} and {hit.kind for hit in waits} == {'chapter-standard'}
    assert index.search('公爵', project='a-moba') == []


def test_a_hit_leads_to_the_place(index):
    hit = index.search('馆主澜姨最后一只', kinds=('cue',))[0]
    cue = next(cue for cue in stream('demo-evening').source.cues if cue.id == hit.node)
    assert (hit.start_ms, hit.end_ms, hit.label) == (cue.start_ms, cue.end_ms, cue.text)


def test_either_script_finds_the_other(index):
    assert index.search('鐵鱗蜥') == index.search('铁鳞蜥') != []


def test_wildcards_and_quotes_in_a_query_are_text(index):
    assert index.search('%') == [] and index.search('_') == [] and index.search("' OR 1=1 --") == []


def test_unknown_filters_are_refused(index):
    with pytest.raises(ValueError, match='事件类型'):
        index.search(event='explosion')
    with pytest.raises(ValueError, match='内容类型'):
        index.search(content_type='cooking')


def test_versions_are_kept_and_search_reads_the_newest():
    source = stream('a-souls').source
    cues = list(source.cues)
    cues[10] = replace(cues[10], text='这里改成了蓝鲸海湾')
    with library.Library() as index:
        old, new = analysed('a-souls'), engine.analyze(replace(source, cues=tuple(cues)))
        assert index.add(old, saved=1) and index.add(new, saved=2) and not index.add(new, saved=3)
        assert [key for key, _ in index.versions('a-souls')] == [new.source_key, old.source_key]
        assert index.load('a-souls') == new and index.load('a-souls', old.source_key) == old
        assert len(index.search('蓝鲸海湾', kinds=('cue',))) == 1
        assert index.search(stream('a-souls').source.cues[10].text, kinds=('cue',)) == []
        assert index.remove('a-souls') == 2 and index.search('公爵') == []


def test_the_index_is_a_file_that_lasts(tmp_path):
    with library.Library(tmp_path / 'sub' / 'i.sqlite') as index:
        index.add(analysed('a-moba'))
    with library.Library(tmp_path / 'sub' / 'i.sqlite') as index:
        assert index.projects() == [('a-moba', analysed('a-moba').video.title, analysed('a-moba').video.game)]


# ---------------------------------------------------------------- versions

def test_comparing_versions_names_the_changed_chapter_only():
    source = stream('a-souls').source
    cues = list(source.cues)
    cues[60] = replace(cues[60], text='谢谢小明的礼物')
    old, new = analysed('a-souls'), engine.analyze(replace(source, cues=tuple(cues)))
    changed = [row for row in versions.compare(old, new).changes if row.status not in ('same', 'moved')]
    assert len(changed) == 1 and '字幕' in changed[0].details
    assert next(row for row in new.chapters['standard'] if row.id == changed[0].new_id).cue_ids.count(cues[60].id) == 1


def test_captions_recognized_again_are_matched_by_text():
    source = stream('a-souls').source
    new = engine.analyze(replace(source, cues=tuple(replace(cue, id=f'n{at}') for at, cue in enumerate(source.cues))))
    assert versions.compare(analysed('a-souls'), new).counts == {'same': len(new.chapters['standard'])}


# ---------------------------------------------------------------- rough cut

def test_dependencies_reach_back_over_the_whole_video():
    result = analysed('demo-evening')
    text = {cue.id: cue.text for cue in result.cues}
    far = {''.join(text[cue_id] for cue_id in row.needs) for row in rough_cut.dependencies(result) if row.distance_ms > 20 * 60_000}
    assert any('敢不敢一只水系都不带' in line for line in far) and any('晒晒太阳' in line for line in far)


def test_cutting_the_dare_breaks_the_win():
    result = analysed('demo-evening')
    dare = next(event for event in result.events if event.kind == 'challenge')
    conflicts = rough_cut.conflicts(result, dare.cue_ids)
    assert [row.cue_id for row in conflicts] == dare.cue_ids
    assert result.find(conflicts[0].needed_by).kind == 'success'
    assert rough_cut.conflicts(result, []) == []
    assert rough_cut.conflicts(result, result.cue_ids) == [], '全部剪掉时没有留下的内容需要保护'


def test_protection_stays_a_small_part_of_the_video():
    for name in ALL:
        result = analysed(name)
        kept = sum(end - start for start, end in rough_cut.guard_ranges(result))
        spoken = sum(cue.end_ms - cue.start_ms for cue in result.cues)
        assert 0 < kept < .35 * spoken, name


def test_the_ranges_fit_the_rough_cut_engine():
    from twobyteasr.studio.ai_rough_cut import compute_rough_cut_ranges
    result = analysed('demo-evening')
    marks = {cue.id: {'keep': False, 'reason': 'manual'} for cue in result.cues}
    guard = rough_cut.guard_ranges(result)
    free = compute_rough_cut_ranges(result.cues, marks, timeline_duration_ms=result.video.duration_ms).cut_ranges
    held = compute_rough_cut_ranges(result.cues, marks, protected_ranges=guard, timeline_duration_ms=result.video.duration_ms).cut_ranges

    def overlap(ranges):
        return sum(max(0, min(b, d) - max(a, c)) for a, b in ranges for c, d in guard)
    assert overlap(free) > 0 and overlap(held) == 0


# ---------------------------------------------------------------- the page and the command line

def test_the_page_is_one_file_without_network_and_captions_cannot_break_it():
    evil = '</script><script>alert(1)</script><!--'
    result = engine.analyze(Source.build('p', [Cue('a', 0, 900, evil), Cue('b', 1_000, 2_000, '你好')], title=evil))
    text = navigator.page([result])
    assert text.count('</script>') == 2 and '<script>alert' not in text
    assert not re.search(r'(?:src|href)\s*=|https?://|@import', text)
    payload = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', text, re.S)[1])
    assert payload['videos'][0]['cues'][0]['text'] == evil


def test_command_line_from_captions_to_page(tmp_path, capsys):
    captions = tmp_path / 'a.srt'
    captions.write_text('\n\n'.join(f'{at + 1}\n{at // 3600:02d}:{at // 60 % 60:02d}:{at % 60:02d},000 --> {at // 3600:02d}:{at // 60 % 60:02d}:{at % 60:02d},900\n{cue.text}'
                                    for at, cue in ((round(cue.start_ms / 1000), cue) for cue in stream('a-souls').source.cues)), encoding='utf-8')
    before = captions.read_bytes()
    result, index, page = (str(tmp_path / name) for name in ('r.json', 'i.sqlite', 'p.html'))
    assert main(['analyze', str(captions), '-o', result, '--cache', str(tmp_path / 'c.sqlite')]) == 0
    assert main(['export', result, '--format', 'youtube']) == 0
    assert main(['index', index, result]) == 0
    assert main(['search', index, '公爵']) == 0
    assert main(['compare', result, str(captions)]) == 0
    assert main(['protect', result]) == 0
    assert main(['demo', result, '-o', page]) == 0
    out = capsys.readouterr().out
    assert '\n0:00 ' in out and '没有变化' in out and 'a  ' in out
    assert '<!DOCTYPE html>' in (tmp_path / 'p.html').read_text(encoding='utf-8') and captions.read_bytes() == before
    assert main(['analyze', str(tmp_path / 'nothing.srt')]) == 1
    assert '错误' in capsys.readouterr().err
