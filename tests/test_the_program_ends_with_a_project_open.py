"""關閉程式時還開著工程：最後的清理就地做完，程式要會結束，不能卡著等一個再也不會啟動的執行緒。"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = """
import sys
from pathlib import Path
from twobyteasr.projects import request_log


class Open:
    def __init__(self):
        self.run, self.out = request_log.run, Path(sys.argv[1])
        self.run(lambda: None)

    def __del__(self):
        self.run(lambda: self.out.write_bytes(b'tidied'))


kept = Open()
sys.modules['kept until the very end'] = kept
"""


def test_the_program_ends_and_the_last_work_is_done(tmp_path):
    (tmp_path / "end.py").write_text(SCRIPT, "utf8")
    subprocess.run([sys.executable, str(tmp_path / "end.py"), str(tmp_path / "done.txt")], cwd=ROOT, timeout=20, check=True,
                   env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert (tmp_path / "done.txt").read_text("utf8") == "tidied"
