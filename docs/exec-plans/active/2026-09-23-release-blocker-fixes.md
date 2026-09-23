# 发布阻断修复（2026-09-23）

## Goal
以当前代码和上一轮审计原始证据为准，实际修复 A02/A01/G02/D01，再修复 D03/G03/G01。

## Non-goals
不改性能架构、界面设计、模型能力、用户数据契约；不覆盖日常 EXE、根启动器或默认 dist；不处理本轮外的审计条目。

## Acceptance criteria
- 每项先取得修复前失败测试，再以最小生产改动转绿；正常、失败、取消、乱序、保存重开按相关路径覆盖。
- A02：canonical 字幕逐字段保留；source 与 timeline_recognition 的 Q/W/气口/撤销重做及导出投影正确。
- A01：请求冻结输入并绑定会话、工程、序列；过期进度/失败/结果无副作用；离开/关闭取消且持有运行线程至 finished。
- G02：候选验证后发布；失败保留旧目标；多格式不能假报全成功。
- D01：真实存储错误区别于重复；部分成功准确，失败候选可重试。
- D03：方案恢复完整非密钥 LLM 身份；旧方案兼容；异步模型回调不能污染后续选择。
- G03：只用现有随包浏览器可完成分段 HTML 导出；缺浏览器明确失败且不下载。
- G01：拒绝外部 CSS/SVG 资源并有渲染请求边界；保留合法本地字体、内部 filter、data 纹理；回环探针零越界请求。
- 源码、自动化、独立冻结候选、真实桌面分别列证据与开放门。

## Current state
起点 c93124a / feature/subtitle-studio；tracked 干净，已有未跟踪 .v2c/、audits/ 保留。日常包 0.2.5/bc9b98a。用户已让忽略未找到的 Release_Blocker_Fix_Prompt.md，按本轮七项要求执行。

## Tasks
- [x] 第一阶段 A02、A01、G02、D01 源码/定向自动化
- [x] 第二阶段 D03、G03、G01 源码/定向自动化
- [x] 相关自动化和真实短媒体/浏览器验证（随包浏览器）
- [x] 独立候选构建、身份、冻结进程内冒烟与候选渲染资源验收
- [ ] 真实桌面验收（能力不足保持开放）
- [x] 更新状态/架构/ADR、按里程碑提交；真实桌面与环境复核未关闭，plan 保持 active

## Verification strategy
所有合成工程、配置、日志位于 tmp/release-blockers-20260923；Qt 逐文件独立进程 offscreen，隔离环境凭据和 QSettings。原审计证据只读。失败日志与 JUnit 保留；不把模拟回调或 offscreen 当桌面验收。不调用真实云端/模型。

## Decisions
主代理统一生产改动；两名子代理仅只读复核 Provider/词库和渲染边界，不修改共享状态。

## Findings
A02 当前仍调用 ripple_cues 改 canonical；projected_cues 已有 source 和 recognition 捕获域协议，可沿用。

## Progress
- 已读四份审计主文档、生命周期原始探针、当前入口/时间域代码；开始失败回归。
- A02：修复前 8 败，修复后 8 过；原非破坏剪辑 8 过、气口 6 过。额外锁定并修复 normalize_timeline 把 2x 重置为 1x、静音区间未按 rate 换算；未新增时间体系。P6 文件 11 过/2 败（默认锁断言、隔离环境个人 skill 不可发现），保持记录，待基线复核。
- A01：原函数实际 mixin + 延迟信号 10 败→10 过；冻结 worker 输入，工程对象/session generation/runtime revision/序列与请求身份共同校验；预览再次应用校验；取消立即失效，parentless QThread 持有到 finished，关闭后台有界等待。
- G02：6 败/1 过→7 过。全格式先 staging/回读再逐文件原子 replace；Windows 锁导致部分发布会抛带精确 published 回执的错误，不声称多文件原子；CRLF/U+2028/U+2029 正常回读。校验/磁盘写失败旧目标逐字节不变。
- 证据：tmp/release-blockers-20260923 下各 before/after/final 日志与独立 JUnit；尚未冻结或真实桌面验收。
- A01 最终 11 项通过，新增真实 QThread 取消→排队成功丢弃→finished 释放验证。第一个 11 项测试草稿误把重复 apply 断言放入新测试，修正测试位置后通过（不计产品失败）。A02/A01/G02 里程碑提交 e26a369。
- D01：真实 atomic_write_json 故障注入 7 败→7 过；既有失败测试 7 过、词库 UI 6 过。存储 I/O/损坏文件不再返回重复，候选部分成功/失败可重试；历史采用原子写并独立报告失败；所有手工 add_learned_mapping 调用方加错误边界保留输入。首次 history 改动 Path 未转 str 被测试发现并修正，保留日志。

## Blockers
真实桌面尚未验收：本轮只能取得离屏与无头证据，当前 CUA native computer API 未启用。冻结候选继续独立构建验证，不因此停工。

系统 Chrome 字体参考在深层隔离 profile 的三个时序测试中曾完成输出但 Node 未退出，均只按命令行核实后停止本轮子进程；单独的系统参考探针正常完成。移除未激活页 rAF 等待并显式关闭参考页，但深层 profile 条件仍开放复核。本轮无系统 Chrome 路径通过已有浏览器环境选择回退随包浏览器完成；不把这条通过算作系统参考全环境通过。

## 第二次反证与 D03
- G02：ASS 反斜线/花括号回读、Windows 不区分大小写的 speaker 名冲突再取得 2 败→绿；补首个空 SRT cue 不吞后条，最终 10 过。
- D01：显式勾选在重试后保持、损坏 history、批量稳定 game 身份与实际失败统计再取得 4 败→绿；最终 10 过。独立批量复核窗口自行关闭，回执刷新批量列表。
- D03：增加可选非密钥 llm_config 快照（保留 schema_version=2）；完整恢复 service/provider/transport/base_url/model/protocol 与统一/断句开关。旧 model-only 书签不跨 provider 回灌。初始 8 败→8 过。
- 只读复核发现失败切换混合状态、浅拷贝提前污染 provider_profiles、旧 CLI 检测/登录/测试晚到。新增 5 个有效失败反例→修复后 13 过；原方案隔离 11 过、store 3 过。完整方案先预校验、一次 settings 写成功后才发布 runtime/控件/活动身份。首次测试草稿 Grok service key 拼错已修正后重跑失败证据；随后 mock 签名适配 persist 参数。
- G01/G03：当前原始行为新增 12 败/1 过（image-set/转义/SVG 属性、仅随包浏览器、全部浏览器缺失），开始最小资源边界修复。
- G01/G03 最终 13 过；原纹理 33 过、web theme 15 过、advanced renderer 5 过。真实随包 Chromium 请求边界 3 过（重启2次、6页、外链/任意文件/proxy拒绝、合法资源放行）。`production-render-source4/result.json`：LIVE乱序seek/still重启2次、单段/分段MOV完整解码、回环探针0请求。
- 构建前只读复核发现单段统一 runner 后合成漏加渲染窗 delay。实际 `timing-before4` 0.5秒出现10653绿色字幕像素（应为0）；加回delay后 `timing-after` 冷/热/非零start九组像素门全过、三片完整解码，确认热segment cache实际命中。同时 service 路径改用 fileURLToPath 支持空格/中文。
- 新验收脚本的初始fixture缺必填字段、进程内回读误用canonical期望而非投影，均已按当前契约修正并保留失败日志。`source-inprocess2/result.json`：正常源码启动、15项明确 require、进程exit0；这是离屏冒烟，不是桌面。
- P6 两项失败用 c93124a 原测试+原 edit_sequence/highlight_analyzer 在同一隔离环境复现（p6-baseline.log）：默认锁过时断言/个人skill不可见。未扩大本轮范围修改其产品默认行为。

## 本轮交付与分层验收

| 层级 | 结果 | 范围与证据（均在 tmp/release-blockers-20260923） |
|---|---|---|
| 源码修复 | 已实现七项 | 主代理整合；e26a369、e958a7e、e5c8cc8、3b4cc68 四个生产里程碑；本轮不宣称整体发布完成 |
| 自动化验证 | 65 定向回归全过 | targeted-test-summary.json，按6个文件最终一轮分别8/11/10/10/13/13计数；不把重复运行累计，也不称全仓库suite通过 |
| 真实渲染自动化 | 通过 | browser-after-escalated.log（3项）；production-render-source4/result.json（5门）；timing-after/result.json（9像素门+3片全解码） |
| 冻结候选 | 身份核对及有限验收通过 | build-truth.json零差异；frozen-inprocess/result.json为EXE内15门、exit0；production-render-candidate/result.json与timing-candidate/result.json为源码验收驱动运行候选自带Node/Chromium/ffmpeg，5门+9像素门全过 |
| 真实桌面 | **未执行，开放** | 当前原生桌面控制能力不可用；离屏窗口、无头浏览器及像素样本不冒充真实桌面操作验收 |

候选：`dist/release-blockers-20260923 candidate/2ByteASR/2ByteASR.exe`。
- 版本 0.2.5，channel `release-blocker-candidate`；Git `3b4cc6820dc321e3ed63665ebad77394b56a3776`。
- Metadata build time `2026-09-23T11:22:00Z`；dirty=true 来自既存未跟踪 `.v2c/`、`audits/`，打包时无未提交生产代码。
- SourceSHA256 `bffe036bae6e51c9f0e39ced80e93b688b5b2799b6927e87d30d1eeac991db6a`；787输入/776原文件/412编译模块/1spec/4主题资源核对，errors=[]。
- EXE 13,205,684 bytes；SHA256 `c9a17ee8b79dd974a3e45bddc7afbe2bd34c1582a8899d4c5c03786a912f0a13`。
- 初次相对tmp workpath构建在写base_library.zip时目录不存在而失败；保留build.log。改为新建绝对 `build/release-blockers-20260923-candidate` workpath后成功（build-retry.log），未修改spec或日常输出。
- 含空格候选路径的服务自动回退浏览器、LIVE乱序seek/still重启、单段/分段完整解码、回环0请求均通过；最终MP4冷/热/非零start字幕出现与消失9门通过。
- 根启动器、日常 `dist/2ByteASR/2ByteASR.exe`、其metadata前后SHA256一致，见protected-after.json。未提升日常版本。

仍开放：真实桌面的方案切换/取消/保存重开/导出短流程；系统Chrome可选字体参考在深层隔离profile条件的驻留复核。两个P6基线失败另记，不改默认锁或依赖用户个人skills来让隔离测试通过。
