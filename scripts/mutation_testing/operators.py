"""由 AST 找出變異點，再以原始碼文字替換表示。

算子分兩層：一般語意（比較、加減、布林、刪除敘述），以及本產品的領域錯誤
（鎖定、版本、保存、交易驗證、取消、部分回覆、ID 對位、增益、影格、快取、錯誤當成功）。
同一段程式只產生行為可能不同的變異；純介面文案、記錄檔與型別註記一律跳過。
"""
from __future__ import annotations

import ast
import re
from collections import Counter

try:
    from .model import Edit, Mutant, stable_id
except ImportError:  # worker 端以頂層模組載入
    from model import Edit, Mutant, stable_id

# 任務列出的 17 類，加上兩類一般變異。
CATEGORIES = {
    "condition_inverted": "比較條件反轉",
    "boundary": "大於改為大於等於",
    "time_shift": "開始／結束時間偏移",
    "arithmetic_swap": "加減符號交換",
    "ignore_field": "忽略某個欄位",
    "lock_check": "移除鎖定檢查",
    "version_check": "移除版本檢查",
    "skip_save": "略過一次保存",
    "skip_validation": "關閉交易驗證",
    "early_return": "提前返回",
    "cancel_ineffective": "取消操作失效",
    "partial_response": "忽略部分回覆",
    "id_mapping": "穩定 ID 映射錯誤",
    "gain": "音訊增益錯誤",
    "frame_off_by_one": "幀數偏移一格",
    "cache_invalidation": "快取失效條件錯誤",
    "failure_as_success": "將錯誤條目視為成功",
    "statement_removed": "刪除敘述",
    "constant": "常數改變",
}

LOCK = re.compile(r"(^|_)(un)?lock(ed|s)?($|_)|locked|frozen|protected|read_?only|editable|DISABLED_KEY", re.I)
VERSION = re.compile(r"version|revision|generation|epoch|stale|expected|fingerprint|identity|schema|token$|stamp|serial", re.I)
CANCEL = re.compile(r"cancel|abort|interrupt|stop_?(requested|event|flag)|stopped|stopping|closing", re.I)
CACHE = re.compile(r"cache|memo(?!ry)|(^|_)hit($|_)|fresh|mtime|invalidat|(^|_)dirty|digest|sha256|signature", re.I)
SAVE = re.compile(r"(^|_)(save|saved|autosave|persist|write|flush|fsync|publish|commit|checkpoint|journal|replace_atomic|store|record|append)", re.I)
VALIDATE = re.compile(r"validat|verif|(^|_)check|ensure|require|guard|integrity|assert_|consisten|rollback|restore", re.I)
GAIN = re.compile(r"gain|volume|loud|(^|_)db($|_)|amplitude|mute|solo|envelope", re.I)
FRAME = re.compile(r"frame|fps|(^|_)pts", re.I)
REPLY = re.compile(r"respon|repl(y|ies)|items?$|rows?$|results?$|chunks?$|batch|blocks?$|records?$|entries|answers?|pages?$|parts?$|cues?$|segments?$|clips?$|words?$|units?$", re.I)
START_END = re.compile(r"(^|_)(start|end|begin|stop|in|out|from|to|left|right|onset|offset|playhead|position|point)(_ms|_s|_us|_sec|_seconds|_frame|_time)?$", re.I)
FAILURE_WORDS = {"failed": "success", "failure": "success", "error": "ok", "partial": "complete", "incomplete": "complete",
                 "cancelled": "completed", "canceled": "completed", "invalid": "valid", "unavailable": "ready",
                 "blocked": "ready", "missing": "ready", "rejected": "accepted", "stale": "current"}

ARID_CALLS = re.compile(
    r"^(log|logger|_log|_logger|LOG|LOGGER|logging)$|^(print|warn|tr|_tr|perf_counter|monotonic|setToolTip|setStyleSheet|"
    r"setObjectName|setStatusTip|setWhatsThis|setAccessibleName|setAccessibleDescription|setContentsMargins|setSpacing|"
    r"setMinimumWidth|setMinimumHeight|setFixedSize|setFixedWidth|setFixedHeight|setCursor|setAlignment|setWordWrap|"
    r"adjustSize|updateGeometry|debug|info|warning|exception|filterwarnings|trace|breadcrumb|deleteLater)$")
SWAPS = [("start", "end"), ("timeline_in", "timeline_out"), ("source_in", "source_out"), ("left", "right"), ("first", "last")]
COMPARE_TEXT = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=",
                ast.Is: "is", ast.IsNot: "is not", ast.In: "in", ast.NotIn: "not in"}
BOUNDARY = {ast.Lt: "<=", ast.LtE: "<", ast.Gt: ">=", ast.GtE: ">"}
INVERSE = {ast.Lt: ">=", ast.LtE: ">", ast.Gt: "<=", ast.GtE: "<", ast.Eq: "!=", ast.NotEq: "==",
           ast.Is: "is not", ast.IsNot: "is", ast.In: "not in", ast.NotIn: "in"}


def identifiers(node):
    found = []
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            found.append(child.id)
        elif isinstance(child, ast.Attribute):
            found.append(child.attr)
        elif isinstance(child, ast.arg):
            found.append(child.arg)
        elif isinstance(child, ast.Constant) and isinstance(child.value, str) and child.value.isidentifier():
            found.append(child.value)
    return found


def matches(pattern, names):
    return any(pattern.search(name) for name in names)


def callee(node):
    function = node.func
    if isinstance(function, ast.Attribute):
        return function.attr
    if isinstance(function, ast.Name):
        return function.id
    return ""


def is_diagnostic(node):
    """寫進記錄、計時或診斷計數的東西；改了它使用者看不出差別。"""
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return isinstance(node, ast.Name) and bool(re.match(r"^_?(log(ger|ging)?|trace|telemetry)$", node.id, re.I))


def is_arid_call(node):
    return bool(ARID_CALLS.search(callee(node))) or is_diagnostic(node.func)


def guard_category(names, default="condition_inverted"):
    """條件式屬於哪一種保護；依產品風險由高到低比對。"""
    for pattern, name in ((LOCK, "lock_check"), (CANCEL, "cancel_ineffective"), (VERSION, "version_check"),
                          (CACHE, "cache_invalidation")):
        if matches(pattern, names):
            return name
    return default


class Generator(ast.NodeVisitor):
    def __init__(self, path, source: bytes):
        self.path, self.source = path, source
        self.tree = ast.parse(source)
        self.offsets = [0]
        for line in source.splitlines(keepends=True):
            self.offsets.append(self.offsets[-1] + len(line))
        self.scope = []       # (名稱, 節點)
        self.functions = 0
        self.statement = None
        self.mutants = []
        self.seen = Counter()

    # ---- 文字工具 --------------------------------------------------------
    def span(self, node):
        return (self.offsets[node.lineno - 1] + node.col_offset, self.offsets[node.end_lineno - 1] + node.end_col_offset)

    def text(self, node):
        start, end = self.span(node)
        return self.source[start:end].decode("utf-8")

    def add(self, node, new, operator, category, span=None, line=None):
        start, end = span or self.span(node)
        old = self.source[start:end].decode("utf-8")
        if old == new:
            return
        qualname = ".".join(name for name, _ in self.scope) or "<module>"
        key = (qualname, operator, old, new)
        occurrence = self.seen[key]
        self.seen[key] += 1
        line = line or node.lineno
        lines = [line]
        if self.statement is not None and self.statement.lineno not in lines:
            lines.append(self.statement.lineno)
        self.mutants.append(Mutant(
            path=self.path, qualname=qualname, line=line, operator=operator, category=category,
            edits=[Edit(self.path, start, end, old, new)], hot=self.functions > 0,
            ident=stable_id(self.path, qualname, operator, old, new, occurrence), lines=lines))

    # ---- 範圍 -------------------------------------------------------------
    def visit_ClassDef(self, node):
        self.scope.append((node.name, node))
        for child in node.body:
            self.visit(child)
        self.scope.pop()

    def visit_FunctionDef(self, node):
        if node.name in ("__repr__", "__str__") or any("overload" in ast.dump(d) for d in node.decorator_list):
            return
        previous = self.statement
        # 預設值在定義時求值：屬於外層範圍。
        for default in [*node.args.defaults, *[d for d in node.args.kw_defaults if d is not None]]:
            self.statement = node
            self.visit(default)
        self.scope.append((node.name, node))
        self.functions += 1
        self.whole_function(node)
        for child in node.body:
            self.visit(child)
        self.functions -= 1
        self.scope.pop()
        self.statement = previous

    visit_AsyncFunctionDef = visit_FunctionDef

    def whole_function(self, node):
        """整個函式不做事／回傳空值：最直接的「有執行但沒人檢查」探針。"""
        body = [item for item in node.body if not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant))]
        if not body or (len(body) == 1 and isinstance(body[0], (ast.Pass, ast.Raise))):
            return
        first = body[0]
        if len(body) == 1 and isinstance(first, ast.Return) and (first.value is None or isinstance(first.value, ast.Constant)):
            return
        names = [node.name]
        category = "early_return"
        if matches(SAVE, names):
            category = "skip_save"
        elif matches(VALIDATE, names):
            category = "skip_validation"
        elif matches(CANCEL, names):
            category = "cancel_ineffective"
        start, _ = self.span(first)
        line_start = self.offsets[first.lineno - 1]
        own_line = not self.source[line_start:start].strip()
        joint = "\n" + self.source[line_start:start].decode("utf-8") if own_line else "; "
        previous, self.statement = self.statement, first
        self.add(first, "return None" + joint, "function_returns_none", category, span=(start, start))
        returns = [child for child in ast.walk(node) if isinstance(child, ast.Return) and child.value is not None]
        if returns and all(isinstance(r.value, (ast.Compare, ast.BoolOp)) or isinstance(r.value, ast.Constant)
                           and isinstance(r.value.value, bool) or isinstance(r.value, ast.UnaryOp) and isinstance(r.value.op, ast.Not)
                           for r in returns):
            self.add(first, "return True" + joint, "function_returns_true", category, span=(start, start))
        self.statement = previous

    # ---- 敘述 --------------------------------------------------------------
    def visit(self, node):
        if isinstance(node, ast.stmt) and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            previous, self.statement = self.statement, node
            super().visit(node)
            self.statement = previous
            return
        return super().visit(node)

    def visit_Import(self, node):
        pass

    visit_ImportFrom = visit_Global = visit_Nonlocal = visit_Import

    def visit_Expr(self, node):
        if isinstance(node.value, ast.Constant):
            return
        call = node.value.value if isinstance(node.value, ast.Await) else node.value
        if isinstance(call, ast.Call):
            if is_arid_call(call):
                return
            name = callee(call)
            if name in ("__init__", "super"):
                self.generic_visit(node)
                return
            names = [name]
            category = "statement_removed"
            if matches(VALIDATE, names):
                category = "skip_validation"
            elif matches(CANCEL, names):
                category = "cancel_ineffective"
            elif matches(CACHE, names + identifiers(call.func)) or name in ("clear", "pop") and matches(CACHE, identifiers(call)):
                category = "cache_invalidation"
            elif matches(SAVE, names):
                category = "skip_save"
            elif matches(LOCK, names):
                category = "lock_check"
            self.add(node, "pass", "call_removed", category)
        self.generic_visit(node)

    def visit_Assign(self, node):
        target = node.targets[0]
        if not isinstance(target, ast.Name) and is_diagnostic(target):
            return
        if isinstance(target, ast.Name) and target.id == "__all__":  # 只影響 import *，沒有產品行為
            return
        if len(node.targets) == 1 and isinstance(target, (ast.Attribute, ast.Subscript)) and self.functions:
            names = identifiers(target)
            in_init = self.scope and self.scope[-1][0] == "__init__"
            if not in_init:
                category = guard_category(names, "ignore_field")
                if matches(GAIN, names):
                    category = "gain"
                self.add(node, "pass", "assignment_removed", category)
        self.shift_value(target, node.value)
        self.visit(node.value)
        for item in node.targets:
            if isinstance(item, ast.Subscript):
                self.visit(item.slice)

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.shift_value(node.target, node.value)
            self.visit(node.value)

    def visit_AugAssign(self, node):
        if not isinstance(node.target, ast.Name) and is_diagnostic(node.target):
            return
        swap = {ast.Add: "-=", ast.Sub: "+=", ast.Mult: "/=", ast.Div: "*="}.get(type(node.op))
        text_like = isinstance(node.value, (ast.JoinedStr, ast.List, ast.Tuple, ast.ListComp)) or (
            isinstance(node.value, ast.Constant) and isinstance(node.value.value, (str, bytes)))
        if swap and not text_like:
            start, end = self.span(node.target)[1], self.span(node.value)[0]
            old = self.source[start:end].decode("utf-8")
            new = re.sub(r"[-+*/]=", swap, old, count=1)
            names = identifiers(node)
            self.add(node, new, "augmented_swap", "gain" if matches(GAIN, names) else "arithmetic_swap", span=(start, end))
        self.visit(node.value)

    def visit_Raise(self, node):
        if self.functions and node.exc is not None:
            names = identifiers(node.exc)
            category = "cancel_ineffective" if matches(CANCEL, names) else "skip_validation"
            self.add(node, "pass", "raise_removed", category)

    def visit_Assert(self, node):
        if self.functions:
            self.add(node, "pass", "assert_removed", "skip_validation")

    def visit_Continue(self, node):
        self.add(node, "pass", "continue_removed", "partial_response")

    def visit_Break(self, node):
        self.add(node, "pass", "break_removed", "statement_removed")

    def visit_Return(self, node):
        value = node.value
        if value is None:
            return
        if isinstance(value, ast.Constant) and isinstance(value.value, bool):
            category = "failure_as_success" if value.value is False else "condition_inverted"
            self.add(value, str(not value.value), "return_flipped", category)
            return
        if not isinstance(value, ast.Constant):
            self.shift_value(ast.Name(id=self.scope[-1][0] if self.scope else "", ctx=ast.Store()), value)
        self.visit(value)

    def visit_If(self, node):
        if isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
            return
        self.condition(node.test, node.body)
        self.generic_visit(node)

    def visit_While(self, node):
        self.condition(node.test, node.body)
        self.generic_visit(node)

    def visit_IfExp(self, node):
        self.condition(node.test, [])
        self.generic_visit(node)

    def condition(self, test, body):
        names = identifiers(test)
        category = guard_category(names)
        leaves = bool(body) and isinstance(body[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break))
        if isinstance(test, ast.Constant):
            return
        if leaves and category == "condition_inverted":
            category = "skip_validation"
        if leaves or category not in ("condition_inverted",):
            # 移除保護：條件永遠不成立。
            self.add(test, "False", "guard_disabled", category)
        if not isinstance(test, (ast.Compare, ast.BoolOp)):
            self.add(test, f"(not ({self.text(test)}))" if not isinstance(test, ast.UnaryOp) else f"({self.text(test.operand)})",
                     "condition_negated", category if category != "skip_validation" else "condition_inverted")

    def visit_For(self, node):
        self.partial(node.iter)
        self.generic_visit(node)

    def visit_comprehension(self, node):
        self.partial(node.iter)
        for test in node.ifs:
            names = identifiers(test)
            self.add(test, "True", "filter_removed", guard_category(names, "ignore_field"))
        self.generic_visit(node)

    def partial(self, iterable):
        names = identifiers(iterable)
        if isinstance(iterable, ast.Call) and callee(iterable) in ("range", "count", "iter", "walk"):
            return
        if isinstance(iterable, (ast.Tuple, ast.List)) and all(isinstance(e, ast.Constant) for e in iterable.elts):
            return
        if matches(REPLY, names):
            self.add(iterable, f"list({self.text(iterable)})[:-1]", "last_item_dropped", "partial_response")

    # ---- 運算式 ------------------------------------------------------------
    def visit_Compare(self, node):
        left = node.left
        names = identifiers(node)
        category = guard_category(names)
        for operator, right in zip(node.ops, node.comparators):
            start, end = self.span(left)[1], self.span(right)[0]
            gap = self.source[start:end].decode("utf-8")
            text = COMPARE_TEXT[type(operator)]
            pattern = r"(?<![=!<>])" + re.escape(text).replace(r"\ ", r"\s+") + r"(?![=<>])" if not text[0].isalpha() \
                else r"\b" + text.replace(" ", r"\s+") + r"\b"
            for table, name, kind in ((BOUNDARY, "boundary", "boundary"), (INVERSE, "comparison_inverted", category)):
                new_text = table.get(type(operator))
                if new_text is None:
                    continue
                if kind == "boundary" and matches(FRAME, names):
                    kind = "frame_off_by_one"
                new, count = re.subn(pattern, new_text, gap, count=1)
                if count:
                    self.add(right, new, name, kind, span=(start, end), line=right.lineno)
            left = right
        self.generic_visit(node)

    def visit_BoolOp(self, node):
        word, other = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
        for index, value in enumerate(node.values):
            rest = [self.text(item) for position, item in enumerate(node.values) if position != index]
            joined = f" {word} ".join(f"({item})" for item in rest)
            category = guard_category(identifiers(value), "ignore_field")
            self.add(node, f"({joined})", "operand_dropped", category, line=value.lineno)
        if len(node.values) == 2 and not self.is_default(node):
            left, right = node.values
            start, end = self.span(left)[1], self.span(right)[0]
            gap = self.source[start:end].decode("utf-8")
            new, count = re.subn(rf"\b{word}\b", other, gap, count=1)
            if count:
                self.add(node, new, "boolean_swapped", guard_category(identifiers(node)), span=(start, end))
        self.generic_visit(node)

    @staticmethod
    def is_default(node):
        """``x or 0`` 是預設值寫法，換成 and 只會製造雜訊。"""
        return isinstance(node.op, ast.Or) and isinstance(node.values[-1], (ast.Constant, ast.Dict, ast.List, ast.Tuple))

    def visit_UnaryOp(self, node):
        if isinstance(node.op, ast.Not):
            self.add(node, f"({self.text(node.operand)})", "not_removed", guard_category(identifiers(node.operand)))
        elif isinstance(node.op, ast.USub) and not isinstance(node.operand, ast.Constant):
            self.add(node, f"({self.text(node.operand)})", "negation_removed", "arithmetic_swap")
        self.generic_visit(node)

    def visit_BinOp(self, node):
        swap = {ast.Add: "-", ast.Sub: "+", ast.Mult: "/", ast.Div: "*", ast.FloorDiv: "/", ast.Mod: "//"}.get(type(node.op))
        names = identifiers(node)
        if swap and not self.is_text(node.left) and not self.is_text(node.right):
            start, end = self.span(node.left)[1], self.span(node.right)[0]
            gap = self.source[start:end].decode("utf-8")
            token = {ast.Add: r"\+", ast.Sub: "-", ast.Mult: r"\*", ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%"}[type(node.op)]
            new, count = re.subn(token, swap, gap, count=1)
            if count:
                category = "gain" if matches(GAIN, names) else "arithmetic_swap"
                self.add(node, new, "arithmetic_swap", category, span=(start, end), line=node.right.lineno)
        if isinstance(node.op, ast.Mult) and matches(GAIN, names):
            for keep, gone in ((node.left, node.right), (node.right, node.left)):
                if matches(GAIN, identifiers(gone)):
                    self.add(node, f"({self.text(keep)})", "gain_ignored", "gain")
        self.generic_visit(node)

    @staticmethod
    def is_text(node):
        return isinstance(node, (ast.JoinedStr, ast.List, ast.Tuple, ast.ListComp, ast.Dict, ast.Set)) or (
            isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)))

    def visit_Call(self, node):
        if is_arid_call(node):
            return
        name = callee(node)
        names = identifiers(node)
        plain = isinstance(node.func, ast.Name)
        if plain and name in ("min", "max") and len(node.args) > 1:
            self.add(node.func, "max" if name == "min" else "min", "min_max_swapped", "time_shift")
        if name in ("floor", "ceil"):
            new = self.text(node.func)
            new = new.replace("floor", "ceil") if name == "floor" else new.replace("ceil", "floor")
            self.add(node.func, new, "floor_ceil_swapped", "frame_off_by_one")
        if plain and name in ("round", "int") and matches(FRAME, names):
            self.add(node, f"({self.text(node)} + 1)", "frame_plus_one", "frame_off_by_one")
        if plain and name == "enumerate" and len(node.args) == 1 and not node.keywords:
            self.add(node, f"enumerate({self.text(node.args[0])}, 1)", "index_shifted", "id_mapping")
        if plain and name == "zip" and len(node.args) == 2 and not any(isinstance(a, ast.Starred) for a in node.args):
            self.add(node, f"zip({self.text(node.args[0])}, list({self.text(node.args[1])})[1:])", "pairs_misaligned", "id_mapping")
        if plain and name == "sorted" and node.keywords:
            self.add(node, f"list({self.text(node.args[0])})", "sort_removed", "id_mapping") if node.args else None
        if isinstance(node.func, ast.Attribute) and name == "get" and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str) and len(node.args) <= 2:
            default = self.text(node.args[1]) if len(node.args) == 2 else "None"
            key = node.args[0].value
            self.add(node, f"({default})", "field_ignored", guard_category([key], "ignore_field"))
        if name in ("replace", "_replace") and node.keywords and len(node.keywords) > 1:
            for keyword in node.keywords:
                if keyword.arg:
                    self.drop_argument(node, keyword)
        for keyword in node.keywords:
            if keyword.arg:
                self.shift_value(ast.Name(id=keyword.arg, ctx=ast.Store()), keyword.value)
                if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                    category = "failure_as_success" if keyword.arg in ("ok", "success", "passed", "complete") \
                        else guard_category([keyword.arg], "constant")
                    self.add(keyword.value, str(not keyword.value.value), "flag_flipped", category)
        self.generic_visit(node)

    def drop_argument(self, call, keyword):
        start, end = self.span(keyword.value)
        # keyword 節點自己帶有 arg= 的起點。
        start = self.offsets[keyword.lineno - 1] + keyword.col_offset
        tail = self.source[end:]
        match = re.match(rb"\s*,\s*", tail)
        if match:
            end += match.end()
        else:
            head = re.search(rb",\s*$", self.source[:start])
            if head is None:
                return
            start = head.start()
        self.add(call, "", "field_not_updated", guard_category([keyword.arg], "ignore_field"), span=(start, end),
                 line=keyword.lineno)

    def visit_Dict(self, node):
        entries = [(key, value) for key, value in zip(node.keys, node.values)
                   if isinstance(key, ast.Constant) and isinstance(key.value, str)]
        if len(entries) == len(node.keys) and 2 <= len(entries) <= 40:
            for index, (key, value) in enumerate(entries):
                start, end = self.span(key)[0], self.span(value)[1]
                match = re.match(rb"\s*,", self.source[end:])
                if match:
                    end += match.end()
                elif index == 0 or self.source[end:end + 1] == b")":
                    continue
                self.add(node, "", "dict_field_dropped", guard_category([key.value], "ignore_field"), span=(start, end),
                         line=key.lineno)
        for key, value in entries:
            self.shift_value(ast.Name(id=key.value, ctx=ast.Store()), value)
        self.generic_visit(node)

    def visit_Tuple(self, node):
        self.field_list(node)
        self.generic_visit(node)

    visit_List = visit_Set = visit_Tuple

    def field_list(self, node):
        """('timeline_in_ms', 'timeline_out_ms', ...) 之類的欄位清單少一個。"""
        elements = node.elts
        if not 3 <= len(elements) <= 60 or not all(isinstance(e, ast.Constant) and isinstance(e.value, str)
                                                   and e.value.isidentifier() for e in elements):
            return
        for element in elements[:-1]:
            start, end = self.span(element)
            match = re.match(rb"\s*,\s*", self.source[end:])
            if match:
                self.add(element, "", "listed_field_dropped", guard_category([element.value], "ignore_field"),
                         span=(start, end + match.end()))

    def visit_Attribute(self, node):
        if isinstance(node.ctx, ast.Load):
            for left, right in SWAPS:
                for one, two in ((left, right), (right, left)):
                    if re.fullmatch(rf"(.*_)?{one}(_ms|_s|_us|_frame)?", node.attr) and re.search(r"_ms$|_s$|_us$|_frame$|^(start|end)$", node.attr):
                        _, end = self.span(node)
                        size = len(node.attr.encode("utf-8"))
                        new = node.attr.replace(one, two, 1)
                        self.add(node, new, "start_end_swapped", "time_shift", span=(end - size, end), line=node.end_lineno)
                        break
        self.generic_visit(node)

    def visit_Subscript(self, node):
        if isinstance(node.ctx, ast.Load) and isinstance(node.slice, ast.Name) and re.search(r"^(i|j|k|idx|index|row|position|n)$", node.slice.id):
            self.add(node.slice, f"{node.slice.id} - 1", "index_shifted", "id_mapping")
        self.generic_visit(node)

    def visit_Constant(self, node):
        value = node.value
        if isinstance(value, bool) or value is None or isinstance(value, bytes) or value is Ellipsis:
            return
        if isinstance(value, str):
            if value in FAILURE_WORDS:
                self.add(node, repr(FAILURE_WORDS[value]), "failure_renamed", "failure_as_success")
            return
        if isinstance(value, int) and abs(value) <= 100000:
            self.add(node, str(value + 1), "integer_plus_one", "constant")
        elif isinstance(value, float):
            self.add(node, repr(value * 2 if value else 1.0), "float_changed", "constant")

    def visit_JoinedStr(self, node):
        pass  # 文案；欄位格式錯誤通常另有邏輯覆蓋

    def visit_Lambda(self, node):
        self.visit(node.body)

    def shift_value(self, target, value):
        """把起訖時間挪一個影格（毫秒）或一格（影格／索引）。"""
        name = target.attr if isinstance(target, ast.Attribute) else target.id if isinstance(target, ast.Name) else \
            target.slice.value if isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant) else ""
        if not isinstance(name, str) or not START_END.search(name):
            return
        if isinstance(value, (ast.Constant, ast.Lambda, ast.Dict, ast.List, ast.Tuple, ast.ListComp, ast.JoinedStr,
                              ast.Set, ast.GeneratorExp, ast.DictComp)):
            return
        if name.lower().endswith("_ms"):
            amount, category = "40", "time_shift"
        elif matches(FRAME, [name]):
            amount, category = "1", "frame_off_by_one"
        elif re.search(r"(_s|_sec|_seconds|_time)$", name):
            amount, category = "0.04", "time_shift"
        elif re.search(r"(^|_)(start|end|begin|stop|onset|offset|playhead|position)$", name):
            amount, category = "1", "time_shift"
        else:
            return
        self.add(value, f"(({self.text(value)}) + {amount})", "time_shifted", category)


def generate(path: str, source: bytes):
    """產生一個檔案的全部變異（尚未依覆蓋率挑選）。"""
    generator = Generator(path, source)
    generator.visit(generator.tree)
    return generator.mutants
