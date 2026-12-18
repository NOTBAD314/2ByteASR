"""Download the HTDemucs model into this profile from inside the app, for people without Vocal Studio."""
from __future__ import annotations

import os
import urllib.request

from . import vocal_enhancement as tool
from ..runtime_paths import get_runtime_paths

# The weights are MIT, like facebook/htdemucs they were converted from. Both hosts serve the same pinned revision;
# what counts is the SHA-256 in ``vocal_enhancement``.
_FILES = 'cstr/htdemucs-GGUF/resolve/e24b8c69380f69b5ad96d8fa5d0e01b1aa2867db/'
SOURCES = (dict(label='Hugging Face', url='https://huggingface.co/' + _FILES, official=True),
           dict(label='hf-mirror', url='https://hf-mirror.com/' + _FILES, official=False))
SIZE = 84_329_376


def offered():
    """Whether the app can separate here once the model is downloaded."""
    return os.name == 'nt' and not tool.assets_present()


class _Redirects(urllib.request.HTTPRedirectHandler):
    def http_error_308(self, request, reply, _code, message, headers):      # hf-mirror answers so; Python 3.10 gives up on it
        return self.http_error_301(request, reply, 301, message, headers)


def _open(request, timeout):
    opener = urllib.request.build_opener(_Redirects)
    return opener.open(request, timeout=min(timeout, 10))                   # a silent host must not hold a cancel up


def fetch(control, report):
    """Download what is missing and check it. ``report(phase, bytes, source)`` is called about once a second.

    A stopped download keeps what it has and goes on from there next time.
    """
    from ..repository_download import preparation_lock
    from ..system.runtime_package_download import WheelDownload, rank_sources
    models = get_runtime_paths().model_root

    def heard(download, phase, done, _speed):
        if phase == 'download':
            control.check()
        report(phase, done, download.sources[download.reading]['label'])
    with preparation_lock(models / '.studio-audio-prepare.lock', timeout=0):
        control.check()
        if not tool.tool_present():             # a source checkout; the packaged app carries the tool
            from ..local_models.haas_runtime import prepare
            report('tool', 0, 'GitHub')
            prepare('cpu')
        sources, _measured = rank_sources(list(SOURCES), tool._MODEL_NAME, opener=_open)
        control.check()
        WheelDownload(models / 'HTDemucs', tool._MODEL_NAME, [tool._MODEL_SHA256], sources, family='HTDemucs',
                      reporter=heard, quiet=True, opener=_open).fetch()
