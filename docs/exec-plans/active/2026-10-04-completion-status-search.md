# 2026-10-04 完成页与可选联网状态

## Goal
重新建立完成页视觉重心；用本轮 23:33:59 DeepSeek 报告建立核心处理、字幕质量、可选联网三层一致状态；交付用户日常入口可运行更新。

## Non-goals
不改变识别/工程/settings 数据契约，不切供应商，不新增外部搜索，不重跑 ASR 或付费 API，不修改历史报告原始字节，不发布远端；Studio 视频导出保持。

## Acceptance criteria
- 左/中/右完整等权主卡为导出字幕、打开字幕工作台、完成并返回主菜单；所有结果分支无压制入口和重复小返回按钮。
- 紧凑摘要下两折叠入口并排；收起释放空间；主卡有限宽度且可视中心靠近内容区 45–58%；窄窗可滚动，中英日/高 DPI/键盘完整。
- 本轮 31 处理记录、32 cue、6 接受修改、0 回退、warning1/review10 分列；完成页/记录/详情核心结论一致，不误写联网成功。
- 真正部分校对、核心/保存失败、取消、混合结果、重试后成功有独立正确状态；当前工程切换与操作目标同步。
- 搜索能力检查前置；已确认词库独立可用；成功文字缓存独立于搜索结果，重试只处理对应范围。
- 正常 Qt 入口、全页截图/展开截图、真实矩形和日常冻结入口身份验证；用户数据 SHA 保持。

## Current state
用户附件报告为唯一此次基线。工作区已有大量未提交修改，before 文件及 git diff 保全于 tmp/completion-status-20261004/baseline 和 dirty-before.patch。本机现有 .venv/.venv-main，先核查使用。

## Tasks
1. 还原报告和状态转换根因；共享 outcome 模型及 history/report 摘要。
2. 修正能力执行、本地词库与缓存/独立重试。
3. 重排结果页组件、摘要/折叠/主卡/次操作和安全返回。
4. 真实报告入口状态矩阵、Qt 交互/几何/全页视觉及定向回归。
5. 独立构建、Build Truth、日常提升/根入口复验、文档和安全增量提交。

## Verification strategy
保留真实附件原始副本，通过生产报告/工程入口驱动 UI；状态变体明确为受控回归，不计新增识别证据。测试隔离用户配置；真实 Qt headed 使用既有 private desktop；没有模型或外部服务请求。冻结包独立输出后校验并保全旧日常，再提升。

## Findings
- 初查 history 把事件名中的 failed/error 递归升级为质量 error；本轮 domain_term_search_failed 污染原 error0，覆盖 degraded_success。
- cache.run_cached_stage 把 terminology failed/partial 计入成功文字阶段 fallback，需隔离。

## Decisions
- 共享纯展示模型兼容既有 status 字符串；历史报告只读，派生内存缓存版本化。
- UI 自适应 Qt 逻辑尺寸，保留应用顶栏与葡萄紫主题。

## Progress
- 已读取完整用户需求、当前状态、active plan 目录导航和有关架构/验证；三个并行子任务分别处理状态、搜索缓存、构建保护调查。

## Blockers
暂无。未验证内容不宣称完成。

### 状态/缓存里程碑
- 真实报告生产before/after：旧事件搜索failed→error1/红失败，新核心完成/文字完成/搜索unsupported，error0 warning1 review10，原SHA保持。
- 共享状态/历史/队列/语言37定向门及typed恢复保存见证通过；完成页动作16回归通过。
- 校对与搜索独立执行；默认本地词库不启用搜索；新失败范围独立retry 14门通过。真实31记录文本cache replay6门通过，成功写/命中无cache_skip_fallback，无新ASR/API。
- 原group child成功缓存用例在本轮before同样失败，保留为既有问题，不宣称全库green。
- Qt实际正常主卡位置初步54%/最大化48%，次操作改水平后重新调整1:3弹性留白；窄窗文件名minimumSizeHint已修，等待最终完整矩阵。

### 独立重试与安全恢复里程碑
- 最终共享状态/历史/真实恢复组合45门通过，必要保存失败与typed恢复行为有证据；完成页动作16门通过。
- 搜索能力/原快照冻结/失败范围/CLI与本地词库55门通过；真实31记录成功缓存replay6门通过。
- 原生QThread→既有FindReplaceDialog的独立重试8门通过（receipt、单undo、过期人工内容、取消、同名第二任务精确目标、无_start_run、unsupported无派发），补充并发重入门等待。
- r8实际页面319项业务/几何已通过；副本保存仅1处原有合法时间归一化（35717→35600ms，clamp到后句起点），原工程SHA保持，末端限制单列。最终r9/高DPI和冻结入口仍待验。
- 5586保护项中实际报告/工程/字幕/配置/密钥/词库保持；仓库reports/startup-trace.jsonl曾被正常启动诊断追加220行，原前缀SHA一致。后续审计显式写tmp startup trace，不回滚原日志、不宣称它零变化。
- durable边界写ADR0086，旧dirty基线保全，未远端发布。

### 真实Qt几何与可读性收口
- 常规source-r10 320门通过，DPR1.75，1320×850中心57.50%、最大化46.99%；窄窗一列滚动，中英日及折叠三轮无漂移。
- 额外scale1.5实际DPR2.625暴露61.79%重心偏下，未放宽断言。按真实逻辑height<650、width>=960启用160高卡与上stretch0；完整字体/区域保留，scale150-r2 320门通过，普通55.82%、最大化53.30%。正常仍190高1:3弹性留白。
- 独立读图发现history plain日志正文对比度不足，已显式当前主题正文色并补真实QTextDocument foreground/Base线性sRGB≥4.5门；完成页16回归重跑通过，最终source-r11等待。
- 重试UI并发重入门已补，9/9通过；禁止配置保存/worker创建/整识别派发，原选中目标和快照保持。
