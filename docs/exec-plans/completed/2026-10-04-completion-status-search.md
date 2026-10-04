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
最终 r2 已更新源码与实际日常 dist，根 normal/高 DPI 各371门通过、launcher和GUI自然0；Build Truth/完整三包SHA比对/原用户数据保护通过。原任务报告为唯一基线，诊断append例外与既有缓存/保存归一化限制保留。交付与不可变源码/精确dirty增量保全见 releases/local-completion-status-20261005/README.zh-CN.md。

## Tasks
- [x] 还原报告和状态转换根因；共享 outcome 模型及 history/report 摘要。
- [x] 修正能力执行、本地词库与缓存/独立重试。
- [x] 重排结果页组件、摘要/折叠/主卡/次操作和安全返回。
- [x] 真实报告入口状态矩阵、Qt 交互/几何/全页视觉及定向回归。
- [x] 独立构建、Build Truth、日常提升/根入口复验、文档和安全增量提交。

## Verification strategy
保留真实附件原始副本，通过生产报告/工程入口驱动 UI；状态变体明确为受控回归，不计新增识别证据。测试隔离用户配置；真实 Qt headed 使用既有 private desktop；没有模型或外部服务请求。冻结包独立输出后校验并保全旧日常，再提升。

## Findings
- 初查 history 把事件名中的 failed/error 递归升级为质量 error；本轮 domain_term_search_failed 污染原 error0，覆盖 degraded_success。
- cache.run_cached_stage 原先把 terminology failed/partial 计入成功文字阶段 fallback，新版已隔离。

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

### 冻结与三语证据修正
- r1独立封存Source05e193ce…b72e/1027，truth1010原文件/532模块/7构建输入/8资源零差异；候选normal与DPR2.625各321门通过。
- r1初次提升完成，新17305文件/1945967327bytes逐SHA同候选；原旧daily17350文件/1946054996bytes完整保全previous-daily，逐SHA保持。
- 独立读English全窗发现geometry门未发现现用desc/次操作/菜单/tooltip缺译；r1保持为中间产物，不当最终三语签收。根尚未跑r1 launcher验收，最终将用r2。
- 补现用exact EN/JA keys，修catalog guard文案tuple形状，路径改raw(label,path)结构以便当前语言选择/恢复重绘；28完成页/恢复/retry UI门通过。新增真实三语文字译文门，source-r12与r2封存等待。


### 最终 r2 日常与根入口收口（2026-10-05）
- 最终source-i18n-r12及scale150-r12、candidate-r2普通/scale、实际root-r2普通/scale150各371/371门通过；同覆盖重复不累加。provider0/GUI natural0。根真实启动器接力至正确dist自有child，父PID/image、BuildIdentity、launcher/child各OSexit0有回执；非直接绕过root测试。
- SourceSHA6db8c2bb3968e52571116ca85b6c62d97f22c56228e1a59e88205209fa5dd36c/1027，EXE4d762ec19bdc904cfc7489760ddbab8582cc341c75cf714b83bf01dbf65cb943/14640226bytes，0.5.0/local-completion-status-20261005。候选/daily truth1010raw/532compiled/7build/8assets零差异；新17305文件/1945975515bytes与候选逐SHA。原旧17350文件和r1中间17305整包分别完整保全全SHA相同，launcher保持。
- 常规DPR1.75中心57.50%/最大化46.99%，DPR2.625中心55.82%/最大化53.30%；740×620窄窗一列可完整滚动。中英日现用标题/desc/次操作/菜单/tooltip/路径前缀有实际译文与文字区域门，真实日志contrast17.42:1。三轮折叠后矩形不漂移，整窗截图未裁底部。
- 最终125去重定向用例通过：45状态/history/report/恢复＋55能力/cache/独立范围＋28UI/recovery/retry，3恢复重复去重。真实31成功记录cache write/hit回放6门通过。真正部分/核心和保存失败/取消/混合/失败后成功/历史重开共有生产入口实景证据；不声明每个字正确。
- 5586固定保护项5583匹配、2项预期产品变更；原报告/工程/人工字幕/词库/配置/密钥/登录保持。仅reports/startup-trace诊断追加28901bytes/221行，原2473730bytes前缀SHA不变；strict originals_unchanged=false，protected_user_data_unchanged=true，无其他非诊断变化。不回滚原诊断，后续trace隔离tmp。
- 固定源、精确task-start before→final增量和原dirty-before保全；不整体提交原有dirty依赖，不推送/Setup/注册表修改。PROJECT_STATE/recognition/packaging与ADR0086更新，计划移completed。

## Acceptance evidence
| 验收项 | 最终证据 |
|---|---|
| 三等权主卡/无压制/无重复返回 | root-result.json全分支检查＋root整窗/窄窗；实际Export/Studio/Finish，Studio视频能力保持 |
| 摘要/两紧凑折叠/居中/滚动/语言/键盘 | root normal/scale各371门，真实geometry/整页截图/实际译文；反复折叠与日志contrast |
| 31处理/32cue/6处/0回退/质量口径/三处一致 | 原23:33:59报告→history/detail/completion生产回放，raw状态/SHA保持，warning1 review10保留 |
| 真实失败/取消/恢复/多任务同步 | 状态矩阵/Typed DeliveryWitness＋UI/retry用例与headful保存失败/真实Studio target门 |
| 搜索能力/本地库/成功缓存/独立重试 | 55门＋真实report-cache replay6门＋9 retryUI门；ASR/provider0 |
| 冻结日常/根identity与数据保全 | BuildTruth、候选→daily全树SHA/旧两包SHA、真实root parent/image/OSexit0、5586保护；startup诊断append例外明列 |

交付证据统一在 `releases/local-completion-status-20261005/README.zh-CN.md` 及 evidence；source/candidate/root原始运行日志保留tmp，不另写REPORT。

## Retained limitations
- 原grouped child缓存旧用例在before也失败，未因本任务扩大修复，不能宣称全库green。
- 审计副本普通Studio Save沿原规则把第19条end35717→35600ms（后句起点）；32cue/ID/文字/说话人/开始时间保持。原用户工程SHA保持，不把副本全部时间称为逐值不变。
- 本轮无新ASR/API/外部搜索，不作为字准确率/音频原意或声部恢复证明。

### 可重建源码保全
- 产品源码/构建依赖ZIP17632允许成员/1075252334bytes，SHA ba5ef1d869d53506454ecdf28d06d41bee866d6092affe6c1d7363e4884279fe；CRC和逐成员SHA、15576构建快照项、1027产品输入通过。排除1历史真实响应fixture与15运行缓存，sealed原件只读保持。排除清单与factory-defaults身份见source-archive-r2.json，不称所有旧私有fixture都被归档。
