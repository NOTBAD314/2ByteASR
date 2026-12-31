"""Exercise formal and overlapping autosave on a private copy; no writes next to the source."""
from pathlib import Path
from time import perf_counter as clock
import json
import shutil
import sys
import threading



def main():
    from concurrent.futures import ThreadPoolExecutor
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects import studio_project as sp
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    app = QApplication.instance() or QApplication([])
    src, folder = map(Path, sys.argv[1:])
    folder.mkdir(parents=True, exist_ok=False)
    source = folder/'s6.2byteproj'
    shutil.copyfile(src, source)
    for file in src.parent.glob('recognition_evidence.*.json.gz'):
        shutil.copyfile(file, folder/file.name)
    p = sp.load_project(source, defer_caption_index=True)
    bind_studio_reader(p)
    rt = state_for(p)
    store = StudioRevisionStore(p)
    rt.subscribe(store.consume)
    stack = QUndoStack()
    target = folder/'saved.2byteproj'
    def geometry(doc):
        return ([(c.id, c.start_ms, c.end_ms, c.text) for c in read_cues(doc)],
                doc.video_tracks, doc.audio_tracks, doc.av_track_groups, sequence_of(doc).to_dict())
    def save(label):
        s = clock()
        rev = store.refresh_persistence(rt.revision, deep=True)
        pin = clock()
        _, data = worker.submit(sp.save_project_revision, rev, target, compact=True).result(timeout=60)
        print(json.dumps(dict(label=label, pin_ms=(pin-s)*1000, wall_ms=(clock()-s)*1000, phases=data)),flush=True)
    def edit(action):
        c = max(p.video_tracks[0].clips, key=lambda x: x.timeline_out_ms-x.timeline_in_ms)
        point = c.timeline_in_ms+80 if action == 'ripple_start' else c.timeline_out_ms-80
        stack.push(playhead_edit_command(p, action, point))
    def enter_persistence():
        threading.current_thread().name = 'studio-persistence'
    with ThreadPoolExecutor(max_workers=1, initializer=enter_persistence) as worker:
        edit('ripple_start')
        save('Q')
        first = geometry(p)
        frozen = store.refresh_persistence(rt.revision)
        pending = worker.submit(sp.save_autosave_revision, frozen, target, session_id='s6test')
        edit('ripple_end')
        auto, _ = pending.result(timeout=60)
        save('W')
        for i in range(98):
            edit('ripple_start' if i%2==0 else 'ripple_end')
        save('100')
        stack.undo()
        save('undo')
        save('repeat')
        sp.release_autosave_session('s6test')
        assert geometry(sp.load_project(auto, defer_caption_index=True)) == first
        assert geometry(sp.load_project(target, defer_caption_index=True)) == geometry(p)
        print('PASS', stack.count(), stack.index(), flush=True)


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
