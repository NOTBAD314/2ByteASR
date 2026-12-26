"""重播工具自己的測試：小倉庫、三個版本、一個可移植反例。"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "replay"))
import replay  # noqa: E402


@pytest.fixture
def repo(tmp_path):
    where = tmp_path / "repo"
    (where / "twobyteasr").mkdir(parents=True)
    git = lambda *a: subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
                                    check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    (where / "twobyteasr" / "__init__.py").write_text("")
    commits = []
    for body in ("return 1", "return 2", "return 1"):
        (where / "twobyteasr" / "value.py").write_text(f"def value():\n    {body}\n# {len(commits)}\n")
        git("add", ".")
        git("commit", "-qm", "x")
        commits.append(git("rev-parse", "HEAD"))
    return where, commits


def run(where, commits, case, out, *more):
    replay.main(["--repo", str(where), "--versions", ",".join(commits), "--cases", str(case), "--out", str(out), "--jobs", "1", *more])
    rows = [json.loads(line) for line in out.read_text("utf-8").splitlines()]
    return {row["commit"]: next(iter(row["cases"].values()))[0] for row in rows}


def test_a_case_shows_when_a_repair_was_lost(repo, tmp_path):
    where, commits = repo
    case = tmp_path / "case_value.py"
    case.write_text("from twobyteasr.value import value\n\ndef test_value():\n    assert value() == 2\n")
    assert list(run(where, commits, case, tmp_path / "out.jsonl").values()) == ["failed", "passed", "failed"]


def test_a_stored_result_is_not_reused_for_another_case_text(repo, tmp_path):
    where, commits = repo
    case, out = tmp_path / "case_value.py", tmp_path / "out.jsonl"
    case.write_text("from twobyteasr.value import value\n\ndef test_value():\n    assert value() == 2\n")
    run(where, commits[:1], case, out)
    case.write_text("from twobyteasr.value import value\n\ndef test_value():\n    assert value() == 1\n")
    assert run(where, commits[:1], case, out)[commits[0]] == "passed"
    assert len(out.read_text("utf-8").splitlines()) == 2


def test_what_ran_is_kept_even_when_the_process_dies(tmp_path, monkeypatch):
    """相對路徑的倉庫、突然結束的行程，都要留下執行過的函式。"""
    (tmp_path / "tree/twobyteasr").mkdir(parents=True)
    (tmp_path / "out").mkdir()
    (tmp_path / "tree/twobyteasr/work.py").write_text("def busy():\n    return 1\n\n\ndef idle():\n    return 2\n", "utf-8")
    code = "import os, time\nfrom twobyteasr.work import busy\nbusy()\ntime.sleep(1.6)\nos._exit(3)\n"
    env = dict(os.environ, HRM_COV_OUT=str(tmp_path / "out"), HRM_COV_ROOT="tree",
               PYTHONPATH=os.pathsep.join([str(ROOT / "replay/trace"), str(tmp_path / "tree")]))
    assert subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env).returncode == 3
    seen = "\n".join(p.read_text("utf-8") for p in (tmp_path / "out").glob("*.tsv"))
    assert "twobyteasr/work.py\t1\tbusy" in seen and "idle" not in seen
