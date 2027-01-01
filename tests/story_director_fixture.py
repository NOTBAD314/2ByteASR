"""Synthetic clocks, speech and simulated (never networked) external director."""
from __future__ import annotations

from pathlib import Path
import subprocess


def recording(path: Path, seconds: int):
    """A seekable timestamped test card with a low-level gated tone, no copyright material."""
    from twobyteasr.system.platform_media import ffmpeg_tool
    cmd = [str(ffmpeg_tool()), "-v", "error", "-nostdin", "-n", "-f", "lavfi", "-i",
           f"testsrc=s=256x144:r=4:d={seconds}:decimals=2", "-f", "lavfi", "-i",
           f"sine=frequency=347:sample_rate=8000:duration={seconds}", "-filter_threads", "2",
           "-af", "volume='if(between(mod(t,2.88),0.30,2.36),0.08,0)':eval=frame",
           "-c:v", "libx264", "-g", "8", "-threads", "2", "-preset", "veryfast", "-pix_fmt", "yuv420p",
           "-crf", "31", "-c:a", "aac", "-b:a", "16k", "-movflags", "+faststart", str(path)]
    subprocess.run(cmd, check=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def episode(path: Path, count=10000):
    from twobyteasr.projects.studio_project import (AudioTrack, AudioClip, StudioCue, StudioMedia, StudioSpeaker,
                                                     SubtitleProject, save_project)
    from twobyteasr.projects.speaker_names import initialize_speaker_names
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    from twobyteasr.subtitle_rules.subtitle_translation import set_manual
    meta = GLOBAL_MEDIA_SERVICE.metadata(path)
    assert meta.duration_ms >= 2880 * count
    speakers = [StudioSpeaker("HOST", "林一"), StudioSpeaker("GUEST", "阿洛"), StudioSpeaker("CO", "小满")]
    lines = ["你听见那两声了吗？", "先别急着开门。", "左边的灯怎么又灭了？", "刚才答应等我的呢？",
             "原来是你在敲门！", "我连门都找不到，哈哈哈。", "可是钥匙还在我手里。", "回去看一眼就知道了。"]
    cues = []
    for i in range(count):
        t = i * 2880 + 320
        text = f"第{i // 50 + 1}站，{lines[i % len(lines)]}"
        cues.append(StudioCue(f"c{i:05}", t, t + 1920, text, speakers[i % 3].id))
    p = SubtitleProject(media=StudioMedia(str(path), duration_ms=count * 2880, width=256, height=144,
                                         fingerprint=meta.fingerprint), speakers=speakers, cues=cues)
    initialize_speaker_names(p)
    p.validate()
    for cue in cues[::500]:
        set_manual(p, cue.id, f"Checkpoint {int(cue.id[1:]) // 50 + 1}")
    asset = p.video_tracks[0].clips[0].asset_id
    p.audio_tracks.append(AudioTrack("A2", "保留的环境声", [
        AudioClip("locked-ambience", asset, source_out_ms=1000, timeline_out_ms=1000, gain_db=-8.0)],
        muted=True, locked=True, z_index=1))
    p.validate()
    return save_project(p, path.with_suffix(".2byteproj"))


def measurements(project, project_path, *, include_frame=False):
    from twobyteasr.studio.harness_dossier import export_evidence
    from twobyteasr.local_mcp.director_harness_tools import encode
    from twobyteasr.system.platform_media import ffmpeg_tool
    duration = project.media.duration_ms
    peaks = [(t, 0.01 if t % 2880 < 300 or t % 2880 >= 2320 else (t // 250 % 8 + 1) / 8)
             for t in range(0, duration, 250)]
    frames = {}
    if include_frame:
        thumb = project_path.with_suffix(".sample.jpg")
        subprocess.run([str(ffmpeg_tool()), "-v", "error", "-nostdin", "-ss", "3", "-i", str(project.media.path),
                        "-frames:v", "1", "-update", "1", str(thumb)], check=True, timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        frames[3000] = str(thumb)
    blob = export_evidence(project, peaks=peaks, scenes=list(range(2880, duration, 14400)),
                           frames=frames, ocr=[(t, "旧桥车站") for t in range(3000, duration, 144000)],
                           evidence_dir=project_path.parent)
    project_path.with_suffix(".director-evidence.json").write_text(encode(blob), encoding="utf8")


def plans(book, n=12):
    """Each order and each event name comes from the local L1, like a Harness response."""
    events = book.events
    assert len(events) >= n
    pool = [events[i * (len(events) - 1) // (n - 1)] for i in range(n)]
    orders = [pool[-1:] + pool[:-1], list(reversed(pool[::2])) + pool[1::2], pool[1::2] + pool[::2]]
    names = ("悬疑叙事版", "高密度欢乐版", "角色互动版")
    arcs = (("先给出结果，留住门后的疑问", "铺垫", "静止后缓推", "低频，留一拍空白"),
            ("先给笑点，再回看此前的误判", "反差", "反应处切近景", "短促切分"),
            ("保留问答，交代两人的误会", "接话", "同框", "对白下留白"))
    versions = []
    for name, order, (why, role, camera, bgm) in zip(names, orders, arcs):
        beats = []
        for i, event in enumerate(order):
            beats.append(dict(event_id=event["event_id"], role=role if i else "开场", why=why,
                              cause="承接上一段的疑问" if i else "先展示冲突",
                              consequence="交给下一位回应" if i + 1 < n else "回应开场",
                              priority=100-i, camera=camera, bgm=bgm,
                              transition="J" if i == 1 else "L" if i == 2 else "cut"))
        target = sum(e["end_ms"] - e["start_ms"] for e in order)
        versions.append(dict(version=1, title=name, dossier_revision=book.revision,
                             target_ms=target, hook=beats[0]["event_id"],
                             must_keep=[beats[0]["event_id"], beats[-1]["event_id"]], beats=beats))
    return versions
