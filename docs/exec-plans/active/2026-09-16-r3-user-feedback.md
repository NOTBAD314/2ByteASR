# 2026-09-16 r3 用户实际反馈

## Goal
在 r2 基础上只修复新生成无响应、离线片段右键重链接、V/A 控制职责、三列按钮对齐、删除片段清除关联空行；交付独立新包。

## Non-goals
不重构时间轴或工程格式，不处理历史性能专项，不修改用户素材/工程/配置及已有 README 修改；不替换默认包或根启动器，不 push，不调用外部视觉审核。

## Acceptance criteria
- [ ] 当前 r2 正常按钮复现新生成与离线右键；记录信号、前置状态和实际身份。
- [ ] V 仅眼睛/锁/删除，A 仅声音/S/删除，字幕眼睛/锁/删除；共用三列几何，当前与代表 DPI 的完整轨头截图。
- [ ] A 操作真实唯一音频目标；V 可见性不静音；音频 Solo/Mute 不隐藏 V/字幕，默认混音及独立音频保持。
- [ ] 右键离线片段与通知共用稳定 asset ID 重链流程；真实文件框、中文/新文件名、取消/失败/短源/缺音轨；撤销、重做、新进程重开。
- [ ] 片段删除只清理涉及的关联空行；保留非空轨和独立/解除关联音频；锁定原子保护；一次撤销完整恢复 ID、顺序、选择和编辑状态。
- [ ] 新生成点击即时反馈及请求身份；前置失败可见；真实当前 Provider 新请求，记录 ID、耗时、结果、缓存；成功后本人预览/选择/应用/保存/重开，失败如实保留。
- [ ] 聚焦回归、三/四字幕及词库校对不回归；固定输入、独立构建、Build Truth；最终 EXE 三项正常 UI 实测。

## Current state
入场 HEAD 7246b84，生产提交 39f5249；唯一预存修改 docs/reports/archive/2026-09-12-cli-playhead-html/README.md。r2 README 记录包内 AI 为恢复草稿，新增生成调用 0。Windows 当前未发现 2ByteASR 窗口；待启动隔离副本。

## Tasks
1. 复现两入口，建立最小离线回归和隔离验收夹具。
2. 修复生成入口与稳定身份重链接。
3. 修复轨头几何、职责及关联片段删除事务。
4. 源码 runtime/visual、真实新生成、组合操作和相关回归。
5. 分块提交，固定输入构建 r3，最终包正常入口验收、文档、清理可重建缓存。

## Verification strategy
复用 .venv-main 和现有审计入口；临时输入/日志/截图放 tmp/user-feedback-r3。所有外发仅用户当前 Provider 与合成内容；先零外发检查。正常鼠标/UI 文件框为入口证据，内部调用只用于定向测试。用户原片只读，离线用隔离素材制造。

## Findings
- 生成按钮确有 clicked 连接；_request_ai_suggestion 在无 selected_cue_id 时直接 return，尚待真实窗口核对该状态。
- 当前重链入口在媒体池，时间轴菜单待验证；现有后台验证/撤销可复用。
- r2 实际 PID47660：正常生成按钮可见/可点，Qt 鼠标事件后 worker 检查失败，phase=EMPTY/request_id 为空；本机端点隔离，零外发。`tmp/user-feedback-r3/r2-repro/generate-result.json` 保留原失败。错误选中对象不应静默返回。
- 同一生产基线的源码正常窗口右键 V3 离线片段，菜单无重链、含重复音频入口；`source-before/result.json` 与窗口/菜单图。桌面工具 WGC 的 SetIsBorderRequired 和坐标接口不可用，采用仓库正常窗口 Qt 事件审计，不冒充真人操作。
- 三类轨头此前有三套独立 x 坐标和点击宽度；现统一 24px 槽、4px 间距、8px 右留白，中心 152/180/208 逻辑像素，y 随行高居中。
- EditSequence.validate 以前无条件 normalize_timeline，删除主轨片段即使只改引用，验证/保存也会压平空隙；现保留现有时间位置，显式 ripple 仍主动 normalize，无新增格式字段。首次 runtime 与 VideoClip 对齐稳定 ID，避免初始兼容段生成另一套 ID。

## Decisions
本轮用户验收范围优先于历史计划的额外性能门；不把恢复旧草稿等同新生成。复用现有 AVTrackGroup 与 asset ID，不引入格式迁移。

## Blockers
暂无。

## Progress
- 已读取治理入口、当前状态顶部、活动计划范围与最新 r2 completed 交接、r2 README；保留所有旧未过门。
- 首批源码修改及离线回归：3 文件20项通过（test_user_feedback_r3 6、track_solo_delete 7、media_availability 7），包括新请求预检/取消/异常恢复、空组删除/原子锁定/撤销保存、非波纹、重链与混音。首次失败原件保留，修正压平空隙与兼容 ID 根因后复测通过。尚未完成新源码/包正常 UI 验收。
- 已按当前配置 DeepSeek/deepseek-v4-pro 从正常新生成按钮启动源码真实请求，使用合成输入、不带 resume-ledger；等待真实结果，不以恢复草稿代替。
