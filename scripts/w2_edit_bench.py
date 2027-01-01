"""W2 command latency inside Qt. Controlled shell, no painting, playback or model calls.

Run from the source tree with TWOBYTE_DOCUMENT_EXE set to the matching Rust release binary.
Each case opens a synthetic project and retains one edit. Process private bytes include
allocator slack and caches. They are not an estimate of the Python command object's size.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace

import psutil


def synthetic(movie, size):
    from scripts.verify_document_matched import fixture
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import SubtitleProject

    data = fixture(movie, size, 1)
    length = size * 1000
    data['media']['duration_ms'] = data['media_pool'][0]['duration_ms'] = length
    data['edit_sequence']['source_duration_ms'] = length
    for clip in (data['video_tracks'][0]['clips'][0], data['audio_tracks'][0]['clips'][0],
                 data['edit_sequence']['segments'][0]):
        clip.update(timeline_out_ms=length, source_out_ms=length)
    for i, cue in enumerate(data['cues']):
        cue.update(start_ms=i * 1000, end_ms=i * 1000 + 800)
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    return project


def memory(process):
    mem = process.memory_info()
    return getattr(mem, 'private', mem.rss)


def measure(app, root, size, cuts, kind):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QWidget
    from twobyteasr.local_mcp.production import ProductionCore
    from twobyteasr.local_mcp.production_layers import LayerOperations, _plan
    from twobyteasr.local_mcp.revision_book import Seen
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.projects.unified_document import bind, release
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    from twobyteasr.studio.timeline_selection import TimelineSelectionMixin
    from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand, SetCueFieldsCommand, delete_cues_command
    from twobyteasr.timeline.studio_selection import ClipSelection

    class Service(LayerOperations):
        refuse_clashes = staticmethod(ProductionCore.refuse_clashes)

    page = QWidget()
    page.project = p = synthetic(root / 'synthetic.mp4', size)
    page.session = SimpleNamespace(project=p, project_path=None)
    page.timeline = SimpleNamespace(playhead_ms=0, clip_selection=ClipSelection, refresh_media_graph=lambda: None,
                                    set_playhead=lambda pos: None, selected_segment_ids=set(), selected_audio_clip_ids=set(),
                                    selected_video_clip_id='', selected_segment_id='', locked_speakers=set())
    page.timeline.drop_gone_clips = lambda: TimelineSelectionMixin.drop_gone_clips(page.timeline, p)
    page._seek = lambda t: None
    page.save_state = SimpleNamespace(setText=lambda t: None)
    page.undo_stack = stack = HistoryStack(page)
    core = bind(p)
    try:
        def snapshot():
            return hashlib.sha256(json.dumps(core.client.request('studio_snapshot'), sort_keys=True).encode()).hexdigest()

        initial = snapshot()
        positions = [(n + 1) * size // (cuts + 1) for n in reversed(range(cuts))]
        ids = {f'c{i}' for i in positions}
        steps = [dict(tool='cut_out', args=dict(start_s=i, end_s=i + 1)) for i in positions]
        values = {f'c{i}': f'Edited {i}' for i in range(size)}
        seen = Seen(p.project_id, 0, {})
        proc, rust = psutil.Process(), psutil.Process(core.client.proc.pid)
        app.processEvents()
        gc.collect()
        py0, rs0 = memory(proc), memory(rust)
        tick = []
        QTimer.singleShot(0, lambda: tick.append(perf_counter()))
        start = perf_counter()
        if kind == 'single':
            stack.push(SetCueFieldsCommand(p, 'c1', {'text': values['c1']}, 'Edit'))
        elif kind == 'replace':
            stack.push(BatchReplaceTextCommand(p, values, needle='Line'))
        elif kind == 'delete':
            stack.push(delete_cues_command(p, ids))
        else:
            answer = Service()._layer_steps(page, p, 'AI cuts', _plan(steps), seen, numbered=True)
            assert len(answer) == cuts
        finish = perf_counter()
        app.processEvents()
        app.processEvents()
        assert tick and stack.count() == stack.index() == 1
        gc.collect()
        py1, rs1 = memory(proc), memory(rust)
        rows = read_cues(p)
        if kind in ('delete', 'ai'):
            assert len(rows) == size - cuts and ids.isdisjoint(cue.id for cue in rows)
            for n, cue in enumerate(rows):
                assert cue.start_ms == 1000 * (n if kind == 'ai' else int(cue.id[1:]))
        else:
            assert len(rows) == size and rows[1].text == values['c1']
            if kind == 'replace':
                assert all(cue.text == values[cue.id] for cue in rows)
        end_state = snapshot()
        undo_start = perf_counter()
        stack.undo()
        undo_end = perf_counter()
        assert snapshot() == initial and stack.index() == 0
        stack.redo()
        assert snapshot() == end_state != initial and stack.index() == 1
        return dict(op=kind, blocked_ms=(finish - start) * 1000, next_turn_ms=(tick[0] - start) * 1000,
                    undo_ms=(undo_end - undo_start) * 1000, python_bytes=py1-py0, rust_bytes=rs1-rs0,
                    total_bytes=py1-py0+rs1-rs0, command=type(stack.command(0)).__name__, undo_redo=True)
    finally:
        release(p)
        page.close()
        page.deleteLater()
        app.processEvents()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--size', type=int, default=10000)
    parser.add_argument('--cuts', type=int, default=60)
    parser.add_argument('--cases', nargs='+', default=['single', 'replace', 'delete', 'ai'],
                        choices=['single', 'replace', 'delete', 'ai'])
    parser.add_argument('--repeat', type=int, default=1)
    args = parser.parse_args()
    root = args.output.resolve().parent / (args.output.stem + '-isolation')
    root.mkdir(parents=True, exist_ok=True)
    for key in ('LOCALAPPDATA', '2BYTEASR_USER_DATA_ROOT', 'TWOBYTEASR_TEST_ROOT', 'TWOBYTE_UNIFIED_HOME'):
        os.environ[key] = str(root)
    os.environ.update(TWOBYTE_UNIFIED_STUDIO='1', QT_QPA_PLATFORM='offscreen')
    sys.path.insert(0, str(Path.cwd()))
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    worker = Path(os.environ['TWOBYTE_DOCUMENT_EXE'])
    report = dict(size=args.size, cuts=args.cuts, worker_sha256=hashlib.sha256(worker.read_bytes()).hexdigest(),
                  rows=[])
    for _ in range(args.repeat):
        for kind in args.cases:
            sample = measure(app, root, args.size, args.cuts, kind)
            report['rows'].append(sample)
            args.output.write_text(json.dumps(report, indent=2), encoding='utf-8')
            print(sample, flush=True)


if __name__ == '__main__':
    main()
