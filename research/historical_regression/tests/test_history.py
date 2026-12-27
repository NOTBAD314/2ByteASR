"""歷史工具自己的測試：四個小版本，錯誤在第三版引入。"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "history"), str(ROOT / "impact"), str(ROOT / "replay")]
import szz  # noqa: E402

CUT = "def cut(rows, end):\n    {}\n    return rows\n"
VERSIONS = {"1": CUT.format("rows = rows[:end]"), "2": CUT.format("rows = rows[:end]  # note"), "3": CUT.format("rows = rows[:end + 1]"),
            "4": CUT.format("rows = rows[:end + 1]").replace("return rows", "rows = list(rows)\n    return rows")}


@pytest.fixture
def history(tmp_path, monkeypatch):
    where = tmp_path / "repo"
    (where / "twobyteasr").mkdir(parents=True)

    def git(*args):
        return subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    rows = []
    for version, text in VERSIONS.items():
        (where / "twobyteasr/clips.py").write_text(text, "utf-8", newline="")
        git("add", "-A")
        git("commit", "-qm", version)
        rows.append({"version": version, "commit": git("rev-parse", "HEAD")})
    monkeypatch.setattr(szz.replay, "releases", lambda: rows)
    return szz.History(where)


def test_the_line_a_fix_takes_away_leads_to_its_first_version(history):
    old = history.text("4", "twobyteasr/clips.py", "cut")
    found = history.trace(4, "twobyteasr/clips.py", "cut", old, [line.replace("end + 1", "end") for line in old])
    assert found["introduced"] == "3" and found["basis"] == "被改掉的敘述"


def test_a_patch_that_is_not_applied_can_be_traced(history, tmp_path):
    patch = tmp_path / "fix.patch"
    patch.write_text("--- a/twobyteasr/clips.py\n+++ b/twobyteasr/clips.py\n@@ -1,4 +1,4 @@\n def cut(rows, end):\n-    rows = rows[:end + 1]\n"
                     "+    rows = rows[:end]\n     rows = list(rows)\n     return rows\n", "utf-8", newline="")
    assert [(r["function"], r["introduced"]) for r in history.of_patch(str(patch))] == [("cut", "3")]
