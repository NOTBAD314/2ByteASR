"""Read-only Studio diagnostics. No media paths, labels, project text, loading DLLs or starting workers."""
from __future__ import annotations

import os
from pathlib import Path
import sys


# An accepted operation has exactly one route. A command class can have several,
# depending on the project, macro, locks and whether the proposal is representable.
ROUTES = {
    'native': 'studio_native',
    'delta': 'studio_edit from field_projection.proposal',
    'rehearsal': 'studio_edit after rehearsal.rehearse or one_step',
    'staged': 'redo on the live project before studio_edit or apply_listen_decision',
    'checkout': 'studio_checkout',
}


def record_write(session, route):
    """Called on the writer owner thread only, after acceptance. Keep no command references."""
    state = getattr(session, '__dict__', None)
    if state is None:
        return
    if '_accepted_writes' not in state:
        state['_accepted_writes'] = dict.fromkeys(ROUTES, 0)
    state['_accepted_writes'][route] += 1


def _file(path):
    try:
        return bool(path) and Path(path).is_absolute() and Path(path).is_file()
    except (ValueError, OSError):
        return False


def page_usage(page, *, project=None):
    """Copy owner-thread counters and booleans, deferring all file probes to capabilities()."""
    from ..projects.unified_document import attached
    project = getattr(page, 'project', None) if project is None else project
    session = attached(project) if project is not None else None
    client = getattr(session, 'client', None)
    live = bool(client is not None and not session.broken and not client.lost) if project is not None else None
    timeline = getattr(page, 'timeline', None)
    lanes = getattr(timeline, '_native_lanes', None)
    index_link = getattr(getattr(timeline, '_thumbnails', None), 'index_link', None)
    proxy = getattr(getattr(page, 'proxy_preview', None), 'engine', None)
    counts = getattr(session, '_accepted_writes', None) or {}
    return dict(writer=live,
                timeline=bool(getattr(timeline, '_native_caption', None) or
                              (lanes and any(lane.index for lane in lanes[2].values())))
                if timeline is not None else None,
                proxy=bool(proxy and not proxy.stop and proxy.mode != 'off') if page is not None else None,
                media_index=bool(index_link and not index_link.closed) if timeline is not None else None,
                accepted={key: counts.get(key, 0) for key in ROUTES})


def capabilities(page=None, *, project=None, job=None, usage=None):
    """JSON ready. A file present on disk is never evidence that a module handled an operation.

    Pass the open page and/or a particular render job for runtime evidence. None means
    that no such observation is available. Do not open a project just to build this report.
    """
    from ..exports.smart_render import worker_path
    from ..playback import gpu_engine
    from ..studio.document_client import executable
    from ..system.studio_mode import daily

    env = os.environ
    usage = usage if usage is not None else page_usage(page, project=project)
    counts = usage.get('accepted')
    accepted = dict.fromkeys(ROUTES, 0)
    if isinstance(counts, dict):
        for key in ROUTES:
            value = counts.get(key)
            if type(value) is int and 0 <= value < 2**63:
                accepted[key] = value

    def observed(key):
        value = usage.get(key)
        return value if type(value) is bool else None

    live = observed('writer')
    route = (getattr(job, 'export_context', None) or {}).get('studio_route') or {}
    # status() would read settings and query the adapter. Observe the loaded module only.
    gpu_state = vars(gpu_engine)
    forced, software = gpu_engine._environment_choice()
    base = Path(__file__).resolve().parents[2]
    render = worker_path()
    media = Path(env.get('CARGO_TARGET_DIR') or base / 'native/media_index/target') / 'release/tubai_media.exe'
    dll = env.get('TWOBYTE_TIMELINE_DLL')
    unified = env.get('TWOBYTE_UNIFIED_STUDIO') == '1'
    try:
        writer = _file(executable())
    except ValueError:
        writer = False

    modules = {
        'rust-document': dict(role='project_writer', enabled=unified, present=writer, bound=live),
        'rust-render': dict(role='compatible_exports', present=_file(render),
                            enabled=env.get('TWOBYTE_DISABLE_RUST_RENDER') != '1',
                            selected=route.get('engine') == 'rust' if route else None),
        'rust-subtitles': dict(role='search', linked_into='rust-document', writer_bound=live),
        'rust-timeline': dict(role='intervals_and_private_geometry', enabled=bool(dll), present=_file(dll),
                              edits=bool(dll) and env.get('TWOBYTE_TIMELINE_EDITS') != '0',
                              shadow=env.get('TWOBYTE_TIMELINE_SHADOW') == '1',
                              bound=observed('timeline')),
        'rust-proxy': dict(role='preview', enabled=bool(env.get('TUBAI_PROXY_EXE') and env.get('TUBAI_PROXY_CACHE')),
                           present=_file(env.get('TUBAI_PROXY_EXE')),
                           bound=observed('proxy')),
        'rust-cut-plan': dict(role='standalone_library', enabled=False, bound=False),
        'native/media_index': dict(role='thumbnails_and_waveform', present=_file(media),
                                   enabled=env.get('TWOBYTE_MEDIA_INDEX') == '1' and os.name == 'nt'
                                   and not getattr(sys, 'frozen', False),
                                   bound=observed('media_index')),
        'native/twobyte_engine': dict(role='compositor', configured=_file(env.get('TWOBYTEASR_GPU_ENGINE')),
                                       choice=forced or gpu_state.get('_configured'), software=software,
                                       loaded=gpu_state.get('_module') is not None,
                                       engine=gpu_state.get('_engine') is not None, disabled=bool(gpu_state.get('_disabled'))),
    }
    return dict(schema=1, daily=daily(), modules=modules, routes=dict(ROUTES),
                accepted=accepted)
