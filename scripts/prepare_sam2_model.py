"""Download the SAM 2.1 weights Studio's object masks use, into the model folder.

Run by the app (``twobyteasr.studio.sam2_setup``) with the model runtime's Python when the user
asks for it; the file is never part of an install or an update. One file, checked against a
pinned size and SHA-256 whichever address it came from; an interrupted download continues
from ``<name>.part`` on the next run.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from twobyteasr.media import sam2_engine as sam


def _digest(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def verified(path, light=False):
    return path.is_file() and path.stat().st_size == (sam.EFFICIENT_SIZE if light else sam.MODEL_SIZE) and _digest(path) == (sam.EFFICIENT_SHA256 if light else sam.MODEL_SHA256)


def _download(url, part, size):
    import requests
    done = part.stat().st_size if part.is_file() else 0
    if done >= size:
        return
    headers = {'Accept-Encoding': 'identity'}
    if done:
        headers['Range'] = f'bytes={done}-'
    with requests.get(url, headers=headers, stream=True, timeout=(20, 60)) as reply:
        reply.raise_for_status()
        if not reply.url.startswith('https://'):
            raise ValueError('unencrypted response')
        if done and reply.status_code != 206:      # the server sent the whole file again
            done = 0
        with open(part, 'ab' if done else 'wb') as output:
            for block in reply.iter_content(1024 * 1024):
                done += len(block)
                if done > size:
                    raise ValueError('longer than the published file')
                output.write(block)
                print(f'progress {done} {size}', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--target', default='', help='where the weights go (default: the model folder)')
    parser.add_argument('--offline-file', default='', help='use this already downloaded file instead of the network')
    parser.add_argument('--efficient', action='store_true', help='download the optional EfficientTAM-S 512 tracker')
    arguments = parser.parse_args()
    light = arguments.efficient
    name = 'EfficientTAM-S' if light else 'SAM 2.1'
    size = sam.EFFICIENT_SIZE if light else sam.MODEL_SIZE
    target = Path(arguments.target) if arguments.target else (sam.efficient_model_path() if light else sam.model_path())
    if verified(target, light):
        print('ready', flush=True)
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + '.part')
    if arguments.offline_file:
        if not verified(Path(arguments.offline_file), light):
            print(f'The offline file does not match the published {name} weights.', file=sys.stderr)
            return 2
        import shutil
        shutil.copyfile(arguments.offline_file, part)
    else:
        failures = []
        for url in (sam.EFFICIENT_URLS if light else sam.MODEL_URLS):
            host = url.split('/')[2]
            try:
                print(f'source {host}', flush=True)
                _download(url, part, size)
                if not verified(part,light):
                    part.unlink(missing_ok=True)
                    raise ValueError('digest mismatch')
                break
            except Exception as error:
                failures.append(f'{host}: {type(error).__name__}')
        else:
            print(f'Could not download {name}: ' + '; '.join(failures), file=sys.stderr)
            return 1
    if not verified(part, light):
        part.unlink(missing_ok=True)
        print(f'The downloaded file does not match the published {name} weights.', file=sys.stderr)
        return 3
    os.replace(part, target)
    print('ready', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
