# 项目当前状态（唯一事实源）

> 维护规则：每个里程碑完成时更新本文件（快照 + 健康度 + 变更日志加一行）。
> 新 Agent 首读顺序：`AGENTS.md` → 本文件 → `docs/exec-plans/active/`。

**快照**：2026-09-01 · 分支 `feature/subtitle-studio` · HEAD `a520201`（P22 RC 稳定化，约 2026-08-21）
· **工作区有大量未提交工作（KI-1，最高风险）**

## 一句话现状

Studio 大版本已在源码层收敛（识别→编辑→双渲染特效→导出全链可用，P9B + P25.3 系列刚完成收尾扫描），
但 2026-08-21 之后的全部工作未提交、最新轮次未按 Build Truth 重建 EXE——当前真正的里程碑不是新功能，
而是**基线固化：提交、重建、回归**（见 active plan）。

## 阶段编号对照（检索历史前必读）

历史上有**两套主编号轨道 + 两套审查编号**，"P0/P1" 在不同日期含义完全不同——看到编号先看日期定轨道：

| 轨道 | 时间 | 内容 | 产出 |
|---|---|---|---|
| 产品轨道 P0…P22 / P25.x | 08-02 → 08-21 | 早期 UI/安装器 → 全库审计 → 词库自学习/Profile/SpeakerManager（P22 RC 冻结 commit `00eeb1f`）→ Transform 证据体系（P25.2.6） | HEAD 基线 `a520201` |
| 阶段轨道（08-22 编号重启） | 08-22 → 09-01 | GLM53-P0..P4（主题引擎）→ GROK46-P5..P6.1（拾色器/NLE 骨架）→ CODEX-P6.2..P6.8（媒体 ingest/子进程纪律/overlay）→ P7.x（运行时基建/视觉所有权）→ P8A/B/C（打包真实工作流/创意引擎/闭环）→ P9A-R1..R8（Build Truth/真实推理/ASR schema v2/清理）→ **P9B（双渲染收敛，最新有报告轮）** | 全部在工作区未提交 |
| 阶段轨道尾部（编号回摆） | 08-31 → 09-01 | P23.1 / P24 / P24B / P25.2.7+ / P25.3a–e（视觉原语、overlay 几何、播放真相源/缓存/AI 收敛、Advanced 稳定验收）——**只有 scripts/tests/tmp 日志，无报告（KI-3）** | 全部在工作区未提交 |
| 审查编号 | 08-12/13 | PROJECT_AUDIT（P0-1…P3-31）与 DEEPSEEK/GROK 复审（P0-01…P3-01） | 5 项未关闭（KI-5） |

新工作命名：`docs/exec-plans/active/` 里用 `YYYY-MM-主题`，**不要再开新编号轨道**。

## 子系统健康度（2026-09-01 判定）

| 子系统 | 状态 | 依据与遗留 |
|---|---|---|
| Recognition 转写核心 | 🟢 稳定 | ASR schema v2 冻结（P9A-R7.2，build id v7.18 四文件统一）；真人 MP3 全流程 199 cues。遗留：KI-5 五项待确认（08-13 起） |
| Studio 编辑/时间线 | 🟢 稳定 | EditSequence 单一事实源、统一 Undo、autosave、Review 降噪语义（329/0/1） |
| Studio 播放 | 🟢 稳定 | mpv 唯一主媒体 owner（P9A-R6）+ 播放单一真相源收敛（ADR-0002，P25 系列） |
| 视觉双渲染 | 🟡 最新且未重建 | LIVE 无条件发布 + bbox 层缓存 + 原语/几何/稳定验收（P9B/P24/P24B/P25.3）全部源码层通过；**EXE 未重建（KI-3）** |
| UI/主题 | 🟢 稳定 | 四主题 token 体系（`twobyteasr/design/`），运行时重主题 `qss_retheme` |
| AI/Provider | 🟡 门未全闭 | DeepSeek 真实 Generate PASS；Antigravity 超时未解（KI-4） |
| 打包/安装/更新 | 🟢 架构稳定 / 🔴 基线过期 | Setup/Lite/Portable + Build Truth 流程固化；但 P22 后未发版，P9B 后未重建 |
| 测试 | 🟡 套件在，环境缺 | ~181 文件；本机无 dev venv（KI-2）；GDI 约束分文件跑（KI-6） |
| 工程文档 | 🟢 本轮已治理 | 本文件为状态 SoT；架构见 `docs/architecture/`；历史见 `docs/reports/archive/INDEX.md` |

## 正在进行

唯一 active plan：[`docs/exec-plans/active/2026-09-studio-baseline-consolidation.md`](exec-plans/active/2026-09-studio-baseline-consolidation.md)
——基线固化（分块提交 → 重建 dev 环境 → 全量回归 → 重建 EXE + frozen 审计）。

## 下一步（固化完成后的候选方向）

1. 关闭 KI-4/KI-5（Provider 真人门、08-13 审查遗留五项确认）
2. 发布下一个版本（CHANGELOG Unreleased 段整理 + 安装器回归）
3. 技术债批次：KI-7 审计模块收敛、`moss_firered_pipeline` 拆分评估、GDI 顺序崩溃根治（KI-6）

## 状态变更日志（倒序，一行一轮）

- 2026-09-01 工程文档治理轮：AGENTS.md/PROJECT_STATE/架构三篇/ADR×4/VERIFICATION/KNOWN_ISSUES 建立；65 份历史报告归档；两套编号轨道定案
- 2026-09-01 P9B + P24/P24B/P25.3 系列源码层收尾（双渲染收敛、播放真相源、层缓存、稳定验收）；EXE 未重建
- 2026-08-31 P9A-R7/R7.1/R7.2：FireRed/Qwen 真实 GPU 推理、numpy 打包根因、ASR schema v2 冻结；R8 清理 −370 行死代码
- 2026-08-30 P9A-R1..R3：Build Truth 规则确立（重建 EXE+进程内审计）、最终用户门、0.5s 回跳根因
- 2026-08-29 P8C-R4..R6 + GROK P9A 设计系统：工作流收尾、音频时钟、design/ token 体系
- 2026-08-28 P8C/R1..R3.1：生产集成、真人回归关（全 NO 起点）、Provider Profile 唯一事实源
- 2026-08-27 P7.4B..D + P8A/B：打包真实工作流、黑屏根因、RuntimePaths、创意引擎双编译器
- 2026-08-25..26 P7 审计 + P7.1..P7.4：延迟型架构诊断、ProjectStateRuntime、视觉所有权状态机、产品正确性 V2
- 2026-08-23..24 CODEX 接管审计 + P6.2..P6.8：24 个 untracked studio 模块定性、子进程纪律、overlay BGRA、交互 P95 35ms
- 2026-08-23 GROK46-P5..P6.1：拾色器/编码器探测/NLE 骨架（完成度声明被接管审计推翻）
- 2026-08-22 GLM53-P0..P4：主题引擎、overlay 生命周期、Timeline token 化、预设 store-first
- 2026-08-18/19 P22 RC 冻结（`00eeb1f`→`a520201`）+ P25.2.6 Transform 证据体系、`\N` P0 修复
- 2026-08-13 全库审计闭环（P0/P1 全修）+ 环境锁 Phase A/B + DEEPSEEK/GROK 对抗复审
- 2026-08-02..15 早期产品轮：拖放入口/模型工坊/下载器/UI-only 修复（详见 archive INDEX）
