"""pytest 外掛：讓為某一版撰寫的測試能匯入另一版的模組。

0.8.2 把扁平的 ``twobyteasr/*.py`` 搬進套件；``twobyteasr.a.b`` 找不到時，若整個
``twobyteasr/`` 底下只有一個同名模組，就把它當成同一個模組（雙向皆可）。找到兩個以上時不猜。
"""
import importlib
import importlib.abc
import importlib.machinery
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("HRM_SOURCE_ROOT") or os.getcwd())
_index: dict[str, list[str]] = {}
_packages: set[str] = set()
for _path in (ROOT / "twobyteasr").rglob("*.py"):
    if _path.name == "__init__.py":
        continue
    _index.setdefault(_path.stem, []).append(".".join(_path.relative_to(ROOT).with_suffix("").parts))
_KNOWN_PACKAGES = set(
    "acceptance app caption_design caption_style container cover design diagnostics exports glossary local_mcp "
    "local_models media playback plugins projects providers puppet recognition rendering storage studio "
    "subtitle_rules system timeline".split()
)


class _Alias(importlib.abc.Loader):
    def __init__(self, real):
        self.real = real

    def create_module(self, spec):
        module = importlib.import_module(self.real)
        self.spec = module.__spec__
        return module

    def exec_module(self, module):
        module.__spec__ = self.spec


class _Package(importlib.abc.Loader):
    def create_module(self, spec):
        return None

    def exec_module(self, module):
        module.__path__ = []


class _Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if not name.startswith("twobyteasr."):
            return None
        found = [item for item in _index.get(name.rsplit(".", 1)[1], ()) if item != name]
        if len(found) == 1:
            return importlib.machinery.ModuleSpec(name, _Alias(found[0]))
        if not found and name.count(".") == 1 and name.split(".")[1] in _KNOWN_PACKAGES:
            return importlib.machinery.ModuleSpec(name, _Package(), is_package=True)
        return None


sys.meta_path.append(_Finder())


# --- 選用：HRM_STUB_MISSING=1 -------------------------------------------------------------
# 反例檔開頭匯入的名稱在舊版可能還不存在。直接失敗會讓整個檔案都「無法判定」，所以缺少的名稱改放
# 一個替身：用到它的測試標成跳過（＝此版沒有這個功能，不可判定），其餘測試照常執行。


class _Missing:
    def __init__(self, name):
        self.__dict__["_name"] = name

    def _skip(self, *_args, **_kwargs):
        import pytest

        pytest.skip(f"HRM: 此版沒有 {self._name}")

    __call__ = __getitem__ = __iter__ = __setattr__ = __enter__ = _skip

    def __getattr__(self, name):
        if name.startswith("_") or name == "pytestmark":  # pytest 收集測試時的探測，不是測試在使用它
            raise AttributeError(name)
        return self._skip()

    def __mro_entries__(self, _bases):
        return ()


def _fill_missing(path):
    import ast
    import types

    for node in ast.parse(Path(path).read_text("utf-8")).body:
        if not isinstance(node, ast.ImportFrom) or not (node.module or "").startswith("twobyteasr"):
            continue
        try:
            module = importlib.import_module(node.module)
        except ImportError:
            module = types.ModuleType(node.module)
            module.__path__ = []
            sys.modules[node.module] = module
        for alias in node.names:
            if hasattr(module, alias.name):
                continue
            try:
                importlib.import_module(f"{node.module}.{alias.name}")
            except ImportError:
                setattr(module, alias.name, _Missing(f"{node.module}.{alias.name}"))


def pytest_configure(config):
    if os.environ.get("HRM_STUB_MISSING") == "1":
        for argument in config.args:
            path = Path(str(argument).split("::", 1)[0])
            if path.suffix == ".py" and path.is_file():
                _fill_missing(path)


def pytest_collection_modifyitems(config, items):
    """HRM_SELECT 指向 {測試檔: [函式名…]} 的 JSON 時，只執行列出的測試。"""
    chosen = os.environ.get("HRM_SELECT")
    if not chosen:
        return
    import json

    table = json.loads(Path(chosen).read_text("utf-8"))
    keep, drop = [], []
    for item in items:
        wanted = table.get(Path(str(item.fspath)).relative_to(ROOT).as_posix())
        name = item.nodeid.split("::", 1)[1].split("[", 1)[0].replace("::", ".")
        (keep if wanted is None or name in wanted else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
