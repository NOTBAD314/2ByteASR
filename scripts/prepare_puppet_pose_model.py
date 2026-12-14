"""Download DWPose, which finds a drawn character's joints, into the model folder.

The app does the same when the user asks for it (``twobyteasr.puppet.ai_pose.install``); the file is never part of an
install or an update. One file, checked against a pinned size and SHA-256 whichever address it came from; an
interrupted download goes on where it stopped. Prints ``progress <percent>`` and finally ``ready``.

usage: python -X utf8 scripts/prepare_puppet_pose_model.py [--target FILE] [--offline-file FILE]
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from twobyteasr.puppet import ai_pose  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--target', default='', help='where the model goes (default: the model folder)')
    parser.add_argument('--offline-file', default='', help='use this already downloaded file instead of the network')
    arguments = parser.parse_args()
    target = Path(arguments.target) if arguments.target else ai_pose.model_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    if arguments.offline_file:
        if not ai_pose._verified(Path(arguments.offline_file)):
            print('The offline file does not match the published DWPose model.', file=sys.stderr)
            return 2
        part = target.with_name(target.name+'.part')
        shutil.copyfile(arguments.offline_file, part)
        os.replace(part, target)
    else:
        print(f'{ai_pose.MODEL_NAME}, {ai_pose.SOURCE}, {ai_pose.MODEL_SIZE} bytes, {ai_pose.LICENSE}', flush=True)
        told = [-1]

        def progress(share, _words):
            if share is not None and int(share*100) != told[0]:
                told[0] = int(share*100)
                print(f'progress {told[0]}', flush=True)
        try:
            ai_pose.fetch_model(target, progress)
        except ai_pose.PoseUnavailable as error:
            print(error, file=sys.stderr)
            return 1
    print('ready', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
