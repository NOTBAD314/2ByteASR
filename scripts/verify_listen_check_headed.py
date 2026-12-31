"""Real-window walk of 智能听校 on a real recording's sound.

The project is put together from one recognised recording kept outside the tree: its sound
(``clip.wav``), the recognised words with their times and the tail-evidence verdicts
(``bench-base.json``), the second recogniser's words (``fire.json``) and the voice regions
(``vad.json``). Every caption, word time, verdict and sound number is the recording's own. Three
things are arranged on top so that each kind of item appears (they are named in ``cases.json``):
two last words are written as "removed by the program", one first word as "moved by the program",
and one caption is left out so its speech is a stretch without a caption.

The real app is started from this source tree on a private desktop with an isolated data folder and
runs the ``listen-check`` scenario (``twobyteasr/acceptance/listen_check_audit.py``). The pointer is
not moved. The workbench volume is zero, and 2 % around the one decision that must be learned (a
decision counts as made by ear only when its sound played with the volume up).

    python -X utf8 scripts/verify_listen_check_headed.py --output <folder> --recording <folder with clip.wav ...>

``--project name=file.2byteproj`` (may be given more than once) opens copies of already recognised
projects instead and measures times and memory only: how long the mode takes to open, a key to the
next item and to its first sound, a jump to a far place of a long recording.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
POLICY = 'tail-evidence-v3'
REMOVED = (46, 275)         # rows whose last word is shown as removed by the program
MOVED = (208, 209, 210)     # the one-word row in the middle is shown as moved from the first to the third
LEFT_OUT = 124              # this row gets no caption: its speech is a stretch without one
HEAD_WORD, CORRECT = 251, 287


def movie(ffmpeg: Path, sound: Path, folder: Path) -> Path:
    """The recording's own samples (PCM, untouched) under a plain dark picture."""
    from verify_overlay_playback_headed import run
    folder.mkdir(parents=True, exist_ok=True)
    stat = sound.stat()
    path = folder / f'listen-{stat.st_size}-{stat.st_mtime_ns}.mkv'
    if not path.is_file():
        partial = path.with_suffix('.partial.mkv')
        run(ffmpeg, '-f', 'lavfi', '-i', 'color=c=0x23262b:s=1280x720:r=10', '-i', str(sound), '-shortest',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '20', '-pix_fmt', 'yuv420p', '-c:a', 'pcm_s16le', str(partial))
        partial.replace(path)
    return path


def identity(path: Path) -> dict:
    stat = path.stat()
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return dict(path=str(path), size=stat.st_size, mtime_ns=stat.st_mtime_ns, sha256=digest.hexdigest(), selection={})


def _sound(word):
    return {key: value for key, value in (word.get('measure') or {}).items() if value is not None}


def _verdict(word, where):
    return dict(policy=POLICY, where=where, signs=list(word.get('signs') or ()), main=dict(state=word.get('main') or 'unknown'),
                facts=dict(word.get('facts') or {}), sound=_sound(word))


def fixture(recording: Path, media: Path, seconds: float, target: Path):
    """(project path, cases) of the recording as a project."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.recognition import speech_coverage as coverage
    bench = json.loads((recording / 'bench-base.json').read_text('utf-8'))
    fire = json.loads((recording / 'fire.json').read_text('utf-8'))
    regions = json.loads((recording / 'vad.json').read_text('utf-8'))['regions']
    rows = {}
    for word in bench['words']:
        rows.setdefault(word['row'], []).append(word)
    for words in rows.values():
        words.sort(key=lambda word: word['index'])
    tokens = [dict(text=str(t['text']), start=float(t['start']), end=float(t['end']), confidence=float(s.get('confidence') or .9))
              for s in fire.get('segments') or () for t in s.get('tokens') or () if str(t.get('text') or '').strip()]

    def heard_by_fire(low, high):
        return ''.join(t['text'] for t in tokens if low-.05 <= (t['start']+t['end'])/2 <= high+.05)

    cues, evidence, final_words, cases = [], {}, [], {}
    order = sorted(rows)
    for place, number in enumerate(order):
        words = rows[number]
        text = words[0]['row_text']
        low, high = float(words[0]['start']), float(words[-1]['end'])
        if number in (LEFT_OUT, MOVED[1]):
            if number == LEFT_OUT:
                cases['gap'] = dict(start=low, end=high, text=text)
            continue
        after = rows[order[place+1]][0]['start'] if place+1 < len(order) else seconds
        end_ms = max(round(low*1000)+60, min(round(high*1000), round(after*1000)) if after > low else round(high*1000))
        raw, word_rows = text, [dict(text=w['text'], start=w['start'], end=w['end']) for w in words]
        more = {}
        if number in REMOVED:
            last = words[-1]
            verdict = _verdict(last, 'final_word')
            text = raw[:-len(last['text'])]
            more['recording_edit'] = dict(kind='remove_verified_tail', before=raw, after=text, start=last['start'], end=last['end'],
                                          verified_by=POLICY, evidence=verdict,
                                          words=[dict(text=last['text'], start=last['start'], end=last['end'], evidence=verdict)])
            if number == REMOVED[0]:
                cases['removed'] = dict(cue=f'r{number:03d}', word=last['text'], full=raw, cut=text, start=last['start'], end=last['end'])
        if number == MOVED[0]:
            gone = rows[MOVED[1]][0]
            raw = text+gone['text']
            word_rows.append(dict(text=gone['text'], start=gone['start'], end=gone['end']))
            more['recording_edit'] = dict(kind='remove_verified_tail', before=raw, after=text, start=gone['start'], end=gone['end'],
                                          verified_by=POLICY, words=[dict(text=gone['text'], start=gone['start'], end=gone['end'],
                                                                          evidence={})])
            final_words.append(dict(start=gone['start'], end=gone['end'], text=raw, suffix=gone['text'], action='move',
                                    **dict(_verdict(gone, 'final_word'), main=dict(state='later'))))
            cases['moved'] = dict(cue=f'r{MOVED[0]:03d}', next=f'r{MOVED[2]:03d}', word=gone['text'], start=gone['start'], end=gone['end'])
        if number == MOVED[2]:
            gone = rows[MOVED[1]][0]
            text = raw = gone['text']+text
            word_rows.insert(0, dict(text=gone['text'], start=gone['start'], end=gone['end']))
            low = float(gone['start'])
        ref = f'segment:{number+1}'
        cues.append(StudioCue(f'r{number:03d}', round(low*1000), end_ms, text, evidence_refs=[ref]))
        evidence[ref] = dict(start_ms=round(low*1000), end_ms=end_ms, text=text, speaker_id='S00', primary_source='api-primary',
                             firered_text=heard_by_fire(low, high),
                             caption_arbitration=dict(provider_source=dict(raw_sentence_text=raw, timestamp_source='qwen31_native_word',
                                                                           valid_word_times=word_rows), **more))
        for word in words:
            if word.get('action') != 'review' or number in MOVED:
                continue
            where = 'first_word' if word['index'] == 0 else 'final_word' if word['index'] == word['row_len']-1 else 'edge_word'
            final_words.append(dict(start=word['start'], end=word['end'], text=raw, suffix=word['text'], action='review',
                                    **_verdict(word, where)))
            if number == HEAD_WORD:
                cases['head_word'] = dict(cue=f'r{number:03d}', word=word['text'], start=word['start'], end=word['end'])
            if number == CORRECT:
                cases['correct'] = dict(cue=f'r{number:03d}', word=word['text'], before=raw, typed=raw[len(word['text']):],
                                        compose='shi')
    project = SubtitleProject(StudioMedia(str(media), duration_ms=round(seconds*1000), width=1280, height=720), cues=cues)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=1280, height=720, fps=10.)
    project.validate()
    state = coverage.make_state([dict(region) for region in regions],
                                [dict(start=cue.start_ms/1000, end=cue.end_ms/1000, text=cue.text, speaker='S00') for cue in cues],
                                duration=seconds)
    coverage.corroborate(state, tokens)
    state['final_words'] = final_words
    project.asr_evidence = evidence
    project.generation_metadata = dict(
        language={'code': 'zh'}, models=dict(primary_asr_backend='api', qwen_asr_api_model='qwen3-asr-flash-filetrans'),
        media_identity=identity(media), speech_coverage=state)
    target.parent.mkdir(parents=True, exist_ok=True)
    return save_project(project, target), cases


def quiet_movie(ffmpeg: Path, folder: Path, seconds: int) -> Path:
    """A long silent file with a plain picture: the ten-thousand-caption project needs something to open."""
    from verify_overlay_playback_headed import run
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'quiet-{seconds}s.mkv'
    if not path.is_file():
        partial = path.with_suffix('.partial.mkv')
        run(ffmpeg, '-f', 'lavfi', '-i', f'color=c=0x23262b:s=320x180:r=5:d={seconds}', '-f', 'lavfi', '-i',
            'anullsrc=r=16000:cl=mono', '-shortest', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '25',
            '-pix_fmt', 'yuv420p', '-c:a', 'flac', str(partial))
        partial.replace(path)
    return path


def big(target: Path, media: Path, count=10_000):
    """Ten thousand captions a second apart, each with one doubtful last word: ten thousand items."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    cues, evidence, final_words = [], {}, []
    for index in range(count):
        text = f'这是第{index}句话啊'
        start = float(index)
        ref = f'segment:{index+1}'
        cues.append(StudioCue(f'c{index}', round(start*1000), round(start*1000)+900, text, evidence_refs=[ref]))
        step = .9/len(text)
        times = [dict(text=char, start=round(start+place*step, 3), end=round(start+(place+1)*step, 3))
                 for place, char in enumerate(text)]
        evidence[ref] = dict(start_ms=round(start*1000), end_ms=round(start*1000)+900, text=text, speaker_id='S00',
                             primary_source='api-primary', firered_text='',
                             caption_arbitration=dict(provider_source=dict(raw_sentence_text=text,
                                                                           timestamp_source='qwen31_native_word', valid_word_times=times)))
        last = times[-1]
        final_words.append(dict(start=last['start'], end=last['end'], text=text, suffix='啊', action='review', policy=POLICY,
                                where='final_word', signs=[], main=dict(state='other'), facts=dict(voiced=.1, room=.4, no_onset=True),
                                sound=dict(gain=-8.5, other=.3, heard=.0, near=.0)))
    project = SubtitleProject(StudioMedia(str(media), duration_ms=count*1000, width=320, height=180), cues=cues)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=320, height=180, fps=5.)
    project.validate()
    project.asr_evidence = evidence
    project.generation_metadata = dict(language={'code': 'zh'}, models=dict(primary_asr_backend='api',
                                       qwen_asr_api_model='qwen3-asr-flash-filetrans'), speech_coverage=dict(final_words=final_words))
    target.parent.mkdir(parents=True, exist_ok=True)
    return save_project(project, target)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='a new folder for result.json and the pictures')
    parser.add_argument('--project', action='append', default=[], metavar='NAME=FILE',
                        help='measure a copy of this recognised project (its media stays where it is)')
    parser.add_argument('--recording', type=Path,
                        help='a folder with clip.wav, bench-base.json, fire.json and vad.json of one recognised recording')
    parser.add_argument('--data', type=Path, help='where the isolated user folders and the media copy go (default: the temp folder)')
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s tools/)')
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--theme', default='plum')
    parser.add_argument('--light-theme', default='warm')
    parser.add_argument('--no-big', action='store_true', help='skip the ten-thousand-item project')
    parser.add_argument('--timeout', type=int, default=780)
    parser.add_argument('--exe', type=Path, help='a packaged 2ByteASR.exe to check instead of this source tree')
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists():
        raise ValueError('A fresh output directory is required')
    if not args.recording and not args.project:
        raise ValueError('--recording or --project is needed')
    recording = args.recording.resolve() if args.recording else None
    sound = recording / 'clip.wav' if recording else None
    if sound is not None and not sound.is_file():
        raise ValueError(f'{sound} is missing')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    base = (args.data or Path(tempfile.gettempdir()) / '2byteasr-listen-check').resolve()
    scratch = base / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    if args.project:
        from twobyteasr.projects.studio_project import load_project, save_project
        copies = {}
        for entry in args.project:
            name, _, path = entry.partition('=')
            copies[name] = data / 'project' / f'{name}.2byteproj'
            copies[name].parent.mkdir(parents=True, exist_ok=True)
            save_project(load_project(path), copies[name])      # with its recognition evidence, which lies beside it
        spec = dict(projects={name: str(path) for name, path in copies.items()}, window=[int(v) for v in args.window.split('x')])
        return report('listen-check', spec, data, profile, next(iter(copies.values())), out, tools, ffmpeg, scratch, args)
    import wave
    with wave.open(str(sound), 'rb') as handle:
        seconds = handle.getnframes()/handle.getframerate()
    media = movie(ffmpeg, sound, base / 'media')
    project, cases = fixture(recording, media, seconds, data / 'project' / 'listen-check.2byteproj')
    missing = [name for name in ('head_word', 'correct', 'removed', 'moved', 'gap') if name not in cases]
    if missing:
        raise ValueError(f'the recording does not hold the rows this walk uses: {missing}')
    spec = dict(project=str(project), media=str(media), cases=cases, window=[int(v) for v in args.window.split('x')],
                theme=args.theme, light_theme=args.light_theme, recording=str(recording), seconds=seconds,
                arranged=dict(removed_rows=list(REMOVED), moved_rows=list(MOVED), left_out_row=LEFT_OUT))
    if not args.no_big:
        spec['big'] = str(big(data / 'project' / 'ten-thousand.2byteproj', quiet_movie(ffmpeg, base / 'media', 10_000)))
    return report('listen-check', spec, data, profile, project, out, tools, ffmpeg, scratch, args)


def report(scenario, spec, data, profile, project, out, tools, ffmpeg, scratch, args) -> int:
    """Run the app with this case file and print what it found."""
    from verify_overlay_playback_headed import launch
    (data / 'cases.json').write_text(json.dumps(spec, ensure_ascii=False, indent=1), 'utf-8')
    code = launch(scenario, data, profile, project, out, tools, ffmpeg, scratch, args.timeout, args.exe)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], steps=[])
    for step in result['steps']:
        facts = {k: v for k, v in step.items() if k not in ('name', 'ok')}
        print(f"{'ok  ' if step['ok'] else 'FAIL'} {step['name']}" + (f'\n       {json.dumps(facts, ensure_ascii=False)}' if facts else ''))
    print(json.dumps(dict(exit=code, passed=result['passed'], shots=result.get('shots'), measures=result.get('measures'),
                          errors=[e[-3000:] for e in result['errors']]), ensure_ascii=False, indent=1))
    return 0 if result['passed'] and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
