# 2026-10-07 全应用视觉体系精修（tokens / 字体 / 组件 / 进度·完成·Studio 样板）

## Goal
在不改功能语义的前提下，对实际桌面 UI 做系统视觉精修：集中的颜色语义（背景/表面/浮层/输入/边框/文字层级/品牌/选中/状态色分离）、统一字体与字重规则、统一公共组件状态；以识别进度页、完成页、Studio 建立样板，再扩展到首页、模型工坊、术语库、识别记录、工程库、设置/存储/导出等弹窗；五套主题均跟随；完成后接入真实日常入口。

## Non-goals
不改识别模型/供应商路由/默认组合/推理参数/字幕算法/缓存策略；不改 Recognition schema、`.2byteasr` 工程格式、settings schema；不改用户字幕作品的字体/颜色/位置/时间/导出效果；不恢复完成页“压制字幕视频”主操作；不恢复中央大型字幕编辑器；不推送远端/发布 Release/上传安装包；不强杀可能有未保存工程的实例。

## Acceptance criteria
- 主题 token：品牌强调与 success/warning/danger/info 四类状态色在每套主题可区分；次要文字对表面对比度 ≥ 4.5（muted ≥ 4.5 于 surface）；选中态不使用状态色。
- 字体：UI 只使用随包思源黑体 Medium（正文/控件）与 Heavy（展示标题）两种真实字面 + 合成半粗（600）一种强调；去掉 650–950 混用；日志等宽+思源 CJK 回退；用户字幕字体不受影响。
- 进度页：总体进度/当前阶段/当前在做什么/已等待时长一眼可见；阶段卡用图标+文字+色彩明确区分 等待/进行中/完成/完成但有回退/异常；AI 回退（polishing_summary.fallback_*、grouping_api_fallback、text_ai_terminal_failure）不显示为纯“已完成”；日志主题化、可复制、面积可调并记忆；不伪造进度/ETA。
- 完成页：摘要 → 任务与输出（默认折叠）→ 运行日志（默认折叠）→ 三主操作 → 对齐三次操作，共享三列网格；结果可用性与未完成项同时表达，减少重复文案；“重试未完成 AI 校对”仅适用时出现并与未完成提示相邻。
- Studio：预览与时间轴为核心；工具栏/时间轴工具/轨道标签/字幕列表/属性面板统一视觉；不移动工具顺序、不改面板职责与布局记忆；窄窗关键属性可访问。
- 全应用其余页面/弹窗跟随同一套规则；五套主题无白块/黑字黑底/不跟随。
- 真实窗口截图验证：1920×1080、1366×768、受控 Qt 1.25/1.5；中/英/日关键页面；空/长文本/禁用/进行中/部分失败；主题切换与弹窗；Studio 基本编辑。未测项明确标注。
- 定向回归测试；完整构建并替换日常入口（保留可恢复备份），从原日常入口启动核验。PROJECT_STATE/架构文档更新，plan 移入 completed。

## Current state
入口：HEAD e70aa708，工作区 543 项既有未提交修改（前轮共享 dirty，保留）。本轮触及文件的入口快照在 `tmp/visual-refresh-20261007/entry-baseline/`，自有改动以 patch 形式与既有 dirty 区分。

## Tasks
- [x] 读规则/状态/主题与组件实现；建立隔离真实窗口截图工具 `scripts/visual_tour.py`（私有桌面、隔离 profile、离线守卫、真实 GE 运行回放）。
- [x] 采集 before 基线（1920×1080：首页/进度/完成/工坊/术语库/记录/设置/导出/Studio）。
- [ ] tokens 与字体体系；公共组件 QSS。
- [ ] 进度页、完成页、Studio 样板 + 截图迭代。
- [ ] 其余页面/弹窗统一；五主题核对。
- [ ] 多尺寸/缩放/语言/状态验证；定向回归。
- [ ] 构建、日常入口替换与核验；文档与归档。

## Findings
- grape 主题所有层级与状态色同为紫/粉：warning=#dab8c9、focus=#e8b8cf、success=#aec5ab，状态与品牌无法区分。
- 字体：`Source Han Sans SC Medium` 族在 600–850 只能合成粗体；`TITLE_FONT_STACK` 选中真实 Heavy；同屏三种“粗”。全仓约 300 处 font-weight 混用 400–950。
- 进度页：真实 GE 任务 8 号阶段 50/50 条回退原文仍显示“字幕校对·已完成”；日志使用与主题无关的硬编码绿黑色；任务动态开始/完成分卡重复。
- 完成页：同一“部分AI校对未完成”在标题/统计/提示重复三次；三主卡为 196px 实色强调块；重试为底部整行。

## Decisions
- 状态色新增语义属性（success_soft/info_soft 等）以 ThemeDefinition property 实现，不新增 dataclass 字段（TOKEN_FIELDS 冻结合同）。
- 字重规则：500=Medium 真实字面（正文/控件/标签），600=强调（区块标题/主按钮），Heavy 仅展示标题（TITLE_FONT_STACK）。
- 完成页两折叠区默认折叠（本轮用户明确要求，覆盖 2026-10-06 默认摘要）。
- 代码提交：仅提交入口为干净文件与本轮新增文件；入口已 dirty 文件的自有改动保存 patch，不把前轮共享 dirty 混入本轮提交。

## Blockers
无。

## Progress
- 2026-10-07 基线：before-r1/r2 真实窗口截图（DPR1.0，Qt 受控 1.0），GE 89e6031c 运行事件回放，无新推理/无 provider 调用。
- 2026-10-07 M1 `7b7debd5`（入口快照 `f347c074` 之上）：tokens/字重/公共组件 + 进度/完成/Studio/首页/工坊/记录/术语库。M2 `ae10cb85`：紧凑阶段卡、胶囊分数缩放、恢复品牌头像恒定尺寸、ADR0094。M3：AI 候选工作台悬停/选中对齐。
- 源码真实窗口矩阵 `tmp/visual-refresh-20261007/matrix-m1/`：五主题、EN/JA（1366×768/1920×1080）、Qt 受控 1.25（1536×864）/1.5（1280×720）、1366×768 与 1100×700 小窗；全部 finished。另有 iter-12/15/16 对话框（渲染/说话人/文本工具/快捷键/存储/外观/技术说明/候选工作台）。
- 回归：UI 定向 25 文件 + 12 补充文件与入口基线一致；p53_stage 3、completion_recovery 2 失败经入口基线代码复跑同样失败（既有）。
- 既有限制（入口基线实测）：Studio 打开工程后最小 1355×847（现 1319×843），<1366 宽或 1280×720@150% 时字幕列表区被压缩；主窗口 QStackedWidget 继承该最小值。

## 剩余（未完成）
- [ ] 冻结构建：`scripts/build_release.py --output tmp/visual-refresh-20261007/build-r1 --channel local-visual-refresh-20261007`（构建期间不改源码）。
- [ ] 日常接入：确认无 2ByteASR 进程→原 dist/2ByteASR 同盘移入 releases/local-visual-refresh-20261007/previous-daily→payload 移入 dist；写 deployment.json 与 restore 脚本（参照上一轮）。
- [ ] 冻结版验证：计划把 visual_tour 内部逻辑移为 opt-in `visual-tour` 验收场景（studio_acceptance_audit 分派），从根启动器在隔离 profile/私有桌面截图。
- [ ] PROJECT_STATE / studio.md / VERIFICATION 更新（草稿 tmp/visual-refresh-20261007/docs-draft.md），plan 移入 completed。
