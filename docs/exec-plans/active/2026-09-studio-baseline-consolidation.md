# Active Plan — 2026-09 Studio 基线固化（Baseline Consolidation）

> 这是活的工作文件：每完成一个 Task 就更新 Progress；结束时移入 `completed/` 并更新 `PROJECT_STATE.md`。

## Goal

把 2026-08-21（HEAD `a520201`）之后积累的 Studio 全部工作固化为可审计、可恢复的基线：
分块提交工作区 → 重建开发测试环境 → 全量回归 → 重建 EXE 并按 Build Truth 完成 frozen 审计。

## Non-goals

- 不做任何新功能开发；不顺手重构（审计模块收敛、pipeline 拆分等留作后续批次）。
- 不发版（发版是本计划完成后的独立决定）。
- 不处理 KI-5 的五项 Recognition 待确认项（另开计划）。

## Acceptance criteria

1. `git status` 干净（或只剩明确说明的忽略项）；提交历史按逻辑分块、信息可对应到阶段。
2. dev venv（`.venv-main`）可用：pytest + PySide6 可跑。
3. 测试套件按分文件方式全量跑过一遍：全绿，或有一份明确的失败清单并归因（进 KNOWN_ISSUES）。
4. `scripts/build_desktop_exe.ps1 -Clean` 重建成功；frozen 进程内审计通过；
   `%LOCALAPPDATA%\2ByteASR\logs\build_identity.json` 的 Build ID 与源码一致。
5. `PROJECT_STATE.md` 快照更新为"基线固化完成"。

## Current state（2026-09-01）

- 工作区：79 个已跟踪文件修改（+20677/−10921）+ ~300 未跟踪（studio_* 45 模块、renderer/、~130 测试、
  ~100 verify 脚本、docs 治理产物）。详见 KI-1。
- 最新产品状态：P9B + P24/P24B/P25.3 系列源码层收尾完成（tmp_p25_* 日志，2026-09-01）。
- 测试：本机无 dev venv（KI-2）；最后一次全量证据是各轮报告中的分文件结果。

## Tasks

- [ ] T1 分块提交（建议块序）：
  1. `docs`（本轮治理 + 归档报告 + .gitignore + ARCHITECTURE 重写 + AGENTS.md）
  2. `renderer/` Remotion 源 + 视觉层（advanced_*、visual_*、live_layer_cache、motion_library、style_*、effect_dsl）
  3. `twobyteasr/studio_*` + playback/media/runtime 服务族 + `design/`
  4. 根 worker 脚本 + `tests/`（新测试文件）+ `tests/data/`（先确认内容，见 KNOWN_ISSUES ⚪）
  5. `scripts/verify_*` + 既有跟踪文件的修改（2ByteASR.bat、launcher、ps1、requirements 等）
  6. `assets/` 未跟踪截图取舍
- [ ] T2 重建 dev venv（`VERIFICATION.md` 命令），跑冒烟（`test_playback_clock` + `test_p25_3e` + `test_studio_architecture`）
- [ ] T3 全量分文件回归，整理失败清单 → KNOWN_ISSUES
- [ ] T4 Build Truth：重建 EXE → frozen 审计 → build_identity 核对
- [ ] T5 收尾：PROJECT_STATE 快照更新；本计划移入 `completed/`

## Verification strategy

见 `docs/VERIFICATION.md`（分文件跑测试 / headed 像素 / Build Truth 三层）。T4 必须产生
`build_identity.json` 证据路径记录在本文件 Progress 中。

## Decisions

- D1（2026-09-01）：当前真正的里程碑判定为"基线固化"而非新功能——依据是工作区风险（KI-1）
  与 Build Truth 缺口（KI-3），均属"不处理就无法可靠判断项目真实状态"。
- D2（2026-09-01）：历史报告不删除、只归档；治理结论进体系文档而非新 REPORT。
- D3（2026-09-01）：两套阶段编号不再扩展；新计划用日期+主题命名。

## Findings

- （考古）git 历史仅 73 个提交，全部在 2026-08-21 前；此后约 300 文件只存在于工作区。
- （考古）`.gitignore` 的 `archive/`、`reports/`、`design-qa.md` 通配会吞掉 docs 归档路径，已加 negation。

## Progress

- 2026-09-01 计划建立（工程文档治理轮产出）。

## Blockers

- 无硬阻塞。T1 需要用户确认提交粒度偏好后执行（或由用户自行提交）。
