"""Download the LaMa model that erases the original on-screen words, into the model folder.

Run by the app (``twobyteasr.recognition.lama_inpaint.download``) with the RapidOCR runtime's
Python when the user asks for it (2026-12-09); the file is never part of an install or an update.
One file (``--model``: ``lama``, or ``manga`` for the anime one the puppet layers use, 2026-12-13), checked against a
pinned size and SHA-256 whichever address it came from; an
interrupted download continues from ``<name>.part`` on the next run. Prints ``source <host>``,
``progress <done> <total>`` and finally ``ready``.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from twobyteasr.recognition import lama_inpaint as lama  # noqa: E402 - standard library only at import


def _digest(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def verified(path, kind='lama'):
    model = lama.MODELS[kind]
    return path.is_file() and path.stat().st_size == model['size'] and _digest(path) == model['sha256']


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
    parser.add_argument('--target', default='', help='where the model goes (default: the model folder)')
    parser.add_argument('--offline-file', default='', help='use this already downloaded file instead of the network')
    parser.add_argument('--model', default='lama', choices=sorted(lama.MODELS))
    arguments = parser.parse_args()
    kind = arguments.model
    target = Path(arguments.target) if arguments.target else lama.model_path(kind)
    if verified(target, kind):
        print('ready', flush=True)
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + '.part')
    if arguments.offline_file:
        if not verified(Path(arguments.offline_file), kind):
            print('The offline file does not match the published LaMa model.', file=sys.stderr)
            return 2
        import shutil
        shutil.copyfile(arguments.offline_file, part)
    else:
        failures = []
        for url in lama.MODELS[kind]['urls']:
            host = url.split('/')[2]
            try:
                print(f'source {host}', flush=True)
                _download(url, part, lama.MODELS[kind]['size'])
                if not verified(part, kind):
                    part.unlink(missing_ok=True)
                    raise ValueError('digest mismatch')
                break
            except Exception as error:  # noqa: BLE001 - try the next address
                failures.append(f'{host}: {type(error).__name__}')
        else:
            print('Could not download LaMa: ' + '; '.join(failures), file=sys.stderr)
            return 1
    if not verified(part, kind):
        part.unlink(missing_ok=True)
        print('The downloaded file does not match the published LaMa model.', file=sys.stderr)
        return 3
    os.replace(part, target)
    print('ready', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
