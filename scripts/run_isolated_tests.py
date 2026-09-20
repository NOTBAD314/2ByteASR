"""Run focused Qt tests without touching native Windows QSettings."""
import os
import sys
from pathlib import Path

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
folder=root/'tmp'/'single-track-cut-range-frame'/'test-settings'
folder.mkdir(parents=True,exist_ok=True)
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['LOCALAPPDATA']=str(folder/'local')
os.environ['APPDATA']=str(folder/'roaming')
from PySide6.QtCore import QSettings
QSettings.setDefaultFormat(QSettings.IniFormat)
QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(folder/'qt'))
QSettings.setPath(QSettings.IniFormat,QSettings.SystemScope,str(folder/'qt-system'))
import pytest
raise SystemExit(pytest.main(sys.argv[1:]))
