# 2026-10-09：整体性能检查与瓶颈修复

日期：2026-10-09。用户要求重新整体检查兔白字幕的性能，直接修复确认的瓶颈，并用同素材前后对比证明改善。

## Goal
找出启动、打开工程、Studio 日常操作、识别后处理与长时间使用中用户最容易感受到的等待和资源浪费，修复有量测依据的瓶颈，保留功能、识别质量和数据正确性。

## Non-goals
不重设计界面，不改产品网页；不靠关闭功能、降低字幕精度、破坏字级时间或说话人分轨换速度；不改用户数据契约（Recognition schema、`.2byteproj`、settings）；不动 `reports/`、用户工程、`%LOCALAPPDATA%\2ByteASR`；不重打包 EXE（另行决定）。

## Acceptance criteria
- 每个修复都有修改前原始量测，修改后用同一素材、同一脚本、同样冷/暖缓存条件复测。
- 区分已确认改善与推测；无法在本机实测的部分明确注明。
- 涉及的功能有回归测试；UI 相关改动在真实窗口跑过。
- 缓存/临时文件清理分清可再生数据、用户工程和模型。
- 后台任务的取消、切换工程、关闭窗口不会把旧结果写回。
- 更新现状、近期变化、相关架构文档；文档目录 build/check 通过；只提交本轮增量。

## Current state
开始量测。素材：`tmp/cover-edit-performance-20261009/headed-final-current/project.2byteproj`（194 条、1 小时 FLV 工程只读副本）及 H 盘原始 FLV；量测输出放 `tmp/perf-overhaul-20261009/`。

## Tasks
- [ ] T1 基线：启动（导入/主窗口/首帧）、打开工程、Studio 操作、资源回收的原始量测
- [ ] T2 分析热点，按用户可感知程度排序
- [ ] T3 修复确认的瓶颈（逐项提交）
- [ ] T4 同条件复测与回归测试、真实窗口验证
- [ ] T5 文档与收尾

## Verification strategy
Qt 测试逐文件 offscreen；GUI 量测走正常入口 + `TWOBYTEASR_TEST_ROOT` 隔离 + 私有 Windows 桌面（`isolated_windows_desktop`）。前后对比使用同脚本、同输入，并分别记录首次与重复运行，避免把暖缓存当成改善。

## Findings

## Decisions

## Blockers
无。

## Progress
