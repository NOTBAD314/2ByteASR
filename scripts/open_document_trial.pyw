"""Local Windows source trial. Every launch starts from a fresh S6 copy."""
import os
from pathlib import Path
import shutil
import sys
import uuid


def main():
    tree = Path(__file__).resolve().parents[1]
    root = tree.parents[1]
    package = root / 'artifacts/rust-document-stage4'
    folder = package / 'trials' / uuid.uuid4().hex[:12]
    folder.mkdir(parents=True)
    os.environ.pop('TWOBYTEASR_TEST_ROOT', None)
    os.environ.update(TWOBYTE_DOCUMENT_EXE=str(package / 'twobyte-document.exe'),
                      TWOBYTEASR_MPV=str(root / 'tools/mpv/mpv.exe'),
                      TWOBYTE_RENDER_WORKER=str(root / 'artifacts/rust-core-next-1224/twobyte-render-worker.exe'),
                      APPDATA=str(folder / 'roaming'), LOCALAPPDATA=str(folder / 'local'),
                      **{'2BYTEASR_USER_DATA_ROOT': str(folder / 'profile')})
    copy = folder / 'S6.2byteproj'
    shutil.copyfile(package / 'S6-未編輯遷移副本.2byteproj', copy)
    sys.path.insert(0, str(tree))
    from twobyteasr.studio.document_client import main as document_main
    return document_main([str(copy)])


if __name__ == '__main__':
    raise SystemExit(main())
