"""AI 剪辑稿：格式检查、排镜、编到时间轴、读回（2026-12-13）。"""
import json
import subprocess

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.timeline import cut_compile as cc
from twobyteasr.timeline import cut_sheet as cs


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    ffmpeg, folder = str(studio_ffmpeg_path()), tmp_path_factory.mktemp('media')
    run = lambda *args: subprocess.run([ffmpeg, '-v', 'error', '-y', *args], check=True, timeout=60)
    run('-f', 'lavfi', '-i', 'sine=frequency=330:duration=12', '-ar', '48000', str(folder / 'vo.wav'))
    run('-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=30:duration=20', '-f', 'lavfi', '-i',
        'sine=frequency=550:duration=20', '-shortest', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
        str(folder / 'pv.mp4'))
    run('-f', 'lavfi', '-i', 'color=blue:size=320x180:duration=1', '-frames:v', '1', str(folder / 'kv.png'))
    return folder


CUES = [('1', 0, 2000, '又又又和美少女携手拯救世界了'), ('2', 2000, 4000, '这次分配到的身份是车队领队'),
        ('3', 4000, 5000, '重录的一句'), ('4', 5000, 7000, '在天灾肆虐的近未来'), ('5', 7000, 10000, '引擎少女们纷纷出动')]


def sheet(media, **changes):
    value = {
        'format': cs.FORMAT, 'fps': 30, 'size': [320, 180],
        'media': {'pv': str(media / 'pv.mp4'), 'kv': {'path': str(media / 'kv.png'), 'note': '宣传图'},
                  'bear': {'path': str(media / 'missing-bear.png'), 'note': '北极熊惊讶'}},
        'narration': {'drop': [{'cues': ['3', '3'], 'why': '重录'}]},
        'shots': [
            {'id': 's01', 'picture': [{'media': 'pv', 'in': 1.0, 'out': 2.5, 'audio': 'duck'},
                                      {'media': 'pv', 'in': '00:10.0'}],
             'layers': [{'kind': 'title', 'text': '无限速', 'at': 0.5, 'dur': 1.5}],
             'reason': '开场'},
            {'id': 's02', 'at': {'quote': '天灾肆虐'}, 'picture': [{'placeholder': '待替换：路网全景'}],
             'layers': [{'kind': 'image', 'media': 'bear', 'at': 0.2, 'dur': 1, 'pos': [0.8, 0.7], 'scale': 0.3},
                        {'kind': 'image', 'media': 'kv', 'at': 0, 'dur': 'shot', 'scale': 0.5},
                        {'kind': 'box', 'rect': [0.1, 0.1, 0.3, 0.3], 'at': 1, 'dur': 1}]},
            {'id': 's03', 'at': 'cue:5', 'picture': [{'media': 'pv', 'in': 5, 'audio': 'full'}]},
        ]}
    value.update(changes)
    return value


def test_times_and_frames():
    assert cs.parse_time('01:27.5') == 87_500
    assert cs.parse_time('1:02:03.250') == 3_723_250
    assert cs.parse_time('00:00:01:30', 60) == 1500
    assert cs.parse_time(2.5) == 2500
    assert cs.snap(1001, 60) == 1000 and cs.snap(1010, 60) == 1017
    assert cs.snap(1000, 29.97) == 1001                     # NTSC frames
    assert cs.format_time(3_723_250) == '1:02:03.250'
    with pytest.raises(cs.CutSheetError):
        cs.parse_time('一分钟')


def test_clean_lists_every_problem(media):
    bad = sheet(media)
    bad['shots'][1].pop('at')
    bad['shots'][0]['picture'][0]['media'] = 'nope'
    bad['shots'][2]['layers'] = [{'kind': 'title', 'text': ''}]
    with pytest.raises(cs.CutSheetError) as caught:
        cs.clean(bad)
    text = '\n'.join(caught.value.problems)
    assert '没写 at' in text and '没登记的素材「nope」' in text and '没写 text' in text


def test_layout_fills_each_shot_and_turns_missing_pictures_into_placeholders(media):
    clean = cs.clean(sheet(media, narration={'drop': []}))
    cues = [cs.Cue(*row) for row in CUES]
    lay = cs.layout(clean, cues, durations={'pv': 20_000, 'kv': 0}, narration_end_ms=12_000)
    assert lay.shots == [('s01', 0, 5000), ('s02', 5000, 7000), ('s03', 7000, 13_000)]
    pictures = [p for p in lay.placements if p.role == 'picture']
    first, second = pictures[0], pictures[1]
    assert (first.start_ms, first.end_ms, first.source_in_ms, first.source_out_ms) == (0, 1500, 1000, 2500)
    assert (second.start_ms, second.end_ms, second.source_in_ms) == (1500, 5000, 10_000)   # fills to the next shot
    assert pictures[2].item == {'placeholder': '待替换：路网全景'}
    last = pictures[3]
    assert (last.start_ms, last.end_ms, last.source_in_ms, last.source_out_ms) == (7000, 13_000, 5000, 11_000)
    bear = next(p for p in lay.placements if p.role == 'layer' and p.index == 0 and p.shot == 's02')
    assert bear.item['kind'] == 'placeholder' and bear.item['text'] == '待替换：北极熊惊讶'
    assert (bear.start_ms, bear.end_ms) == (5200, 6200)
    assert ('s02', '北极熊惊讶') in lay.missing and ('s02', '路网全景') in lay.missing


def test_layout_takes_footage_from_earlier_when_the_file_runs_out(media):
    clean = cs.clean(sheet(media, narration={'drop': []}))
    clean['shots'][2]['picture'][0]['in'] = 18_000
    lay = cs.layout(clean, [cs.Cue(*row) for row in CUES], durations={'pv': 20_000, 'kv': 0}, narration_end_ms=12_000)
    last = [p for p in lay.placements if p.role == 'picture'][-1]
    assert (last.source_in_ms, last.source_out_ms) == (14_000, 20_000)
    assert any('往后不够长' in line for line in lay.warnings)


def test_shots_out_of_order_are_refused(media):
    bad = sheet(media, narration={'drop': []})
    bad['shots'][2]['at'] = 'cue:1'
    with pytest.raises(cs.CutSheetError, match='早于上一镜'):
        cs.layout(cs.clean(bad), [cs.Cue(*row) for row in CUES], durations={'pv': 20_000, 'kv': 0},
                  narration_end_ms=12_000)


def _project(media, tmp_path):
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
    project = SubtitleProject(StudioMedia(str(media / 'vo.wav'), duration_ms=12_000),
                              cues=[StudioCue(*row) for row in CUES])
    project.validate()
    path = save_project(project, tmp_path / 'p.2byteproj')
    project = load_project(path)
    bind_studio_reader(project)
    return project, path


def test_compile_cuts_the_narration_and_lays_every_track(app, media, tmp_path):
    project, path = _project(media, tmp_path)
    raw = sheet(media)
    report = cc.compile_now(project, raw, generated_dir=tmp_path / 'gen')
    assert report.dropped_ms == 1000
    assert [cue.id for cue in project.cues] == ['1', '2', '4', '5']
    assert [(c.start_ms, c.end_ms) for c in project.cues][2] == (4000, 6000)          # moved up with the cut
    names = [track.name for track in project.video_tracks]
    assert names[0] == cc.NARRATION_NAME and names[1:4] == ['画面', '图片', '字卡']
    picture = cc.track_named(project, '画面')
    assert [(c.timeline_in_ms, c.timeline_out_ms) for c in picture.clips] == [(0, 1500), (1500, 4000), (4000, 6000),
                                                                              (6000, 12_000)]
    gains = {c.linked_video_clip_id: c.gain_db for t in project.audio_tracks for c in t.clips if c.linked_video_clip_id}
    assert gains[picture.clips[0].id] == cs.DUCK_DB and gains[picture.clips[3].id] == 0
    assert picture.clips[1].id not in gains                                           # 'off': picture only
    placeholders = [a.display_name for a in project.media_pool if a.display_name.startswith('待替换')]
    assert sorted(placeholders) == ['待替换：北极熊惊讶', '待替换：路网全景']
    title = cc.track_named(project, '字卡').clips[0]
    assert title.effects['contentLayer']['doc']['text'] == '无限速'
    cc.write_sidecar(cc.sidecar_path(path), raw, report)
    stored = json.loads(cc.sidecar_path(path).read_text(encoding='utf-8'))
    assert stored['shots'] == raw['shots'] and len(stored['compiled']['clips']) == report.clips
    table = cc.timeline_table(project, stored)
    assert '## s02' in table and '“无限速”' in table and '原声 -16 dB' in table


def test_recompiling_replaces_only_what_it_made_and_read_back_keeps_human_edits(app, media, tmp_path):
    from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip
    project, path = _project(media, tmp_path)
    raw = sheet(media)
    report = cc.compile_now(project, raw, generated_dir=tmp_path / 'gen')
    sidecar = dict(raw, compiled=report.compiled)
    # a person trims the first PV clip, retypes the title and drops a picture of their own on 图片
    picture = cc.track_named(project, '画面')
    picture.clips[0].source_in_ms, picture.clips[0].source_out_ms = 1200, 2700
    title = cc.track_named(project, '字卡').clips[0]
    title.effects['contentLayer']['doc']['text'] = '无限速！'
    kv = next(a for a in project.media_pool if a.canonical_source.endswith('kv.png'))
    own = add_video_clip(project, cc.track_named(project, '图片').id, kv.asset_id, timeline_in_ms=600,
                         source_in_ms=0, source_out_ms=500, audio_enabled=False)
    back = cc.read_back(project, sidecar)
    first = back['shots'][0]
    assert first['picture'][0]['in'] == '00:01.200' and first['picture'][0]['out'] == '00:02.700'
    assert first['picture'][0]['audio'] == 'duck'
    assert first['layers'][0]['text'] == '无限速！'
    manual = [layer for layer in first['layers'] if layer.get('origin') == 'manual']
    assert manual and manual[0]['kind'] == 'image' and manual[0]['at'] == 0.6
    assert back['narration']['drop'] == [{'vo_from': '00:04.000', 'vo_to': '00:05.000', 'why': '重录'}]
    # the read-back sheet compiles again; the person's own clip is left where it was
    report2 = cc.compile_now(project, back, generated_dir=tmp_path / 'gen', previous=sidecar)
    assert report2.dropped_ms == 0
    assert any(c.id == own.id for c in cc.track_named(project, '图片').clips)
    picture = cc.track_named(project, '画面')
    assert (picture.clips[0].source_in_ms, picture.clips[0].source_out_ms) == (1200, 2700)
    texts = [c.effects['contentLayer']['doc']['text'] for t in project.video_tracks if t.name.startswith('字卡')
             for c in t.clips if c.effects['contentLayer']['kind'] == 'text']
    assert texts == ['无限速！']
    assert len([c for c in picture.clips]) == 4                                        # old ones gone, not doubled


def test_read_back_keeps_sounds_that_are_still_missing(app, media, tmp_path):
    """A sound with no file yet has no clip on the timeline; reading back must not take it for one a person removed."""
    project, _path = _project(media, tmp_path)
    shots = sheet(media)['shots']
    shots[2] = dict(shots[2], sounds=[{'media': 'sfx', 'note': '「生活费」放大强调音效', 'at': 0.5}])
    raw = sheet(media, shots=shots)
    report = cc.compile_now(project, raw, generated_dir=tmp_path / 'gen')
    back = cc.read_back(project, dict(raw, compiled=report.compiled))
    assert back['shots'][2]['sounds'] == [{'media': 'sfx', 'note': '「生活费」放大强调音效', 'at': 0.5}]


def test_read_back_keeps_pictures_whose_file_is_still_missing(app, media, tmp_path):
    """A picture with no file yet is a card on the timeline; it stays the picture that was asked for, so that it
    shows once the file is there. What a person changed on the card is kept."""
    import shutil
    project, _path = _project(media, tmp_path)
    raw = sheet(media)
    raw['media']['late'] = str(tmp_path / 'late.mp4')
    asked = {'media': 'late', 'in': 1.0, 'out': 2.5, 'audio': 'duck', 'fit': 'contain'}
    raw['shots'][0]['picture'][0] = dict(asked)
    report = cc.compile_now(project, raw, generated_dir=tmp_path / 'gen')
    sidecar = dict(raw, compiled=report.compiled)
    assert ('s01', '素材 late 打不开') in report.missing
    back = cc.read_back(project, sidecar)
    assert back['shots'][0]['picture'][0] == asked and set(back['media']) == {'pv', 'kv', 'bear', 'late'}
    # a person shortens the card, or says something else on it
    card = cc.track_named(project, '画面').clips[0]
    card.timeline_out_ms -= 1000
    changed = cc.read_back(project, sidecar)['shots'][0]['picture'][0]
    assert changed == {'media': 'late', 'in': 1.0, 'dur': 2.0, 'audio': 'duck', 'fit': 'contain'}
    card.effects['contentLayer']['doc']['text'] = '待替换：雪山航拍'
    assert cc.read_back(project, sidecar)['shots'][0]['picture'][0] == {'placeholder': '待替换：雪山航拍', 'dur': 2.0}
    # the file arrives: the sheet read back before shows it, as it was asked for
    shutil.copy(media / 'pv.mp4', tmp_path / 'late.mp4')
    report = cc.compile_now(project, back, generated_dir=tmp_path / 'gen', previous=sidecar)
    assert not any('late' in what for _shot, what in report.missing)
    first = cc.track_named(project, '画面').clips[0]
    assert (first.source_in_ms, first.source_out_ms, first.transform.fit_mode) == (1000, 2500, 'contain')


def test_indexing_reads_screen_text_and_keeps_going_when_it_cannot(media, tmp_path, monkeypatch):
    """2026-12-14: the text rows used a field the scanner does not have, so any footage with words on it stopped
    the window's AI round; a scan that fails (a project on a network share) now leaves the shots and cuts."""
    from twobyteasr.media import footage_index
    from twobyteasr.recognition import visual_ocr
    seen = []

    def scan(path, start, end, *, cache, step_ms, skip_bottom):
        seen.append(cache)
        line = visual_ocr.OcrLine('无限速', 0.9, (0., 0., .1, .1))
        frames = (visual_ocr.FrameRecord(0, 900, '', (line,)), visual_ocr.FrameRecord(1000, 1900, '', (line,)))
        return visual_ocr.ScanResult(frames, 2, 'fake', ('zh',))
    monkeypatch.setattr(visual_ocr, 'scan_video', scan)
    data = footage_index.index_media(media / 'pv.mp4', tmp_path / 'pv', ocr=True)
    assert data['text'] == [{'from_ms': 0, 'to_ms': 1900, 'text': '无限速'}]
    assert not str(seen[0]).startswith(str(tmp_path))          # the scan's frames are not kept beside the project

    def broken(*_args, **_kwargs):
        raise NotADirectoryError('目录名称无效')
    monkeypatch.setattr(visual_ocr, 'scan_video', broken)
    data = footage_index.index_media(media / 'kv.png', tmp_path / 'kv', ocr=True)
    assert data['width'] == 320 and '目录名称无效' in data['text_error']
    assert '画面文字没读成' in (tmp_path / 'kv' / 'index.md').read_text(encoding='utf-8')


def test_title_style_and_anim_become_the_text_cards_look_and_entrance(app, media, tmp_path):
    """2026-12-14: a title's style and anim were read and then ignored; now they are the text card's one-click look
    and entrance, so a person can change them there, and reading back reports what the card shows."""
    from twobyteasr.timeline import text_presets as tp
    project, _path = _project(media, tmp_path)
    shots = sheet(media)['shots']
    shots[0] = dict(shots[0], layers=[{'kind': 'title', 'text': '无限速', 'at': 0.5, 'dur': 1.5, 'style': '综艺',
                                       'anim': 'rise'},
                                      {'kind': 'title', 'text': '第二张', 'at': 0, 'dur': 0.4, 'style': 'gold',
                                       'color': '#00ff00'},
                                      {'kind': 'title', 'text': '第三张', 'at': 0, 'dur': 0.4, 'style': 'bold',
                                       'anim': 'zoom'}])
    raw = sheet(media, shots=shots)
    report = cc.compile_now(project, raw, generated_dir=tmp_path / 'gen')
    assert any('style「bold」不认识' in line for line in report.warnings)
    assert any('anim「zoom」不认识' in line for line in report.warnings)
    layers = {c.effects['contentLayer']['doc']['text']: c.effects['contentLayer']
              for t in project.video_tracks if t.name.startswith('字卡') for c in t.clips
              if c.effects['contentLayer']['kind'] == 'text'}
    assert tp.look_of(layers['无限速']) == 'variety'
    assert tp.animator_of(layers['无限速'], 'rise') is not None
    assert layers['第二张']['doc']['paint']['fill']['color'] == '#00ff00'
    assert not layers['第三张']['doc']['animators']                 # unknown names: the plain title
    sidecar = dict(raw, compiled=report.compiled)
    back = cc.read_back(project, sidecar)['shots'][0]['layers']
    assert back[0]['style'] == '综艺' and back[0]['anim'] == 'rise'  # as written: nothing changed on the card
    card = next(c for t in project.video_tracks if t.name.startswith('字卡') for c in t.clips
                if c.effects['contentLayer']['doc'].get('text') == '无限速')
    card.effects['contentLayer'] = tp.apply_look(card.effects['contentLayer'], 'neon')
    assert cc.read_back(project, sidecar)['shots'][0]['layers'][0]['style'] == 'neon'
