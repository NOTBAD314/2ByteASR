"""Smallest cases that show one timing mistake each, with the right answer and what really came out.

Every case generates its own media, does the thing once and returns ``reproduced``. "Yes" means the
mistake exists in the named tool or rounding habit on this computer; it says nothing about the product.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
import re
import subprocess

import numpy as np

from . import identity, mpv, probe, subtitles
from .analyze import analyse
from .engines import copy, filtergraph, prepare, programme_offset, reference, seek
from .ff import HIDDEN, tool
from .scenes import plain, source
from .synth import build, raw_stream
from .timebase import FLOOR, MS, NEAR_AWAY, floor, to_int
from .timeline import SNAP, START, Cue, sequence, stored
from .video import vfr_times

CASES = {}


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    why: str
    remedy: str
    run: object


def case(title, why, remedy):
    def keep(function):
        name = function.__name__.replace('_', '-')
        CASES[name] = Case(name, title, why, remedy, function)
        return function
    return keep


def _frames(path) -> list:
    pictures = probe.read(path, packets=False).pictures
    return [int(f) for f in pictures.frames]


def _numbers(plan, sources, rule=SNAP) -> list:
    return [f for _, f in plan.pictures(sources, rule)]


@case('毫秒取整讓切點早於影格邊緣，露出已刪除的一格',
      '30 fps 第 10 格開始於 333.333 ms，專案存成 333 ms。333 ms 時畫面還是第 9 格，直接照算就會多顯示它一格。',
      '切點距離影格邊緣不到半個儲存單位（0.5 ms）時，視為就在邊緣上（規則 snap）。')
def ms_cut_shows_deleted_frame(folder):
    sources = prepare({'A': plain('30')}, folder)
    plan = stored(sequence([('A', '1', '1.2'), ('A', Fraction(10, 30), Fraction(16, 30))], 30))
    path = reference(plan, sources, folder / 'r1.mp4', rule=START)
    seen, right = _frames(path), _numbers(plan, sources)
    return dict(expected=right, observed=seen, reproduced=seen[6] == 9 and right[6] == 10)


@case('trim=start 丟掉切點上正在顯示的那一格',
      'FFmpeg 的 trim 只保留「開始時間不早於切點」的影格。567 ms 晚於第 17 格的 566.667 ms，整格被丟掉，改顯示第 18 格。',
      'trim 前先把切點對到影格邊緣，或以影格編號（start_frame）裁切。')
def trim_loses_first_frame(folder):
    sources = prepare({'A': plain('30')}, folder)
    plan = stored(sequence([('A', '1', '1.2'), ('A', Fraction(17, 30), Fraction(23, 30))], 30))
    seen, right = _frames(filtergraph(plan, sources, folder / 'r2.mp4')), _numbers(plan, sources)
    return dict(expected=right, observed=seen, reproduced=seen[6] == 18 and right[6] == 17)


@case('mpv 播放毫秒 EDL：接縫多留一格、少一格，甚至露出已刪除畫面',
      'mpv 只顯示「開始時間落在片段內」的影格。起點 567 ms 時第 17 格不算，前一段的最後一格就多停留一格。',
      'EDL 起點對到影格邊緣後再提前約 2 ms（本實驗室的護欄 EDL）。')
def mpv_ms_edl(folder):
    sources = prepare({'A': plain('30')}, folder)
    plan = stored(sequence([('A', '1', '1.2'), ('A', Fraction(17, 30), Fraction(23, 30)), ('A', '2', '2.2')], 30))
    right, out = _numbers(plan, sources), {}
    for name, guard in (('plain', 0), ('guarded', Fraction(1, 500))):
        out[name] = [int(f) for f in mpv.on_lattice(plan, mpv.record(plan, sources, folder / f'{name}.mkv', guard)).pictures.frames]
    return dict(expected=right, observed=out['plain'], with_guard=out['guarded'],
                reproduced=out['plain'] != right and out['guarded'] == right)


@case('mpv 精確跳轉會取到目標前 5 ms 內的影格',
      'mpv 用浮點數累加片段長度（0.1+0.2+0.133+0.167 秒 ＝ 0.6000000000000001 秒），跳到 0.6 秒會落在前一段；'
      '前一段尾端多帶到的第 86 格開始於 0.5997 秒，在 5 ms 容許範圍內，暫停畫面就是這個已刪除的一格。',
      '使用護欄 EDL，讓接縫前 5 ms 內沒有前一段的影格。')
def mpv_seek_shows_neighbour(folder):
    sources = prepare({'A': plain('30')}, folder)
    plan = stored(sequence([('A', Fraction(a, 30), Fraction(a + n, 30)) for a, n in ((76, 3), (17, 6), (78, 4), (81, 5), (9, 6))], 30))
    rows = {name: mpv.scrub(plan, sources, folder, [18], guard=guard)[0] for name, guard in (('plain', 0), ('guarded', Fraction(1, 500)))}
    return dict(expected=rows['plain'][2][1], observed=rows['plain'][3][1], with_guard=rows['guarded'][3][1],
                mpv_time=rows['plain'][4], reproduced=rows['plain'][3] != rows['plain'][2] and rows['guarded'][3] == rows['guarded'][2])


@case('分段編碼 AAC 再串接，每個接縫多出約 21 ms 的空隙',
      '每段 AAC 都有自己的起始填充（1024 樣本）與尾端補齊；直接串接封包時，這些填充留在成品中間。',
      '整條聲音一次編碼；影片可以分段，聲音不要分段。')
def aac_concat_gaps(folder):
    sources = prepare({'A': plain('30')}, folder)
    plan = stored(sequence([('A', '0.5', '1'), ('A', '2', '2.5'), ('A', '1', '1.5')], 30))
    report = analyse(plan, sources, seek(plan, sources, folder / 'r5.mp4'))
    found = [f for f in report.findings if f.symptom in ('AUDIO_GAP', 'AUDIO_OFFSET')]
    return dict(expected='接縫沒有空隙', observed=[f.line() for f in found], reproduced=bool(found))


@case('不重新編碼的剪輯只能從關鍵影格開始',
      '切點不在關鍵影格時，直接複製封包會帶進切點之前的畫面與聲音。',
      '非關鍵影格的切點必須重新編碼該段 GOP。')
def copy_cut_brings_earlier_pictures(folder):
    sources = prepare({'A': source('gop-60', 110, 30, 4, gop=60)}, folder)
    plan = stored(sequence([('A', '1', '1.5'), ('A', '3', '3.5')], 30))
    report = analyse(plan, sources, copy(plan, sources, folder / 'r6.mp4'))
    return dict(expected='第一段從第 30 格開始', observed=[f.line() for f in report.findings][:4],
                reproduced='SEAM_DELETED_PICTURE' in report.symptoms() or 'FRAME_EXTRA' in report.symptoms())


@case('MKV 內的 Opus 讓來源時間零點提前 7 ms',
      'Opus 有 6.5 ms 預跳樣本，MKV 以毫秒記成 -7 ms，播放器與 ffmpeg -ss 都把它當成檔案起點，第一格畫面因此在 7 ms。',
      '來源時間換算一律扣掉容器起點，不可假設第一格在 0。')
def opus_moves_time_zero(folder):
    path = build(source('start-opus', 93, 30, 3, box='matroska', audio='opus'), folder)
    media = probe.read(path)
    first = float(media.source(93).video.edge(0)) * 1000
    return dict(expected='第一格在 0 ms', observed=f'容器起點 {float(media.origin) * 1000:.0f} ms，第一格在 {first:.0f} ms', reproduced=first > 5)


@case('MP4 編輯清單只有毫秒精度，延後開始的聲音會早到最多 1 ms',
      'FFmpeg 寫 MP4 時，音軌延後量以影片總時脈（預設 1/1000 秒）記錄並捨去，AAC 107 ms 的延後會少掉 0.67 ms。',
      '屬於容器容許誤差；需要更精確時以 -movie_timescale 提高時脈。')
def mp4_edit_list_rounds(folder):
    recipe = source('edit-list', 111, 30, 2, audio_start='0.107')
    path, out = build(recipe, folder), {}
    media = probe.read(path)
    track = probe.audio_track(media, media.stream('audio'))
    offset, _ = programme_offset(path, 0, track, recipe)
    heard = float(track.start + Fraction(offset) / track.rate - media.source(111).video.edge(0)) * 1000
    return dict(expected='聲音從 107 ms 開始', observed=f'{heard:.3f} ms', reproduced=.1 < 107 - heard <= 1)


@case('VFR 影片寫進 MP4/MOV 時，最後一格可能沒有時長而被解碼器丟掉',
      '最後一格沒有「下一格」可推算時長。編碼端沒有提供時長時，編輯清單正好結束在它的開始時間，解碼器就把它丟掉。',
      '編碼時明確給出最後一格的結束時間；匯出後核對「封包數＝解碼格數」。')
def vfr_last_frame_dropped(folder):
    path = folder / 'r9.mp4'
    times = vfr_times('jitter', '0.3', 38)[:-1]
    data = b''.join(raw_stream((identity.picture(5, i) for i in range(len(times))), times, durations=False))
    subprocess.run([tool('ffmpeg'), '-v', 'error', '-y', '-f', 'matroska', '-i', 'pipe:0', '-fps_mode', 'passthrough', '-c:v', 'libx264',
                    '-preset', 'ultrafast', '-enc_time_base', '1:90000', '-video_track_timescale', '90000', str(path)],
                   input=data, check=True, timeout=60, **HIDDEN)
    media = probe.read(path)
    packets = len(media.packets[media.stream('video')['index']])
    return dict(expected=f'{len(times)} 格', observed=f'{packets} 個封包，解出 {len(media.pictures)} 格',
                reproduced=packets == len(times) and len(media.pictures) < len(times))


@case('atrim 後用 PTS-STARTPTS 歸零，會吃掉延後開始的聲音前面的安靜',
      '來源聲音晚 107 ms 開始時，atrim 取到的第一個樣本不在切點上；把它的時間歸零，整段聲音就提早。',
      '以切點歸零（PTS-切點/TB），或先用 aresample=first_pts=0 補上安靜。')
def startpts_eats_late_audio(folder):
    sources = prepare({'A': source('start-late', 91, 30, 3, audio_start='0.107')}, folder)
    plan = stored(sequence([('A', '0', '0.5'), ('A', '1', '1.5')], 30))
    report = analyse(plan, sources, filtergraph(plan, sources, folder / 'r10.mp4'))
    found = [f for f in report.findings if f.symptom == 'AUDIO_OFFSET']
    return dict(expected='聲音從 107 ms 開始', observed=[f.line() for f in found], reproduced=bool(found))


@case('字幕檔時間取整後，字幕晚一格出現',
      '23.976 fps 第 31 格開始於 1292.958 ms，SRT 四捨五入成 1293 ms，播放器在第 31 格時還不到 1293 ms，要到第 32 格才顯示。',
      '寫檔時向下取整到毫秒，或寫入影格時間前 0.5 ms。')
def subtitle_one_frame_late(folder):
    fps = Fraction(24000, 1001)
    plan = replace(sequence([('A', 0, '3')], fps), cues=(Cue(31 / fps, 45 / fps, 0, 'x'),))
    out = {}
    for name, rounding in (('nearest', NEAR_AWAY), ('floor', FLOOR)):
        subtitles.write_srt(plan, folder / 'x.srt', rounding)
        begin = subtitles.read(folder / 'x.srt')[0][0].begin
        out[name] = -(-begin * fps // 1)                      # first frame that starts at or after it
    return dict(expected=31, observed=int(out['nearest']), with_floor=int(out['floor']), reproduced=out['nearest'] == 32 and out['floor'] == 31)


@case('總長毫秒取整後用 ceil 算格數，片尾多一格',
      '60 fps 的 50 格是 833.333 ms，存成 833 ms 沒事；但 46 格的 766.667 ms 存成 767 ms，ceil(0.767×60) = 47。',
      '先扣掉半個儲存單位再取 ceil（規則 snap）。')
def ceil_adds_tail_frame(folder):
    plan = stored(sequence([('A', 0, Fraction(46, 60))], 60))
    return dict(expected=46, observed=plan.frame_count(START), with_snap=plan.frame_count(SNAP),
                reproduced=plan.frame_count(START) == 47 and plan.frame_count(SNAP) == 46)


@case('時間反覆換算：影格取整方向不一致，每來回一次就少一格',
      '影格轉毫秒向下取整，毫秒轉影格也向下取整時，29.97 fps 每一輪都退一格；兩次都用四捨五入則不變。',
      '影格編號與毫秒之間只用四捨五入，或根本只保存其中一種。')
def round_trips_walk_backwards(folder):
    fps, down, near = Fraction(30000, 1001), 100, 100
    for _ in range(20):
        down = floor(floor(down * 1000 / fps) * fps / 1000)
        near = to_int(to_int(near * 1000 / fps, NEAR_AWAY) * MS * fps, NEAR_AWAY)
    return dict(expected=100, observed=down, with_nearest=near, reproduced=down < 100 and near == 100)


@case('MPEG-TS 只取畫面時，畫面自己的起點被當成 0，聲畫錯開',
      'TS 的畫面常比聲音晚一點開始。同一個檔案開成兩個輸入（一個只用畫面、一個只用聲音）時，FFmpeg 會把每個輸入的時間歸零到'
      '「用到的串流」的起點，兩邊減掉的量不同。',
      '讀 TS 時把畫面起點和容器起點的差加回去，或用 -copyts 後自己減去容器起點，不要依賴自動歸零。')
def ts_picture_only_moves_zero(folder):
    path = build(source('r-ts', 94, box='mpegts', start='1.4', audio_start='1.4', seconds='1'), folder)
    first = {}
    for name, streams in (('picture_and_sound', ['-map', '0:v', '-map', '0:a']), ('picture_only', ['-map', '0:v'])):
        text = subprocess.run([tool('ffmpeg'), '-hide_banner', '-nostdin', '-i', path, *streams, '-frames:v', '1', '-vf', 'showinfo',
                               '-f', 'null', '-'], capture_output=True, text=True, **HIDDEN).stderr
        first[name] = float(re.search(r'n: *0 .*?pts_time:([-\d.]+)', text)[1])
    right = float(probe.read(path, picture=False).origin)
    right = round(1.4 - right, 6)
    return dict(expected=right, observed=first['picture_only'], with_sound=first['picture_and_sound'],
                reproduced=abs(first['picture_and_sound'] - right) < 1e-3 and right > .01 and abs(first['picture_only']) < 1e-6)


@case('放慢的聲音在每段結尾變成靜音',
      'atempo 的輸出比輸入落後一個拉伸視窗。來源只讀到出點、後面補靜音時，每段最後約 15～21 ms 放出來的是補上去的靜音。',
      '多讀 0.1 秒「出點之後的真實聲音」再拉伸，最後才裁到正確長度。')
def atempo_ends_in_silence(folder):
    path = build(plain('30'), folder)

    def silent_tail(length, pad):
        chain = f'[0:a]atrim=start=0.1,asetpts=PTS-STARTPTS,{pad}atempo=0.5,asetpts=N/SR/TB,atrim=duration=0.6[a]'
        data = subprocess.run([tool('ffmpeg'), '-v', 'error', '-nostdin', '-ss', '0.9', '-t', length, '-i', path, '-filter_complex', chain,
                               '-map', '[a]', '-ac', '1', '-ar', '48000', '-f', 'f32le', 'pipe:1'], capture_output=True, **HIDDEN).stdout
        wave = np.frombuffer(data, np.float32)
        loud = np.flatnonzero(np.sqrt(np.convolve(wave ** 2, np.ones(48) / 48, 'same')) > .01)
        return round((len(wave) - 1 - int(loud[-1])) / 48, 1)

    seen, right = silent_tail('0.4', 'apad=pad_dur=0.1,'), silent_tail('0.5', '')
    return dict(expected='0 ms 靜音', observed=f'{seen} ms 靜音', with_real_sound=f'{right} ms 靜音', reproduced=seen > 5 and right < 2)


@case('FFmpeg 6 的 overlay enable 讀錯影格編號，上層影片整段消失',
      "FFmpeg 6.1 用「剛到的那個輸入」的編號計算 enable='gte(n,…)'；上層的編號從 0 開始，條件永遠不成立。新版只看主畫面。",
      '驗收時用和產品隨附相同主版本的 FFmpeg；舊版的結果不能拿來判定產品對錯。')
def overlay_enable_counts_wrong_input(folder):
    a, b = (build(plain(r), folder) for r in ('30', '60'))
    path = folder / 'overlay.mkv'
    graph = ('[0:v]trim=end_frame=30,setpts=N/30/TB[a];[1:v]trim=start_frame=30:end_frame=40,setpts=(N+10)/30/TB[b];'
             "[a][b]overlay=eof_action=pass:enable='gte(n,10)*lt(n,20)'[v]")
    subprocess.run([tool('ffmpeg'), '-v', 'error', '-nostdin', '-y', '-i', a, '-i', b, '-filter_complex', graph, '-map', '[v]', '-c:v', 'ffv1',
                    path], check=True, **HIDDEN)
    pictures = probe.read(path, packets=False).pictures
    keys = [int(k) for k in pictures.keys]
    upper = keys.count(keys[12]) if keys[12] != keys[0] else 0
    return dict(expected='10 格上層畫面', observed=f'{upper} 格上層畫面', reproduced=upper < 10)


@case('燒錄字幕晚一格：專案時間四捨五入，字幕濾鏡卻把影格時間向下取整',
      'FFmpeg 的 ass 濾鏡把影格時間換成整數毫秒時直接捨去小數。30 fps 第 14 格是 466.667 ms，專案存成 467 ms，濾鏡卻拿 466 ms '
      '去查字幕，要到第 15 格才出現；只有一格長的字幕可能整句消失。',
      '燒字幕前把影格時間加 0.5 ms，濾鏡的捨去就等於四捨五入，之後再換回原本的時間。')
def burnt_caption_one_frame_late(folder):
    event = 'Dialogue: 0,0:00:00.46,0:00:00.90,Default,,0,0,0,,{\\fade(255,0,255,7,7,307,307)\\an7\\pos(0,0)\\p1}m 0 0 l 90 0 90 90 0 90\n'
    (folder / 'burn.ass').write_text('[Script Info]\nScriptType: v4.00+\nPlayResX: 160\nPlayResY: 90\n\n[V4+ Styles]\n'
        'Format: Name, Fontname, Fontsize, PrimaryColour, BorderStyle, Outline, Shadow, Alignment, Encoding\n'
        'Style: Default,Arial,20,&H00FFFFFF,1,0,0,7,1\n\n[Events]\n'
        'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n' + event, 'utf8')

    def visible(shift):
        data = subprocess.run([tool('ffmpeg'), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i', 'color=black:s=160x90:r=30:d=1.2', '-vf',
                               f'settb=AVTB,setpts=round((N/30+{shift})*1000000),ass=burn.ass,format=gray', '-fps_mode', 'passthrough',
                               '-f', 'rawvideo', 'pipe:1'], capture_output=True, cwd=folder, **HIDDEN).stdout
        lit = np.flatnonzero(np.frombuffer(data, np.uint8).reshape(-1, 90 * 160).mean(1) > 60)
        return [int(lit[0]), int(lit[-1])] if len(lit) else []

    now, right = visible(0), visible(.0005)
    return dict(expected=[14, 22], observed=now, with_half_ms=right, reproduced=now != [14, 22] and right == [14, 22])


def run(folder, only: str = '') -> list:
    folder, rows = Path(folder), []
    folder.mkdir(parents=True, exist_ok=True)
    for item in CASES.values():
        if only and only not in item.id:
            continue
        row = dict(id=item.id, title=item.title, why=item.why, remedy=item.remedy)
        try:
            row |= item.run(folder)
        except FileNotFoundError as error:                    # mpv not installed: not run, never "fine"
            row |= dict(reproduced=None, not_run=str(error))
        rows.append(row)
    return rows
