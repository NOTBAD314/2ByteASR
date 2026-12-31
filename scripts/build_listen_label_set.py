"""Build one ordinary project whose listen-check list is a set of cases to be labelled by a person.

    python -X utf8 scripts/build_listen_label_set.py <cases.json> <folder of the recordings> <output folder>
        [--name listen-labels] [--practice] [--tools <folder with ffmpeg/>]

``cases.json`` holds one row per case (``id``, ``set``, ``start``, ``end``, ``text``, ``index``, the other
recognisers' readings, ``v4``: what the present rules did). ``<folder>/<set>/clip.wav`` is each
recording's sound and ``<folder>/<set>/bench-r9-full.json`` its recognised words with their times and
caption lines. Only the natural cases are taken (``solo`` and ``kind == 'fake'``): words that only the
main recogniser wrote. That is a reason to listen, not a finding that they are wrong.

The recordings are put one after the other into one file (their own samples, two seconds of silence
between them) under a plain picture, and every time is moved along. The captions are the recognised
lines, with every doubtful word in place. A line made of nothing but cases is joined to its nearer
neighbour with a space, because a caption cannot be left empty by the answer "not said".

``--practice`` marks the set as practice: labels made on it are marked too and the evaluation refuses them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RATE = 16000
SILENCE_S = 2.0
TITLES = dict(ev='白银之城实况', hold='妮夏抽卡实况', holdc='旁白混音', luoke='洛克王国实况')
COLOURS = ('0x23262b', '0x2b2523', '0x232b28', '0x28232b')
KINDS = {'句尾': 'extra_tail', '句首': 'extra_head'}


def natural(rows):
    return [row for row in rows if row.get('solo') and row.get('kind') == 'fake']


def recorded_rule(row):
    v4 = row.get('v4') or {}
    return {key: v4.get(key) for key in ('judged', 'action', 'verdict', 'reason', 'where')}


def sound_of(path):
    with wave.open(str(path), 'rb') as handle:
        if (handle.getnchannels(), handle.getsampwidth(), handle.getframerate()) != (1, 2, RATE):
            raise ValueError(f'{path}: 16 kHz mono 16-bit sound is expected')
        return handle.readframes(handle.getnframes())


def movie(ffmpeg, pcm, seconds, target):
    """The joined samples, untouched, under one plain colour per recording."""
    with tempfile.TemporaryDirectory() as scratch:
        joined = Path(scratch) / 'joined.wav'
        with wave.open(str(joined), 'wb') as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(RATE)
            handle.writeframes(pcm)
        pictures = []
        for index, length in enumerate(seconds):
            pictures += ['-f', 'lavfi', '-t', f'{length:.3f}', '-i', f'color=c={COLOURS[index % len(COLOURS)]}:s=1280x720:r=5']
        links = ''.join(f'[{index}:v]' for index in range(len(seconds)))
        command = [str(ffmpeg), '-v', 'error', '-y', *pictures, '-i', str(joined), '-filter_complex',
                   f'{links}concat=n={len(seconds)}:v=1:a=0[v]', '-map', '[v]', '-map', f'{len(seconds)}:a',
                   '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '10', '-pix_fmt', 'yuv420p', '-c:a', 'pcm_s16le', str(target)]
        subprocess.run(command, check=True, timeout=600, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def lines_of(words, cases):
    """The caption lines of one recording: ``[{words, text, joints}]`` with every line that is nothing but
    cases joined to its nearer neighbour. ``joints``: where in ``words`` a new recognised line begins."""
    rows = {}
    for word in words:
        rows.setdefault(word['row'], []).append(word)
    lines = [[sorted(rows[number], key=lambda w: w['index'])] for number in sorted(rows)]
    doubtful = {(row['start'], row['text']) for row in cases}

    def nothing_else(line):
        return all((w['start'], w['text']) in doubtful for part in line for w in part)
    index = 0
    while index < len(lines):
        if len(lines) > 1 and nothing_else(lines[index]):
            before = lines[index][0][0]['start']-lines[index-1][-1][-1]['end'] if index else float('inf')
            after = (lines[index+1][0][0]['start']-lines[index][-1][-1]['end'] if index+1 < len(lines) else float('inf'))
            if after < before:
                lines[index:index+2] = [lines[index]+lines[index+1]]
            else:
                lines[index-1:index+1] = [lines[index-1]+lines[index]]
                index -= 1
            continue
        index += 1
    return lines


def build(cases_path, recordings, output, *, name='listen-labels', practice=False, ffmpeg):
    sys.path.insert(0, str(ROOT))
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.subtitle_rules import listen_label_set as label_set
    cases = natural(json.loads(Path(cases_path).read_text('utf-8')))
    if not cases:
        raise ValueError('no natural cases in this file')
    order = list(dict.fromkeys(row['set'] for row in cases))
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    media, target = output / f'{name}.mkv', output / f'{name}.2byteproj'
    if media.exists() or target.exists():
        raise ValueError(f'{output} already holds a label set; build into an empty folder')

    pcm, lengths, recorded, cues, evidence, listed = bytearray(), [], [], [], {}, []
    for number, key in enumerate(order):
        offset = len(pcm)/2/RATE
        sound = sound_of(Path(recordings) / key / 'clip.wav')
        pcm += sound
        if number+1 < len(order):
            pcm += bytes(int(SILENCE_S*RATE)*2)
        lengths.append(len(pcm)/2/RATE-offset)
        recorded.append(dict(set=key, title=TITLES.get(key, key), offset_s=round(offset, 6), seconds=round(len(sound)/2/RATE, 3)))
        words = json.loads((Path(recordings) / key / 'bench-r9-full.json').read_text('utf-8'))['words']
        mine = {(row['start'], row['text']): row for row in cases if row['set'] == key}
        lines = lines_of(words, mine.values())
        own = []
        for place, parts in enumerate(lines):
            text, spots, times = '', {}, []
            for part in parts:
                text += ' ' if text else ''
                for word in part:
                    spots[(word['start'], word['text'])] = [len(text), len(text)+len(word['text'])]
                    text += word['text']
                    times.append(dict(text=word['text'], start=round(offset+word['start'], 3), end=round(offset+word['end'], 3)))
            cue_id = f'{key}-{parts[0][0]["row"]:03d}'
            start = round(times[0]['start']*1000)
            following = lines[place+1][0][0]['start'] if place+1 < len(lines) else None
            end = round(times[-1]['end']*1000)
            if following is not None:
                end = min(end, round((offset+following)*1000))
            end = max(end, start+60)
            ref = f'segment:{len(cues)+1}'
            cues.append(StudioCue(cue_id, start, end, text, evidence_refs=[ref]))
            evidence[ref] = dict(start_ms=start, end_ms=end, text=text, speaker_id='S00', primary_source='local-primary',
                                 caption_arbitration=dict(provider_source=dict(
                                     raw_sentence_text=text, timestamp_source='qwen3_forced_aligner', valid_word_times=times)))
            own.append(cue_id)
            for spot, at in spots.items():
                row = mine.get(spot)
                if row is None:
                    continue
                low, high = round(offset+row['start'], 3), round(offset+row['end'], 3)
                listed.append(dict(
                    id=row['id'], set=key, start=row['start'], end=row['end'], word=row['text'], kind=KINDS.get(row['position'], 'extra_inside'),
                    position=row['position'], cue_id=cue_id, line=text, at=at, at_s=[low, high], model=str(row.get('model') or ''),
                    rule=recorded_rule(row),
                    others=[dict(model=title, text=str(row.get(field) or '')) for field, title in
                            (('paraformer', 'Paraformer'), ('sensevoice', 'SenseVoice'), ('firered', 'FireRed')) if row.get(field)],
                    words=[w for w in times if w['end'] >= low-1.5 and w['start'] <= high+1.5]))
        beside = {cue_id: (own[i-1] if i else None, own[i+1] if i+1 < len(own) else None) for i, cue_id in enumerate(own)}
        for case in listed:
            if case['set'] == key:
                case['prev_cue_id'], case['next_cue_id'] = beside[case['cue_id']]
    missing = sorted({row['id'] for row in cases}-{case['id'] for case in listed})
    if missing or len(listed) != len(cases):
        raise ValueError(f'cases without a recognised word: {missing}')
    seconds = len(pcm)/2/RATE
    movie(ffmpeg, bytes(pcm), lengths, media)
    project = SubtitleProject(StudioMedia(str(media), duration_ms=round(seconds*1000), width=1280, height=720), cues=cues)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=1280, height=720, fps=5.)
    project.validate()
    project.asr_evidence = evidence
    stat = media.stat()
    project.generation_metadata = {
        'language': {'code': 'zh'}, 'models': dict(primary_asr_backend='qwen_asr'),
        'media_identity': dict(path=str(media), size=stat.st_size, mtime_ns=stat.st_mtime_ns,
                               sha256=hashlib.sha256(media.read_bytes()).hexdigest(), selection={}),
        label_set.KEY: dict(schema=label_set.SCHEMA, version=label_set.VERSION, title='自然多字标注集', practice=bool(practice),
                            digest=label_set.digest(listed), media_name=media.name, recordings=recorded, cases=listed)}
    save_project(project, target)
    return dict(project=str(target), media=str(media), seconds=round(seconds, 2), captions=len(cues), cases=len(listed),
                by_set={key: sum(1 for case in listed if case['set'] == key) for key in order}, practice=bool(practice))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('cases', type=Path)
    parser.add_argument('recordings', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--name', default='listen-labels')
    parser.add_argument('--practice', action='store_true')
    parser.add_argument('--tools', type=Path, default=ROOT / 'tools')
    args = parser.parse_args()
    ffmpeg = next(p for p in (args.tools / 'ffmpeg/bin/ffmpeg.exe', args.tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    print(json.dumps(build(args.cases, args.recordings, args.output, name=args.name, practice=args.practice, ffmpeg=ffmpeg),
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
