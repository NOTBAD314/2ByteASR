"""同一個檔案、同一個類別裡，同名的函式只能有一份；同一張表裡，同一個鍵也只能寫一次。

Python 不會提醒，只會默默用後面那份。兔白在對話裡按完按鈕一直推、模型卡第一次出現時少做一半工作，都是這樣來的。
"""
import ast
from pathlib import Path

import twobyteasr

PROGRAM = Path(twobyteasr.__file__).parent
MEANT = ("setter", "getter", "deleter", "overload", "register")       # decorators that add to the first one


def adds_to_the_first(node):
    names = [part.attr if isinstance(part, ast.Attribute) else part.id for decorator in node.decorator_list
             for part in ast.walk(decorator) if isinstance(part, (ast.Attribute, ast.Name))]
    return any(name in MEANT for name in names)


def defined_twice(body, owner=""):
    seen = set()
    for node in body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if node.name in seen and not adds_to_the_first(node):
            yield f"{owner}{node.name} (line {node.lineno})"
        seen.add(node.name)
        if isinstance(node, ast.ClassDef):
            yield from defined_twice(node.body, f"{owner}{node.name}.")


def written_twice(tree):
    for table in ast.walk(tree):
        if isinstance(table, ast.Dict):
            seen = set()
            for key in table.keys:
                if isinstance(key, ast.Constant):
                    if (type(key.value), key.value) in seen:
                        yield f"{key.value!r} (line {key.lineno})"
                    seen.add((type(key.value), key.value))


def test_no_later_definition_silently_replaces_an_earlier_one():
    found = []
    for path in sorted(PROGRAM.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        found += [f"{path.relative_to(PROGRAM)}: {what}" for what in (*defined_twice(tree.body), *written_twice(tree))]
    assert not found


def test_the_check_sees_what_it_is_for():
    tree = ast.parse("def a(): pass\ndef a(): pass\nclass B:\n    def c(self): pass\n    def c(self): pass\nD = {'e': 1, 'f': 2, 'e': 3}\n")
    assert [*defined_twice(tree.body)] == ["a (line 2)", "B.c (line 5)"]
    assert [*written_twice(tree)] == ["'e' (line 6)"]
    fine = ast.parse("class A:\n    @property\n    def b(self): pass\n    @b.setter\n    def b(self, value): pass\n")
    assert not [*defined_twice(fine.body)]
