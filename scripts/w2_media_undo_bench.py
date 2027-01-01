"""Memory retained by four proposed single-clip changes on a 1,000-pair AV graph.

Run from the selected checkout with an output JSON path. Measures Python
allocations with tracemalloc enabled, excluding project setup and Rust/Qt memory.
"""
import argparse
from copy import deepcopy
import gc
import json
import os
from pathlib import Path
import sys
from time import perf_counter
import tracemalloc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    output = parser.parse_args().output.resolve()
    root = output.parent / (output.stem + '-isolation')
    root.mkdir(parents=True, exist_ok=True)
    for name in ('LOCALAPPDATA', '2BYTEASR_USER_DATA_ROOT', 'TWOBYTEASR_TEST_ROOT'):
        os.environ[name] = str(root)
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    sys.path.insert(0, str(Path.cwd()))
    from PySide6.QtWidgets import QApplication
    from scripts.verify_document_matched import fixture
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.timeline.studio_media_commands import MediaGraphCommand

    app = QApplication.instance() or QApplication([])
    project = SubtitleProject.from_dict(fixture('movie.mp4', 10000, 1000))
    tracks = deepcopy(project.video_tracks)
    gc.collect()
    tracemalloc.start()
    start = perf_counter()
    commands = []
    for i in range(4):
        tracks[0].clips[i].transform.scale_x = 1.8
        commands.append(MediaGraphCommand(project, project.media_pool, tracks, project.audio_tracks,
                                          project.av_track_groups, 'scale'))
        tracks[0].clips[i].transform.scale_x = 1.
    elapsed = perf_counter() - start
    gc.collect()
    retained, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    for i, command in enumerate(commands):
        assert command.after_tracks[0].clips[i].transform.scale_x == 1.8
        assert command.before_tracks[0].clips[i].transform.scale_x == 1.
    result = dict(seconds=elapsed, retained=retained, peak=peak)
    output.write_text(json.dumps(result, indent=2), encoding='utf8')
    print(result)
    app.processEvents()


if __name__ == '__main__':
    main()
