"""Isolated source Home phase benchmark. Run twice in fresh processes per revision."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def measure():
    from twobyteasr.test_isolation import install, install_pytest_network_guard
    install()
    install_pytest_network_guard()
    start = time.perf_counter()
    from twobyteasr.app import ui
    imported = time.perf_counter()
    requests_imported = 'requests' in sys.modules
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    from quick_start import PIPELINE_BUILD_ID
    from twobyteasr.app.recognition_entry import RecognitionEntry
    root = Path(__file__).resolve().parents[1]
    entry = RecognitionEntry(root, str(root / 'quick_start.py'), PIPELINE_BUILD_ID)
    from twobyteasr.design.icon_fonts import install as install_fonts
    install_fonts()
    from twobyteasr.runtime_paths import single_scan
    prepared = time.perf_counter()
    with single_scan():
        window = ui.MainWindow([], entry.legacy, entry.pipeline, None)
    built = time.perf_counter()
    window.show()
    app.processEvents()
    print(json.dumps(dict(import_ms=round((imported-start)*1000),
                          preparation_ms=round((prepared-imported)*1000),
                          window_ms=round((built-prepared)*1000),
                          show_ms=round((time.perf_counter()-built)*1000),
                          requests_imported=requests_imported, requests_after_show='requests' in sys.modules,
                          visible=window.isVisible(), platform=app.platformName())), flush=True)
    window.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"] and os.environ.get("TWOBYTEASR_TEST_ROOT"):
        measure()
    else:
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(Path(directory) / "tmp" / "home"),
                       PYTHONPYCACHEPREFIX=str(Path(directory) / "bytecode"))
            for _ in range(2):
                subprocess.run([sys.executable, "-X", "utf8", __file__, "--measure"],
                               env=env, timeout=45, check=True)
