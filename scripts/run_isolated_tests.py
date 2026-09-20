"""Run focused Qt tests without touching native Windows QSettings."""
import os
import sys
from pathlib import Path

def main():
    import uuid
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root))
    folder=root/'tmp'/'single-track-cut-range-frame'/'test-settings'/uuid.uuid4().hex
    folder.mkdir(parents=True)
    os.environ.update(QT_QPA_PLATFORM='offscreen',LOCALAPPDATA=str(folder/'local'),APPDATA=str(folder/'roaming'))
    from PySide6 import QtCore
    original=QtCore.QSettings
    class IsolatedSettings(original):
        def __init__(self,*args,**kwargs):
            if len(args)>=2 and isinstance(args[1],original.Format):
                super().__init__(*args,**kwargs)
            else:super().__init__(str(folder/'qt.ini'),original.IniFormat)
    QtCore.QSettings=IsolatedSettings
    import pytest
    return pytest.main(sys.argv[1:])


if __name__=='__main__':raise SystemExit(main())
