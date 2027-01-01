"""Small local previews and optional blink screening. No downloads or cloud images."""
from __future__ import annotations

import io
import json
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time


def closed_eyes(points):
    """COCO WholeBody, face landmarks 36–47. Insufficient resolution stays unknown."""
    if not isinstance(points, list) or len(points) != 133:
        return None
    ratios = []
    for offset in (23 + 36, 23 + 42):
        eye = points[offset:offset + 6]
        if any(len(p) != 3 or not all(map(math.isfinite, p)) or p[2] < .35 for p in eye):
            return None
        width = math.dist(eye[0][:2], eye[3][:2])
        if width < 8:
            return None
        ratios.append((math.dist(eye[1][:2], eye[5][:2]) + math.dist(eye[2][:2], eye[4][:2])) / (2 * width))
    if max(ratios) < .19:
        return True
    return False if min(ratios) > .22 else None


def pose_reader():
    """Reuse the locally installed pose worker. No dependency in the Studio interpreter."""
    from ..puppet import ai_pose
    from ..system.processes import external_python_environment, popen_hidden_subprocess, stop_process_tree

    if not ai_pose.installed():
        return None
    python = ai_pose.runtime_python()
    model = ai_pose.model_path()
    if not ai_pose._verified(model):
        return None

    def inspect(image, token):
        with TemporaryDirectory(prefix="director-eyes-") as folder:
            root = Path(folder)
            picture, reply, request = root / "frame.png", root / "points.json", root / "request.json"
            image.save(picture)
            request.write_text(json.dumps(dict(picture=str(picture), model=str(model), reply=str(reply),
                                               box=[0, 0, image.width, image.height])), encoding="utf8")
            command = [python, "-I", "-X", "utf8", "-B", str(ai_pose.worker_script()), "--request", str(request)]
            worker = popen_hidden_subprocess(command, purpose="director eye landmarks", own_process_tree=True,
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, env=external_python_environment())
            deadline = time.monotonic() + 15
            try:
                while worker.poll() is None:
                    token.wait(.06)
                    if time.monotonic() >= deadline:
                        raise TimeoutError
            finally:
                if worker.poll() is None:
                    stop_process_tree(worker)
            if worker.returncode or not reply.is_file():
                raise ValueError("no pose response")
            return closed_eyes(json.loads(reply.read_text(encoding="utf8"))["points"])
    return inspect


def frame_image(path, source_ms, token):
    """Seek to the exact decoded PTS from the scene detector, never an adjacent transition."""
    import av
    with av.open(str(path), options={"protocol_whitelist": "file"}) as media:
        stream = media.streams.video[0]
        stream.thread_count = 2
        origin = media.start_time
        if origin is not None and source_ms > 500:
            media.seek(origin + (source_ms - 250) * 1000, backward=True)
        for frame in media.decode(stream):
            token.raise_if_cancelled()
            if frame.pts is None or frame.is_corrupt:
                continue
            tick = round(frame.pts * frame.time_base * 1_000_000)
            if origin is None:
                origin = tick
            stamp = round((tick - origin) / 1000)
            if stamp == source_ms:
                ratio = min(1., 640 / frame.width, 480 / frame.height)
                return frame.to_image(width=max(1, round(frame.width * ratio)), height=max(1, round(frame.height * ratio)))
            if stamp > source_ms:
                break
    return None


def cover_previews(dossier, spans, token, *, eye_reader=None):
    """Check the strongest eligible frames. A thumbnail always comes from its visible clip."""
    import av
    from ..recognition.service import CancelledError
    paths = {s.clip_id: s.path for s in spans}
    reader = eye_reader if eye_reader is not None else pose_reader()
    eyes, previews = {}, {}
    checked = 0
    for scene in sorted(dossier.scenes, key=lambda s: -s.score):
        for frame in scene.frames:
            token.raise_if_cancelled()
            if frame.at_ms not in scene.covers_ms:
                continue
            try:
                image = frame_image(paths[frame.clip_id], frame.source_ms, token)
            except (OSError, ValueError, KeyError, IndexError, av.FFmpegError):
                image = None
            if image is None:
                continue
            if reader is not None and checked < 8:
                try:
                    checked += 1
                    eyes[frame.at_ms] = reader(image, token)
                except (CancelledError, InterruptedError):
                    raise
                except (OSError, RuntimeError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                    reader = None
            if eyes.get(frame.at_ms) is True:
                continue
            stream = io.BytesIO()
            image.save(stream, format="JPEG", quality=86)
            previews[frame.at_ms] = stream.getvalue()
            break
    return eyes, previews
