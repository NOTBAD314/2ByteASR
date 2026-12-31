"""Operate a real WaveformTimeline against an isolated Studio project copy."""
import gc
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch


def main():
    import psutil
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtTest import QTest
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.projects.save_ownership import bind_studio_reader
    from twobyteasr.projects import document_read as dr
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.studio.studio_timeline import WaveformTimeline

    app = QApplication([])
    dest = Path(sys.argv[2])
    dest.mkdir(exist_ok=True, parents=True)
    project = load_project(sys.argv[1], apply_annotations=False, defer_caption_index=True)
    bind_studio_reader(project)
    owner = vars(project)['_formal_owner']
    state_for(project)
    timeline = WaveformTimeline()
    timeline.resize(1160, 560)
    timeline.set_project(project)
    timeline.set_tool_mode('razor')
    timeline.visible_start_ms = 0
    timeline.visible_duration_ms = 30000
    timeline.show()
    QTest.qWait(300)
    data = dict(legacy_before=owner.legacy, native=bool(getattr(timeline, '_native_caption', None)),
                gc_before=gc.get_stats(), samples=[], rss_before=psutil.Process().memory_info().rss)
    coords = []
    for c in timeline.visible_cues():
        row = timeline._track_layout()[0].get(c.speaker_id)
        if row is None:
            continue
        for i in (2, 4, 6, 8):
            x = round(timeline._time_to_x(c.start_ms + (c.end_ms - c.start_ms)*i/10))
            if timeline.TRACK_HEADER_WIDTH < x < timeline.width() - 20:
                coords.append(QPoint(x, round(row.center().y())))
    assert coords
    clock = time.perf_counter
    with patch.object(dr, '_detached_journal', wraps=dr._detached_journal) as expand:
        rev = state_for(project).revision
        for i in range(100):
            point = coords[i % len(coords)]
            t = clock()
            QTest.mouseMove(timeline.windowHandle(), point)
            app.processEvents()
            middle = clock()
            timeline.repaint()
            end = clock()
            data['samples'].append([(middle-t)*1000, (end-t)*1000, bool(timeline._razor_hover)])
        data.update(legacy_after=owner.legacy, detached=expand.call_count,
                    unchanged=rev == state_for(project).revision,
                    rss_after=psutil.Process().memory_info().rss, gc_after=gc.get_stats())
    timeline.grab().save(str(dest/'hover.png'))
    (dest/'hover.json').write_text(json.dumps(data))
    values = sorted(r[1] for r in data['samples'] if r[2])
    print(len(values), [values[int((len(values)-1)*q)] for q in (.5, .95, .99, 1)],
          data['native'], data['legacy_before'], data['legacy_after'], data['detached'], data['unchanged'])
    timeline.close()
    app.processEvents()
    assert len(values) >= 50 and data['unchanged'] and not data['legacy_after'] and not data['detached']


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
