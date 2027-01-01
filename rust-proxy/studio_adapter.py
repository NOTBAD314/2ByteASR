"""Opt-in sidecar prototype. Call on a background decoder thread, never the UI."""
import json
from pathlib import Path
import subprocess
import tempfile
import av


def worker(exe, **job):
    result = subprocess.run([exe], input=json.dumps(job).encode(), capture_output=True,
                            timeout=95, check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace'))
    return json.loads(result.stdout)


def save_links(sidecar, links):
    """Caller gives a dedicated .proxy-links.json next to an isolated project."""
    sidecar = Path(sidecar)
    if not sidecar.name.endswith('.proxy-links.json'):
        raise ValueError('dedicated sidecar required')
    with tempfile.NamedTemporaryFile(dir=sidecar.parent, delete=False) as f:
        f.write(json.dumps(dict(version=1, assets=links)).encode())
    Path(f.name).replace(sidecar)


def overlay(exe, cache, plan, media, sidecar):
    """Return a separate, revision-owned decode request. Leave plan intact."""
    links = json.loads(Path(sidecar).read_text(encoding='utf8'))
    if links['version'] != 1:
        raise ValueError('unknown links version')
    requests = {}
    for row in plan['video']:
        asset = row['asset']
        link = links['assets'].get(asset)
        if not link or not Path(media[asset]).samefile(link['source']):
            continue
        requests[row['id']] = worker(exe, op='preview', cache=str(cache),
                                     binding=link, row=row)
    return dict(at=plan['at'], revision=plan['revision'], requests=requests)


def picture(request):
    """None asks the existing player to retain the original. Never display a near miss."""
    if request['kind'] != 'proxy':
        return None
    try:
        with av.open(request['video']) as container:
            stream = container.streams.video[0]
            stream.thread_count = 2
            target = request['seek_us']
            container.seek(target, stream=stream)
            for frame in container.decode(stream):
                if frame.pts >= target:
                    return frame if frame.pts == target else None
    except (OSError, av.error.FFmpegError):
        pass
    return None  # End of stream before the requested frame.
