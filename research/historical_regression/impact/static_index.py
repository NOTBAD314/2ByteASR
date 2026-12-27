"""靜態索引：函式（忽略排版的 AST 雜湊）、參照圖、匯入圖、測試對程式與資源的文字參照。

每個檔案以 Git blob 雜湊快取，第二次執行只重新解析改過的檔案。
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

warnings.filterwarnings("ignore")
FORMAT = 4
_SKIP = {"ctx", "kind", "type_comment", "type_ignores"}
_RESOURCE = re.compile(r"[\w./\\-]*[\w-]+\.(?:json|jsonl|qss|js|mjs|cjs|ts|tsx|html|css|rs|glsl|hlsl|wgsl|frag|comp|cu|ps1|bat|iss|txt|md|toml|yml|yaml|svg|png|py|cpp|cs|lua)$")
_MODULE = re.compile(r"^twobyteasr(?:\.\w+)+$")


def git(repo, *args, data=None, text=True):
    result = subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True, check=True)
    return result.stdout.decode("utf-8", "replace") if text else result.stdout


def _strip_docs(tree):
    """就地去掉說明字串。"""
    for item in ast.walk(tree):
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            body = item.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                item.body = body[1:] or [ast.Pass()]


def _plain(node, out):
    """不依賴 Python 版本的 AST 文字：略過空欄位、ctx 與行號。"""
    if isinstance(node, ast.AST):
        out.append(type(node).__name__)
        out.append("(")
        for name in node._fields:
            value = getattr(node, name, None)
            if value is None and not isinstance(node, ast.Constant) or value == [] or name in _SKIP:
                continue
            out.append(name)
            _plain(value, out)
        out.append(")")
    elif isinstance(node, list):
        for item in node:
            _plain(item, out)
            out.append(",")
    else:
        out.append(repr(node))


def digest(node):
    out = []
    _plain(node, out)
    return hashlib.blake2b("".join(out).encode("utf-8", "surrogatepass"), digest_size=6).hexdigest()


def _package(path, level):
    parts = path[:-3].split("/")
    parts = parts[:-1] if parts[-1] != "__init__" else parts[:-1]
    if level > 1:
        parts = parts[: -(level - 1)] if level - 1 < len(parts) else []
    return ".".join(parts)


class _Scan(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.functions = {}
        self.stack = []
        self.owner = ["<module>"]
        self.references = {"<module>": set()}
        self.imports = []            # (模組, 名稱或空字串, 別名)
        self.strings = set()
        self.aliases = {}

    def _enter(self, node):
        qual = ".".join([*self.stack, node.name])
        first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        self.functions[qual] = [first, node.end_lineno, digest(node)]
        self.references.setdefault(qual, set())
        for item in [*node.decorator_list, *node.args.defaults, *(d for d in node.args.kw_defaults if d)]:
            self.visit(item)
        self.stack.append(node.name)
        self.owner.append(qual)
        for item in node.body:
            self.visit(item)
        self.owner.pop()
        self.stack.pop()

    def visit_FunctionDef(self, node):
        if len(self.owner) > 1:      # 巢狀函式算在外層函式內
            for item in node.body:
                self.visit(item)
            return
        self._enter(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        if len(self.owner) > 1:
            self.generic_visit(node)
            return
        for item in [*node.bases, *node.decorator_list]:
            self.visit(item)
        self.stack.append(node.name)
        for item in node.body:
            self.visit(item)
        self.stack.pop()

    def visit_Import(self, node):
        for item in node.names:
            self.imports.append((item.name, "", item.asname or item.name.split(".")[0]))

    def visit_ImportFrom(self, node):
        module = node.module or ""
        if node.level:
            base = _package(self.path, node.level)
            module = ".".join(p for p in (base, module) if p)
        for item in node.names:
            self.imports.append((module, item.name, item.asname or item.name))

    def visit_Name(self, node):
        self.references[self.owner[-1]].add(node.id)

    def visit_Attribute(self, node):
        value = node.value
        if isinstance(value, ast.Name):
            self.references[self.owner[-1]].add(f"{value.id}.{node.attr}")
            self.references[self.owner[-1]].add(value.id)
        else:
            self.references[self.owner[-1]].add(f"?.{node.attr}")
            self.visit(value)

    def visit_Constant(self, node):
        value = node.value
        if isinstance(value, str) and 3 < len(value) < 200 and "\n" not in value:
            if _MODULE.match(value) or _RESOURCE.match(value.strip()):
                self.strings.add(value.strip().replace("\\", "/"))


def scan(path, source):
    """單一檔案的索引；無法解析時回傳 None。"""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    _strip_docs(tree)            # 雜湊不含行號，所以排版、註解、說明與換行都不算修改
    visitor = _Scan(path)
    visitor.visit(tree)

    constants = {}

    def strip(owner, prefix=""):
        kept = []
        for child in owner.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if isinstance(child, ast.ClassDef):
                strip(child, prefix + child.name + ".")
            for target in (child.targets if isinstance(child, ast.Assign) else [child.target] if isinstance(child, (ast.AnnAssign, ast.AugAssign)) else []):
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        constants[prefix + name.id] = digest(child)
            kept.append(child)
        owner.body = kept or [ast.Pass()]

    strip(tree)
    return dict(
        functions={**visitor.functions, "<module>": [0, 0, digest(tree)]},
        references={k: sorted(v) for k, v in visitor.references.items() if v},
        imports=[list(item) for item in dict.fromkeys(visitor.imports)],
        strings=sorted(visitor.strings),
        constants=constants,
    )


def _scan_job(job):
    path, source = job
    return path, scan(path, source.decode("utf-8-sig", "replace"))


def python_files(repo, tree=None):
    """{路徑: blob}；tree 為 None 時使用工作樹（含未提交的修改與新檔）。"""
    out = {}
    if tree:
        for line in git(repo, "ls-tree", "-r", tree).splitlines():
            meta, path = line.split("\t", 1)
            if path.endswith(".py"):
                out[path] = meta.split()[2]
        return out
    for line in git(repo, "ls-files", "-s").splitlines():
        meta, path = line.split("\t", 1)
        if path.endswith(".py"):
            out[path] = meta.split()[1]
    changed = set(git(repo, "diff", "--name-only", "HEAD").splitlines())
    changed |= set(git(repo, "ls-files", "--others", "--exclude-standard").splitlines())
    for path in changed:
        full = Path(repo) / path
        if path.endswith(".py"):
            if full.is_file():
                out[path] = "wt-" + hashlib.sha1(full.read_bytes()).hexdigest()
            else:
                out.pop(path, None)
    return out


def _read_blobs(repo, blobs):
    """{blob: bytes}，一次以 cat-file --batch 讀完。"""
    data = git(repo, "cat-file", "--batch", data="\n".join(blobs).encode() + b"\n", text=False)
    out, at = {}, 0
    for blob in blobs:
        end = data.index(b"\n", at)
        size = int(data[at:end].split()[2])
        out[blob] = data[end + 1:end + 1 + size]
        at = end + 1 + size + 1
    return out


class Index:
    """整棵樹的索引與反向查詢。"""

    def __init__(self, repo, tree=None, *, cache=None, jobs=None, wanted=None):
        self.repo = Path(repo)
        files = python_files(repo, tree)
        self.blobs = {p: b for p, b in files.items() if wanted is None or wanted(p)}
        cache_file = Path(cache) if cache else self._cache_file()
        known = {}
        if cache_file and cache_file.is_file():
            try:
                stored = json.loads(cache_file.read_text("utf-8"))
                if stored.get("format") == FORMAT:
                    known = stored["files"]
            except (OSError, ValueError):
                known = {}
        missing = [(p, b) for p, b in self.blobs.items() if f"{b}:{p}" not in known]
        if missing:
            stored = _read_blobs(repo, sorted({b for _, b in missing if not b.startswith("wt-")})) if missing else {}
            work = [(p, stored[b] if b in stored else (self.repo / p).read_bytes()) for p, b in missing]
            if len(work) > 60:
                with ProcessPoolExecutor(jobs or os.cpu_count()) as pool:
                    results = list(pool.map(_scan_job, work, chunksize=24))
            else:
                results = [_scan_job(item) for item in work]
            for (path, blob), (_, value) in zip(missing, results):
                known[f"{blob}:{path}"] = value
            if cache_file:
                try:
                    cache_file.parent.mkdir(parents=True, exist_ok=True)
                    temporary = cache_file.with_suffix(f".{os.getpid()}.tmp")
                    temporary.write_text(json.dumps(dict(format=FORMAT, files=known), ensure_ascii=False), "utf-8")
                    temporary.replace(cache_file)
                except OSError:
                    pass
        self.files = {p: known[f"{b}:{p}"] for p, b in self.blobs.items() if known.get(f"{b}:{p}")}
        self._link()

    def _cache_file(self):
        try:
            return Path(git(self.repo, "rev-parse", "--path-format=absolute", "--git-path", "hrm-impact-index.json").strip())
        except subprocess.CalledProcessError:
            return None

    def _link(self):
        self.modules = {}
        for path in self.files:
            name = path[:-3].replace("/", ".")
            self.modules[name[:-9] if name.endswith(".__init__") else name] = path
        self.methods = {}
        for path, item in self.files.items():
            if path.startswith("tests/"):
                continue
            for qual in item["functions"]:
                if "." in qual:          # 不知道物件是什麼時，``x.name`` 只可能是類別的方法
                    self.methods.setdefault(qual.rsplit(".", 1)[-1], []).append((path, qual))
        self.importers = {}
        for path, item in self.files.items():
            for module, name, _ in item["imports"]:
                for target in {self.modules.get(module), self.modules.get(f"{module}.{name}") if name else None}:
                    if target and target != path:
                        self.importers.setdefault(target, set()).add(path)
            for text in item["strings"]:
                target = self.modules.get(text)
                if target and target != path:
                    self.importers.setdefault(target, set()).add(path)

    def targets(self, path, reference, imports=None):
        """一個參照可能指向的 (檔案, 函式)。只在能確定，或候選不超過三個時才算。"""
        item = self.files[path]
        functions = item["functions"]
        head, _, tail = reference.partition(".")
        if imports is None:
            imports = {alias: (module, name) for module, name, alias in item["imports"]}
        if not tail:
            if head in functions:
                return [(path, head)]
            if head in imports:
                module, name = imports[head]
                target = self.modules.get(module)
                if target and name:
                    known = self.files[target]["functions"]
                    if name in known:
                        return [(target, name)]
                    if f"{name}.__init__" in known:
                        return [(target, f"{name}.__init__")]
            if f"{head}.__init__" in functions:
                return [(path, f"{head}.__init__")]
            return []
        if head in imports:
            module, name = imports[head]
            target = self.modules.get(f"{module}.{name}" if name else module)
            if target:
                known = self.files[target]["functions"]
                if tail in known:
                    return [(target, tail)]
                return []
        if head in ("self", "cls"):
            own = [(path, q) for q in functions if q.endswith("." + tail) and q.count(".") == 1]
            if own:
                return own[:3]
        candidates = self.methods.get(tail, ())
        return list(candidates) if len(candidates) <= 3 else []

    def edges(self):
        """參照圖：{(檔案, 函式): {(檔案, 函式)}}，包含 connect(self.x) 這類回呼參照。"""
        if hasattr(self, "_edges"):
            return self._edges
        out, back = {}, {}
        for path, item in self.files.items():
            if path.startswith("tests/"):
                continue
            imports = {alias: (module, name) for module, name, alias in item["imports"]}
            for qual, references in item["references"].items():
                found = set()
                for reference in references:
                    found.update(self.targets(path, reference, imports))
                found.discard((path, qual))
                if found:
                    out[path, qual] = found
                    for target in found:
                        back.setdefault(target, set()).add((path, qual))
        self._edges, self._back = out, back
        return out

    def callers(self):
        self.edges()
        return self._back
