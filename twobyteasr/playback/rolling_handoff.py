"""Fence an already bound mpv input at an independently decodable transport PTS."""
from dataclasses import asdict, replace
from threading import Thread
from time import monotonic, sleep

from .rolling_prefetch import Graph, Schedule


def graph_for(project, plan, spec):
    # Coalesced contiguous clips may come from distinct asset IDs referencing
    # the same path. Carry that boundary into the decoder's media identity.
    clips = []
    for track, index, _ in getattr(plan, "tracks", ()):
        if track.id == spec.track_id:
            clips = sorted((clip for _, clip, _ in index.rows), key=lambda clip:clip.timeline_in_ms)
            break
    runs = []
    assets = []
    point = 0
    ci = 0
    for run in spec.runs:
        end = point+run.end_ms-run.start_ms
        offset = run.start_ms-point
        while point < end:
            while ci < len(clips) and clips[ci].timeline_out_ms <= point:
                ci += 1
            clip = clips[ci] if ci < len(clips) else None
            stop = min(end, clip.timeline_out_ms) if clip is not None else end
            if stop <= point:
                raise ValueError("invalid preview asset range")
            asset = clip.asset_id if clip is not None else run.path
            part = replace(run, start_ms=offset+point, end_ms=offset+stop)
            if (runs and assets[-1] == asset and runs[-1].path == part.path and runs[-1].end_ms == part.start_ms
                    and (runs[-1].audio_stream, runs[-1].gain_db) == (part.audio_stream, part.gain_db)):
                runs[-1] = replace(runs[-1], end_ms=part.end_ms)
            else:
                runs.append(part)
                assets.append(asset)
            point = stop
    return Graph(str(getattr(project, "project_id", "") or plan.project_identity), plan.revision,
                 replace(spec, runs=tuple(runs)), tuple(assets))


def payload(graph):
    return dict(**asdict(graph.spec), project_id=graph.project, revision=graph.revision, assets=graph.assets)


def seek_cached(controller, message, fps, alive, publish):
    """A seek in the existing demuxer cache flushes already-decoded old media.
    On missing cache/picture evidence the caller keeps the transport paused.
    """
    serial = message["serial"]
    target = message["transport_sample"]/48000
    def data(*args):
        result = controller._send(list(args), timeout=.35)
        return result.get("data") if isinstance(result, dict) and ("error" in result or "data" in result) else result
    def run():
        try:
            end = monotonic()+1.25
            while alive() and monotonic() < end:
                state = data("get_property", "demuxer-cache-state") or {}
                if any(r["start"]-.001 <= target <= r["end"]+.001 for r in state.get("seekable-ranges", ())):
                    break
                sleep(.004)
            else:
                if alive():
                    raise RuntimeError(f"new revision {target:.4f} outside player cache {state.get('seekable-ranges')} end={state.get('cache-end')}")
                return
            if not alive():
                return
            data("set_property", "file-local-options/sub-delay", (message["transport_sample"]-message["project_sample"])/48000)
            data("seek", target, "absolute+exact")
            while alive() and monotonic() < end:
                seeking = data("get_property", "seeking")
                frame = data("get_property", "video-frame-info")
                pts = data("get_property", "time-pos")
                at_target = frame and pts is not None and target-.001 <= float(pts) < target+1/fps-.001
                if at_target and (not seeking or _picture_matches(data, message.get("signature"))):
                    publish({"status":"presentable", "serial":serial, **{k:message[k] for k in ("project_sample", "transport_sample")}})
                    return
                sleep(.003)
            if alive():
                raise RuntimeError(f"picture deadline: target={target:.4f} observed={pts} seeking={seeking} frame={bool(frame)}")
        except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
            if alive():
                publish({"status":"hold", "serial":serial, "reason":str(exc)})
    Thread(target=run, daemon=True, name="rolling-player-fence").start()

def _picture_matches(call, expected):
    if not expected:
        return False
    from pathlib import Path
    from tempfile import TemporaryDirectory
    import numpy as np
    from PIL import Image
    with TemporaryDirectory(prefix="rolling-picture-") as folder:
        path = Path(folder)/"frame.png"
        call("screenshot-to-file", str(path), "video")
        if not path.exists():
            return False
        with Image.open(path) as image:
            view = image.convert("RGB").crop((0, image.height//8, image.width, image.height)).resize((32, 18), Image.Resampling.BOX)
        difference = np.abs(np.frombuffer(view.tobytes(), np.uint8).astype(np.int16)-
                          np.frombuffer(bytes.fromhex(expected), np.uint8))
        return float(difference.mean()) < 2 and int(difference.max()) <= 8
