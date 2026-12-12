"""「选片汇总表」: overlapping chunks, AI segments to times, merging, TSV / CSV / xlsx (2026-12-09)."""
from __future__ import annotations

import json

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import highlight_summary as hs


def stream(minutes=20):
    cues = []
    for i in range(minutes * 6):           # one line every 10 s
        text = f'第{i}句' + ('啊啊啊这也太强了吧哈哈哈哈哈哈哈哈哈哈哈哈' * 3 if 60 <= i < 63 else '')
        cues.append(StudioCue(f'c{i}', i * 10_000, i * 10_000 + 8_000, text, speaker_id='S01'))
    return SubtitleProject(media=StudioMedia(path='D:/rec/stream.mp4', duration_ms=minutes * 60_000), cues=cues)


def test_chunks_overlap_and_cover_everything():
    project = stream(20)
    parts = hs.chunks(project.cues, chunk_ms=8 * 60_000, overlap_ms=60_000)
    assert [(p.start_ms, p.end_ms) for p in parts][:2] == [(0, 480_000), (420_000, 900_000)]
    covered = {c.id for p in parts for c in p.cues}
    assert covered == {c.id for c in project.cues}
    assert {c.id for c in parts[0].cues} & {c.id for c in parts[1].cues}       # the overlap is seen twice
    hints = hs.energy_hints(parts[1])
    assert hints and hints[0]['reason'].startswith('语速变密') and hints[0]['time'] == '0:10:00'


class _Provider:
    """Answers per chunk with two segments; the second chunk repeats the boundary topic."""

    def __init__(self):
        self.calls = 0

    def structured_complete(self, messages, schema, **kwargs):
        payload = json.loads(messages[1]['content'])
        ids = [line.split('|')[0][1:] for line in payload['subtitles']]
        self.calls += 1
        if self.calls == 1:
            return {'segments': [
                {'start_ref': ids[0], 'end_ref': ids[29], 'category': '聊天', 'topic': '开场聊天',
                 'summary': '和观众打招呼。', 'cut_points': []},
                {'start_ref': ids[30], 'end_ref': ids[-1], 'category': '游戏', 'topic': 'Boss 战',
                 'summary': '开始打第一个 Boss。', 'cut_points': [{'ref': 'c45', 'note': '差点失败'}]}]}
        if self.calls == 2:
            return {'segments': [
                {'start_ref': ids[0], 'end_ref': 'c65', 'category': '高能', 'topic': 'Boss 战',
                 'summary': '一路苦战，最后极限反杀第一个 Boss。', 'cut_points': [{'ref': 'c60', 'note': '极限反杀'},
                                                                         {'ref': 'nope', 'note': '不存在'}]},
                {'start_ref': 'c66', 'end_ref': 'bad-id', 'category': '剧情', 'topic': '坏 id', 'summary': '丢弃',
                 'cut_points': []},
                {'start_ref': 'c70', 'end_ref': ids[-1], 'category': '奇怪分类', 'topic': '逛商店',
                 'summary': '去商店买药水。', 'cut_points': []}]}
        return {'segments': []}


def test_summarize_maps_ids_to_times_merges_overlap_and_drops_bad_ids():
    project = stream(15)
    rows, problems = hs.summarize(project, _Provider(), chunk_ms=8 * 60_000, overlap_ms=60_000)
    assert problems == []
    assert [(r.topic, hs.clock(r.start_ms), hs.clock(r.end_ms)) for r in rows] == [
        ('开场聊天', '0:00:00', '0:04:58'), ('Boss 战', '0:05:00', '0:10:58'), ('逛商店', '0:11:40', '0:14:58')]
    boss = rows[1]
    assert boss.summary == '一路苦战，最后极限反杀第一个 Boss。' and boss.category == '高能'
    assert [(hs.clock(c.ms), c.note) for c in boss.cut_points] == [('0:07:30', '差点失败'), ('0:10:00', '极限反杀')]
    assert rows[2].category == '其他'                     # unknown category


def test_failed_chunk_is_reported_and_cancel_stops():
    from twobyteasr.providers.ai_providers import AIProviderError

    class Flaky(_Provider):
        def structured_complete(self, messages, schema, **kwargs):
            if self.calls == 0:
                self.calls += 1
                raise AIProviderError('busy', category='rate_limited')
            return super().structured_complete(messages, schema, **kwargs)
    rows, problems = hs.summarize(stream(15), Flaky(), chunk_ms=8 * 60_000, overlap_ms=60_000)
    assert len(problems) == 1 and 'busy' in problems[0] and rows
    rows, problems = hs.summarize(stream(15), _Provider(), cancel_check=lambda: True)
    assert rows == [] and problems == ['已取消']


def test_tsv_csv_and_xlsx_outputs(tmp_path):
    rows = [hs.SummaryRow(0, 65_000, '聊天', '开场', '打招呼\t换行\n测试', [hs.CutPoint(30_000, '笑点')]),
            hs.SummaryRow(3_600_000, 3_725_000, '游戏', 'Boss', '反杀', [])]
    tsv = hs.to_tsv(rows).splitlines()
    assert tsv[0].split('\t') == list(hs.HEADERS)
    assert tsv[1].split('\t') == ['1', '0:00:00', '0:01:05', '0:01:05', '聊天', '开场', '打招呼 换行 测试', '0:00:30 笑点']
    assert tsv[2].split('\t')[1:4] == ['1:00:00', '1:02:05', '0:02:05']
    data = hs.write_csv(rows, tmp_path / 'a.csv').read_bytes()
    assert data.startswith(b'\xef\xbb\xbf') and '打招呼\t换行\n测试'.encode() in data
    from twobyteasr.glossary.term_import_files import read_xlsx
    sheet = read_xlsx(hs.write_xlsx(rows, tmp_path / 'a.xlsx').read_bytes())
    assert sheet[0] == list(hs.HEADERS) and sheet[1][6] == '打招呼\t换行\n测试' and sheet[2][5] == 'Boss'
    import zipfile
    with zipfile.ZipFile(tmp_path / 'a.xlsx') as archive:
        assert archive.testzip() is None and 'xl/worksheets/sheet1.xml' in archive.namelist()
