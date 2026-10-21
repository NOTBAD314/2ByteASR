# 设置、字幕日常操作与模型下载八项反馈

2026-10-20 开始并完成本机候选交付。工作内容来自本轮完整用户附件。候选版本独立交付，未授权替换日常或公开发布；不把源码测试、HTTP 可达或已有缓存当作用户环境验收。

## Goal

先解决设置窗口、插入字幕定位与模型准备的已证实问题，再完成所选翻译、合并翻译、姓名显示、API 用量费用及英文断句质量；与任务 A/B 的契约与导出规则在同一 EXE 验证。

## Non-goals

不动 reports、用户工程和正式用户配置；不替换其他会话的修改。不放宽 A 的正文/时间验证，不擅改 steam，不把姓名写进原文或造字级时间。不调用用户付费 API，不宣称未实际具备的中国大陆无代理网络已测。

## Acceptance criteria

- [x] 设置：单击、快速重复点击、保存/取消/重开、翻译直达入口；生命周期日志与具体失败原因，异步回调关闭安全。
- [x] 插入：长工程中/尾、暂停/播放、多轨、撤销重做、编辑焦点与组字；按 ID 选取，内部刷新不抢回旧位置。
- [x] 下载：MOSS/FireRed/Qwen3 各必要资产、worker/runtime、续传版本与 Range、重试取消、错误阶段与下一步；真实冻结入口与隔离缓存；网络覆盖如实记录。
- [x] 翻译：所选入口、合并并翻译、已有快捷键、手工译文规则、过期 revision/工程/语言/ID 保护、失败取消保留原文、重复请求防护。
- [x] 姓名：工程开关、即时预览、改名、保存重开；原文干净；原/双语、SRT/ASS/TXT/JSON/视频一致，使用 B 的输出表示规则。
- [x] 用量：每个实际请求可去重，错误 JSON/重试/测试/取消已知用量保留；API 用量与本地缓存分开；历史费率快照、第三方价格未知；任务/工程/软件分项可见。
- [x] 英文：原始 AI→本地→最终对照，保持原词/时序，语义边界与真实长停顿；不改变中日既有规则。
- [x] 同候选串联设置→合并翻译→迟到保护→姓名→插入→用量→保存重开→导出回读；截图、构建身份、逐项限制交付。

## Current state

八项本机实现与候选交付已完成。固定来源提交 `5ae323dd`，渠道 `feedback-candidate-20261020`，source SHA `164c8ffb9569389edbcd1a715e2a5d3dee3f5a4ab2b9d117e68bf82fd99c86c2`，EXE SHA `431b33bc9b67541403192e8bf1b0eb55ff82032f6ac74c8cdfbd42dde737c61a`。A/B 接口与成果已合流，同一 EXE 与最终解压 EXE 分别验证。

隔离工作树位于 `.codex/worktrees/settings-feedback-20261020/2ByteASR`，分支 `codex/settings-feedback-20261020`。主工作区既有 2154 项修改未被整批覆盖；共享目录只同步本轮文档与交付包。日常 `0.8.1/daily-20261019-mfa` 的 EXE 散列与 A 交付记录相同。用户回复没有旧故障版本，所以不宣称追溯了其原始闪退。

## Tasks

1. 固定本轮基线、确认共同文件所有者与接口。
2. 分别重现设置和插入问题，优先修复并验证。
3. 完善下载保护和可执行诊断。
4. 实现所选翻译、Key 导航、姓名及用量/费用。
5. 英文质量规则、契约回归及阶段对照。
6. 合流固定快照、打包、真实窗口/冻结进程验收、更新文档与按里程碑提交。

## Verification strategy

Qt 测试逐文件 offscreen；实际窗口与 GPU 验收串行，在 tmp 隔离数据根，不修改正式用户数据。依现有 private-desktop/acceptance/Build Truth 工具。故障注入与真实外网、模拟 IME 与实体 IME 分开说明。

## Decisions

优先复用已有 translation records、API usage 与模型下载器。公共协议接口以任务 A/B 当前代码为准；新功能以独立快照/分支隔离，整合时逐文件核对。持久配置仅为用户明确要求的工程显示项与请求账本，不迁移现有正文。

## Findings

- 应用设置同步创建且没有持有单例；AI 设置另有 show/finished 流程，必须分别验。
- 已有翻译记录和手工译文保护，需查快速入口和迟到结果；已有 api_usage 只记录成功响应，错误/取消与费用仍存在缺口。
- 新增字幕已调用按 ID select，但 add 命令与事务刷新可能先恢复旧选择，待运行追踪。

## Progress

- 2026-10-20：已读用户完整附件、导航、现状、代码地图、架构相关段和验证方法；读取 A/B 计划及当前进度，发出所有权/接口协调消息。
- 2026-10-20 第一里程碑：隔离分支 `codex/settings-feedback-20261020`，基线 `e38ed46c`，工作树 `.codex/worktrees/settings-feedback-20261020/2ByteASR`。A/B 要求冻结期间不改共享生产文件，已遵守。5 个改前失败：插入不选择新 ID、结构变动按旧行号选错 ID、三条合并只处理两条、播放覆盖编辑选择、非法自动保存字段；改后与既有命令回归共 15 项通过（主目录 `tmp/feedback-20261020/before.xml`、`first-fix.xml`）。尚无本轮 headed 证据，等待 A 结束性能窗口测试。
- 设置补强：单实例创建/显示保护、原有诊断通道记录生命周期、异常明确提示；旧字段只在内存恢复，保存前备份原文件、原子写入；MCP 客户端探测只在该页可见时执行。

## 第二里程碑（2026-10-20，尚待真实窗口与冻结验证）

- 所选翻译、明确发送请求的合并翻译和可自定义快捷键；工程实例/cue ID/内容 revision/目标语言保护，设置往返保留意图。合并三条以上的旧分支漏合并已修正。
- 姓名为显示视图前缀，原稿/翻译输入/字级时间不变；双语一次前缀，ASS/Remotion/Live 与 SRT/TXT/JSON 输出共用规则；JSON 单列 display_text。
- 新请求账本：实际 HTTP 尝试 UUID、SQLite 后台写入与幂等更新，API 回传数值与当次费率快照；失败 JSON/重试/中断保留已知与未知。软件/任务/工程界面已接入，未进行付费调用。DeepSeek 官方价格与 usage 定义已在 2026-10-20 核对；工作日峰值窗口没有已核实假日表时显示上下限，不冒充精确费用；第三方/未知模型费用未知。
- 生产英文链路仍在通用 grouping 中受 16 字限制；旧 english_segmentation 的 42 字元算法目前不是生产入口。已在原契约内为英文加入词边界、双行 84 字元容量与真实长停顿处理。保留 steam、标点和顺序；原始 AI / 本地 / 最终对照进入既有事件记录。
- 下载完整 .part 在重启前未原子发布时会请求 bytes=size-，遭 416。现在先用锁定 SHA-256 验证再提交。下载诊断可逐一探测全部必要资产及权重分片，并报告文件清单、阶段、版本、CDN、安装/载入未验证范围；关闭窗口后的回调有存活检查。
- 验证：翻译/姓名与既有双语 61 项；请求账本/usage/流协议 50 项；英文与 A 契约 53 项；下载 32 项通过。旧下载测试的 resume identity 缺 PIECE_LAYOUT=2，补齐夹具后维持真实复用断言。
- 真实网络探测：沙箱初次全部 WinError 10013，仅为沙箱限制；授权外网探测在独立数据根完成，ModelScope 五个下载 ID 的 41 个资产前缀及 8 个 runtime 索引/包前缀全部可达。仅前缀测试，不代表完整下载、安装、载入或大陆无代理。记录位于主目录 tmp/feedback-20261020/network-probe-authorized/diagnostic.json。
- UI/runtime/最终候选仍在验收任务中；以上不宣称八项完成。A 已冻结 r2，等待明确 GUI 释放与最终交接。

## 第三里程碑（2026-10-20，真实窗口发现并补修）

- 共享代码按 A 的 r2 固定快照三方比较，19 个互不冲突的差异已整合，保留 B 的救援与独立回读。A 已完成 101 项工作流、9 项导出、27 项一致性及九组性能对照；万条字幕 P95 改善但 P99 与保存长尾仍未全面达标，此候选不抹去限制。
- 源码普通窗口串联 43 项通过（工作树 `tmp/feedback-headed-source-r6/result.json`）：设置保存／取消／重复入口、缺 Key 定位并恢复翻译、错误 JSON 两次真实回环请求、edit→undo revision 拦截、姓名保存重开及四格式输出；真实五小时合成影片 + 一万条双说话人字幕，中／尾、暂停／播放、立即输入与 Qt IME 事件、撤销重做和可见行检查。
- 像素检查发现阅读模式把第 0 栏隐藏，原 scrollTo 指向隐藏单元格，导致选取正确但列表不动；改定位可见正文栏。结构变化也清理已删除 ID 的选择范围，避免“合并成一条仍显示已选三条”。
- 实际压制发现长姓名在自定义左右位置越界；加入显示视图宽度，按原位置与同时说话者之间的可用空间换行。画面保留用户位置和字号。另发现普通渐隐的 Remotion 路线优先系统 Chrome 而遇到 CDP 拒绝；统一先用已随包的 headless Chromium。源码原生／高保真／双语／动效视频检查 15 项通过（`tmp/speaker-render-source-r3`），随后 r4 补充边界像素与逐词前缀，18 项通过；已人工查看逐词初帧，姓名完整静态出现，正文逐词推进。
- 最新请求记账／进度／流协议 54 项；设置字段备份 3 项；字级动效 13 项；渲染器 6 项；长姓名 6 项通过。额外试跑的旧 `test_round33_api_usage_chain.py` 有 3 个 MAI 2 旧卡片/ID 断言失败，当前代码已拒绝 MAI 2 并要求 MAI 2.1，属既有版本预期差异，未为本轮回退模型。
- 费率与显示边界分别写 ADR 0139/0140。冻结 EXE、同包回归与下载 worker 的包内验证仍需完成。

- 2026-10-20 冻结前复核：r7 实际重现播放迟到通知在新增提交后抢走重做选取；新 ID 的编辑目标现在保持至明确 seek／E／改选，不再被观察帧覆盖，删除／重做遵循事务身份。多轨目标同时排除隐藏轨。r8 普通窗口 46 项通过，包含真实生产英文切分和费用实例；选择／播放头与套件布局 31 项通过。文件目录 build/check 通过（隔离工作树补齐 62 份已存在的交付说明链接）。

## 最终冻结验收与交付

- 同一 EXE：设置／合并翻译／缺 Key 往返／错误 JSON 重试／迟到结果拒绝／姓名保存重开／长工程中尾插入／费用／英文生产链路 **46 项**；实际原生／高保真／双语／逐词影片 **18 项**；A 编辑 **101 项**、一致性 **27 项**；B 导出 **9 项**；受控异常退出→自动保存／未确认草稿恢复通过。所有运行使用合成素材及隔离数据，未调用付费 API。
- 来源一致性：固定快照 1474 个指纹输入，1465 个原始文件与 794 个已编译模块匹配，7 个构建输入单列，错误为 0。第一次 B 外部验收器的 profile 路径在输出外，被隔离守卫拒绝；只修外部 runner，同一 EXE 重跑通过，来源索引附验证补丁。
- 模型：全新缓存完整下载 MOSS、FireRed AED、FireRed VAD、Qwen3 ASR、Qwen3 ForcedAligner 共 **13,110,477,959 字节（12.21 GiB）**，所有必要文件和 SHA 通过；下载／校验耗时分别 **49.821、149.137、1.776、120.602、48.635 秒**。独立 main 与 MOSS 环境从零准备成功，固定源码生产 bootstrap 用时 195.36 秒；候选交付载荷的 worker 五项真实推理通过（MOSS 47.61 秒、AED 59.59 秒、VAD 9.22 秒、Qwen ASR 35.31 秒、对齐 28.44 秒），对齐 12 个可靠片段。包内 CLI 另有 49 个端点／前缀全部通过。
- 目标网络范围：ModelScope/CDN 与国内运行库镜像实际成功，环境／系统代理／PAC 未发现配置，**大陆所在地与全局 TUN 未证实**。完整下载使用生产外部下载脚本；bootstrap 来自固定源码快照；载入来自候选包 worker，不把它写成 GUI 下载按钮从零端到端重测。
- 最终 ZIP **1,273,966,228 字节**；解压 **18,804** 个载荷文件逐项 SHA 一致，中文路径里的实际 EXE 再跑 46 项通过并正常退出；启动器数据根解析为包旁 profile，日常 EXE 未改变。源码索引另附。
- 交付路径：主工作区 `releases/feedback-candidate-20261020/`，完整说明 `README.zh-CN.md`，构建／文件清单／费用和英文实例／UI 截图／模型回执在其 evidence 与 JSON 内。最终 archive SHA 与解压运行回执见 `delivery.json`。

## 修正位置

| 需求 | 主要文件 |
|---|---|
| 所选／合并翻译 | `studio/translation_actions.py`、`studio/studio_translation_dialog.py`、`studio/studio_ai_flow.py`、`timeline/studio_commands.py`、`projects/studio_runtime_state.py` |
| 姓名 | `caption_style/speaker_names.py`、`caption_style/bilingual_layout.py`、`caption_style/word_animation.py`、`studio/speaker_name_controls.py`、`exports/studio_subtitle_export.py`、`rendering/advanced_renderer.py`、Remotion `renderer/src/` |
| 下载 | `scripts/download_file_fast.py`、`local_models/model_download_diagnostic.py`、`local_models/model_workshop.py`、`quick_start.py` |
| 新增定位 | `studio/studio_cue_controller.py`、`timeline/studio_commands.py` |
| 费用 | `providers/usage_ledger.py`、`providers/api_usage.py`、`providers/asr_http_transport.py`、`providers/provider_stream.py`、`providers/llm_adapter.py`、`studio/usage_dialog.py` |
| 英文 | `subtitle_rules/english_cue_quality.py`、`subtitle_rules/grouping.py`；保留 `grouping_contract.py` 与独立一致性检查 |
| 设置 | `app/settings_lifecycle.py`、`app/application_settings.py`、`app/application_settings_ui.py`、`app/ui.py` |
| Key 导航 | `studio/translation_actions.py`、`studio/studio_translation_dialog.py`、`app/ui.py`、既有 `providers/llm_config.py` |

除 scripts／quick_start／renderer 外，上表均在 `twobyteasr/` 下。完整修改在隔离分支，不能把共享目录其他会话的后续源码当作此 EXE 的构建输入。

## Blockers 与后续条件

本机候选交付无阻塞。用户原始故障工程／机器诊断、实体中日文 IME、其他 GPU／驱动、可证明的大陆无代理网络仍待补证；A 的 P99／保存长尾未全面达标，未关闭普适闪退问题。英文实录质量与真实付费翻译未重新采样。以上是已交付候选的适用范围，不冒充全部用户环境已修复。
