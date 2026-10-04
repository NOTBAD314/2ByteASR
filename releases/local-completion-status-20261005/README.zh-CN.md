# 完成页与 DeepSeek 状态修订（2026-10-05，最终 r2）

当前工作区和日常 EXE 已更新。继续打开根目录 [2ByteASR.exe](../../2ByteASR.exe)，它实际启动 [dist/2ByteASR/2ByteASR.exe](../../dist/2ByteASR/2ByteASR.exe)。完成页三个主操作依次为「导出字幕」「打开字幕工作台」「完成并返回主菜单」，第三张卡与前两张等权；任务/日志入口并排默认收起，次操作集中在卡片下方。Studio 原有视频导出仍保留。

## 本轮任务的真实状态

唯一基线为用户提供的 **2026-10-04 23:33:59 DeepSeek / deepseek-v4-pro** 报告。同名旧 Grok 任务不参与本轮结论。原报告字节保持，完成页、识别记录与详情均按共享模型重新派生为 **已完成 · 有待检查项**。

| 项目 | 本轮记录与新版显示 |
|---|---|
| 核心结果 | 字幕已生成，工程可用 |
| AI 文字校对 | HTTP 200、完整终态；31 条处理记录成功、0 条回退 |
| 最终字幕 | 32 条；断句后条数，与处理记录是不同单位 |
| 实际接受修改 | 6 处 |
| 文件耗时 | 156.424 秒，摘要显示 2:36；不混作整批耗时 |
| 校对 / 断句耗时 | 5.997 / 13.851 秒 |
| 联网核验 | 未执行（当前通道不支持）；已核验 0 / 未核验 31 条处理记录 |
| 联网诊断 | unsupported_search，0.404 毫秒、无 HTTP 状态码，缺少可验证搜索执行器 |
| 质量问题 | error=0、warning=1、review=10；11 项待检查问题 |

11 项是问题项数，并非 11 条错误字幕。原报告只提供 3 条相关处理记录，无法可靠反推最终涉及多少 cue，页面不猜写该数量。保留的检查包括 MOSS 转写尾端 55.64s 与 VAD 人声尾端 56.21s 不一致、待确认说话人、术语候选未采纳、阅读速度/短显示时长/重叠时长。API 完成不构成逐字听校或声学准确率证明。

## 已确认的根因与实现边界

1. 旧 history 的 `_severity_summary` 把任何 failed/error 命名事件升级为质量 error。本任务只有可选 `domain_term_search_failed`，却被补成 error1，随后覆盖报告 `degraded_success`，显示整项失败。新版 `recognition_outcome` 将核心交付、内容检查与可选搜索分开，完成页、历史/详情、报告摘要共用；既有历史派生内存缓存按模型版本失效，原报告与诊断事件保留。
2. 旧 `cache.run_cached_stage` 将嵌套术语失败计入成功文字阶段 fallback，导致 `cache_skip_fallback(stage=polished)`。新版成功文字结果独立缓存；搜索选择变化不使成功文字或 ASR 缓存失效，也不把没有搜索证据的记录缓存成「已核验」。
3. 旧校对将启用本地词库与搜索混在一起。新版本地用户确认词库独立可用，可选搜索默认关闭；能力检查发生在请求/开始事件之前。DeepSeek 普通 HTTP、JSON Mode 或 structured output 不构成搜索能力。未额外启用搜索服务、未切提供商、未写用户密钥。

真正文字部分失败、核心/必要保存失败、取消和证据不足仍独立显示。旧报告缺少结果证据时保留待确认；工程后来移动/损坏是当前访问问题，不改写其历史交付结论。恢复副本必须经过实际保存、重载及 SHA 见证。

重试联网只选未完成核验范围；重试文字只选真实失败请求，沿原 31 个处理 ID、冻结服务配置和输入快照执行。结果进入 Studio 差异预览，保护人工/锁定文字和模糊 cue 投影，由用户确认后单步撤销；取消和过期结果不自动应用。当前这份任务无失败文字范围、搜索能力不支持，因此不显示假装可重试的小灰按钮；详情与更多菜单提供准确说明/配置入口。主动「按当前词库重新校对」仍走既有明确的新文字预览流程。

「完成并返回主菜单」先验证可用工程；Studio 有待保存内容时实际保存并确认成功，失败保留在结果页并提示。无需先导出 SRT，显式返回主页，不读取无文件启动时的工程库偏好。多素材切换按报告路径同步摘要、详情、工程、导出/打开目标，不按文件名误用上一份。

## 真实窗口截图

以下图片来自**直接启动根目录 EXE** 后正常 production Qt 窗口的完整 PrintWindow；没有裁掉底部空白，没有重排合成。真实报告/工程的原始副本经生产入口回放，验证数据和设置隔离在 tmp。

![新版完成页整窗](screenshots/root-01-real-completion-whole-window.png)

![任务与日志展开整窗](screenshots/root-03-details-and-log-expanded-whole-window.png)

[识别记录整窗](screenshots/root-01c-real-history-whole-window.png) · [同任务详情整窗](screenshots/root-01d-real-history-detail-whole-dialog.png) · [最大化](screenshots/root-02-maximized-whole-window.png) · [窄窗上部](screenshots/root-04-narrow-top-whole-window.png) / [滚动到底部](screenshots/root-04b-narrow-bottom-whole-window.png) · [键盘焦点](screenshots/root-01b-keyboard-focus.png)。

[English](screenshots/root-05-language-en-whole-window.png) / [English 展开](screenshots/root-05b-language-en-details-whole-window.png) · [日本語](screenshots/root-05-language-ja-whole-window.png) / [日本語 展开](screenshots/root-05b-language-ja-details-whole-window.png) · [额外 scale 1.5 完整窗口](screenshots/root-scale150-01-real-completion-whole-window.png)。用户提供的 before 全图：[完成页](screenshots/before-completion.png)、[识别记录](screenshots/before-history.png)。

| 实际窗口 | DPR | 主卡逻辑高度 | 中心占内容区高度 |
|---|---:|---:|---:|
| 常规 1320×850 | 1.75 | 190 | 57.50% |
| 最大化 2194×1194 | 1.75 | 190 | 46.99% |
| 额外 scale1.5，1320×766 | 2.625 | 160 | 55.82% |
| 高 DPI 最大化 1463×796 | 2.625 | 160 | 53.30% |
| 窄窗 740×620 | 1.75 / 2.625 | 190，一列 | 自然滚动，所有操作可到达 |

容器最大宽度 1120 逻辑像素，使用弹性布局，未设固定 Y 或巨型占位。常规卡标题 20 / 说明 13，次按钮 40 高；中英日标题/说明/菜单/提示/路径前缀有实际译文检查。三轮展开收起后真实矩形不漂移。日志实际 foreground/Base 对比度 17.42:1，正文可复制，原报告事件照常保留。

## 验证与冻结身份

- **125 个去重定向测试通过**：状态/历史/报告/恢复45，搜索能力/缓存/范围/冻结配置/本地词库55，完成页/恢复/重试UI28；三个恢复用例重复，去重后125。见 [测试汇总](evidence/final-targeted-test-summary.json) 及相应 XML。未声明全仓库测试通过。
- 成功报告文字缓存实际回放 6/6 门：31 条成功结果真实生产 cache write+hit；修改搜索选择后命中，无 text fallback、无虚构 search success。ASR/API 请求 0，原工程/词库写入 0。见 [缓存回放](evidence/report-search-cache-replay-r3.json)。失败范围、原输入/服务快照、人工保护、取消和单 undo 见定向测试。
- 最终 source、候选包及实际根入口在普通/高 DPI 下分别 **371/371** 通过。多次验证覆盖相同场景，不累加为不同功能数量；状态变体明确为受控回归，只有本轮原报告回放属于真实任务证据。
- 实际导出组合字幕与四个说话人分轨、打开正确 Studio 工程、安全保存/返回、保存失败阻止返回、混合素材换目标、历史重开、失败后成功、键盘焦点、三语/窄窗/折叠均检查。没有为了调布局再次运行 ASR 或调用付费/外部服务。
- [根 normal 接力与 OS 退出](evidence/root-handoff.json) / [高 DPI 接力](evidence/root-scale150-handoff.json)：实际根 launcher→自有 GUI 子进程；核对父 PID、准确 child image、源码身份，launcher0 和 GUI0。不是只看启动器提前退出。

| 身份 | 最终 r2 |
|---|---|
| 版本 / 通道 | 0.5.0 / local-completion-status-20261005 |
| Source SHA / 输入 | `6db8c2bb3968e52571116ca85b6c62d97f22c56228e1a59e88205209fa5dd36c` / 1027 |
| 日常 EXE SHA / bytes | `4d762ec19bdc904cfc7489760ddbab8582cc341c75cf714b83bf01dbf65cb943` / 14640226 |
| 根 launcher SHA | `53772f41ad8c7371b4eccbdbb97240157abf9e1bfdf5fa30578c32de1e78c525`，本轮未改 |
| 构建时 git | `f77e6d02bb10eae8369b427b18f590dae35f8448`，dirty=true；完整 source SHA 固定当时整个工作区 |
| 候选/日常 Build Truth | 1010 原文件 / 532 编译模块 / 7 构建输入 / 8 主题资源，零差异 |
| 日常整包 | 17305 文件 / 1945975515 bytes，与候选完整路径/bytes/SHA 一致 |

[日常 Build Truth](evidence/build-truth-daily-r2.json) · [整包相同](evidence/candidate-to-daily-tree-r2.json) · [根普通完整断言与矩形](evidence/root-result.json) · [根高 DPI 完整断言与矩形](evidence/root-scale150-result.json) · [最终汇总](evidence/final-verification-summary.json)。

## 保全与限制

原旧日常整包在 [previous-daily/2ByteASR](previous-daily/2ByteASR)，17350 文件/1946054996 bytes；r1 中间版在 [intermediate-daily-r1/2ByteASR](intermediate-daily-r1/2ByteASR)，17305 文件/1945967327 bytes。两者逐文件 SHA 保持，r1 不作为最终交付身份。r2 从独立目录整包复制，未把候选 DLL 与旧日常混装。见 [旧包保全](evidence/old-daily-preserved-tree.json)、[中间版保全](evidence/intermediate-preserved-tree.json)。

5586 项固定保护清单中 5583 项完全相同，2 项为预期 EXE/构建元数据更新。原用户报告 SHA `a6c68be2929c67ee70c288bf8c59d8e5932f04c07d28774a80bfbca1d36e0cfd`、工程 SHA `b6c092fe5b3ab55bc97ebb5bd76f8cf8bf92479b3975d728da7eeae564637fc9` 保持，人工字幕、词库、密钥、配置、登录状态无额外变化。

**诊断日志例外**：前期启动审计向仓库 `reports/startup-trace.jsonl` 追加 28901 bytes / 221 行（2473730→2502631 bytes）。原前缀 SHA 相同，未覆盖旧内容；后续审计显式写 tmp。严格 `originals_unchanged=false`，单列 `protected_user_data_unchanged=true`，没有把该日志称为零变化。见 [完整保护回执](evidence/protection-after.json)。

工作区既有大量 dirty 修改保留，不整体暂存。只提交安全隔离的新模型/重试模块/测试与原先干净组件；既有 dirty 依赖继续保留。`evidence/dirty-before.patch`、`evidence/before-source/`、`evidence/incremental-source.patch` 及 SHA 清单记录本轮精确 before→after；可重建 EXE 的产品源码与构建依赖已封存，不能用构建 git SHA 单独替代 dirty 源码身份。尚无远端推送、发布、Setup/安装关联修改。


[产品源码与构建依赖归档](frozen-source-r2.zip)：1075252334 bytes，SHA `ba5ef1d869d53506454ecdf28d06d41bee866d6092affe6c1d7363e4884279fe`。17632 个允许成员，展开1742442418 bytes；CRC、成员集合、逐成员 bytes/SHA、15576 项构建快照清单及全部1027产品输入校验通过。归档排除1份历史真实响应fixture和15项构建后运行缓存，精确路径/原因/SHA在[归档回执](evidence/source-archive-r2-summary.json)（[完整成员清单](evidence/source-archive-r2.json)）；封存源原件未删改。源码ZIP只保留在本地，未提交大归档或远端上传。

保留两项边界：原 grouped child 成功缓存旧用例在精确 before 同样失败，属于既有问题，本轮未扩展修复；实际 Studio 保存仅审计副本的第19条 cue 尾时刻由35717→35600ms（跟随原规则夹到后句起点），32条 ID/文字/说话人/开始时间保持，原工程 SHA 不变。该既有保存归一化在 audit receipt 单列，不宣称保存副本的全部时间逐值不变。本轮没有重听每字、准确率或缺失声部恢复验收。

[完成计划](../../docs/exec-plans/completed/2026-10-04-completion-status-search.md) · [ADR0086](../../docs/adr/0086-recognition-outcomes-and-optional-search.md)。
