# AGENTS.md — 2ByteASR Agent 导航与工作规则

面向在本仓库工作的 AI Agent（Codex / GLM / Grok / 任何后来者）。
本文件是协作规则入口。普通读者从 [文档首页](docs/README.md) 进入；几天后回来先看 [当前状态](docs/PROJECT_STATE.md) 与 [近期变化](docs/RECENT_CHANGES.md)。技术细节、任务与历史证据按需展开。
人类协作者也可以把它当作贡献约定的速查表。

## 这个项目是什么

2ByteASR：面向中文游戏实况的**本地**字幕流水线（Windows，Python 3.10/3.12 + PySide6 + mpv + Remotion）。
拖进视频 → MOSS 骨架 + FireRed 字级证据 + Qwen 复核的三路仲裁 → 断句/时间轴 → 剪映文稿 / SRT / 主播分轨。
Subtitle Studio 提供逐 cue 编辑、双渲染器特效预览（LIVE 近似 + 高保真）与压制导出。
分发形态：Setup / Lite / Portable（PyInstaller 冻结 + uv 环境 + 模型国内镜像下载）。

## 首次进入仓库：按此顺序读

1. 本文件
2. `docs/PROJECT_STATE.md` — **当前状态唯一事实源**（阶段、健康度、正在做什么、下一步）
3. [待办导航](docs/TASKS.md)与本次任务相关的 `docs/exec-plans/active/` 计划；全部记录可从 [总目录](docs/CATALOG.md) 查找。旧 active 不自动代表当前承诺，先核对最后进展与未验条件。
4. 与任务相关的 `docs/architecture/*.md`（recognition / studio / packaging，按需选读）
5. 需要时：`docs/KNOWN_ISSUES.md`、`docs/VERIFICATION.md`、`docs/adr/`

**默认不要读 `docs/reports/archive/`**（60+ 份历史报告，只在追溯历史根因时先查该目录下的 `INDEX.md` 定位，再读具体文件）。
旧报告写 "broken" 不代表现在 broken，写 "fixed" 不代表现在 fixed —— 一律以当前代码和测试为准。

根目录 `ARCHITECTURE.md` 是给人看的架构总览（模块地图 + 指向 `docs/architecture/`）。

## Source of Truth 层级（冲突时自上而下）

1. 当前可运行行为 / 测试
2. 当前代码
3. `docs/PROJECT_STATE.md`
4. `docs/architecture/*.md`（含根 `ARCHITECTURE.md` 总览）
5. `docs/exec-plans/active/`
6. `docs/adr/`
7. `docs/reports/archive/`（历史证据，永不作为现实依据）

## 工作规则

- **写作与检索**：遵循 [白话写作约定](docs/WRITING_GUIDE.md)。先写日期、前后变化、用户影响、实际检查和剩余事项，再放技术细节；更新现状和近期变化后运行 `python -X utf8 scripts/document_library.py build` 与 `check`。目录不另作事实来源。

- **计划**：任务涉及 >3 处有意义改动时，先在 `docs/exec-plans/active/` 建或续写 plan
  （Goal / Non-goals / Acceptance criteria / Current state / Tasks / Findings / Decisions / Blockers / Progress），
  实施过程中每个里程碑后更新，不要写完代码再补。
- **完成定义 ≠ 代码写完**：跑相关测试 → UI 改动做 runtime/visual 验证 → 逐条核对验收标准 →
  更新 `PROJECT_STATE.md` → 更新受影响的架构文档 → plan 移入 `docs/exec-plans/completed/`。
  没有验证证据不得宣称"修复/完成"。
- **默认不写新 REPORT**：结论进 `PROJECT_STATE.md` / plan / ADR。只有重大 forensic 过程、
  benchmark 数据、迁移证据需要原样保留时才写报告，并且**直接放入 `docs/reports/archive/`**
  （同时在 `INDEX.md` 加一行），不进仓库根目录。
- **提交纪律**：每完成一个可验证的里程碑就分块 `git commit`，不要让工作区累积数百个未提交文件
  （P22→P25 的教训：整个 Studio 层一度只存在于工作区，单点丢失风险）。commit 信息用中文或英文均可，但要能对应到阶段/plan。
- **临时文件纪律**：一律放 `tmp/`（已 gitignore），不要在仓库根留 `tmp_*` 文件。
- **阶段编号**：历史上有两套编号轨道并存（产品线 P0…P25.x 与工程线 P5…P9B），对照表见
  `PROJECT_STATE.md`。新工作在 active plan 里用日期+主题命名（如 `2026-09-xxx`），不要再开新编号轨道。
- **ADR**：做出"durable"的架构决策时（边界、所有权、协议、约定），写一条 ADR 到 `docs/adr/`；
  实现细节级别的决定写在 plan 的 Decisions 节即可。

## 环境与验证

- 开发/测试环境现状与重建方法见 `docs/VERIFICATION.md`（本机近期已有运行环境的记录；新机器按文档准备，不沿用早期“无现成环境”的描述）。
- 测试约定：PySide6 测试统一 `QT_QPA_PLATFORM=offscreen`；headed/像素级验收走 `scripts/verify_*_headed*.py`；
  打包验收走 EXE 进程内审计（详见 VERIFICATION.md）。
- 已知的测试坑（GDI 字体枚举崩溃、`test_studio_ui` 顺序执行崩溃等）列在 `VERIFICATION.md` 与 `KNOWN_ISSUES.md`。

## 绝对不要

- 动 `reports/`（应用输出的用户任务数据）、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`（用户数据/配置）。
- 改 Recognition 结果 schema、`.2byteasr` 工程格式、settings schema 等用户数据契约，除非任务明确要求。
- 根据旧报告回滚当前实现；先验证现状再动手。
- 把文档/治理任务膨胀成功能开发。发现的代码 bug 记入 `KNOWN_ISSUES.md` 或 active plan，不顺手大修。
- 在没有 runtime/visual 验证的情况下宣称 UI 问题已修复（合成测试通过 ≠ 用户看到的正确）。
