# Windows 模型选择与日语 CTC 启用状态

## Goal

2026-10-17：修正用户截图里的 Apple 专用模型出现在 Windows 选择列表、日语 CTC 点使用后首页仍显示已关闭的问题。

## Non-goals

不改模型权重、识别算法、设置或工程 schema；不读取或改写真实用户配置、工程、报告；不把共享工作区其他改动一起打包。

## Acceptance criteria

1. Windows 的模型选择与工坊列表不展示 Apple 专用模型；Apple Silicon 仍保留 MLX 入口，目录存在也不能绕过平台过滤。
2. 时间轴关闭时 CTC 不再显示正在使用；明确启用 CTC 会同时接通 Qwen3 时间轴，缺少依赖时指出需要安装的模型。
3. CTC 开关变化后首页模型名、语言提示立即更新；关闭时间轴时不再声称正在对齐。
4. 日语、英语、中文及 CTC 开关回归通过；真实 Windows 窗口验证操作与画面，证据保存在 tmp/。

## Current state

共享工作区含大量既有未提交改动（模块已经移动到功能子套件）。本轮先保存目标文件基线，只改本任务涉及逻辑。当前日常版本与源码分别记录，不混作完成。

## Tasks

- [x] 追踪首页、工坊和识别执行条件。
- [x] 平台过滤、CTC 依赖与刷新修正。
- [x] 单元回归、真实窗口操作和截图。
- [x] 更新现状、架构与近期变化；保存独立改动，归档计划。

## Verification strategy

Qt 测试逐文件 offscreen；真实窗口在私有 Windows 桌面与隔离资料下运行。使用本机模型只读检测或测试替身分别注明，不调用付费 API。

## Findings

- 工坊 _compute_model_state 会禁用 Apple 专用模型，但选择窗口与工坊列表没按平台隐藏；高级下拉只查目录是否安装。
- CTC 开关默认开，但 _auto_stage_enabled 不检查时间轴；识别流程对 FIRERED_ASR_BACKEND=off 跳过整个日英对齐/CTC 段。
- CTC 切换只刷新工坊；首页关闭弹窗时只在模型安装集合改变后刷新，因此开关变化不更新首页。
- 首页语言提示在时间轴 off 时仍写 Qwen3 会对齐。

## Decisions

保持 CTC 为日语句首校正附加步骤，保留既有设置键。明确点击使用可以启用必要的主时间轴，取消 CTC 保留主时间轴。

## Blockers

无。

## Progress

- 2026-10-17：完成根因定位，待实施与验证。
- 2026-10-17：源码修正完成。Windows 选择器/工坊隐藏 MLX 卡，高级下拉也检查平台；CTC 的有效开关同时检查主时间轴，明确启用会接通已安装的 Qwen3，缺失则说明依赖。首页收到 helper 变化信号即刷新；启动和关闭主时间轴后的语言提示与卡片一致。
- 单元回归：`test_timeline_model_platform_ctc` 4、`test_ctc_workshop_entry` 6、`test_tutorial_overlay` 16、`test_mlx_backend` 13、`test_no_cuda_round2` 13，共 52 项通过。最后一组有 3 个已有 QColor 弃用警告。
- 真实窗口：`scripts/verify_timeline_models_headed.py --output tmp/timeline-models-20261017/headed-r2` 在私有 Windows 桌面、隔离资料中运行，真实主页与弹层、葡萄主题、按钮点击，4 项通过、进程退出 0。截图已人工查看：`screenshots/windows-picker.png`、`ctc-on-home.png`、`ctc-off-home.png`。安装就绪使用测试替身，未跑新音频推理；模型算法未变。Mac 只有平台规则测试，没有实机结论。
- 没有打包或更换日常 EXE。本轮补丁在独立工作树与分支 `codex/timeline-platform-ctc-20261017`（基于 `claude/home-layout-c-20261017`）保存，不提交共享工作区其他改动。
- 独立分支再跑新增 4 项回归通过，确认补丁不依赖共享工作区其他未提交改动。共享工作区文档 `build` / `check` 通过；独立工作树的 `check` 只报原有本机交付/清理说明链接缺失（这些 releases/archive 文件不在 Git 内），没有复制它们或改旧链接。

- 后续交付：用户要求打包后，2026-10-17 18:43 已换入日常 `daily-20261017-timeline-ctc`（版本仍为 0.7.5，未公开发布）。验收与回退见[打包计划](2026-10-17-daily-timeline-models.md)。
