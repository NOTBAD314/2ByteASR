"""Synthetic source for story acceptance. No credentials, comments, audio or external files."""
from pathlib import Path

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of, store_sequence

# Interleaved source. The first second and the final second must not be in any film.
# The long, hand-picked opening tests the final clock without an hour of decoding.
ROWS = [
    ("map", "大雪前的营地", "雪停以前，先把营地地图铺开。", .12),
    ("g0", "蓝门的来历", "因为蓝门一直上锁，钥匙藏在井底。", .01),
    ("g1", "蓝门的钥匙", "目标是找回蓝门钥匙。", .03),
    ("b0", "吊桥断了", "如果吊桥断开，回程就会被困。", .02),
    ("b1", "放下吊桥", "我要放下吊桥才能过河。", .06),
    ("g2", "蓝门试锁", "先试着把钥匙插进蓝门。", .11),
    ("g3", "蓝门的反面", "没想到蓝门钥匙是反的！", .95),
    ("b2", "试转吊桥", "试着摇起吊桥绞盘。", .08),
    ("g4", "蓝门开了", "终于用钥匙打开蓝门了！", .99),
    ("g5", "蓝门的笑声", "哈哈哈，蓝门钥匙原来在我手里！", .98),
    ("gx", "蓝门再播", "哈哈哈 蓝门钥匙原来在我手里", .97),
    ("b3", "吊桥抬起", "结果吊桥反而升了起来！", .81),
    ("b4", "过了吊桥", "终于放下吊桥，成功过河。", .91),
    ("b5", "吊桥保住了", "太好了，吊桥保住了！", .74),
]
ORDER = "map g4 g5 gx b4 g3 b3 b5 g2 b2 g1 b1 g0 b0".split()
LABELS = {key: (title, line, score) for key, title, line, score in ROWS}
BUDGET = 3613000


def intervals(long=True):
    base = 3602000 if long else 3000
    spans = {"map": (1000, base)}
    for n, (key, *_) in enumerate(ROWS[1:]):
        spans[key] = (base + 2000*n, base + 2000*(n+1))
    return spans


def source(path, *, long=True):
    spans = intervals(long)
    length = spans["b5"][1] + 1000
    path = str(Path(path))
    cues, candidates = [], {}
    for key, title, line, score in ROWS:
        start, end = spans[key]
        left, right = start+200, start+1500
        cue = StudioCue("line-"+key, left, right, line)
        cues.append(cue)
        manual = key == "map"
        candidates[key] = HighlightCandidate(
            key, title, start, end, score=score,
            status="accepted", origin="manual" if manual else "local",
            range_status="manual" if manual else "suggested",
            source_path=path, source_duration_ms=length, key_moment_ms=left,
            key_moment_ref=cue.id, user_adjusted=manual,
            evidence=[dict(kind="subtitle", ref=cue.id, text=line, start_ms=left, end_ms=right)],
        )
    project = SubtitleProject(StudioMedia(path, duration_ms=length, width=320, height=180), cues=cues)
    project.validate()
    seq = sequence_of(project)
    seq.clip_candidates = [candidates[key] for key in ORDER]
    seq.video_track_locked = project.video_tracks[0].locked = False
    for track in project.audio_tracks:
        track.locked = False
    store_sequence(project, seq)
    project.validate()
    return project


def observations(keys):
    """Independent fixture labels count only extra repeats and actual ordering violations."""
    keys = list(keys)
    extras = max(0, sum(k in ("gx", "g5") for k in keys)-1)
    missing, conflicts = [], []
    for event in ("g", "b"):
        first = next((i for i, k in enumerate(keys) if k.startswith(event) and k[1] in "345x"), None)
        if first is not None and event+"0" not in keys[:first]:
            missing.append(dict(event=event, first=first+1, id=keys[first]))
        prev = -1
        for i, key in enumerate(keys):
            if key.startswith(event):
                beat = 5 if key=="gx" else int(key[1])
                if beat < prev:
                    conflicts.append(dict(index=i+1, id=key, event=event))
                prev = max(prev, beat)
    return dict(ids=keys, total=len(keys), extra_replays=extras, repeat_ratio=extras/max(1,len(keys)),
                missing_setup_at_first_payoff=missing, reversed_beats=conflicts,
                human_ratings=None)


def write_vfr(path, *, long=True):
    """Lossless, silent VFR. Distinct pictures, black, held pictures and one-frame flashes."""
    from fractions import Fraction
    import av
    import numpy as np
    from PIL import Image, ImageDraw
    offsets = (0, 52, 121, 205, 295, 411, 523, 617, 762, 866, 954)
    base = intervals(long)["g0"][0]
    right = intervals(long)["b5"][1]+1000
    seconds = list(range(0, 3000, 1000))
    if long:
        seconds += list(range(3000, base-1000, 60000))
    seconds += list(range(max(3000, base-1000), right, 1000))
    index = []
    tick = Fraction(1, 1000)
    with av.open(str(path), mode="w", format="matroska") as out:
        video = out.add_stream("ffv1", rate=20)
        video.width, video.height, video.pix_fmt = 320, 180, "bgr0"
        video.time_base = video.codec_context.time_base = tick
        video.codec_context.thread_count = 1
        for sec in seconds:
            # sparse intermediate minute markers only, no long render
            ticks = offsets if sec < 3000 or sec >= base-1000 else (0,)
            for i, offset in enumerate(ticks):
                ms = sec+offset
                local = ms if ms<base else 3000+ms-base
                scene = local//1000
                if scene == 0 or scene == 10:
                    frame = Image.new("RGB", (320, 180), (0, 0, 0))
                    kind = "black"
                elif scene in (11, 12):
                    frame = Image.new("RGB", (320, 180), (108, 125, 152))
                    ImageDraw.Draw(frame).rectangle((104, 39, 298, 118), fill=(235, 222, 79), outline="black", width=5)
                    kind = "freeze"
                elif i == 6 and scene in (4, 8, 16, 23):
                    frame = Image.new("RGB", (320, 180), (255, 254, 252))
                    kind = "flash"
                else:
                    kind = "moving"
                    tone = ((scene*17)%111+45, (scene*51)%140+35, (scene*37)%100+50)
                    frame = Image.new("RGB", (320, 180), tone)
                    pen = ImageDraw.Draw(frame)
                    x = (142 if scene%2 else 9) + i*2
                    y = 6 + scene*17%35
                    for n in range(15):
                        shade = ((n*23+scene*37)%232+16, 230-n*11, 42+(n*31)%190)
                        left = x+((n*19+scene*31)%114)
                        top = y+((n*17+scene*11)%98)
                        shape = (left, top, left+18+scene%12, top+15+n%9)
                        (pen.ellipse if scene%3 else pen.rectangle)(shape, fill=shade, outline="white", width=2)
                    # Stable source identity readable from each lossless picture.
                    for bit in range(23):
                        pen.rectangle((bit*8, 171, bit*8+6, 179), fill="white" if ms & (1<<bit) else "black")
                raw = av.VideoFrame.from_ndarray(np.asarray(frame), format="rgb24")
                raw.pts, raw.time_base = ms, tick
                for packet in video.encode(raw):
                    out.mux(packet)
                index.append((ms, kind))
        for packet in video.encode():
            out.mux(packet)
    with av.open(str(path)) as video:
        stream = video.streams.video[0]
        decoded = [round(f.pts*stream.time_base*1000) for f in video.decode(stream)]
        assert decoded == [ms for ms, _ in index]
        assert not video.streams.audio
    return index
