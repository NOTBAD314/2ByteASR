"""Light AI dubbing: lines from the timeline, a voice per speaker, clips fitted to the captions, a mix.

2026-12-09 (user): 复用现有「人声分离（保留原伴奏）+ 说话人分离 + 双语时间轴」，按说话人分配音色，
自动将配音贴合字幕时长（轻微超长温和变速防重叠）后与原伴奏混音预览/导出；不内置任何 TTS 模型.

* ``collect_lines`` — one line per visible spoken caption, in timeline time, with the translation
  when there is one (the bilingual timeline) or the original text.
* ``reference_clip`` — a few seconds of a speaker's own voice (from the separated vocals when they
  exist), for zero-shot cloning on the user's local server or ElevenLabs cloning.
* ``synthesize_lines`` — calls ``providers.tts_providers.synthesize`` per line; clips are cached by
  text, voice and engine, so a second run only asks for what changed.
* ``fit`` — a clip longer than its caption is sped up gently (at most ``max_rate``, 1.25× by
  default) and may run on into the silence after it, never into the next line; if it still does
  not fit it is cut there with a short fade, and the result says how many were.
* ``render_stem`` / ``mix`` — the dub as one WAV, then FFmpeg mixes it with the bed: the separated
  accompaniment (``SeparationService``), the original sound turned down while someone is dubbed, or
  nothing. ``tracks_command`` instead adds the dub (and accompaniment) as audio tracks of the
  project in one undo step, so the Studio previews and exports it like any other sound.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import subprocess
import wave

import numpy as np

STEM_RATE = 24000
MAX_STEM_MS = 3 * 3600_000
GAP_MS = 80
FADE_MS = 60
BED_MODES = ('accompaniment', 'duck', 'none')
DUCK_DB = -15.


class DubCancelled(Exception):
    pass


@dataclass
class DubLine:
    cue_id: str
    speaker_id: str
    start_ms: int
    end_ms: int
    text: str
    original: str = ''
    translated: bool = False

    @property
    def slot_ms(self):
        return max(1, self.end_ms - self.start_ms)


@dataclass
class FitPlan:
    rate: float
    keep_ms: int
    trimmed: bool


@dataclass
class Placed:
    line: DubLine
    path: Path
    duration_ms: int
    plan: FitPlan


@dataclass
class DubSummary:
    lines: int = 0
    sped_up: int = 0
    trimmed: int = 0
    fastest: float = 1.
    failures: list = field(default_factory=list)


def _hidden():
    from ..system.processes import hidden_subprocess_kwargs
    return hidden_subprocess_kwargs()


def _ffmpeg():
    from .vocal_studio_bridge import media_tool
    return media_tool('ffmpeg')


# ---- lines ---------------------------------------------------------------------------------------
def translation_text(project, cue):
    """The cue's translation (its own before its source cue's; render map before records), or ''."""
    from ..timeline.studio_edit_sequence import source_cue_id_of
    metadata = getattr(project, 'generation_metadata', {}) or {}
    keys = list(dict.fromkeys((str(cue.id), source_cue_id_of(str(cue.id)))))
    table = metadata.get('translations')
    if isinstance(table, dict):
        for key in keys:
            if str(table.get(key) or '').strip():
                return str(table[key])
    container = metadata.get('translation_records')
    records = container.get('records') if isinstance(container, dict) else None
    if isinstance(records, dict):
        for key in keys:
            record = records.get(key)
            if isinstance(record, dict) and str(record.get('text') or '').strip():
                return str(record['text'])
    return ''


def _skip_tracks(project):
    """Tracks that are not speech: on-screen text (花字) read from the picture."""
    tracks = (getattr(project, 'generation_metadata', {}) or {}).get('subtitle_imports', {}).get('tracks', {})
    return {track for track, info in tracks.items() if isinstance(info, dict) and info.get('role') == 'onscreen_text'}


def collect_lines(project, *, use_translation=True):
    """One line per spoken caption in timeline order: the translation when there is one, else the text."""
    from ..projects.document_read import read_cues          # looked at beside an open window: never taken out of the document
    skip = _skip_tracks(project) | set(project.hidden_speaker_ids())
    lines = []
    for cue in sorted(read_cues(project), key=lambda row: (row.start_ms, row.end_ms)):
        if cue.speaker_id in skip or cue.end_ms <= cue.start_ms:
            continue
        original = ' '.join(str(cue.text).split())
        translated = ' '.join(translation_text(project, cue).split()) if use_translation else ''
        text = translated or original
        if text:
            lines.append(DubLine(cue.id, cue.speaker_id, int(cue.start_ms), int(cue.end_ms), text, original,
                                 bool(translated)))
    return lines


def speakers(project, lines):
    """[(speaker_id, name, line count, seconds)] in order of first line."""
    from ..projects.speaker_names import transcript_speaker_names
    names = transcript_speaker_names(project)
    seen = {}
    for line in lines:
        row = seen.setdefault(line.speaker_id, [line.speaker_id, names.get(line.speaker_id, line.speaker_id), 0, 0.])
        row[2] += 1
        row[3] += line.slot_ms / 1000
    return [tuple(row) for row in seen.values()]


# ---- reference clips -----------------------------------------------------------------------------
def pick_reference(lines, speaker_id, *, shortest=3000, longest=10000):
    """The speaker's line best suited as a reference: 3–10 s, the longest such; else the longest one."""
    own = [line for line in lines if line.speaker_id == speaker_id and line.original]
    fitting = [line for line in own if shortest <= line.slot_ms <= longest]
    pool = fitting or own
    return max(pool, key=lambda line: (line.slot_ms if fitting else -abs(line.slot_ms - longest))) if pool else None


def reference_clip(source_audio, line, target, *, ffmpeg=None, timeout=60):
    """Cut ``line``'s time from ``source_audio`` to a 24 kHz mono WAV; returns (path, its text)."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    length = min(line.slot_ms, 12000) / 1000
    subprocess.run([ffmpeg or _ffmpeg(), '-nostdin', '-hide_banner', '-loglevel', 'error', '-ss', f'{line.start_ms/1000:.3f}',
                    '-t', f'{length:.3f}', '-i', str(source_audio), '-vn', '-ac', '1', '-ar', str(STEM_RATE), '-y', str(target)],
                   check=True, timeout=timeout, capture_output=True, **_hidden())
    return target, line.original


# ---- synthesis -----------------------------------------------------------------------------------
def clip_key(line, voice, settings):
    from ..providers.tts_providers import public_values
    # OpenAI-style services and ElevenLabs speak with a named voice; the reference clip is not sent.
    uses_reference = settings.engine in ('cosyvoice', 'gpt_sovits', 'fish_speech')
    payload = dict(text=line.text, voice=voice.name, language=voice.language, engine=public_values(settings),
                   reference=_file_digest(voice.reference_audio) if uses_reference else '',
                   reference_text=voice.reference_text if uses_reference else '')
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


def _file_digest(path):
    if not path:
        return ''
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return ''


def whole_clip(path) -> bool:
    """A kept clip that is all there. Its header names the full length even when the disk was full half way."""
    path = Path(path)
    try:
        size = path.stat().st_size
        with path.open('rb') as file:
            riff = file.read(12)
            if size <= 64 or path.suffix.lower() == '.wav' and not any(riff):
                return False
            if riff[:4] != b'RIFF':
                return True                                 # another format under this name: FFmpeg reads it
            at = 12                                         # not ``wave``: it refuses float and extensible files
            while len(head := file.read(8)) == 8:
                length = int.from_bytes(head[4:], 'little')
                at += 8
                if head[:4] == b'data':
                    return size >= at + length or length > 0x7fffff00      # a stream that did not know its length
                at += length + length % 2
                file.seek(at)
        return False
    except OSError:
        return False


def audio_ms(path, *, ffmpeg=None):
    path = Path(path)
    if path.suffix.lower() == '.wav':
        try:
            with wave.open(str(path), 'rb') as reader:
                return round(reader.getnframes() * 1000 / reader.getframerate())
        except (wave.Error, EOFError):
            pass
    return round(len(decode(path, 1., ffmpeg=ffmpeg)) * 1000 / STEM_RATE)


def synthesize_lines(lines, voices, settings, folder, *, progress=None, cancel=None, synth=None, also=()):
    """Clips for ``lines`` (``voices[speaker_id]`` → ``Voice``): [(line, path, duration_ms)] and failures."""
    from ..providers import tts_providers as tts
    synth = synth or tts.synthesize
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    done, failures = [], []
    for number, line in enumerate(lines, 1):
        if cancel and cancel():
            raise DubCancelled()
        voice = voices.get(line.speaker_id)
        if voice is None:
            continue
        key = clip_key(line, voice, settings)
        cached = next((path for place in (folder, *also) for path in place.glob(key + '.*') if path.suffix != '.tmp' and whole_clip(path)), None)
        try:
            path = cached or synth(settings, line.text, voice, folder / f'{key}.wav')
            done.append((line, Path(path), audio_ms(path)))
        except Exception as error:  # noqa: BLE001 - one failed line must not stop the rest
            failures.append(f'{line.start_ms/1000:.1f}s：{error}')
        if progress:
            progress(number, len(lines), line)
    return done, failures


# ---- fitting -------------------------------------------------------------------------------------
def fit(duration_ms, line, next_start_ms=None, *, max_rate=1.25, end_ms=None):
    """How a clip of ``duration_ms`` is played for ``line``: rate ≥ 1, kept length, cut or not."""
    slot = line.slot_ms
    if duration_ms <= slot:
        return FitPlan(1., int(duration_ms), False)
    rate = min(max(1., float(max_rate)), duration_ms / slot)
    played = duration_ms / rate
    limit = (next_start_ms - GAP_MS) if next_start_ms is not None else (end_ms if end_ms is not None else None)
    room = max(slot, limit - line.start_ms) if limit is not None else None
    if room is not None and played > room:
        return FitPlan(round(rate, 4), int(room), True)
    return FitPlan(round(rate, 4), int(round(played)), False)


def place(clips, *, max_rate=1.25, total_ms=None):
    """Fit every clip; the next line of any speaker is the limit (dubbed lines never overlap)."""
    ordered = sorted(clips, key=lambda row: row[0].start_ms)
    placed, summary = [], DubSummary(lines=len(ordered))
    for index, (line, path, duration) in enumerate(ordered):
        following = next((row[0].start_ms for row in ordered[index+1:] if row[0].start_ms >= line.start_ms + 1), None)
        plan = fit(duration, line, following, max_rate=max_rate, end_ms=total_ms)
        if plan.rate > 1.001:
            summary.sped_up += 1
            summary.fastest = max(summary.fastest, plan.rate)
        summary.trimmed += int(plan.trimmed)
        placed.append(Placed(line, path, duration, plan))
    return placed, summary


# ---- rendering -----------------------------------------------------------------------------------
def decode(path, rate=1., *, ffmpeg=None, timeout=120):
    """A clip as mono float32 at ``STEM_RATE``, played ``rate`` times faster (FFmpeg atempo, pitch kept)."""
    filters = [f'atempo={rate:.4f}'] if abs(rate - 1) > 1e-3 else []
    command = [ffmpeg or _ffmpeg(), '-nostdin', '-hide_banner', '-loglevel', 'error', '-i', str(path), '-vn']
    if filters:
        command += ['-af', ','.join(filters)]
    command += ['-ac', '1', '-ar', str(STEM_RATE), '-f', 'f32le', '-']
    result = subprocess.run(command, capture_output=True, timeout=timeout, **_hidden())
    if result.returncode:
        raise RuntimeError('FFmpeg 读不了配音片段：' + result.stderr.decode('utf-8', 'replace').strip()[-200:])
    return np.frombuffer(result.stdout, dtype=np.float32)


def render_stem(placed, total_ms, target, *, ffmpeg=None, progress=None, cancel=None, gain_db=0.):
    """All placed clips in one mono 24 kHz WAV of ``total_ms``."""
    if total_ms <= 0 or total_ms > MAX_STEM_MS:
        raise ValueError('配音时长无效（最长 3 小时）')
    buffer = np.zeros(int(total_ms * STEM_RATE / 1000) + 1, dtype=np.float32)
    gain = 10 ** (gain_db / 20)
    fade = int(FADE_MS * STEM_RATE / 1000)
    for number, item in enumerate(placed, 1):
        if cancel and cancel():
            raise DubCancelled()
        samples = decode(item.path, item.plan.rate, ffmpeg=ffmpeg)
        keep = min(len(samples), int(item.plan.keep_ms * STEM_RATE / 1000))
        samples = samples[:keep].copy()
        if item.plan.trimmed and keep > fade:
            samples[-fade:] *= np.linspace(1., 0., fade, dtype=np.float32)
        start = int(item.line.start_ms * STEM_RATE / 1000)
        end = min(len(buffer), start + len(samples))
        if end > start:
            buffer[start:end] += samples[:end-start] * gain
        if progress:
            progress(number, len(placed))
    np.clip(buffer, -1., 1., out=buffer)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(STEM_RATE)
        for begin in range(0, len(buffer), STEM_RATE * 30):
            output.writeframes((buffer[begin:begin + STEM_RATE*30] * 32767).astype('<i2').tobytes())
    return target


def duck_expression(intervals, duck_db=DUCK_DB):
    """An FFmpeg volume expression: ``duck_db`` while any (start, end) ms interval is on, else 0 dB.

    FFmpeg goes one level deeper with every ``+`` and refuses about a hundred, so the lines are not summed: each
    ``if`` halves them by time. A film with ten thousand lines is some fifteen levels deep.
    """
    factor = 10 ** (duck_db / 20)
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1] + 300:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    if not merged:
        return '1'

    def speaking(first, stop):
        if first + 1 == stop:
            start, end = merged[first]
            return f'between(t,{start/1000:.3f},{end/1000:.3f})'
        middle = (first + stop) // 2
        return f'if(lt(t,{merged[middle][0]/1000:.3f}),{speaking(first, middle)},{speaking(middle, stop)})'

    return f'if({speaking(0, len(merged))},{factor:.4f},1)'


def _to_stereo(index, path):
    """A filter chain making input ``index`` 48 kHz stereo; mono is copied to both sides (no -3 dB pan)."""
    channels = 2
    if Path(path).suffix.lower() == '.wav':
        try:
            with wave.open(str(path), 'rb') as reader:
                channels = reader.getnchannels()
        except (wave.Error, EOFError, OSError):
            channels = 2                  # 24-bit / RF64 WAVs: FFmpeg's own layout handling
    layout = 'pan=stereo|c0=c0|c1=c0' if channels == 1 else 'aformat=channel_layouts=stereo'
    return f'[{index}:a]aresample=48000,{layout}'


def mix(dub_wav, target, *, bed=None, bed_mode='none', intervals=(), video=None, dub_gain_db=0., bed_gain_db=0.,
        ffmpeg=None, timeout=3600):
    """FFmpeg: the dub over the bed (accompaniment, or the original ducked), to WAV/M4A, or muxed into ``video``."""
    if bed_mode not in BED_MODES:
        raise ValueError('未知背景方式')
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [ffmpeg or _ffmpeg(), '-nostdin', '-hide_banner', '-loglevel', 'error', '-i', str(dub_wav)]
    graph = [_to_stereo(0, dub_wav) + f',volume={dub_gain_db:.2f}dB[dub]']
    if bed_mode != 'none' and bed:
        command += ['-i', str(bed)]
        bed_filter = _to_stereo(1, bed) + f',volume={bed_gain_db:.2f}dB'
        if bed_mode == 'duck':
            bed_filter += f",volume='{duck_expression(intervals)}':eval=frame"
        graph.append(bed_filter + '[bed]')
        graph.append('[dub][bed]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[out]')
    else:
        graph.append('[dub]alimiter=limit=0.95[out]')
    if video is not None:
        command += ['-i', str(video)]
        index = 2 if bed_mode != 'none' and bed else 1
        maps = ['-map', f'{index}:v:0', '-map', '[out]', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest']
    else:
        maps = ['-map', '[out]'] + (['-c:a', 'aac', '-b:a', '192k'] if target.suffix.lower() in ('.m4a', '.aac') else [])
    script = ';'.join(graph)
    if len(script) > 24_000:
        holder = target.with_name(target.stem + '.filters.txt')
        holder.write_text(script, encoding='utf-8')
        command += ['-/filter_complex', str(holder)]
    else:
        command += ['-filter_complex', script]
    partial = target.with_name(target.stem + '.part' + target.suffix)
    command += maps + ['-y', str(partial)]
    result = subprocess.run(command, capture_output=True, timeout=timeout, **_hidden())
    if result.returncode:
        raise RuntimeError('FFmpeg 没有混好：' + result.stderr.decode('utf-8', 'replace').strip()[-300:])
    partial.replace(target)
    target.with_name(target.stem + '.filters.txt').unlink(missing_ok=True)
    return target


# ---- the accompaniment ---------------------------------------------------------------------------
def accompaniment_ready(discover=None):
    """(ok, reason): whether the vocal separation runtime can make an accompaniment here."""
    try:
        if discover is None:
            from .vocal_studio_bridge import discover
        runtime = discover()
    except Exception as error:  # noqa: BLE001
        return False, f'人声分离不可用：{type(error).__name__}'
    if any(name in (getattr(runtime, 'engines', None) or {}) for name in SEPARATION_MODES):
        return True, ''
    return False, '人声分离组件还没有准备好：请先在混音菜单「人声分离…」里准备，或把背景改成「原声压低」'


# ---- into the project ----------------------------------------------------------------------------
def tracks_command(project, dub_wav, duration_ms, *, bed=None, mute_original=True, label='AI 配音'):
    """One undo step: a 「配音」 track (and an 「伴奏」 track) from 0, the existing tracks muted."""
    from uuid import uuid4
    from ..projects.studio_project import AudioClip, AudioTrack, MediaAsset, _next_audio_track_id
    from ..timeline.studio_media_commands import media_graph_command
    files = [('配音', Path(dub_wav), 1, STEM_RATE)] + ([('伴奏', Path(bed), 2, 48000)] if bed else [])

    def mutate(working):
        if mute_original:
            for track in working.audio_tracks:
                track.muted = True
        for name, path, channels, rate in files:
            asset_id, clip_id = uuid4().hex, uuid4().hex
            lane_id = _next_audio_track_id(working)             # A2, A3…: the header shows the id first
            working.media_pool.append(MediaAsset(asset_id, str(path), f'{name}.wav', duration_ms=int(duration_ms),
                video_metadata={'has_video': False}, audio_metadata={'has_audio': True, 'sample_rate': rate,
                    'channels': channels, 'dub_role': name}))
            clip = AudioClip(clip_id, asset_id, 0, int(duration_ms), 0, int(duration_ms))
            working.audio_tracks.append(AudioTrack(lane_id, f'{label} · {name}', [clip], z_index=len(working.audio_tracks)))
        working.studio_state['audio_master_mode'] = 'mix_all'
    return media_graph_command(project, '加入 AI 配音音轨', mutate)


def work_folder(project, project_path=''):
    """Where a project's dub clips are kept: ``<project>.dub`` beside a saved project, else the cache."""
    if project_path:
        return Path(project_path).with_suffix('.dub')
    from ..runtime_paths import get_runtime_paths
    identity = hashlib.sha1(str(getattr(project.media, 'path', '') or 'unsaved').encode()).hexdigest()[:16]
    return Path(get_runtime_paths().cache_root) / 'dubbing' / identity


# ---- the whole run -------------------------------------------------------------------------------
_TAKES_HERE: set[str] = set()


def drop_old_takes(newest, project, *, days=1.) -> None:
    """Every take is a sound of the film's whole length. Drop those no save, no recovery point and no undo leads to.

    An undo can lead only to a take of this run of the program, or to one the opened save names. A save that cannot be
    read as text means nobody knows, and then everything stays."""
    from ..projects.studio_project import studio_data_root
    newest = Path(newest)
    folder = newest.parent
    try:
        takes, before = {}, newest.stat().st_mtime - days * 86400
        for path in folder.glob('*.wav'):
            kind, _, take = path.stem.rpartition('-')
            if kind in ('dub', 'bed-ducked') and len(take) == 12 and take not in _TAKES_HERE and path.stat().st_mtime < before:
                takes.setdefault(take, []).append(path)
        if not takes:
            return
        saves = [path for place in (folder.parent, folder.parent / 'backup', folder.parent / 'autosave', studio_data_root() / 'autosaves')
                 if place.is_dir() for path in place.iterdir() if '.2byteproj' in path.name and path.is_file()]
        saves += (studio_data_root() / 'ai-repair').rglob('*.2byteproj')             # 「兔白处理之前」
        texts = [''.join(asset.canonical_source for asset in project.media_pool).encode(), *(path.read_bytes() for path in saves)]
        if any(text and text.lstrip()[:1] not in (b'{', b'[') for text in texts[1:]):
            return
        for take, paths in takes.items():
            if not any(take.encode() in text for text in texts):
                for path in paths:
                    path.unlink()
    except OSError:
        pass
def original_lane(project):
    """The audio lane the dub replaces: the first enabled lane with clips that is not a stem or a dub."""
    pool = {asset.asset_id: asset for asset in project.media_pool}
    for track in sorted(project.audio_tracks, key=lambda row: row.z_index):
        if not track.enabled or not track.clips:
            continue
        metadata = [getattr(pool.get(clip.asset_id), 'audio_metadata', {}) or {} for clip in track.clips]
        if any(row.get('stem_role') or row.get('dub_role') for row in metadata):
            continue
        return track.id
    return None


def project_duration(project):
    from ..projects.document_read import read_cues
    ends = [cue.end_ms for cue in read_cues(project)]
    for track in list(project.audio_tracks) + list(project.video_tracks):
        ends += [clip.timeline_out_ms for clip in track.clips]
    duration = int(getattr(project.media, 'duration_ms', 0) or 0)
    return max([duration] + [int(value) for value in ends if value])


@dataclass
class DubResult:
    dub: Path
    duration_ms: int
    bed: Path | None
    summary: DubSummary
    placed: list
    intervals: list
    voices: dict = field(default_factory=dict)


SEPARATION_MODES = ('fast', 'quality', 'general', 'three', 'experiment')


def prepare_sound(project, lane, duration_ms, work, control, *, bed_mode, separate=True, mode=None, service=None):
    """(bed, voice source): the accompaniment or the original for the bed; the cleanest voice for references."""
    from . import vocal_separation_service as stems
    from ..playback.audio_graph import capture_lane_audio_graph
    layers = capture_lane_audio_graph(project, lane)['segments'] if lane else []
    if not layers:
        return None, None
    if separate:
        service = service or stems.SeparationService()
        ready = getattr(getattr(service, 'runtime', None), 'engines', None) or {}
        mode = mode or next((name for name in SEPARATION_MODES if name in ready), 'fast')
        result = service.separate(layers=layers, mode=mode, start_ms=0, end_ms=int(duration_ms), control=control)
        files = {role: Path(path) for role, path in result.files.items()}
        accompaniment = files.get('other')
        if accompaniment is None:
            music = [files[role] for role in ('music', 'sfx') if role in files]
            if len(music) == 1:
                accompaniment = music[0]
            elif music:
                accompaniment = Path(work) / 'accompaniment.wav'
                control.run([_ffmpeg(), '-nostdin', '-v', 'error', '-i', str(music[0]), '-i', str(music[1]), '-filter_complex',
                             'amix=inputs=2:duration=longest:normalize=0', '-c:a', 'pcm_s16le', '-y', str(accompaniment)], work)
        return (accompaniment if bed_mode == 'accompaniment' else None), files.get('vocal')
    original, _ = stems.render_lane(layers, 0, int(duration_ms), Path(work), control)
    return (original if bed_mode == 'duck' else None), original


def run(project, voices, settings, folder, *, use_translation=True, max_rate=1.25, bed_mode='accompaniment',
        clone=(), progress=None, cancel=None, synth=None, sound=None, cloner=None):
    """Lines → reference clips for ``clone`` speakers → clips → fitted dub stem, plus the bed. A ``DubResult``.

    ``sound(lane, duration, work, control, bed_mode, separate)`` → (bed, voice source) replaces
    ``prepare_sound`` in tests. ``progress(text)`` gets a short message. On ElevenLabs a cloned
    speaker without a voice id is cloned first (``cloner``, default ``clone_voice``); the result's
    ``voices`` carry the new ids so the next run reuses them.
    """
    from .vocal_studio_bridge import JobControl
    from ..providers.tts_providers import Voice
    say = progress or (lambda _text: None)
    stopped = cancel or (lambda: False)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    lines = collect_lines(project, use_translation=use_translation)
    lines = [line for line in lines if line.speaker_id in voices]
    if not lines:
        raise ValueError('没有要配音的字幕（检查说话人的音色是否都设了）')
    duration = project_duration(project)
    control = JobControl(cancel=stopped, progress=lambda percent, text: say(text), timeout=7200)
    lane = original_lane(project)
    separate = bed_mode == 'accompaniment'
    needs_voice = bool(set(clone) & {line.speaker_id for line in lines})
    bed = voice_source = None
    if lane and (bed_mode != 'none' or needs_voice):
        say('正在分离人声和伴奏…' if separate else '正在读取原声…')
        work = folder / 'sound'
        work.mkdir(exist_ok=True)
        if sound is None:
            bed, voice_source = prepare_sound(project, lane, duration, work, control, bed_mode=bed_mode, separate=separate)
        else:
            bed, voice_source = sound(lane, duration, work, control, bed_mode, separate)
    voices = dict(voices)
    for speaker_id in clone:
        if speaker_id not in voices or voices[speaker_id].reference_audio:
            continue
        if voice_source is None:
            raise ValueError('没有可截取原声的音轨，不能用原声克隆')
        line = pick_reference(lines, speaker_id)
        if line is None:
            continue
        path, text = reference_clip(voice_source, line, folder / 'references' / f'{speaker_id}.wav')
        voice = voices[speaker_id]
        voices[speaker_id] = Voice(voice.name, str(path), text, voice.language, dict(voice.extra))
        if settings.engine == 'elevenlabs' and not voice.name:
            from ..providers.tts_providers import clone_voice
            say('正在克隆音色…')
            voices[speaker_id].name = (cloner or clone_voice)(settings, f'2ByteASR {speaker_id}', [path])
    say(f'正在配音 0 / {len(lines)}…')
    # A project saved under another name has a new folder; the lines already paid for are beside its dub.
    paid = {Path(asset.canonical_source).parent / 'clips' for asset in project.media_pool if Path(asset.canonical_source).name.startswith('dub')}
    clips, failures = synthesize_lines(lines, voices, settings, folder / 'clips', cancel=stopped, synth=synth, also=sorted(paid),
                                       progress=lambda done, total, _line: say(f'正在配音 {done} / {total}…'))
    if not clips:
        raise RuntimeError('一句也没有配成：' + (failures[0] if failures else '配音服务没有返回声音'))
    placed, summary = place(clips, max_rate=max_rate, total_ms=duration)
    summary.failures = failures
    say('正在合成配音轨…')
    # A name of its own for every take: undo leads back to the earlier one, and that has to be there still.
    take = hashlib.sha1(repr([duration, bed_mode, *((Path(clip.path).name, clip.line.start_ms, clip.plan) for clip in placed)]).encode()).hexdigest()[:12]
    dub = render_stem(placed, duration, folder / f'dub-{take}.wav', cancel=stopped)
    _TAKES_HERE.add(take)
    drop_old_takes(dub, project)
    intervals = [(item.line.start_ms, item.line.start_ms + item.plan.keep_ms) for item in placed]
    if bed is not None and bed_mode == 'duck':
        say('正在压低原声…')
        bed = duck_bed(bed, intervals, folder / f'bed-ducked-{take}.wav')
    return DubResult(dub, duration, bed, summary, placed, intervals, voices)


def duck_bed(original, intervals, target, *, duck_db=DUCK_DB, ffmpeg=None, timeout=3600):
    """The original sound turned down by ``duck_db`` wherever a dubbed line plays (a WAV)."""
    target = Path(target)
    script = f"volume='{duck_expression(intervals, duck_db)}':eval=frame"
    command = [ffmpeg or _ffmpeg(), '-nostdin', '-hide_banner', '-loglevel', 'error', '-i', str(original)]
    if len(script) > 24_000:
        holder = target.with_name(target.stem + '.filters.txt')
        holder.write_text(f'[0:a]{script}[out]', encoding='utf-8')
        command += ['-/filter_complex', str(holder), '-map', '[out]']
    else:
        command += ['-af', script]
    command += ['-c:a', 'pcm_s16le', '-y', str(target)]
    result = subprocess.run(command, capture_output=True, timeout=timeout, **_hidden())
    if result.returncode:
        raise RuntimeError('FFmpeg 没有压低原声：' + result.stderr.decode('utf-8', 'replace').strip()[-300:])
    target.with_name(target.stem + '.filters.txt').unlink(missing_ok=True)
    return target


def summary_text(summary):
    text = f'{summary.lines} 句'
    if summary.sped_up:
        text += f'，{summary.sped_up} 句温和加速（最快 {summary.fastest:.2f}×）'
    if summary.trimmed:
        text += f'，{summary.trimmed} 句加速后仍超出、在下一句前截短'
    if summary.failures:
        text += f'，{len(summary.failures)} 句没配成'
    return text
