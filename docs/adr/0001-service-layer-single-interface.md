# ADR-0001 服务层单一接口

- 状态：Accepted（自项目早期，持续有效）
- 影响范围：UI ↔ 字幕核心的所有交互

## 背景

UI 与 11 阶段媒体流水线直接耦合会导致：换 UI 框架（历史上 Tk→PySide6）需要重写管线调用、
状态判断退化为解析控制台输出、取消/失败隔离失控。

## 决策

`twobyteasr/service.py` 的 `run_media_queue` 是 UI 与字幕核心之间**唯一**的队列接口。
UI 只消费结构化 `PipelineEvent`，不得解析控制台文字、不得直接调用模型或字幕规则模块。
每队列一个 `RuntimeContext`（`runtime.py`）作为可变状态唯一载体。

## 后果

- 换 UI（Tk→PySide6 已发生一次）不动管线。
- `subtitle_core.py` 退化为兼容门面（只读常量 + 旧 API），新算法禁止入内。
- 事件结构演进必须向后兼容或显式版本化（参考 `asr_schema` 契约与缓存签名规则）。

## 证据

- `twobyteasr/service.py` docstring（"shared by the current Tk and future Qt UI"——Tk 一词已过时，接口原则不变）
- `docs/architecture/recognition.md` 模块职责表
- 归档报告：早期 TRANSFORM_AUDIT / REFACTOR_COMPATIBILITY_MANIFEST 记录了门面化过程
