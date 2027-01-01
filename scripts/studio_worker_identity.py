"""Pin only the two executable workers built for this daily. No project is opened."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

ROLES = {'twobyte-document.exe': 'document', 'twobyte-render-worker.exe': 'render'}
TEMPO = ('tb_tempo.dll', 'tb_tempo.json')
TEMPO_SOURCE = 'native/tb_tempo/src/lib.rs'


CANVAS = 'tb_timeline_canvas.cp310-win_amd64.pyd'
EXTRA = ('libtwobyte_cut_plan.rlib', 'tubai-proxy.exe', 'twobyte_timeline.dll', CANVAS, 'tb_playback.pyd',
         'tb_caption_fx.pyd', 'tb_media_runtime.dll', 'tb_hevc_worker.exe', 'tb_media_export.exe')


def bundled(name):
    if name == CANVAS:
        return 'native/tb_timeline_canvas/artifacts/' + name
    if name == 'tb_caption_fx.pyd':
        return name
    return 'native/tb_tempo/artifacts/' + name if name in TEMPO else 'native/' + name


SEARCH = 'subsearch.exe'
SEARCH_SOURCES = (
    'native/subtitle_search/.cargo/config.toml',
    'native/subtitle_search/Cargo.lock',
    'native/subtitle_search/Cargo.toml',
    'native/subtitle_search/crates/ss-bench/Cargo.toml',
    'native/subtitle_search/crates/ss-bench/src/backends.rs',
    'native/subtitle_search/crates/ss-bench/src/corpus.rs',
    'native/subtitle_search/crates/ss-bench/src/engine.rs',
    'native/subtitle_search/crates/ss-bench/src/main.rs',
    'native/subtitle_search/crates/ss-cli/Cargo.toml',
    'native/subtitle_search/crates/ss-cli/src/main.rs',
    'native/subtitle_search/crates/ss-cli/src/service.rs',
    'native/subtitle_search/crates/ss-cli/src/show.rs',
    'native/subtitle_search/crates/ss-cli/tests/cli.rs',
    'native/subtitle_search/crates/ss-core/Cargo.toml',
    'native/subtitle_search/crates/ss-core/data/everyday.txt',
    'native/subtitle_search/crates/ss-core/data/fold.txt',
    'native/subtitle_search/crates/ss-core/data/pinyin.txt',
    'native/subtitle_search/crates/ss-core/src/engine.rs',
    'native/subtitle_search/crates/ss-core/src/exec.rs',
    'native/subtitle_search/crates/ss-core/src/find.rs',
    'native/subtitle_search/crates/ss-core/src/fold.rs',
    'native/subtitle_search/crates/ss-core/src/index.rs',
    'native/subtitle_search/crates/ss-core/src/lib.rs',
    'native/subtitle_search/crates/ss-core/src/nl.rs',
    'native/subtitle_search/crates/ss-core/src/number.rs',
    'native/subtitle_search/crates/ss-core/src/pattern.rs',
    'native/subtitle_search/crates/ss-core/src/pinyin.rs',
    'native/subtitle_search/crates/ss-core/src/postings.rs',
    'native/subtitle_search/crates/ss-core/src/query.rs',
    'native/subtitle_search/crates/ss-core/src/replace.rs',
    'native/subtitle_search/crates/ss-core/src/service.rs',
    'native/subtitle_search/crates/ss-core/src/store.rs',
    'native/subtitle_search/crates/ss-core/src/terms.rs',
    'native/subtitle_search/crates/ss-core/tests/model.rs',
    'native/subtitle_search/crates/ss-core/tests/replace.rs',
    'native/subtitle_search/crates/ss-core/tests/versions.rs',
    'native/subtitle_search/crates/ss-files/Cargo.toml',
    'native/subtitle_search/crates/ss-files/src/glossary.rs',
    'native/subtitle_search/crates/ss-files/src/lib.rs',
    'native/subtitle_search/crates/ss-files/src/project.rs',
    'native/subtitle_search/crates/ss-files/src/subtitles.rs',
    'native/subtitle_search/crates/ss-files/tests/scenarios.rs',
    'native/subtitle_search/crates/ss-wasm/Cargo.toml',
    'native/subtitle_search/crates/ss-wasm/src/lib.rs',
)
NATIVE = frozenset((*ROLES, SEARCH, *EXTRA, *TEMPO, 'twobyte_gpu.cp310-win_amd64.pyd', 'tubai_core.dll', 'tubai_core.json'))


def inspect(folder: Path, commit: str, tree: str):
    if any(not re.fullmatch('[0-9a-f]{40}', x) for x in (commit,tree)):
        raise ValueError('Invalid frozen source identity')
    rows = {}
    for name, role in ROLES.items():
        file = folder / name
        if not file.is_file() or file.resolve() != file:
            raise ValueError('Missing or redirected worker: '+name)
        answer = subprocess.run([file,'--studio-build-info'], stdin=subprocess.DEVNULL,
                                capture_output=True, check=True, timeout=15, cwd=folder,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        data = json.loads(answer.stdout)
        if (data.get('role') != role or not data.get('version')
                or data.get('commit') != commit or data.get('tree') != tree):
            raise ValueError('Stale or foreign worker: '+name)
        rows[name] = data
    return rows


def verify_roles(names, workers):
    if set(names) != NATIVE or set(workers) != set(ROLES):
        raise ValueError('Unexpected daily native inventory')
