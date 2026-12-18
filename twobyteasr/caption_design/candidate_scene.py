"""The picture under the caption candidates: the user's own film at the caption they are redesigning.

Read in the background from a frozen copy of the project, first without captions (what the candidates lie on),
then with the caption as it is now (what they are compared with). Until it arrives, and when it cannot be read, the
candidate window uses the frame the AI was given, or a plain ground.
"""
from __future__ import annotations

import json
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QImage

LARGEST = QSize(1920, 1080)


def ledger_picture(concept) -> str:
    """The film frame that went to the AI with the request, '' when there was none."""
    try:
        rows = json.loads(Path(concept['ledger_path']).read_text('utf8')).get('reference_files') or []
        return next((row['path'] for row in rows if row.get('role') == 'current-media' and Path(row['path']).is_file()), '')
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ''


def _fitted(path) -> QImage:
    image = QImage(str(path))
    if not image.isNull() and (image.width() > LARGEST.width() or image.height() > LARGEST.height()):
        image = image.scaled(LARGEST, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return image


class CandidateScene(QObject):
    """``load`` from the GUI thread; ``arrived('scene' | 'present' | 'failed', picture)`` comes back on it."""
    arrived = Signal(str, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._turn = 0
        self._stopped = threading.Event()

    def load(self, project, cue_id) -> bool:
        from ..projects.project_snapshot import document_snapshot
        cue = next((c for c in getattr(project, 'cues', ()) if c.id == cue_id), None)
        if cue is None:
            return False
        try:
            frozen = document_snapshot(project)
        except (RuntimeError, AttributeError, TypeError, ValueError):     # an edit is being committed: keep what is shown
            return False
        self.stop()
        self._stopped = stopped = threading.Event()
        threading.Thread(target=self._read, args=(frozen, (cue.start_ms+cue.end_ms)//2, stopped), daemon=True,
                         name='candidate-scene').start()
        return True

    def stop(self):
        self._stopped.set()

    def _read(self, frozen, ms, stopped):
        from ..exports.frame_export import save_project_frame
        from ..exports.video_export import capture_video_graph
        from ..playback.audio_engine import studio_ffmpeg_path
        from ..timeline.pip_keyframes import sample_frame_graph
        try:
            graph = sample_frame_graph(capture_video_graph(frozen), ms)
            with tempfile.TemporaryDirectory(prefix='2byte-candidate-scene-') as folder:
                for name, subtitles in (('scene', False), ('present', True)):
                    if stopped.is_set():
                        return
                    result = save_project_frame(frozen, graph, ms, folder, name, subtitles=subtitles,
                                                require_video_frame=True, ffmpeg=studio_ffmpeg_path())
                    image = _fitted(result['path'])
                    if not image.isNull() and not stopped.is_set():
                        self.arrived.emit(name, image)
        except Exception as exc:        # no film at this moment, media gone, a codec: the window has its other grounds
            from ..diagnostics.startup_trace import mark
            mark('CANDIDATE_SCENE_FAILED', error=f'{type(exc).__name__}: {exc}'[:200])
            if not stopped.is_set():
                self.arrived.emit('failed', QImage())
