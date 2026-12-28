"""測試品質盤點：靜態讀測試怎麼寫，動態看它實際檢查了什麼。

靜態結果只是線索；「真的執行到幾個斷言」以基準執行時的計數為準。
"""
from __future__ import annotations

import ast
import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

from . import targets

MOCK_NAMES = {"Mock", "MagicMock", "AsyncMock", "patch", "create_autospec", "SimpleNamespace"}
MOCK_CHECKS = {"assert_called", "assert_called_once", "assert_called_with", "assert_called_once_with", "assert_any_call",
               "assert_has_calls", "assert_not_called", "assert_awaited", "assert_awaited_once", "assert_not_awaited"}
READERS = {"read_text", "read_bytes", "getsource", "getsourcelines"}


def name_of(node):
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def constant_truth(node):
    """只看字面就知道一定成立的斷言。"""
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.Tuple):
        return bool(node.elts)
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.BoolOp):
        parts = [constant_truth(value) for value in node.values]
        return any(parts) if isinstance(node.op, ast.Or) else all(parts)
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.Is, ast.LtE, ast.GtE)):
        same = ast.dump(node.left) == ast.dump(node.comparators[0])
        return same and not any(isinstance(item, ast.Call) for item in ast.walk(node))
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.GtE):
        return isinstance(node.left, ast.Call) and name_of(node.left.func) == "len" and _zero(node.comparators[0])
    return False


def _zero(node):
    return isinstance(node, ast.Constant) and node.value == 0


def weak_kind(node):
    """斷言有檢查東西，但很多錯誤的結果也會通過。"""
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        right = node.comparators[0]
        if isinstance(node.ops[0], ast.IsNot) and isinstance(right, ast.Constant) and right.value is None:
            return "is_not_none"
        if isinstance(node.ops[0], ast.GtE) and isinstance(node.left, ast.Call) and name_of(node.left.func) == "len" and _zero(right):
            return "len_at_least_zero"
    if isinstance(node, ast.Call) and name_of(node.func) in ("isinstance", "hasattr", "callable"):
        return "type_only"
    if isinstance(node, (ast.Name, ast.Attribute)):
        return "truthy_only"
    return ""


_IMPORTED = {}


def imported_helpers(tree, repo):
    """``from tests.x import assert_same``：斷言寫在共用輔助模組裡。"""
    found = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module:
            path = repo / "tests" / (node.module.removeprefix("tests.").replace(".", "/") + ".py")
            if node.module.split(".")[0] in ("twobyteasr", "PySide6") or not path.is_file():
                continue
            if path not in _IMPORTED:
                _IMPORTED[path] = {item.name: item for item in ast.parse(path.read_bytes()).body
                                   if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
            for name in node.names:
                if name.name in _IMPORTED[path]:
                    found.update({k: v for k, v in _IMPORTED[path].items() if not k.startswith("test")})
                    found[name.asname or name.name] = _IMPORTED[path][name.name]
    return found


class FileAudit(ast.NodeVisitor):
    def __init__(self, path, source, repo=None):
        self.path, self.source = path, source
        self.tree = ast.parse(source)
        self.helpers = imported_helpers(self.tree, repo) if repo else {}
        self.helpers |= {node.name: node for node in ast.walk(self.tree)
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("test")}
        self.tests, self.shadowed = [], []
        self._collect(self.tree.body, "")

    def _collect(self, body, prefix):
        seen = {}
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                if node.name in seen:  # 後面的同名函式蓋掉前面的：前一個從來沒執行過
                    self.shadowed.append((prefix + node.name, seen[node.name]))
                seen[node.name] = node.lineno
                self.tests.append((prefix + node.name, node))
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                self._collect(node.body, node.name + "::")

    def checks(self, node, depth=0, visited=frozenset()):
        """這個函式（含同檔案輔助函式）裡的檢查。"""
        found = Counter()
        for item in ast.walk(node):
            if isinstance(item, ast.Assert):
                found["assert"] += 1
                if constant_truth(item.test):
                    found["always_true"] += 1
                kind = weak_kind(item.test)
                if kind:
                    found["weak"] += 1
            elif isinstance(item, ast.Call):
                name = name_of(item.func)
                if name in ("raises", "warns"):
                    found["raises"] += 1
                    if item.args and name_of(item.args[0]) in ("Exception", "BaseException") and not any(
                            keyword.arg == "match" for keyword in item.keywords):
                        found["raises_anything"] += 1
                elif name in MOCK_CHECKS:
                    found["mock_assert"] += 1
                elif name.startswith("assert_") and isinstance(item.func, ast.Attribute):
                    found["library_assert"] += 1   # numpy.testing 等；動態計數看不到
                elif name.startswith("assert") and isinstance(item.func, ast.Attribute):
                    found["assert"] += 1
                elif name == "fail" and isinstance(item.func, ast.Attribute):
                    found["fail"] += 1
                elif name in MOCK_NAMES or name in ("setattr", "setitem", "setenv") and isinstance(item.func, ast.Attribute):
                    found["fake"] += 1
                elif name in READERS:
                    found["reads_text"] += 1
                    found["reads_source"] += name.startswith("getsource")
                elif name in ("run", "check_call", "check_output", "Popen", "communicate"):
                    found["subprocess"] += 1
                if name in self.helpers and name not in visited and depth < 3:
                    inner = self.checks(self.helpers[name], depth + 1, visited | {name})
                    for key in ("assert", "raises", "mock_assert", "library_assert", "fail"):
                        if inner[key]:
                            found["helper_" + key] += inner[key]
            elif isinstance(item, ast.Constant) and isinstance(item.value, str) and item.value.endswith(".py"):
                found["names_source_file"] += 1
            elif isinstance(item, ast.ExceptHandler):
                broad = item.type is None or name_of(item.type) in ("Exception", "BaseException", "AssertionError")
                if broad and all(isinstance(line, ast.Pass) for line in item.body):
                    found["swallows"] += 1
        return found

    def swallowed_assert(self, node):
        """try 裡的 assert 被 ``except Exception: pass`` 吃掉。"""
        for item in ast.walk(node):
            if isinstance(item, ast.Try) and any(isinstance(sub, ast.Assert) for line in item.body for sub in ast.walk(line)):
                for handler in item.handlers:
                    broad = handler.type is None or name_of(handler.type) in ("Exception", "BaseException", "AssertionError")
                    if broad and all(isinstance(line, ast.Pass) for line in handler.body):
                        return True
        return False


EXPRESSIONS = (ast.BinOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.ListComp, ast.DictComp, ast.GeneratorExp, ast.Call)


def long_expressions(tree, least=22):
    """節點數夠多的運算式；整棵樹只走一次。"""
    found = []

    def size(node):
        total = 1
        for child in ast.iter_child_nodes(node):
            total += size(child)
        if total >= least and isinstance(node, EXPRESSIONS):
            found.append(node)
        return total
    size(tree)
    return found


def product_statements(repo, paths):
    """產品函式裡夠長的敘述與運算式 -> 出處；用來找測試把實作抄一遍的地方。"""
    table = {}
    for path in paths:
        try:
            tree = ast.parse((repo / path).read_bytes())
        except SyntaxError:
            continue
        long = set(long_expressions(tree))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.Return, ast.AugAssign)) and node.value in long:
                table.setdefault(ast.dump(node.value), f"{path}:{node.lineno}")
    return table


def copied_logic(tree, table):
    found = ((node.lineno, table.get(ast.dump(node))) for node in long_expressions(tree))
    return sorted((line, origin) for line, origin in found if origin)


def static_rows(repo, files, table):
    rows, shadowed, copies = {}, [], []
    for path in files:
        audit = FileAudit(path, (repo / path).read_bytes(), repo)
        for name, node in audit.tests:
            found = audit.checks(node)
            found["swallowed_assert"] = int(audit.swallowed_assert(node))
            rows[f"{path}::{name}"] = found
        shadowed += [(f"{path}::{name}", line) for name, line in audit.shadowed]
        copies += [(path, line, origin) for line, origin in copied_logic(audit.tree, table)]
    return rows, shadowed, copies


def in_parts(work, items, *shared, workers=3):
    """同一件工作分給幾個程序，結果依原順序交回。"""
    size = max(1, min(60, len(items) // (workers * 4) + 1))
    parts = [items[start:start + size] for start in range(0, len(items), size)]
    with ProcessPoolExecutor(workers) as pool:
        return list(pool.map(partial(work, *shared), parts))


def all_static_rows(repo, files, products):
    table = {}
    for part in in_parts(product_statements, products, repo):
        table = {**part, **table}
    rows, shadowed, copies = {}, [], []
    for part in in_parts(partial(static_rows, table=table), files, repo):
        rows.update(part[0])
        shadowed += part[1]
        copies += part[2]
    return rows, shadowed, copies


def classify(static, dynamic):
    """每個測試一個主要判定，由最嚴重到最輕。"""
    strong = static["assert"] + static["helper_assert"] + static["raises"] + static["helper_raises"] + static["fail"] + static["helper_fail"]
    library = static["library_assert"] + static["helper_library_assert"]
    strong += library
    ran = None if dynamic is None else dynamic.get("assert", 0) + dynamic.get("raises", 0)
    mocked = static["mock_assert"] + static["helper_mock_assert"]
    if static["swallowed_assert"]:
        return "assertion_swallowed"
    if static["assert"] and static["always_true"] == static["assert"] and not static["raises"] and not static["helper_assert"]:
        return "cannot_fail"
    if not strong and not mocked and not ran:
        return "no_check"
    if ran == 0 and dynamic is not None and not dynamic.get("mock_assert") and strong and not library and not static["helper_assert"]:
        return "checks_never_ran"
    if mocked and not strong and not ran:
        return "calls_only"
    if static["raises"] and static["raises_anything"] == static["raises"] and not static["assert"] and not static["helper_assert"]:
        return "accepts_any_exception"
    if static["assert"] and static["weak"] == static["assert"] and not static["raises"] and not static["helper_assert"]:
        return "weak_only"
    return "checked"


MEANING = {
    "no_check": "沒有任何檢查：只要不丟例外就通過",
    "checks_never_ran": "寫了斷言，但通過時一個都沒執行到",
    "cannot_fail": "斷言是恆真式，永遠不會失敗",
    "assertion_swallowed": "斷言失敗會被 except 吃掉",
    "calls_only": "只驗證假物件被呼叫",
    "accepts_any_exception": "只要求丟出任何例外，錯的例外也算過",
    "weak_only": "只檢查非 None、型別或真假值",
    "checked": "有檢查實際結果",
}


CAUSES = {
    "environment": "這台電腦缺東西（FFmpeg、字型、Windows 功能、顯示卡、套件）",
    "missing_material": "測試要讀的檔案沒有進版本庫，換一台電腦必定失敗",
    "outdated": "要用的產品模組、屬性或參數已經不在，或假物件少了產品現在會讀的欄位；在任何電腦都會失敗",
    "wrong_result": "跑得起來，但結果和測試期待的不同：產品或測試有一方過時，或結果和作業系統有關",
    "other": "其他例外，要看訊息",
}
_ENVIRONMENT = re.compile(
    r"FFprobe missing|ffmpeg|ffprobe|filter_complex|CREATE_NO_WINDOW|STARTUPINFO|WinDLL|windll|winreg|msvcrt|DPAPI|"
    r"powershell|\.exe'|OpenGL|DirectX|Direct3D|D3D|twobyte_gpu|libmpv|ConnectionError|ProxyError|Name or service|"
    r"HTTPSConnection|Permission denied|缺少|缺失", re.I)
_PACKAGE = re.compile(r"No module named '(?!twobyteasr|subtitle_core|tests|scripts)")
_GONE = re.compile(r"(cannot import name '\w+' from|No module named|import error in) '?twobyteasr")
_OUTDATED = re.compile(
    r"^(AttributeError: (?!'NoneType').*has no attribute|TypeError: .*(unexpected keyword|positional argument|required)|NameError)")
_FILE = re.compile(r"No such file or directory: (?:\w*Path\()?'([^']+)'")


def cause_of(message, repo=None):
    """一個沒有通過的測試，看訊息判斷是環境、素材、測試過時，還是結果真的不同。只是分類，不當成證明。"""
    message = message or ""
    first = message.strip().split("\n", 1)[0]
    if _GONE.search(message):
        return "outdated"
    found = _FILE.search(message)
    if found:
        inside = re.sub(r"^.*/sandboxes/copy\d+/", "", found.group(1).replace("\\", "/"))
        material = inside.startswith(("tests/", "assets/", "docs/", "renderer/", "third_party/", ".agents/", "native/"))
        return "missing_material" if material and repo and not (repo / inside).exists() and "node_modules" not in inside else "environment"
    if _ENVIRONMENT.search(message) or _PACKAGE.search(message):
        return "environment"
    if _OUTDATED.search(first):
        return "outdated"
    if first.startswith(("AssertionError", "assert", "Failed:")):
        return "wrong_result"
    return "other"


def base_name(test):
    return re.sub(r"\[.*\]$", "", test)


def coverage_rows(repo, impact, paths):
    """每個產品檔的敘述與分支覆蓋率，以及 {產品檔: {測試檔: 執行到幾行}}。分支資料來自 branch 模式的基準。"""
    from coverage.parser import PythonParser
    arcs = defaultdict(set)
    from .impact import unpack
    for path, blob in impact.db.execute("SELECT path, data FROM arcs"):
        arcs[path].update(map(tuple, unpack(blob)))
    rows, relation = {}, {}
    for path in paths:
        lines, by_file = impact.files_for(path)
        relation[path] = {file: len(seen) for file, seen in sorted(by_file.items(), key=lambda row: (-len(row[1]), row[0]))}
        try:
            parser = PythonParser(text=(repo / path).read_text("utf-8"))
            parser.parse_source()
        except Exception:
            continue
        by_test = set().union(*by_file.values())
        statements = parser.statements
        hit = parser.translate_lines(lines) & statements
        tested = parser.translate_lines(by_test) & statements
        row = {"statements": len(statements), "covered": len(hit), "covered_by_a_test": len(tested),
               "missing": sorted(statements - hit)}
        if arcs.get(path):
            executed = set(parser.translate_arcs(arcs[path]))
            exits = {line for line, count in parser.exit_counts().items() if count > 1}
            possible = {arc for arc in parser.arcs() if arc[0] in exits}
            row.update(branches=len(possible), branches_covered=len(possible & executed),
                       half_tested=sorted({arc[0] for arc in possible - executed if arc[0] in hit}))
        rows[path] = row
    return rows, relation


def write(repo, names, files, impact, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    products = [name for name in names if name.startswith("twobyteasr/") and name.endswith(".py")
                and not name.startswith("twobyteasr/acceptance/")]
    static, shadowed, copies = all_static_rows(repo, files, products)
    dynamic, outcomes, messages = {}, {}, {}
    if impact is not None:
        for test, outcome, counts, message in impact.db.execute("SELECT test, outcome, counts, message FROM tests"):
            key, counts = base_name(test), json.loads(counts)
            merged = dynamic.setdefault(key, Counter())
            merged.update(counts)
            outcomes.setdefault(test, set()).add(outcome)
            if outcome != "passed":
                messages[test] = [outcome, message, "skipped" if outcome == "skipped" else cause_of(message, repo)]
    verdicts, listing = Counter(), defaultdict(list)
    passed = {base_name(test) for test, seen in outcomes.items() if seen == {"passed"}}
    for test, found in static.items():
        verdict = classify(found, dynamic.get(test) if test in passed else None)
        verdicts[verdict] += 1
        listing[verdict].append(test)
    fakes = sorted(((found["fake"], found["assert"] + found["helper_assert"], test) for test, found in static.items()
                    if found["fake"] >= 8 and found["fake"] > 3 * (found["assert"] + found["helper_assert"])), reverse=True)
    result = {
        "test_files": len(files), "test_functions": len(static), "verdicts": dict(verdicts), "meaning": MEANING,
        "listing": {key: sorted(rows) for key, rows in listing.items() if key != "checked"},
        "shadowed": shadowed, "copied_logic": copies,
        "mostly_fakes": [[test, fake, checks] for fake, checks, test in fakes],
        "reads_product_source": sorted(test for test, found in static.items()
                                       if found["reads_source"] or found["reads_text"] and found["names_source_file"]),
        "outcomes": dict(Counter("/".join(sorted(seen)) for seen in outcomes.values())),
        "not_passing": messages,
        "why_not_passing": dict(Counter(cause for _, _, cause in messages.values())),
    }
    if impact is not None:
        coverage, relation = coverage_rows(repo, impact, products)
        groups = targets.assign(products)
        result["coverage"] = coverage
        result["reaches_the_network"] = {}
        for file, host in impact.db.execute("SELECT DISTINCT file, host FROM network ORDER BY file, host"):
            result["reaches_the_network"].setdefault(file, []).append(host)
        result["untested_files"] = sorted(path for path in products if path in coverage and coverage[path]["statements"]
                                          and not coverage[path]["covered_by_a_test"])
        (folder / "relation.json").write_text(json.dumps(relation, indent=1), "utf-8")
        (folder / "groups.json").write_text(json.dumps(groups, indent=1), "utf-8")
    (folder / "inventory.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    lines = [f"tests: {len(static)} functions in {len(files)} files"]
    lines += [f"  {verdicts[key]:6} {text}" for key, text in MEANING.items()]
    lines += [f"  {len(shadowed):6} 被同名函式蓋掉、從未執行", f"  {len(fakes):6} 假物件遠多於檢查",
              f"  {len(copies):6} 處照抄產品運算式",
              f"  {len(result.get('reaches_the_network', {})):6} 個測試檔想連外部網路（已擋下）", f"  {len(result['reads_product_source']):6} 直接讀產品原始碼文字來判斷", str(folder)]
    return "\n".join(lines)
