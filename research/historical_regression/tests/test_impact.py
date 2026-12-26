"""影響分析工具自己的測試：用一個很小的暫時 Git 倉庫，不需要產品環境。"""
import json
import lzma
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "impact"), str(ROOT / "replay")]
import impact  # noqa: E402
import static_index  # noqa: E402

FILES = {
    "twobyteasr/__init__.py": "",
    "twobyteasr/timeline/__init__.py": "",
    "twobyteasr/timeline/clips.py": "LIMIT = 64\n\ndef cut(rows):\n    return rows[:LIMIT]\n\ndef keep(rows):\n    return list(rows)\n",
    "twobyteasr/studio/__init__.py": "",
    "twobyteasr/studio/page.py": "from ..timeline import clips\nfrom ..timeline.clips import keep\n\nclass Page:\n    def press(self, rows):\n        return clips.cut(rows)\n\ndef hold(rows):\n    return keep(rows)\n",
    "twobyteasr/studio/far.py": "from .page import hold\n\ndef outer(rows):\n    return hold(rows)\n",
    "tests/test_clips.py": "from twobyteasr.timeline.clips import cut\n\ndef test_cut():\n    assert cut([1]) == [1]\n",
    "tests/test_unrelated.py": "def test_nothing():\n    pass\n",
}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    where = tmp_path / "repo"
    for name, text in FILES.items():
        write(where, name, text)
    git(where, "init", "-q")
    commit(where, "first")
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(impact, "DATA", tmp_path / "data")
    return where


def git(where, *args):
    subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


def commit(where, subject):
    git(where, "add", "-A")
    git(where, "commit", "-qm", subject)


def write(where, name, text):
    (where / name).parent.mkdir(parents=True, exist_ok=True)
    (where / name).write_text(text, "utf-8", newline="")


def edit(where, name, old, new):
    text = (where / name).read_text("utf-8")
    assert old in text
    write(where, name, text.replace(old, new))


def analyse(where, base="HEAD", head=None, budget=80):
    base = impact.git(str(where), "rev-parse", base).strip()
    return impact.Analysis(str(where), base, head, cache=str(where.parent / "index.json")).report(budget)


def selected(result):
    return [item["file"] for item in result["tests"]["run"]]


def test_comments_and_line_endings_are_not_changes(repo):
    text = (repo / "twobyteasr/timeline/clips.py").read_text("utf-8")
    write(repo, "twobyteasr/timeline/clips.py", ("# note\n" + text).replace("\n", "\r\n"))
    result = analyse(repo)
    assert result["functions"] == {} and result["formatting_only"] == ["twobyteasr/timeline/clips.py"]


def test_a_changed_function_reaches_its_callers_and_its_test(repo):
    edit(repo, "twobyteasr/timeline/clips.py", "return rows[:LIMIT]", "return rows[1:LIMIT]")
    result = analyse(repo)
    assert result["functions"] == {"twobyteasr/timeline/clips.py::cut": "修改"}
    assert set(result["features"]) == {"時間軸", "UI事件"}
    assert selected(result) == ["tests/test_clips.py"]


def test_an_indirect_dependency_two_calls_away_is_found(repo):
    edit(repo, "twobyteasr/timeline/clips.py", "return list(rows)", "return sorted(rows)")
    analysis = impact.Analysis(str(repo), impact.git(str(repo), "rev-parse", "HEAD").strip(), None, cache=str(repo.parent / "i.json"))
    assert analysis.reach()[("twobyteasr/studio/far.py", "outer")] == 2


def test_a_changed_constant_counts_for_the_functions_that_use_it(repo):
    edit(repo, "twobyteasr/timeline/clips.py", "LIMIT = 64", "LIMIT = 8")
    result = analyse(repo)
    assert result["constants"] == {"twobyteasr/timeline/clips.py": ["LIMIT"]}
    assert selected(result) == ["tests/test_clips.py"]


def test_an_import_of_a_module_that_is_gone_is_reported(repo):
    git(repo, "mv", "twobyteasr/timeline/clips.py", "twobyteasr/timeline/cuts.py")
    missing = {(item["file"], item["missing"]) for item in analyse(repo)["missing_imports"]}
    assert ("twobyteasr/studio/page.py", "twobyteasr.timeline.clips") in missing


def test_a_second_definition_that_hides_the_first_is_reported(repo):
    edit(repo, "twobyteasr/studio/page.py", "def hold(rows):", "def hold(rows):\n    return None\n\ndef hold(rows):")
    assert analyse(repo)["shadowed"] == ["twobyteasr/studio/page.py::hold"]


def test_going_back_to_an_older_text_is_reported(repo):
    """1.0 → 1.1 repaired cut(); the change now being checked writes the text of 1.0 again."""
    digest = lambda: static_index.scan("x.py", (repo / "twobyteasr/timeline/clips.py").read_text("utf-8"))["functions"]["cut"][2]
    old = digest()
    edit(repo, "twobyteasr/timeline/clips.py", "return rows[:LIMIT]", "return [r for r in rows[:LIMIT] if r]")
    repaired = digest()
    commit(repo, "repair")
    data = dict(versions=[["1.0", "a", "2020-01-01T00:00:00+08:00"], ["1.1", "b", "2020-02-01T00:00:00+08:00"]],
                functions={"twobyteasr/timeline/clips.py": {"cut": [[0, old], [1, repaired]]}})
    (repo.parent / "data" / "function_history.json.xz").write_bytes(lzma.compress(json.dumps(data).encode()))
    edit(repo, "twobyteasr/timeline/clips.py", "return [r for r in rows[:LIMIT] if r]", "return rows[:LIMIT]")
    row, = analyse(repo)["rollbacks"]
    assert (row["function"], row["same_as"], row["undoes"]) == ("cut", "1.0", ["1.1"])


def test_a_patch_is_read_without_touching_the_work_tree(repo, tmp_path, monkeypatch):
    monkeypatch.delenv("GIT_ALTERNATE_OBJECT_DIRECTORIES", raising=False)
    edit(repo, "twobyteasr/timeline/clips.py", "return list(rows)", "return tuple(rows)")
    (tmp_path / "a.patch").write_text(impact.git(str(repo), "diff"), "utf-8", newline="")
    git(repo, "checkout", "--", ".")
    base = impact.git(str(repo), "rev-parse", "HEAD").strip()
    tree = impact.tree_of_patch(str(repo), base, tmp_path / "a.patch")
    assert analyse(repo, head=tree)["functions"] == {"twobyteasr/timeline/clips.py::keep": "修改"}
    assert impact.git(str(repo), "status", "--porcelain") == ""


def test_measured_execution_selects_a_test_that_never_names_the_module(repo):
    coverage = dict(base="x", tests=["tests/test_unrelated.py"], seconds=[1], sizes=[1], known={},
                    functions={"twobyteasr/timeline/clips.py": {"keep": 0}}, sets=[[0]])
    (repo.parent / "data" / "coverage.json.xz").write_bytes(lzma.compress(json.dumps(coverage).encode()))
    edit(repo, "twobyteasr/timeline/clips.py", "return list(rows)", "return sorted(rows)")
    assert "tests/test_unrelated.py" in selected(analyse(repo))


def test_the_command_writes_a_list_that_pytest_can_read(repo, tmp_path, monkeypatch, capsys):
    edit(repo, "twobyteasr/timeline/clips.py", "return rows[:LIMIT]", "return rows[1:LIMIT]")
    monkeypatch.chdir(repo)
    assert impact.main(["--tests-out", str(tmp_path / "run.txt"), "--cache", str(tmp_path / "i.json"), "--fail-on-risk"]) == 0
    assert (tmp_path / "run.txt").read_text("utf-8").split() == ["tests/test_clips.py"]
    assert "時間軸" in capsys.readouterr().out


def test_a_new_package_does_not_drag_in_callers_that_only_share_a_name(repo):
    """新檔案裡的方法和別處同名時，沒有匯入它的舊程式不算受影響。"""
    write(repo, "twobyteasr/studio/shelf.py", "def show(box):\n    return box.answer()\n")
    write(repo, "tests/test_shelf.py", "from twobyteasr.studio.shelf import show\n\ndef test_show():\n    assert show\n")
    commit(repo, "shelf")
    write(repo, "twobyteasr/notes/__init__.py", "")
    write(repo, "twobyteasr/notes/store.py", "class Store:\n    def answer(self):\n        return 1\n")
    write(repo, "tests/test_store.py", "from twobyteasr.notes.store import Store\n\ndef test_answer():\n    assert Store().answer() == 1\n")
    result = analyse(repo)
    assert selected(result) == ["tests/test_store.py"]
    assert result["tests"]["uncovered"] == [] and result["tests"]["unknown"]
    write(repo, "twobyteasr/studio/page.py", FILES["twobyteasr/studio/page.py"].replace(
        "\nclass Page", "from ..notes.store import Store\n\nclass Page").replace("return clips.cut(rows)", "return Store().answer()"))
    assert "twobyteasr/studio/far.py::outer" not in str(analyse(repo)["functions"])
    assert any("page.py" in str(v) for v in analyse(repo)["functions"])


def test_the_budget_holds_however_many_far_reasons_there_are(repo):
    for number in range(12):
        write(repo, f"tests/test_far_{number}.py", "from twobyteasr.timeline.clips import cut\n\ndef test_cut():\n    assert cut([1])\n")
    commit(repo, "more tests")
    edit(repo, "twobyteasr/timeline/clips.py", "return rows[:LIMIT]", "return rows[:LIMIT + 1]")
    assert len(selected(analyse(repo, budget=3))) == 3
