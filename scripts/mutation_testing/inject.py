"""把變異放進執行中的 Python：import hook，加上已載入函式的程式碼替換。

只用標準函式庫，因為 ``site/sitecustomize.py`` 會在被測程式開的子程序裡載入它。
從頭到尾不寫任何原始碼檔；讀檔的測試看到的仍是原文，所以變異只能靠行為被發現。
"""
from __future__ import annotations

import gc
import importlib.abc
import importlib.machinery
import json
import os
import sys
import types

SPEC_ENV = "TWOBYTEASR_MUTANT_SPEC"


class _MutatedLoader(importlib.machinery.SourceFileLoader):
    def __init__(self, fullname, path, source):
        super().__init__(fullname, path)
        self._source = source

    def get_code(self, fullname):  # 不讀也不寫 .pyc
        return compile(self._source, self.path, "exec", dont_inherit=True)


class MutantFinder(importlib.abc.MetaPathFinder):
    """命中的模組改用變異後的文字編譯，其餘交回一般 finder。"""

    def __init__(self, sources):
        self.sources = {_norm(path): source for path, source in sources.items()}

    def find_spec(self, fullname, path=None, target=None):
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is None or not spec.origin:
            return None
        source = self.sources.get(_norm(spec.origin))
        if source is None:
            return None
        spec.loader = _MutatedLoader(fullname, spec.origin, source)
        return spec


def _norm(path):
    return os.path.normcase(os.path.realpath(path))


def install_hook(sources):
    """``sources``: 絕對路徑 -> 變異後的原始碼 (bytes)。須在模組載入前呼叫。"""
    finder = MutantFinder(sources)
    sys.meta_path.insert(0, finder)
    main_path = getattr(sys.modules.get("__main__"), "__file__", None)
    del main_path  # ``python file.py`` 的主程式不經 import；見 docs 的限制說明
    return finder


def install_from_environment():
    path = os.environ.get(SPEC_ENV)
    if not path:
        return
    try:
        with open(path, encoding="utf-8") as handle:
            spec = json.load(handle)
    except OSError:
        return
    install_hook({name: text.encode("utf-8") for name, text in spec["sources"].items()})


def _walk_code(code):
    yield code
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            yield from _walk_code(const)


def same_code(left, right):
    """兩份程式碼除了行列資訊外完全相同（等價變異的可靠子集）。"""
    if (left.co_code != right.co_code or left.co_names != right.co_names
            or left.co_varnames != right.co_varnames or left.co_freevars != right.co_freevars
            or left.co_cellvars != right.co_cellvars or left.co_flags != right.co_flags
            or left.co_argcount != right.co_argcount or len(left.co_consts) != len(right.co_consts)
            or getattr(left, "co_exceptiontable", b"") != getattr(right, "co_exceptiontable", b"")):
        return False
    for a, b in zip(left.co_consts, right.co_consts):
        if isinstance(a, types.CodeType) and isinstance(b, types.CodeType):
            if not same_code(a, b):
                return False
        elif type(a) is not type(b) or repr(a) != repr(b):
            return False
    return True


def segment_code(path, source: bytes, line):
    """只編譯含 ``line`` 的最上層敘述（其餘以空行代替），大檔案不必整份重編。"""
    import __future__
    import ast
    tree = ast.parse(source)
    flags = 0
    owner = None
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            for name in node.names:
                flags |= getattr(__future__, name.name).compiler_flag
        first = min([node.lineno, *[item.lineno for item in getattr(node, "decorator_list", ())]])
        if first <= line <= node.end_lineno:
            owner = node
    if owner is None:
        raise LookupError("line is outside every top-level statement")
    return compile(ast.Module([owner], []), path, "exec", flags=flags, dont_inherit=True)


def is_equivalent(path, original: bytes, mutated: bytes, line):
    """變異沒有改變任何位元組碼。變異須在同一個最上層敘述內。"""
    try:
        return same_code(segment_code(path, original, line), segment_code(path, mutated, line))
    except (LookupError, SyntaxError):
        return False


def hot_swap(path, mutated_source, line):
    """把已載入模組裡含 ``line`` 的最外層函式換成變異版；換不了就丟 LookupError。"""
    wanted = _norm(path)
    target = _outermost(segment_code(path, mutated_source, line), line)
    if target is None:
        raise LookupError("mutation is not inside a function body")
    swapped = 0
    for obj in gc.get_objects():
        if type(obj) is not types.FunctionType:
            continue
        live = obj.__code__
        if (live.co_name == target.co_name and live.co_firstlineno == target.co_firstlineno
                and _norm(live.co_filename) == wanted):
            if live.co_freevars != target.co_freevars:
                raise LookupError("closure layout changed")
            obj.__code__ = target
            swapped += 1
    if not swapped:
        raise LookupError("function is not loaded")
    return swapped


def _outermost(module_code, line):
    """走過類別本體，找到包含 ``line`` 的第一層函式。"""
    best = None
    for const in module_code.co_consts:
        if not isinstance(const, types.CodeType):
            continue
        lines = [number for code in _walk_code(const) for _, _, number in _lines(code) if number]
        if not lines or not (const.co_firstlineno <= line <= max(lines)):
            continue
        if const.co_flags & 0x0002 and const.co_name != "<lambda>" and not const.co_name.startswith("<"):
            if best is None or const.co_firstlineno > best.co_firstlineno:  # CO_NEWLOCALS：函式
                best = const
        elif not const.co_flags & 0x0002:  # 類別本體
            inner = _outermost(const, line)
            if inner is not None:
                best = inner
    return best


def _lines(code):
    return code.co_lines()
