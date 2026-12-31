"""Offline acceptance for the Dec 22 Qwen recording, without any API calls.

Use the matching report and its cache. Evaluate final captions as recorded,
then apply only the foreground guard to the same rows. No model rerun,
manual acceptance of tail suggestions, or extrapolation to other recordings.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twobyteasr.recognition.recording_foreground import inspect_rows, delivery_lines
from twobyteasr.recognition.speech_coverage import _content

JOB = '4b74866a68f7436bb4575463cd50e8bc'
AUDIO = '4e45cbc723a64be58b22cceac8809602a2292f5a4ce70c1b3bf3aeefc94de293'
# Source times in seconds, not contiguous playback. Final IDs belong to the
# 1473-cue run only. 439 and 669 were user-confirmed, the rest listening labels.
WINDOWS = [(38, 59), (1029, 1056), (1656, 1680), (2083, 2102), (1976, 1995)]
SPEECH = {28: '第一个重点', 436: '白色的云朵是美好的记忆', 437: '这里边可以出异色',
          438: '然后这个出污染血脉', 439: '这个出奇异血脉', 442: '里面提到的',
          665: '然后看一下异色', 670: '这个怎么变成绿的了这个', 801: '小报里面都有说过的'}
SONG = {27, 435, 664, 667, 668, 669, 768, 769, 802}


def distance(ref, hyp):
    """Levenshtein with deterministic insertion/deletion/substitution counts."""
    prev = [(i, i, 0, 0) for i in range(len(hyp)+1)]
    for j, a in enumerate(ref, 1):
        cur = [(j, 0, j, 0)]
        for i, b in enumerate(hyp, 1):
            c, ins, delete, sub = prev[i-1]
            diag = (c + (a != b), ins, delete, sub + (a != b))
            c, ins, delete, sub = cur[-1]
            left = (c+1, ins+1, delete, sub)
            c, ins, delete, sub = prev[i]
            cur.append(min(diag, left, (c+1, ins, delete+1, sub)))
        prev = cur
    return prev[-1]


def metrics(final, hidden):
    actual = {idx: '' if idx in hidden else _content(final[idx]['text']) for idx in SPEECH}
    errors, ins, delete, sub = map(int, np.sum([distance(ref, actual[i]) for i, ref in SPEECH.items()], axis=0))
    return dict(speech_cer=errors/sum(map(len, SPEECH.values())), insertions=ins, deletions=delete,
                substitutions=sub, speech_rows=len(SPEECH), missing_dialogue=sum(not s for s in actual.values()),
                added_tail=sum(actual[i].startswith(t) and len(actual[i]) > len(t) for i, t in SPEECH.items()),
                missing_tail=sum(not actual[i].endswith(t[-1]) and not actual[i].startswith(t)
                                 for i, t in SPEECH.items()),
                song_rows=len(SONG), admitted_song_rows=len(SONG-hidden))


def integrity(segments, final, duration):
    """Audit the cached text and clocks without relabelling the old run as a new recognition."""
    from subtitle_core import content_exact
    from twobyteasr.subtitle_rules.number_fidelity import format_numbers, numeric_event_values
    from twobyteasr.subtitle_rules.language_rules import language_scope
    rows = list(final.values())
    source = "".join(content_exact(r["text"]) for r in segments)
    output = "".join(content_exact(r["text"]) for r in rows)
    if not source or output != source:
        raise ValueError("grouping inserted, reordered or dropped content")
    timings = [(r["start"], r["end"]) for r in rows]
    if any(not 0 <= a < b <= duration + .001 for a, b in timings):
        raise ValueError("invalid final interval")
    if any(right[0] < left[0] for left, right in zip(timings, timings[1:])):
        raise ValueError("time moved backwards")
    overlaps = [i for i in range(1,len(rows)) if timings[i][0] < timings[i-1][1]]
    changed = []
    with language_scope("zh"):
        for row in segments:
            text = row["text"]
            new, _ = format_numbers(text)
            if new != text:
                changed.append(row["segment_id"])
            if numeric_event_values(new) != numeric_event_values(text) or format_numbers(new)[0] != new:
                raise ValueError(f"numeric value or idempotence failure in {row['segment_id']}")
    return dict(content_length=len(output), overlaps=overlaps, short=sum(b-a < .45 for a,b in timings),
                single=sum(len(r["text"].strip()) == 1 for r in rows), number_updates=changed)


def replay(report, cache, project):
    def read(path):
        return json.loads(path.read_text('utf-8-sig'))

    def artifact(name):
        data = read(cache/(name+'.json'))
        if data['identity']['sha256'] != AUDIO:
            raise ValueError('cache audio mismatch: '+name)
        return data.get('data')

    def selected(start):
        return any(low <= start <= high for low, high in WINDOWS)

    task = read(report)
    if task['job_id'] != JOB or task['media']['identity']['sha256'] != AUDIO:
        raise ValueError('wrong recording')
    artifact('audio_meta')
    pcm = np.load(cache/'audio_16k.npy', mmap_mode='r', allow_pickle=False)
    original = artifact('primary_api')
    merged = artifact('firered_primary')
    polished = artifact('polished')
    final = {x['cue_id']: x for x in artifact('final_timing')}
    if (len(original), len(merged), len(polished), len(final)) != (954, 1043, 1043, 1473):
        raise ValueError('different cache revision')
    # The asynchronous lyrics classifier has already hidden some captions.
    # The pre-handoff timing cache does not contain those decisions.
    saved = read(project)
    identity = saved['generation_metadata']['recognition_result']
    if identity['job_id'] != JOB or len(saved['cues']) != 1473:
        raise ValueError('use the unedited 1473-cue version of this job')
    hidden_speakers = {s['id'] for s in saved['speakers'] if s.get('hidden')}
    existing = set()
    for cue in saved['cues']:
        idx = int(cue['id'])
        if idx in set(SPEECH) | SONG and (_content(cue['text']) != _content(final[idx]['text'])
                                     or abs(cue['start_ms'] - final[idx]['start']*1000) > 1):
            raise ValueError('edited reference cue')
        if cue['speaker_id'] in hidden_speakers:
            existing.add(idx)
    rows = [r for r in original if selected(r['start'])]
    for event in task['events']:
        if event['event'] == 'speech_recovery_window' and selected(event['start_sample']/16000):
            offset = event['start_sample']/16000
            for r in event.get('returned_rows', []):
                rows.append(dict(start=r['start']+offset, end=r['end']+offset,
                                 text=r['text'], speaker='RECOVERY_api'))
    for row in merged:
        if row['primary_source'] == 'firered-gap-fill' and selected(row['start']):
            rows.append(dict(row, speaker='RECOVERY_firered', source='firered-gap-fill'))
    rows.sort(key=lambda r: r['start'])
    tokens = []
    seen = set()
    for f in (cache/'firered-windows').rglob('*.json'):
        x = read(f)['row']
        # This run used 117 overlapping 38-second windows, 36-second stride.
        offset = 36*(x['segment_id']-1)
        if any(offset <= high and offset+38 >= low for low, high in WINDOWS):
            if offset in seen:
                raise ValueError('ambiguous evidence window')
            seen.add(offset)
            tokens.extend(dict(w, start=w['start']+offset, end=w['end']+offset) for w in x['timestamp'])
    cues = [SimpleNamespace(**x) for x in final.values()]
    start = time.perf_counter()
    findings = inspect_rows(rows, tokens, pcm)
    lines = delivery_lines(cues, dict(foreground_evidence=findings))
    elapsed = round((time.perf_counter()-start)*1000, 2)
    hidden = {cue.cue_id for cue in cues for line in lines if round(cue.start*1000) == line['start_ms']
              and round(cue.end*1000) == line['end_ms'] and cue.text == line['text']}
    trace = []
    for row in findings:
        t = (row['start']+row['end'])/2
        trace.append(dict(row, merged=[x['text'] for x in merged if x['start'] <= t < x['end']],
                          polished=[x['final_text'] for x in polished if x['start'] <= t < x['end']],
                          final=[x.text for x in cues if x.start <= t < x.end]))
    checks = integrity(artifact("pause_marks"), final, task["media"]["audio_seconds"])
    return dict(rows=len(rows), tokens=len(tokens), analysis_ms=elapsed, trace=trace, hidden=sorted(hidden),
                integrity=checks,
                project_hidden_count=len(existing), already_hidden=sorted(existing & SONG),
                newly_hidden=sorted(hidden-existing),
                before=metrics(final, existing), after=metrics(final, hidden | existing))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('cache', type=Path)
    parser.add_argument('project', type=Path, help='1473-cue project after background annotation')
    args = parser.parse_args()
    result = replay(args.report, args.cache, args.project)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if (set(result['newly_hidden']) != {669, 802} or set(result['hidden']) != {27, 435, 669, 802} or
            not any(r['kind'] == 'unsupported_tail' and abs(r['start']-1046.98) < .01 for r in result['trace'])):
        raise SystemExit('foreground regression')
