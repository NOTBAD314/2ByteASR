# 模型工坊任务语义、播放头编辑与压制提醒

## Goal
落实用户附件中的模型工坊信息优化，并让普通 Studio 的 E 键编辑当前播放头字幕，压制成功主动提醒。

## Non-goals
不重做视觉系统、不重算现有有来源的参考分、不更改用户工程/设置/识别 schema、不改下载和运行后端协议。

## Acceptance criteria
- 普通模式 E 在播放/暂停时按序列播放头命中字幕；空白处不编辑旧选择；重叠轨道确定性选择；已有文本输入与复核模式编辑不被破坏。
- 实际发布成片成功后仅提醒一次，有声音和任务栏提示；失败/取消不发成功提醒。
- 工坊卡片/详情指标按任务命名，ASR 与 Aligner 明确区分；工作方式、适用范围和限制来自元数据。
- 标签最多五个；无分数不画空评分条；速度越高越快、跨任务不可比、大小不代表能力均有说明。
- 保留有来源的参考分与估算标记；Canary 可看英语指标，Omni/Aligner 无证据项不造分。
- 针对性测试、实际 UI 截图和冻结包验证通过，文档更新、分块提交。

## Current state
基线 1de688a，工作区仅既存未跟踪 .v2c/。日常包与最近 0.2.5 候选的状态需分别核验。

## Tasks
- [x] 定位与实现 E、成功提醒。
- [x] 整理结构化模型任务元数据和工坊消费。
- [x] 回归测试、真实 UI 与短成片验证。
- [x] 构建完整独立包、包内审计、文档与提交。

## Verification strategy
所有生成工程/配置/日志放 tmp/workshop-playhead-20260923，设置 TWOBYTEASR_TEST_ROOT，Qt 单元测试逐文件运行。真实窗口使用程序化 Qt 事件及截图，短合成媒体完成一次真实生产压制。不改用户已有进程、配置或数据。冻结包独立 dist/work 路径，Build Truth 验证。

## Findings
- E 的显式分派要求 selected_cue_id 并直接打开该 cue；canvas 双击/列表双击共用编辑器，需仅改快捷键目标解析。
- 导出成功已有完成页与发布 receipt，没有主动提醒。
- WorkshopModel 已有 asr_capabilities、adapter_bindings、languages，ModelRegistry 仅管理安装健康；参考分与官方技术数据分别在 model_benchmarks/model_evaluation_metadata。
- 现有对齐 evidence caption 已为对齐精度，但详情场景标题仍取全局中文场景；普通转写仍为泛称准确度，无数据仍画中性空条。

## Decisions
优先复用序列域索引和公共播放位置；复核模式保留已锁定候选。元数据按任务扩展，不在 QWidget 按模型名特判；原有分数、来源与估算不变。

## 交付说明（对应用户附件十项）
1. **原结构**：`model_registry.ModelRecord` 管安装健康；`model_workshop.WorkshopModel` 管名称/定位/角色/语言/能力/adapter绑定；`model_evaluation_metadata` 管官方能力/条件/来源；`model_benchmarks` 管原始表、严格同组分与产品参考分。后两层未更改数值。
2. **字段**：WorkshopModel 新增可选 `model_type`；新增纯数据 `ModelTask(model_type,label,primary_metric,input,operation,output,requires_text,standalone_asr,metric_scope)` 与 `ModelCopy(summary,best_for,limitations,workflow_note,advantages)`。既有 capabilities/languages/runtime_available/mode/size 复用，没有扩展用户配置 schema。
3. **指标规则**：显式类型优先，否则由 asr_capabilities 推导：ASR_TEXT→转写准确度；ALIGNMENT→对齐精度；DIARIZATION→说话人区分；TEXT_REVIEW→文本复核能力；TRANSLATION→翻译质量。API 是接入方式，review 是流程角色，两者不覆盖模型本身任务。未知任务显示任务参考，无数据不造分。新增模型可仅加元数据。
4. **ASR/Aligner**：Qwen3-ForcedAligner 明示需要已有文本、音频+文本→时间对齐→字词位置、不能独立转写，固定对齐场景；FireRed/Qwen3-ASR可独立转写。重叠的 MOSS ASR+DIARIZATION 主指标仍转写准确度，额外说话人标签，不另造说话人分。
5. **文案范围**：19个既有注册模型的定位统一放入 MODEL_COPY；重点重整MOSS、FireRed AED/LLM、Qwen3-ASR、GLM、Canary、Omnilingual、SenseVoice、Paraformer、Whisper、FunASR Nano、Aligner及七个API入口。独立Runtime信息留在安装与兼容。Qwen“本地通常比在线准确”的无充分依据泛称删除。SenseVoice卡片不宣传软件未使用的情感/事件能力。
6. **缺失分**：Omnilingual准确度保留“暂无可比数据”；Aligner速度保留“暂无速度数据”；未收录自定义API不默认填分。Canary已有英语公开参考，因此显示英语转写准确度约78而非中文空条，同时写不支持中文。FireRed97、Aligner100等既有来源/换算/约数保留，工具提示明确不同任务不能横向比较。
7. **联网核实**：本轮只读复核 [Qwen 官方README](https://github.com/QwenLM/Qwen3-ASR) 与 [FireRed 官方README](https://github.com/FireRedTeam/FireRedASR2S)。其它能力和benchmark沿用仓库2026-09-18有来源快照，未声称刷新全部榜单；未做本机GPU速度/真实收费API测量。Omni逐语言成绩和Aligner公开速度仍为真实数据缺口。
8. **产品文件**：model_task_metadata.py、model_workshop.py、studio_canvas_edit.py、studio_ui.py、export_notification.py、studio_export_ui.py；审计：studio_acceptance_audit.py、workshop_playhead_audit.py、scripts/verify_workshop_playhead.py；3个新增语义测试文件与2个既有评分断言文件，另更新事实源与架构说明。精确差异见 a058552 / bc9b98a。
9. **实际UI**：正常入口真实Qt按键/按钮，warm/plum五模型、E编辑与成功页截图在 `tmp/workshop-playhead-20260923/source-r5/`。42门通过，包括resize后依据保留。截图为可见Qt控件，不用Qt grab冒充mpv原生视频画面；压制最终容器另完整解码。请求矮窗被主窗口约束到1049px，已记录实际值。
10. **测试/构建**：13文件161项不同测试通过；源码6秒成片0.797秒，发布后一次提醒。冻结包42项通过，6秒成片0.968秒且完整解码成功；Build Truth无差异，详见下方。测试未执行真正的模型下载/卸载或收费识别，现有动作路由/健康/搜索/选择回归由对应单测覆盖。

## Blockers
暂无。

## 日常入口提升（用户后续明确授权）
- 用户要求“换到日常入口吧”；以已验证的 bc9b98a 完整包为源，不重新构建或只替换 EXE。
- [x] 暂存完整副本并逐文件核对，旧日常包整体保留到新的备份目录。
- [x] 换入 `dist/2ByteASR`，保持根启动器字节不变。
- [x] 安装后 Build Truth、原根入口实际子程序身份及正常 UI/短成片验证。
- [x] 更新当前事实源、交付说明与提交。
- 提升前检查：没有运行中的 `2ByteASR.exe`；旧/新包内历史 settings 文件哈希一致，冻结版实际配置使用独立用户数据目录，本次验收继续隔离到 tmp。
- 16,463 文件 / 1,658,702,981 bytes 全量 SHA256 核对一致后整体换入；旧 0.2.4 完整保留在 `dist/before-workshop-playhead-20260923-2ba8ea4/2ByteASR`。根启动器 SHA256 `e7160c12dd82bf1551f736109d6d1f4904eed06a80b908587b44ac2889708664` 未变，新旧 EXE 身份与提升前相符；`tmp/workshop-playhead-20260923/promotion` 留存完整清单和切换记录。
- 安装后 Build Truth 再次零差异。原根启动器立即转交后，临时验证包装器按隔离环境标记跟踪实际主程序并等待其回执，不修改生产启动器。`daily-root/root-launch.json` 确认实际路径 `dist/2ByteASR/2ByteASR.exe` / 0.2.5 / bc9b98a，全部测试子进程自然退出；`runtime.json` 42项检查全过、真实6秒生产压制0.829秒且完整解码通过、提醒调用一次。正常界面截图本地核对；沿用前述声音/系统气泡人工感知及760px高度的限制，不扩大已验证范围。
- 验证证据复制到 `dist/workshop-playhead-20260923/evidence/daily-root`；事实源/打包架构/交付说明已更新，独立包继续保留。没有修改用户工程、实际用户配置或终止既有进程。

## Progress
- 2026-09-23：读取用户附件、当前代码和相关活动计划，确认三部分范围并建计划。
- 源码里程碑：10 文件 136 项定向回归通过（Qt 逐文件）；新增 E 边界/重叠/锁定/复核、提醒幂等与系统失败、任务元数据与缺数据 UI 测试。
- `source-r4/runtime.json` 正常 quick_start 入口 40 项通过，实际空格播放保留旧选择后 E 切到当前 cue，提交只改当前字幕、撤销、空白提示通过。warm/plum 五模型与矮窗滚动均截图；6 秒真实 x264 成片发布一次通知，0.875 秒压制，完整解码通过。
- 首次脚本夹具误传 fps（source-r1）已修；source-r2 沙箱内系统互斥量使启动停在错误提示，仅关闭本轮进程；source-r3 默认 sizeHint 判定不考虑实际列宽误报，改用 heightForWidth 后通过，原失败留存。
- GitHub CLI 只读核实 Qwen3-ASR 官方 README（30语言/22方言、11语言对齐）与 FireRedASR2S（20+方言/口音、字词时间戳），原文在 tmp/.../sources。没有重算或补造 benchmark。
- agy 外发四张合成工坊截图被自动审批拒绝，理由是该特定外部目的地缺明确授权及 skip-permissions 风险；未绕过，改本地逐图阅读。视觉非用户审美代签，系统通知调用成功不冒称人工听音。
- 本地读图发现既存 ElideLabel 的 setText 未更新全文缓存，窗口 resize 后依据退回“读取官方资料”；新增回归先红后绿并修正。`source-r5` 42项正常UI通过，0.797秒生产压制及完整解码通过。共13文件161项不同测试通过，新增剪切序列域播放头命中回归。
- 窗口尺寸如实记录：请求1280×760时，主窗口受当前整体布局最小高度限制实际1280×1049；只计该实际尺寸下操作可达，不声称760px高度完整验收。完成页先前截图早于布局稳定，source-r5等待布局后文字/缩略图正常，本地已查看。
- 首次独立构建在源输入修改前已停止，仅匹配本轮 workpath 的构建进程；最终构建将使用修正后的固定提交，原日志保留。

## 最终交付与验收
- 完整独立包：`dist/workshop-playhead-20260923/2ByteASR/2ByteASR.exe`，0.2.5 / bc9b98a；构建124.15秒。SourceSHA `14974506ea2da5683b817cf82567927e28c9502ddf3c4a420137687b8a49ff97`，780输入；EXE 13,192,338 bytes / SHA256 `7fff6357b8c458f440ef16e0cba1dad0250443a980e7e58ea4c802ea5a9e77b4`。dirty=true仅既存.v2c/；之后改动为交付文档。
- Build Truth：769原文件、409编译模块、1spec、4主题资源，无差异。报告 `tmp/workshop-playhead-20260923/build-truth.json`，随独立包 evidence 一起复制。
- 正常冻结入口 `frozen-r1/runtime.json`：packaged身份、实际空格/E/编辑/撤销/空白、warm/plum5模型/resize依据与详情可达、成功通知一次/重复回执不重复，全42项通过；6秒1280×720/30fps生产成片全解码成功，压制0.968秒。截图本地阅读通过；没有声称人工听音、原生系统气泡肉眼出现或任意系统通知策略均可显示。
- 首次独立交付时根日常入口仍为0.2.4/2ba8ea4；用户后续明确要求提升后，现根入口已指向0.2.5/bc9b98a，详细切换与回退目录见上方“日常入口提升”。没有修改用户原工程/配置，现有未跟踪.v2c/保留；未push。
- 验收逐条闭环：E普通/暂停/边界/空白/轨道/剪切域由定向测试及真实正常播放验证；复核/既有输入由定向测试验证。提醒仅成功发布后调用且幂等/通知服务失败不污染成功。工坊类型/流程/指标/缺失/工具提示/扩展由元数据与UI测试覆盖，真实五模型两主题截图留证。760px窗口受宿主最小高度限制不作为已过门，也不扩展本次为全应用布局重做。
