"""pytest 外掛：記錄每個測試的結果、斷言次數與執行到的產品程式碼行。

基準與每個變異都用同一個外掛執行，所以兩邊的條件相同。
"""
from __future__ import annotations

import threading
import sys
import time

import pytest


COUNTER = "@mutation_testing_assert"


def count_assert_statements(count):
    """測試裡每個 ``assert`` 執行前先呼叫 ``count``。

    不用 pytest 的 ``pytest_assertion_pass``：它會把比較的物件都轉成文字，而有些產品物件
    被完整讀取後就換一條路走，等於觀察改變了行為。
    """
    import ast
    import builtins
    from _pytest.assertion import rewrite
    setattr(builtins, COUNTER, count)
    if getattr(rewrite.AssertionRewriter.visit_Assert, "_mutation_counted", False):
        return
    original = rewrite.AssertionRewriter.visit_Assert

    def visit_Assert(self, node):
        call = ast.Expr(ast.Call(ast.Name(COUNTER, ast.Load()), [], []))
        for part in ast.walk(call):
            if isinstance(part, (ast.expr, ast.stmt)):
                ast.copy_location(part, node)
        return [call, *original(self, node)]
    visit_Assert._mutation_counted = True
    rewrite.AssertionRewriter.visit_Assert = visit_Assert
    rewrite.PYC_TAIL = "-mutation" + rewrite.PYC_TAIL  # 不和一般 pytest 共用改寫後的快取


class Recorder:
    """收集每個測試的結果。``counts`` 是實際執行過的斷言數，不是原始碼裡寫了幾個。"""

    def __init__(self, coverage=None, stop_at_failure=False, only=None, on_result=None):
        self.coverage = coverage
        self.stop_at_failure = stop_at_failure
        self.only = set(only) if only is not None else None
        self.on_result = on_result
        self.tests = {}
        self.collect_errors = []
        self._current = None
        self._patch_assertion_helpers()

    # ---- 斷言計數 -------------------------------------------------------
    def _count(self, kind):
        row = self.tests.get(self._current)
        if row is not None:
            row["counts"][kind] = row["counts"].get(kind, 0) + 1

    def _patch_assertion_helpers(self):
        """unittest、pytest.raises 與 mock.assert_* 不經過斷言改寫，另外計數。"""
        import unittest
        from unittest import mock
        recorder = self

        def counted(function, kind):
            def wrapper(*args, **kwargs):
                recorder._count(kind)
                return function(*args, **kwargs)
            wrapper._mutation_counted = True
            wrapper.__wrapped__ = function
            return wrapper

        for name in dir(unittest.TestCase):
            if name.startswith("assert") and callable(getattr(unittest.TestCase, name)):
                method = getattr(unittest.TestCase, name)
                if not hasattr(method, "_mutation_counted"):
                    setattr(unittest.TestCase, name, counted(method, "assert"))
        for name in dir(mock.NonCallableMock):
            if name.startswith("assert_"):
                method = getattr(mock.NonCallableMock, name)
                if not hasattr(method, "_mutation_counted"):
                    setattr(mock.NonCallableMock, name, counted(method, "mock_assert"))
        if not hasattr(pytest.raises, "_mutation_counted"):
            pytest.raises = counted(pytest.raises, "raises")
        count_assert_statements(lambda: recorder._count("assert"))

    # ---- 收集 -----------------------------------------------------------
    def pytest_collectreport(self, report):
        if report.failed:
            self.collect_errors.append([report.nodeid, _message(report)])

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        if self.only is not None:
            order = {name: index for index, name in enumerate(self.only_order)} if hasattr(self, "only_order") else None
            items[:] = [item for item in items if item.nodeid in self.only]
            if order:
                items.sort(key=lambda item: order[item.nodeid])

    # ---- 執行 -----------------------------------------------------------
    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item, nextitem):
        self._current = item.nodeid
        self.tests[item.nodeid] = {"outcome": "passed", "seconds": 0.0, "counts": {}}
        if self.coverage is not None:
            trace_qt_threads()
            self.coverage.switch_context(item.nodeid)
        began = time.perf_counter()
        yield
        row = self.tests[item.nodeid]
        row["seconds"] = round(time.perf_counter() - began, 4)
        if self.coverage is not None:
            self.coverage.switch_context("")
        self._current = None
        if self.on_result:
            self.on_result(item.nodeid, row)
        if self.stop_at_failure and row["outcome"] in ("failed", "error"):
            item.session.shouldstop = "mutant killed"

    def pytest_runtest_logreport(self, report):
        row = self.tests.get(report.nodeid)
        if row is None:
            return
        if report.failed:
            row["outcome"] = "failed" if report.when == "call" else "error"
            row.setdefault("message", _message(report))
            row.setdefault("kind", _kind(report))
        elif report.skipped and row["outcome"] == "passed":
            row["outcome"] = "xfailed" if hasattr(report, "wasxfail") else "skipped"
            row["message"] = _message(report)


def _message(report):
    crash = getattr(getattr(report, "longrepr", None), "reprcrash", None)
    text = crash.message if crash is not None else str(getattr(report, "longrepr", "") or "")
    if isinstance(report.longrepr, tuple):
        text = str(report.longrepr[-1])
    return text[:400]


def _kind(report):
    """assert = 測試的檢查發現了錯誤；exception = 程式自己先壞掉。"""
    message = _message(report)
    head = message.split(":", 1)[0].strip()
    if message.startswith("assert") or head in ("AssertionError", "Failed") or "DID NOT RAISE" in message:
        return "assert"
    return "exception"


_TRACED = set()


def trace_qt_threads():
    """QThread / QRunnable 的 Python ``run`` 不經 threading，coverage 預設看不到。"""
    QtCore = sys.modules.get("PySide6.QtCore")
    if QtCore is None:
        return
    pending = [QtCore.QThread, QtCore.QRunnable]
    while pending:
        base = pending.pop()
        for cls in base.__subclasses__():
            pending.append(cls)
            run = cls.__dict__.get("run")
            if cls in _TRACED or run is None or not hasattr(run, "__code__"):
                continue
            _TRACED.add(cls)
            try:
                cls.run = _traced_run(run)
            except (TypeError, AttributeError):
                pass


def _traced_run(run):
    def traced(self, *args, **kwargs):
        hook = getattr(threading, "_trace_hook", None)
        if hook is not None and sys.gettrace() is None:
            sys.settrace(hook)
        return run(self, *args, **kwargs)
    traced.__wrapped__ = run
    traced.__name__ = getattr(run, "__name__", "run")
    return traced


class MutantServer:
    """收集一次測試，之後每個變異 fork 一次：省下重複匯入與收集的時間。"""

    def __init__(self, job, emit, runtime):
        self.job, self.emit, self.runtime = job, emit, runtime

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtestloop(self, session):
        if session.testsfailed and not session.items:
            self.emit(event="collect_failed", detail="collection errors")
            return True
        items = {item.nodeid: item for item in session.items}
        self.runtime.serve(self.job, items, session, self.emit)
        return True
