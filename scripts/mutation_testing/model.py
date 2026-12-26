"""變異的資料模型：一個變異 = 對若干檔案的若干段文字替換，可重現、可序列化。"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict

# 結果分類（與報告一致）。
KILLED = "killed"                    # 有測試因這個變異而失敗
SURVIVED = "survived"                # 相關測試全部照常通過
NO_COVERAGE = "no_coverage"          # 沒有任何通過基準的測試執行到這一行
EQUIVALENT = "equivalent"            # 位元組碼相同，或人工判定行為等價
INVALID = "invalid"                  # 變異無法套用（文字已變、無法對應）
COMPILE_ERROR = "compile_error"      # 變異後的原始碼不能編譯
ENVIRONMENT = "environment_blocked"  # 測試程序無法啟動、收集失敗或工作者中斷
UNSTABLE = "unstable"                # 殺死它的測試在未變異時也會失敗
TIMEOUT = "timeout"                  # 超過基準時間推得的上限
STATUSES = (KILLED, SURVIVED, NO_COVERAGE, EQUIVALENT, INVALID, COMPILE_ERROR,
            ENVIRONMENT, UNSTABLE, TIMEOUT)


@dataclass
class Edit:
    """``path`` 內 UTF-8 位元組區間 [start, end) 換成 ``new``；``old`` 用來驗證沒有對錯位置。"""
    path: str
    start: int
    end: int
    old: str
    new: str


@dataclass
class Mutant:
    path: str
    qualname: str
    line: int
    operator: str
    category: str
    edits: list
    hot: bool = False           # 可在 fork 後直接換函式碼物件
    group: str = ""             # 風險分組（targets.py）
    ident: str = ""
    note: str = ""
    lines: list = field(default_factory=list)  # 需要被測試執行到的行

    def __post_init__(self):
        self.edits = [e if isinstance(e, Edit) else Edit(**e) for e in self.edits]
        self.lines = list(self.lines) or [self.line]

    def as_dict(self):
        return asdict(self)

    @property
    def label(self):
        first = self.edits[0]
        return f"{self.path}:{self.line} {self.qualname} [{self.operator}] {short(first.old)} -> {short(first.new)}"


def short(text, limit=70):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def apply_edits(source: bytes, edits) -> bytes:
    """套用同一檔案的編輯；區間必須仍是當初的文字。"""
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        old = edit.old.encode("utf-8")
        if source[edit.start:edit.end] != old:
            raise ValueError(f"{edit.path}: text at {edit.start} is no longer {short(edit.old)!r}")
        source = source[:edit.start] + edit.new.encode("utf-8") + source[edit.end:]
    return source


def stable_id(path, qualname, operator, old, new, occurrence):
    """不含行號：上方加減幾行不會讓同一個變異換編號。"""
    digest = hashlib.sha256(json.dumps([path, qualname, operator, old, new, occurrence],
                                       ensure_ascii=False).encode("utf-8")).hexdigest()
    return digest[:16]
