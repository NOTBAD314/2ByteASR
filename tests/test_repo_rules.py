"""Repository rules as tests (see scripts/repo_rules.py and AGENTS.md).

Each rule returns the list of problems it found; the message says how to fix them.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("repo_rules", ROOT / "scripts" / "repo_rules.py")
repo_rules = importlib.util.module_from_spec(_spec)
sys.modules["repo_rules"] = repo_rules
_spec.loader.exec_module(repo_rules)


@pytest.mark.parametrize("rule", repo_rules.RULES, ids=lambda rule: rule.__name__[5:])
def test_rule(rule):
    problems = rule()
    assert not problems, "\n".join([(rule.__doc__ or "").strip(), *problems])


def _lines(text: str) -> list[bytes]:
    return text.encode("utf-8").splitlines(keepends=True)


def test_dated_notes_are_found_in_all_three_shapes():
    lines = _lines(
        "<!-- daily-20261208:start -->\n2026-12-08。换入日常。\n<!-- daily-20261208:end -->\n\n"
        "2026-12-07，源码已改。\n\n"
        "# 标题\n\n正文。\n\n"
        "## 2026-11-30 某次修订\n\n内容。\n\n"
        "## 组成\n\n不带日期的正文留下。\n")
    found = repo_rules.find_blocks(lines)
    assert [block["date"] for block in found] == ["2026-12-08", "2026-12-07", "2026-11-30"]
    kept = b"".join(line for i, line in enumerate(lines)
                    if not any(block["start"] <= i < block["end"] for block in found)).decode("utf-8")
    assert "# 标题" in kept and "## 组成" in kept and "不带日期的正文留下" in kept
    assert "换入日常" not in kept and "某次修订" not in kept


def test_code_fences_are_not_read_as_headings_or_notes():
    lines = _lines("# 标题\n\n```powershell\n# 2026-12-08 注释\n## 2026-12-08 也是注释\n```\n")
    assert repo_rules.find_blocks(lines) == []


def test_rotate_moves_the_oldest_notes_word_for_word_and_fixes_links(tmp_path, monkeypatch):
    (tmp_path / "docs" / "architecture").mkdir(parents=True)
    name = "docs/architecture/studio.md"
    old = "## 2026-10-01 旧修订\n\n见[计划](../exec-plans/active/x.md)和[官网](https://example.com)。\n\n"
    new = "## 2026-12-08 新修订\n\n" + "新" * 40 + "\n\n"
    body = "# 工作台架构\n\n" + "正文。" * 20 + "\n\n"
    (tmp_path / name).write_bytes((body + new + old + old).encode("utf-8"))
    monkeypatch.setattr(repo_rules, "ROOT", tmp_path)
    monkeypatch.setitem(repo_rules.BUDGETS, name, len((body + new).encode("utf-8")) + 10)
    monkeypatch.setattr(repo_rules, "ROTATE_TO", 1.0)
    result = repo_rules.rotate(name)
    live = (tmp_path / name).read_text(encoding="utf-8")
    journal = (tmp_path / "docs/history/journal/architecture-studio.md").read_text(encoding="utf-8")
    assert result["moved"] == 1 and result["repeats_removed"] == 1
    assert "新修订" in live and "旧修订" not in live and "# 工作台架构" in live
    assert journal.count("旧修订") == 1
    assert "(../../exec-plans/active/x.md)" in journal and "(https://example.com)" in journal
    assert repo_rules.rotate(name)["moved"] == 0  # already within budget: nothing more moves


def test_rotate_keeps_crlf_documents_crlf(tmp_path, monkeypatch):
    (tmp_path / "docs").mkdir()
    name = "docs/RECENT_CHANGES.md"
    text = "# 最近改了什么\r\n\r\n2026-12-08。新的。\r\n\r\n2026-10-01。旧的。\r\n"
    (tmp_path / name).write_bytes(text.encode("utf-8"))
    monkeypatch.setattr(repo_rules, "ROOT", tmp_path)
    monkeypatch.setitem(repo_rules.BUDGETS, name, len(text.encode("utf-8")) - 5)
    repo_rules.rotate(name)
    for path in (tmp_path / name, tmp_path / "docs/history/journal/RECENT_CHANGES.md"):
        data = path.read_bytes()
        assert data.count(b"\r\n") == data.count(b"\n"), path
    assert "旧的" not in (tmp_path / name).read_text(encoding="utf-8")


def test_where_prefers_the_outermost_pointer_whose_tree_exists():
    found = repo_rules.current_source()
    assert Path(found["tree"]).is_dir()


def test_offline_library_does_not_republish_private_parts_of_older_documents(tmp_path, monkeypatch):
    from scripts import document_library as library
    monkeypatch.setattr(library, 'ROOT', tmp_path)
    (tmp_path/'scripts').mkdir()
    (tmp_path/'scripts/document_library.template.html').write_text('@@DATA@@', encoding='utf8')
    person = 'Example' + ' Person'
    key = 'sk' + '-' + 'example-only-fixture'
    prefix = 'C:' + '/Users/' + person
    text = '\n'.join((prefix+'/one.py', prefix.replace('/', '\\')+'\\two.py',
                      '/home/' + person + '/three.py', 'api_key='+key, 'https://example.org/users/docs/intro'))
    doc = tmp_path/'doc.md'
    doc.write_text(text, encoding='utf8')
    import json
    html = library.render_html(dict(reviewed_on='test'), [dict(path='doc.md', kind='test', historic=False)])
    body = json.loads(html)['readable']['doc.md']
    assert person not in body and key not in body
    assert all(item in body for item in ('one.py', 'two.py', 'three.py', 'https://example.org/users/docs/intro'))
    assert doc.read_text(encoding='utf8') == text
