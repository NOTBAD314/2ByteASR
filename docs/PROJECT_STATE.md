# 项目当前状态（唯一事实源）

> 维护规则：每个里程碑完成时更新本文件（快照 + 健康度 + 变更日志加一行）。
> 新 Agent 首读顺序：`AGENTS.md` → 本文件 → `docs/exec-plans/active/`。

**快照**：2026-09-01（第 4 次更新，Pre-Feature Closure 轮） · 分支 `feature/subtitle-studio`
· 已入库 HEAD `ccf63b5`（8 提交）+ **暂存待提交**：语义裁决轮修复（7 测试文件）、治理文档收尾、
  P1-05 回归测试——被 KI-13 插件缓存门禁暂阻，重启会话后一键 `git commit`
· `dist/2ByteASR/2ByteASR.exe`（0.2.0，git_sha=ccf63b5）= 当前源码基线的冻结产物

## 一句话现状

Pre-Feature Closure 完成：**语义裁决 13/13 全部明确（0 UNKNOWN / 0 PRODUCT BUG，套件 164/179 文件绿）**；
Mimosa 门禁刷新已穷尽可用接口（官方扫描 215 sealed，残余为插件进程内存，KI-13）；
下一里程碑判定为 **0.2.0 Release Readiness**（active plan 已建），其首个任务 KI-5 P1-05
（完全本地模式密钥强制）已验证为已修并加回归锁定。**正式进入 feature/release 开发。**

## 阶段编号对照（检索历史前必读）

历史上有**两套主编号轨道 + 两套审查编号**，"P0/P1" 在不同日期含义完全不同——看到编号先看日期定轨道：

| 轨道 | 时间 | 内容 | 产出 |
|---|---|---|---|
| 产品轨道 P0…P22 / P25.x | 08-02 → 08-21 | 早期 UI/安装器 → 全库审计 → 词库自学习/Profile/SpeakerManager（P22 RC 冻结 commit `00eeb1f`）→ Transform 证据体系（P25.2.6） | 旧 HEAD `a520201` |
| 阶段轨道（08-22 编号重启） | 08-22 → 09-01 | GLM53-P0..P4（主题引擎）→ GROK46-P5..P6.1（拾色器/NLE 骨架）→ CODEX-P6.2..P6.8（媒体 ingest/子进程纪律/overlay）→ P7.x（运行时基建/视觉所有权）→ P8A/B/C（打包真实工作流/创意引擎/闭环）→ P9A-R1..R8（Build Truth/真实推理/ASR schema v2/清理）→ **P9B（双渲染收敛，最新有报告轮）** | 已入 Baseline A |
| 阶段轨道尾部（编号回摆） | 08-31 → 09-01 | P23.1 / P24 / P24B / P25.2.7+ / P25.3a–e（视觉原语、overlay 几何、播放真相源/缓存/AI 收敛、Advanced 稳定验收）——只有 scripts/tests 证据，无报告 | 已入 Baseline A |
| 审查编号 | 08-12/13 | PROJECT_AUDIT（P0-1…P3-31）与 DEEPSEEK/GROK 复审（P0-01…P3-01） | 5 项未关闭（KI-5） |
| 基线固化轮 | 09-01 | 本轮：Baseline A（docs/renderer/core/studio/tests/build 六提交）+ 收敛（test 修复 ×10 文件、孤儿审计模块 ×5 删除、卫生门修复） | HEAD `ccf63b5` |

新工作命名：`docs/exec-plans/active/` 里用 `YYYY-MM-主题`，**不要再开新编号轨道**。

## 子系统健康度（2026-09-01 基线固化后）

| 子系统 | 状态 | 依据与遗留 |
|---|---|---|
| Recognition 转写核心 | 🟢 稳定 | ASR schema v2 冻结；build id v7.18 四文件统一；kiro：KI-5 五项待确认 |
| Studio 编辑/时间线 | 🟢 稳定 | EditSequence 单一事实源、统一 Undo、autosave、Review 降噪（329/0/1） |
| Studio 播放 | 🟢 稳定 | mpv 唯一 owner（P9A-R6）+ 播放单一真相源（ADR-0002，P25 系列） |
| 视觉双渲染 | 🟢 源码层稳定 | LIVE 无条件发布 + bbox 层缓存 + 原语/几何/稳定验收（P9B/P24/P24B/P25.3）；EXE 重建中（KI-3） |
| UI/主题 | 🟢 稳定 | 四主题 token 体系；157/179 测试文件全绿 |
| AI/Provider | 🟡 门未全闭 | DeepSeek PASS；Antigravity 超时（KI-4）；unified_glm 路由契约待确认（KI-11） |
| 打包/安装/更新 | 🟢 基线已对齐 | EXE 已重建（1071.4MB/360 文件）并通过隔离冷启动 frozen 审计（identity=ccf63b5）；发版待做 |
| 测试 | 🟡 真相已量化 | 1649 测试/181 文件；**164 文件全绿**；剩余 15 文件分类见 KI-11（GDI 7/超时 1/门控 1/几何 3/AI-V4 fixture 3——语义裁决 0 产品 bug） |
| 工程文档 | 🟢 已治理 | 本文件为状态 SoT；架构 docs/architecture/；历史 archive+INDEX |

## 正在进行

Active plan：[`docs/exec-plans/active/2026-09-0.2.0-release-readiness.md`](exec-plans/active/2026-09-0.2.0-release-readiness.md)
——**0.2.0 发布就绪**。T1 进行中（KI-5 五项定性；P1-05 已完成=已修+回归锁定）。
Git 注意：暂存区有本轮全部变更，受 KI-13 门禁暂阻，重启会话后先 `git commit` 落地再继续 T2。

## 下一步（按 active plan 顺序）

1. T1 余下四项 KI-5 定性（P0-01 CI wheels / P1-02 缓存签名 / P1-04 超长 VAD / P1-09 settings 模板）
2. T2 Antigravity 超时根因或降级策略（KI-4）
3. T3 AI Style V4 fixture 重建（test_p65/p74/p8b——KI-11 推迟项）
4. T4 CHANGELOG 0.2.0 + 版本一致性；T5 安装器冒烟 + run_tests.bat 发布门；T6 打包 EXE 真人冒烟

## 状态变更日志（倒序，一行一轮）

- 2026-09-01(深夜) Pre-Feature Closure 轮：语义裁决 13/13 明确（0 UNKNOWN/0 产品 bug；9 修绿 7 文件、4 项同族 C 推迟 AI-V4 fixture 重建）→ 套件 164/179；Mimosa 门禁刷新穷尽（官方扫描 215 sealed；残余=插件进程内存 KI-13，docs/tests 留暂存）；下一里程碑判定 0.2.0 Release Readiness（active plan 已建）；T1 P1-05 验证已修+回归锁定
- 2026-09-01(晚) 基线固化轮完成：Baseline A+B（8 提交，HEAD ccf63b5）；1649 测试分文件全量；10 测试文件修复转绿；孤儿审计模块 ×5 删除；发布卫生门转绿；核心生存冒烟 6 步通过；EXE 重建+frozen 身份审计对齐（0.2.0/ccf63b5）
- 2026-09-01 工程文档治理轮：AGENTS.md/PROJECT_STATE/架构三篇/ADR×4/VERIFICATION/KNOWN_ISSUES 建立；67 份历史报告归档；两套编号轨道定案
- 2026-09-01 P9B + P24/P24B/P25.3 系列源码层收尾；EXE 未重建
- 2026-08-31 P9A-R7/R7.1/R7.2：真实 GPU 推理、numpy 打包根因、ASR schema v2 冻结；R8 清理
- 2026-08-30 P9A-R1..R3：Build Truth 规则、最终用户门、0.5s 回跳根因
- 2026-08-29 P8C-R4..R6 + GROK P9A 设计系统
- 2026-08-28 P8C/R1..R3.1：生产集成、真人回归关、Provider Profile 唯一事实源
- 2026-08-27 P7.4B..D + P8A/B：打包真实工作流、创意引擎双编译器
- 2026-08-25..26 P7 审计 + P7.1..P7.4
- 2026-08-23..24 CODEX 接管审计 + P6.2..P6.8
- 2026-08-23 GROK46-P5..P6.1
- 2026-08-22 GLM53-P0..P4
- 2026-08-18/19 P22 RC 冻结 + P25.2.6
- 2026-08-13 全库审计闭环 + 环境锁 + DEEPSEEK/GROK 复审
- 2026-08-02..15 早期产品轮
