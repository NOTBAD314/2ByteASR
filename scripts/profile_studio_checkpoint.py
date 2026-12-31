"""Where the time of one durable Studio save goes, with the real page queue and Rust worker.

python scripts/unified_sandbox.py scripts/profile_studio_checkpoint.py --cues 10000 --clips 5000 --edits 6 --history 0
Offscreen, private data only. Every save follows one accepted edit, exactly as autosave and Ctrl+S see it.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['TWOBYTE_UNIFIED_STUDIO'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def trace_save_stages():
    """Extra nesting only for this standalone profiler, never the application."""
    from functools import wraps
    from twobyteasr.projects import unified_storage, unified_background, unified_document
    from twobyteasr.diagnostics.save_trace import phase

    def install(owner, field, label):
        original = getattr(owner, field)
        @wraps(original)
        def traced(*args, **kwargs):
            with phase("detail." + label):
                return original(*args, **kwargs)
        setattr(owner, field, traced)

    for name in ('_scan', '_index', '_history_blocks', '_owned_blocks', '_backup', '_append',
                 '_saved', '_keep_foreign', 'sweep'):
        install(unified_storage, name, name.lstrip('_'))
    install(unified_storage._Encoder, 'frame', 'encode_frame')
    install(unified_document.FrozenTicket, 'read', 'ticket_read')
    install(unified_document.FrozenTicket, '_ready', 'ticket_poll')
    install(unified_storage, 'read_ticket', 'ticket_decode')
    install(unified_background, '_verify_tracks', 'verify_media')
    install(unified_background, '_shared_fields', 'shared_fields')
    install(unified_background.BackgroundRevision, '_resolve', 'verify_snapshot')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kind', choices=('split', 'text'), default='split')
    parser.add_argument('--cues', type=int, default=10000)
    parser.add_argument('--clips', type=int, default=5000)
    parser.add_argument('--edits', type=int, default=6)
    parser.add_argument('--history', type=int, default=0, help='accepted edits before the first save')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    from PySide6.QtWidgets import QApplication
    from scripts.verify_document_matched import fixture
    from tests.test_studio_manual_save import _Page, drain
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project
    from twobyteasr.projects.unified_document import bind, release
    from twobyteasr.studio import native_intent
    from twobyteasr.studio.history_drawer_ui import HistoryStack

    trace_save_stages()
    app = QApplication([])
    if sys.platform == 'win32':
        import ctypes                                   # else sleep(.001) lasts 15.6 ms and reads as a GUI stall
        ctypes.windll.winmm.timeBeginPeriod(1)
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    install_gui_thread_collector(app)                   # as the desktop program does
    native_intent.refresh = lambda *a, **kw: None
    folder = Path(tempfile.mkdtemp(prefix='save-profile-'))
    raw = fixture('movie.mp4', args.cues, args.clips)
    raw['asr_evidence'] = {'independent': {'words': ['before'] * 1000}}
    target = save_project(SubtitleProject.from_dict(raw), folder/'formal.2byteproj')
    project = load_project(target)
    page = _Page(project, target)
    own_loaded_project(project)
    bind_studio_reader(project)
    page.session.undo_stack = HistoryStack(page)
    page.timeline = SimpleNamespace(playhead_ms=2000, clip_selection=lambda: None)
    core = bind(project)
    rows = []

    edit_count = 0
    def edit():
        nonlocal edit_count
        edit_count += 1
        if args.kind == 'text':
            from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
            old = core.head
            page.undo_stack.push(SetCueFieldsCommand(project,'c0',{'text': f'edit {edit_count}'}, 'text'))
            assert core.head != old
            return
        # A split then its undo keep the project the same size however long the run is.
        if page.undo_stack.index() % 2:
            page.undo_stack.undo()
        command = dict(op='split', id='video:v0', at=2000, new_id='clip-'+uuid4().hex)
        assert native_intent.push(page, command, 'split'), page.errors

    try:
        for _ in range(args.history):
            edit()
        for number in range(args.edits):
            edit()
            widest, seen, done = 0., time.perf_counter(), []
            started = seen
            page.project_controller.save(on_finished=lambda path, error: done.append(error))
            dispatch = time.perf_counter()-started
            seen = time.perf_counter()
            while not done:
                app.processEvents()
                now = time.perf_counter()
                widest, seen = max(widest, now-seen), now
                time.sleep(.001)
                assert now-started < 60
            elapsed = time.perf_counter()-started
            drain(page)
            assert done == [None], done
            line = page._last_save_timeline
            spans = {}
            for item in line.get('spans', []):
                name = item.get('name') if isinstance(item, dict) else item[0]
                spans[name] = item
            rows.append(dict(number=number, dispatch_ms=round(dispatch*1000, 2), durable_ms=round(elapsed*1000, 1),
                             gui_gap_ms=round(widest*1000, 1), bytes=target.stat().st_size,
                             phases={k: round(v, 2) if isinstance(v, float) else v
                                     for k, v in line['phases'].items()}, trace=line))
            print(json.dumps({k: v for k, v in rows[-1].items() if k != 'trace'}), flush=True)
        started = time.perf_counter()
        copy = load_project(target)
        reopened = time.perf_counter()-started
        assert len(copy.cues) == args.cues
        if args.kind == 'text':
            assert next(cue for cue in copy.cues if cue.id == 'c0').text == f'edit {edit_count}'
        print('reopen_ms', round(reopened*1000, 1))
        if args.output:
            args.output.write_text(json.dumps(rows, default=str, indent=1), encoding='utf8', newline='\n')
    finally:
        drain(page)
        release(project)
        page.deleteLater()
        app.processEvents()


if __name__ == '__main__':
    main()
