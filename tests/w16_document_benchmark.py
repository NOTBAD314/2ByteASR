"""Offline command latency from a prepared Studio document through an observed projection.

No publisher, decoder, GUI paint or service is timed. Each sample verifies the
changed cue and its retained source, then undoes it before the next edit.
"""
from __future__ import annotations

import json
from math import ceil
from pathlib import Path
import random
import sys
from time import perf_counter_ns

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.document_read import published_root, read_cue_by_id, read_value
from twobyteasr.projects.save_ownership import own_loaded_project, bind_studio_reader
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.timeline.semantic_provenance import source_span_for
from twobyteasr.timeline.studio_caption_timeline import KEY
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command, clip_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command, copy_selection_command

STEP = 1200


def document(count):
    total = count * STEP
    cues = [StudioCue(f'line{i}', i*STEP+100, i*STEP+880, f'月影剑 {i}', 'A', evidence_refs=[str(i)])
            for i in range(count)]
    p = SubtitleProject(StudioMedia('episode.wav', duration_ms=total), cues=cues, speakers=[StudioSpeaker('A','主播')])
    p.validate()
    p.render_settings['_cue_domain'] = 'timeline'
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    clip_edit_command(p, 'V1', 'split', clip_id=p.video_tracks[0].clips[0].id, time_ms=STEP).redo()
    p.studio_state[KEY] = dict(version=1, instances={
        c.id: dict(source_cue_id=c.id, source_path=p.media.path, source_start_ms=c.start_ms, source_end_ms=c.end_ms,
                   text=c.text, evidence_refs=[str(i)], word_alignment='exact_token_text',
                   words=[dict(start_ms=c.start_ms, end_ms=c.end_ms, char_start=0, char_end=len(c.text),
                               text=c.text, evidence_ref=str(i))])
        for i, c in enumerate(cues)})
    p.asr_evidence = {str(i): dict(text=c.text, speaker_id=c.speaker_id, start_ms=c.start_ms, end_ms=c.end_ms,
                                  words=[dict(text=c.text, start_ms=c.start_ms, end_ms=c.end_ms)])
                      for i, c in enumerate(cues)}
    p.generation_metadata['translations'] = {c.id: f'Moonlight {i}' for i, c in enumerate(cues)}
    p.studio_state['manual_caption_text'] = {'line0': cues[0].text}
    own_loaded_project(p)
    bind_studio_reader(p)
    assert published_root(p) is not None
    return p


def benchmark(count=100_000, samples=120):
    app = QApplication.instance() or QApplication([])
    p = document(count)
    clock = perf_counter_ns
    stack = QUndoStack()
    cuts = [0, int(count/2), count-1]
    rng = random.Random(1601)
    cuts.extend(rng.randrange(count) for _ in range(samples-len(cuts)))
    report = {'captions': count, 'samples': len(cuts)}
    kinds = ['caption_move', 'gap_ripple', 'delete_sentence', 'clip_copy', 'clip_move']
    for kind in kinds:
        costs = []
        if kind == 'clip_move':
            group = ClipSelection(video_ids={p.video_tracks[0].clips[0].id})
            prepared = copy_selection_command(p, group, count*STEP)
            copied, = prepared.copied_selection.cue_ids
            video, = prepared.copied_selection.video_ids
            stack.push(prepared)
        for i in cuts:
            pos = STEP * i
            key = f'line{i}'
            start = clock()
            if kind == 'gap_ripple':
                command = ripple_ranges_command(p, [(pos, pos + 50)])
                expected = pos+50
            elif kind == 'delete_sentence':
                erased = i
                command = ripple_ranges_command(p, [(pos, pos + STEP)])
                i = i + 1 if i + 1 < count else i - 1
                pos = STEP*i
                expected = pos+100-(STEP if i > erased else 0)
                key = f'line{i}'
            elif kind == 'clip_move':
                target = (count+1)*STEP + i % STEP
                command = clip_edit_command(p, 'V1', 'move', clip_id=video, start=target)
                expected, key, i, pos = target+100, copied, 0, 0
            elif kind == 'clip_copy':
                group = ClipSelection(video_ids={p.video_tracks[0].clips[0].id})
                command = copy_selection_command(p, group, count*STEP)
                key, = command.copied_selection.cue_ids
                expected, i, pos = count*STEP+100, 0, 0
            else:
                command = move_selection_command(p, ClipSelection(cue_ids={key}), 50)
                expected = pos+150
            stack.push(command)
            cue = read_cue_by_id(p, key)
            span = source_span_for(p, cue)
            text = read_value(p, 'generation_metadata', 'translations')[key]
            costs.append((clock()-start)/1e6)
            assert cue.text == f'月影剑 {i}' and cue.start_ms == expected
            assert text == f'Moonlight {i}' and span.start_ms == pos+100 and span.end_ms == pos+880
            if kind == 'delete_sentence':
                assert published_root(p).tree.get_by_id(f'line{erased}') is None
            stack.undo()
            if kind == 'delete_sentence':
                assert read_cue_by_id(p, f'line{erased}').start_ms == STEP*erased+100
            assert read_cue_by_id(p, f'line{i}').start_ms == pos+100
            assert published_root(p) is not None, 'local command borrowed the full transcript'
            app.processEvents()
        if kind == 'clip_move':
            stack.undo()
        costs.sort()
        report[kind] = dict(p50_ms=costs[ceil(.5*len(costs))-1], p95_ms=costs[ceil(.95*len(costs))-1],
                            max_ms=costs[-1], n=len(costs))
    stack.clear()
    return report


if __name__ == '__main__':
    result = benchmark(**json.loads(sys.argv[1])) if len(sys.argv) > 1 else benchmark()
    print(json.dumps(result, ensure_ascii=False))
    assert max(row['p95_ms'] for row in result.values() if isinstance(row, dict)) <= 30
