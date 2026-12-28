"""被測程式用 subprocess / multiprocessing 開的 Python 也要帶著同一個變異。

只有變異測試平台把這個資料夾放進 PYTHONPATH 時才會載入；沒有變異規格時什麼都不做。
"""
import os
import sys

if os.environ.get("TWOBYTEASR_MUTANT_SPEC"):
    _here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, _here)
    try:
        import inject as _inject
    finally:
        sys.path.remove(_here)
    _inject.install_from_environment()
