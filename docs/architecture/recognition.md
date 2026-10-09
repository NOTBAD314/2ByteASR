# Recognition 管线架构（ASR 三路仲裁）

## 先读这段

这篇解释“录音怎样变成可编辑的字幕”。一个模型先写出文字，其他模型帮助定位字词的时间或提供另一份文字。软件比较它们的结果，再整理成字幕；原始结果要能找回，不能把参考文字当成已经确认的正确台词。

最近的两个关键约束：剪过的 FLV 使用与预览一致的素材参考；含邻句的原稿只作参考，不能整段覆盖当前句。当前模型入口已移除 DiariZen 和 VibeVoice，下面更早的接入记录按对应日期阅读。

本篇的实现细节供维护者定位代码。最新交付和未验条件看[当前状态](../PROJECT_STATE.md)，词义看[白话词表](../GLOSSARY.md)，找其他资料看[文档首页](../README.md)。

## 实现与历次调整

## 2026-10-10 环境检查与模型目录扫描不再重复

`environment.reuse_ready_probe(key, probe, is_ready)` 在本次开启期间只沿用“通过”的子进程检查结果；键由调用方给出，含 `runtime_identity(直译器)`（直译器文件与 site-packages 目录的 mtime/大小，装/升/删套件即变）、模型目录与源码目录身份、`CUDA_VISIBLE_DEVICES`。失败结果从不沿用；`reset_preflight_cache()`（环境修复、模型下载完成时调用）一并清空。使用者：`hardware.ready_torch_probe()`（识别前门槛的 torch/torchaudio 与 CUDA 检查、`asr._cuda_runtime_ready`、冻结模式 MOSS 预检共用一次）、`asr._model_runtime_probe`（遥测标 `probe_reused`）。`collect_gpu_telemetry` 的剩余显存仍每次实测，因为它决定调度。模型登记扫描用 `runtime_paths.single_scan()`：同一次扫描内路径只解析一次、模型关联记录只读一次，扫描结束即丢弃，安装/卸载/解除关联后的下一次扫描照旧看到新状态。源码模式 FireRed AED 在主进程内加载带来的约 10.5–11GB 驻留（第二次起不回落、第三次不再增加）与打包版回收实测见[本轮计划](../exec-plans/completed/2026-10-10-performance-round2.md)；可重跑的识别审计为 `twobyteasr/perf_recognition_audit.py`（`scripts/verify_perf_recognition_headed.py`）。

## 2026-10-09 识别前环境检查并行

`environment.preflight_roles` 并行运行各角色的深检查（每个是独立解释器进程并导入 torch），失败仍按请求角色顺序汇总。深检查结果只在进程内缓存，所以每次启动程序后的第一次识别都会付这段时间：暖缓存 MAIN 约 2.7–2.9s、MOSS 约 5.1–5.2s，依序 7.7–8.1s，并行 5.2–5.3s。`llm_config._read_secrets` 按 (路径, mtime_ns, size) 复用解密结果，写入时失效。155 秒片段的本机识别实测与源码模式 FireRed 主进程内存限制见[性能计划](../exec-plans/active/2026-10-09-performance-overhaul.md)。

## 2026-10-09 说话人交接先看可信字词边界

`display_timing` 政策4共用于新识别最终显示区间和已有工程显式交接修复。`cue_words` 的完整文本匹配优先于粗句段范围，且按当前工程时间映射、限定本句说话人。完整对齐后只修改内文拼写时，可分别保留未修改的首词或尾词边界；孤立局部词、MOSS均分显示估算不能充当可靠发音证据。独立时间轴的旧来源不能映射到当前钟时保守待审，不直接拿源时间比较。

可靠词证据显示已经接话时，上一句结束取“下一句显示起点”和“本句实际末词终点”的较晚者，避免截字；真实字词重叠只去掉发音结束后的阅读拖尾。明确确认的独立双人重叠证据优先保留。证据不足时仍保留重叠，不按S00/S01标签猜测谁在说话。`extend_cue_tails_by_speaker` 最多200ms的阅读延长遇任何说话人下一次开口即止，另一个人正在说话时也不增加尾巴。

用户171条结果的副本7处收口，“我会了”4850→4540ms；下一句显示4533ms，仍有7ms量化重叠，不冒称绝对零重叠。模型字证据不等于人工听审。本轮未重新识别整段、未修改识别或工程schema，详见[计划](../exec-plans/completed/2026-10-09-compact-overlap-handoffs.md)。

2026-10-08 字词与来源回执：新任务在 `attach_timeline_result` 创建独立 caption receipt，绑定冻结任务区间、片段实例、父 cue、job/revision；`stamp_result` 补齐提交身份。MOSS 句界均分字戳明确标为显示估算，独立 FireRed 声学 tokens 保留在 arbitration，自动重断句只接受可完整匹配的真字边界。旧结果恢复必须通过 recognition_result 完整封印及任务指纹校验，不按文本相似度或列表下标认领父来源。Studio AI 断句走当前 group provider，显式 JSON 契约、每批最多两次可取消请求，分别记录传输/解析/字段/应用失败，仅失败 cue 可重试；校对与断句状态分账。实际模型仍可能给出不合格建议，护栏拒绝且保留原字幕。参见 ADR0096。

## 2026-10-08 剪后 FLV 输入内容时钟

`prepare_recognition_input` 在缓存命中前通过 `timeline_media.resolve_audio_layers` 解析冻结音频图，工作线程复用 `IndexedMediaCache` 的逐源扫描/生成锁及 continuous proxy。内容域片段坐标不得直接寻址有 PTS 空洞的原 FLV。v2 缓存含实际逐源映射与代理身份、完整图/片段实例/源身份，校验 16k mono PCM16 样本数及 WAV SHA；旧 v1 留存而不复用。所有主稿/对齐/复核仍读取同一任务 WAV；最终结果仅继承冻结工程副本，时间域为工程时间。参见 ADR0095 与 active 2026-10-08-edited-flv-recognition-sync。


## 2026-10-08 当前模型可用范围

当前工坊/首页及主稿路由移除 VibeVoice 两版与 DiariZen 独立身份入口；旧下载/安装 key 在准备或落盘前明确拒绝，直接旧 Vibe worker 请求也报退役错误。speaker_strategy 仅返回所选主转写的 MOSS / native 原生标签，不再加载额外身份模型。MOSS 完整任务一次上下文与既有 FireRed/Qwen、术语/数字/人工修改保护不回退。历史工程的 Vibe/Diari 来源标签、时间与身份恢复处理继续兼容，仅是旧结果读取，不赋予模型可用性。两模型专用 runtime/权重已清理，当前其余组合保持；下方可选模型段为历史集成记录。

## 2026-10-07 R3 最终实际识别合同

同输入all_dialogue的源码/冻结MOSS冷调用1/1/1、完整223.296s上下文、8原生feature块与相同163cue正文已实际核验；缓存0/0/0，旧独立块不恢复。Diari同稿真实105区间分析影响最终141cue归属；重叠混合正文保守单来源待审，不复制给所有活动身份。Vibe实际1.5B固定版本77原生连续块/尾flush、MOSS0、133cue，家族选择、worker、缓存/报告一致。

alternate host筛选已实际执行且留存到工程诊断：B135→135，匿名UNCONFIRMED保守全保留；C131→129，另一冷原生会话与all_dialogue有文字差异，不能仅凭数量评价。Vibe tokenizer高斯声学采样不因文本temperature0而保证重复原生文字一致；旧新65块有待听审材料，未记录RNG不能唯一归因。所有真人身份/声学质量未签收。最终9组/219工程门与1323匿名cue材料见R3交付；缓存主模型0与辅助真实调用分别记录。历史过程段不代表最新验收状态。

## 2026-10-06 可选模型与证据精度

`optional_model_worker.py` 固定上游接口与断网加载；`optional_model_process.py` 沿既有可取消进程runner传完整任务PCM、冻结任务模型/术语。DiariZen v2独立全局身份分析，`optional_speaker_evidence.py` 保存区间/RTTM/重叠并保守逐段归属；没有可靠文字的活动不补词。VibeVoice两版本一次官方连续streaming_generate，配置决定帧/块/lookahead，原生文字/身份/块范围可追踪。检查点版本不共享结果身份；DiariZen缓存绑定完整PCM SHA、revision和worker输入。

`optional_timing.py` 只接受全文字词序一致的真实FireRed字边界；未对齐正文保持完整原生块和待审项，独立于字级显示护栏，不均分字戳、不以MOSS概率评分。文字所有者、精度、speaker evidence及unknown概率穿过本地仲裁写入工程。派生时间轴的owner/cache模式为`vibevoice-native-chunk-measured-words-v1`，报告明确VibeVoice文字与FireRed声学证据。机制见ADR0092；真实验证与失败范围见PROJECT_STATE/本轮计划。

Windows源码与Source7966a7bf…冻结实际223.296s输入均通过：一次连续77块（22帧、4帧lookahead、24k重采样），DiariZen完整任务105原始区间，local capacity4/global cluster limit20分别记录；原始RTTM padding越界保留并显式裁剪到任务长。12秒非连续剪辑派生输入两worker的192000样本与PCM SHA一致。7B只通过完整下载/环境和实际资源检查，BF16张量最低量超总显存，加载/推理BLOCKED。上述是工程与输入契约证明，人工身份/漏词听审未执行。

## 2026-10-06 MOSS 整段上下文

MOSS 调度以任务统一16k float32 PCM为唯一音频输入，通过完整NPY运输给一个独立worker；时间从任务0秒开始。Studio先渲染剪后音频，MOSS不重新读取未剪原媒体。旧180s/20s应用切片、并行manifest及队列预热分块路径停用；旧performance键保留兼容但无法启用旧请求。官方processor内部30s特征块与映射保留，同一次generate内Whisper编码batch2，OOM时仅允许同完整输入batch1重试一次。

`full_context`、`moss-full-context-v1`、提示版本、生成策略、实际任务PCM指纹、worker/官方实现/模型配置和运行库身份进入MOSS缓存签名；新文件名`moss-full-context-{signature}.json`不读取或覆盖旧`moss.json`与`moss_chunks`。派生主稿/可选复核/校对/断句（含子批次）/最终时间轴加入上下文契约版本，audio/VAD/FireRed/Qwen独立证据签名保持。缓存复用单独生成本轮回执：0应用请求/0worker/0生成、空PID、无新token/显存与0执行耗时；原PID、tokens、重试、耗时只留source_execution，不冒充本轮推理。完整输入、单chunk、原生标签校验后直接规范化，不走历史跨块身份合并器；已有注册主播身份与筛选策略继续，并记录raw→internal映射及各阶段分布。

生成依据实际展开input_tokens、text_config.max_position_embeddings与时长预算（24 token/s，至少2048，预留32上下文token）；无固定8192上限。EOS、token_limit、异常停止、解析不完整与VAD尾部缺口分别报告；不完整结果不作为完整MOSS缓存写入，原始输出与错误阶段保留。SDPA/eval/inference_mode，不升级环境、不回退独立音频块。进度事件记录真实阶段、耗时、最后有效活动和token；heartbeat不重置无活动超时，不显示已听秒数。

源码真实223.296s/3572736样本一次worker/generate：2990输入、3197输出、EOS、原稿到223.11s；135原段/4原生标签，三模型本地流程最终163cue。旧报告3/4局部→5全局与新4标签只是分布，不能证明真人身份准确。无逐speaker人工标注；重叠漏识别未被宣称修复。源UI正常入口已验七阶段不定进度、真实工程保存重开/名字颜色/10份SRT及JSON导出。冻结核验与全部限制见[本轮计划](../exec-plans/completed/2026-10-06-moss-full-context.md)。

## 2026-10-06 任务身份、来源时间与本地确认词条

识别启动冻结job_id，新Home工程不继承同basename旧媒体/时间轴。完成页消费保存后验证的result reference，ready核对实际project_id、输入指纹、cue摘要与版本；旧/取消/重复信号不改变当前任务。完整输入SHA每job一次，cache与project身份分离；见[ADR0089](../adr/0089-recognition-job-owned-results.md)。

FireRed邻域裁切标记`bounded_search_window`，不能以平均token confidence证明端点或同时发言。来源证据仅归属同speaker，显示尾部/bridge之后检查来源已分开的交接，共用下一条已有帧边界；未验证来源重叠保留待审。每阶段保存边界及monotonic时间，不以并行batch耗时累加冒充总耗时。

Frozen confirmed别名本地落实，英文规范大小写及数字原样，独立于可选联网。文字改长不按字数扩时间；派生ID映射原昵称span并标明非独立英文声学时间。审计分扫描、命中、替换和召回缺口。请求投影保留独立证据，分组批次保护ID、speaker与强制turn切点；正常短完整片段的本地结果标`local_fast`/`mixed`，缓存不冒充AI来源。

可选检索共享45s预算含准备、队列、重试、来源核验及清理预留；超时/晚回/未收终态不标已核验。`unknown_model`是不可重试配置拒绝，本任务同snapshot后批不重复发送；改模型或明确重试建立新预算。源码/冻结正常窗口各117门及实际13s压制通过，真实cold3三本地模型57cue已进入实际Studio；当前CLI/ACP拒绝选择Grok4.7，不能算同质量优化速度，仍由[本轮计划](../exec-plans/active/2026-10-06-recognition-identity-timing-terms-performance.md)记录外部限制。

新Home只在无现有timeline snapshot时依据实际decoded audio/已知video尾建立初始时长，未知video尾保守保留container。异步waveform是向上取整的显示缓存，不扩写已保存有效时长。FireRed/Qwen隔离Python用显式`-X utf8`，不能依赖会被`-I`忽略的编码环境变量；日志与UTF8 JSON分开验证，inprocess空捕获不能作为worker日志正确证明。

## 2026-10-05 当前完成页次级对称与主体平衡

三个次级按钮统一272×50、24横距、三列864，三语外框精确稳定，窄窗单列、四操作2×2；主次64、内部块距12。summary+两folds+cards+secondary完整主体上4/下5弹性，非滚动完整主体center46%–50%；普通底空162→86减少46.91%，最大化362→261减少27.90%。本轮用户新视觉目标替代上轮仅卡centre45%–58%，不是业务门放宽；状态、原信号/菜单回调、缓存/重试/保存/导出及31记录/32cue/6采纳/error0 warning1 review10保持。audit等待仅在步骤完成后起算；前轮异常不声称已确证因果。agy审美skill未恢复，普通CLI/provider保持。见[本轮交付与实际DPI](../../releases/local-completion-symmetry-20261005/README.zh-CN.md)，下面旧版间距/布局仅是历史。


## 2026-10-05 当前完成页版式

本轮仅完成页内容组件统一：主圆角12、小圆角8；任务与输出/日志两折叠入口各占完整行、标题左/箭头右、默认收起；主次区40逻辑px留白，次按钮横距24并窄窗逐行居中。业务仍使用既有recognition_outcome和原任务数据；31记录/32字幕/6采纳/0回退、error0 warning1 review10保持，未重跑ASR/API。下面并排折叠入口描述属于上轮版式历史，本轮覆盖显示布局而不改状态、重试、缓存、保存/导出契约。agy审美skill及有效流程已移除；普通CLI/provider与历史证据保持。见[本轮交付](../../releases/local-completion-layout-20261005/README.zh-CN.md)。


2026-10-05 完成页与DeepSeek分项状态：本轮仅采用2026-10-04 23:33:59原报告（31处理记录→32字幕、6处采纳、0回退），不混用此前Grok链。`recognition_outcome`统一核心交付、质量问题、可选搜索；`domain_term_search_failed`配置事件不再污染质量error或核心失败，warning1/review10保持。history原报告只读，内存派生缓存按模型版本失效；当前工程访问失败和历史保存失败分列，恢复有typed保存/重载/SHA见证。

完成页紧凑摘要→并排任务/日志折叠→有限宽度三张等权卡（导出、Studio、完成返回）→居中次操作，窄窗换列/滚动。单素材长文件名省略且完整tooltip，多素材按报告路径绑定全部目标。返回显式主菜单，不要求SRT，待保存或恢复的Studio内容先实际保存并确认，失败常驻提示。完成页全部分支移除压制入口，Studio视频导出保持。

本地确认词库与`enable_term_search`本次选项独立，后者默认关闭且不增加持久settings字段。实际搜索能力在请求前检查；DeepSeek普通HTTP无检索执行器时unsupported，不制造31个模型失败。成功polished缓存独立于搜索；真实检索回执+HTTPS来源才计核验。`completion_retry`沿原处理ID及服务快照只重试未完成文字/搜索范围，直接进入Studio差异预览，保护手工文本和模糊投影；不重跑ASR、不自动应用。见[ADR0086](../adr/0086-recognition-outcomes-and-optional-search.md)及[本轮计划](../exec-plans/completed/2026-10-04-completion-status-search.md)。

2026-10-04 本轮原生身份（覆盖历史独立开关描述）：speaker_strategy.resolve以任务冻结models.primary_asr_backend派生MOSS/native。主页与工坊删除独立第四角色及旧两行，旧single/auto/Nemotron/ECAPA选择不控制新任务、不强换主ASR；MOSS只消费这次主转写返回，无额外调用。API/Qwen解析保留实际返回的speaker，未返回时保持合理单轨。任务新主稿cache策略primary-native-identities-v4；原ASR缓存不删除。
ProjectProfile.asr_config为实际三角色快照，角色摘要同步且手动参数差异标custom，保留方案名字。只有新project constructor运行native lane政策；原有人工合轨/改名不在load时重建。显式organize继续保存cue_origins/original_speakers，导出策略独立。真实MOSS短对话和洛克单人推理、生产合块/断句/保存/分轨导出2/1身份见本轮plan；没有声学确认真人身份声明。


2026-10-04 当前35cue续验：`mapping_is_confirmed`统一快照和存储/自动合并对旧人工记录的确认认定，显式false不提升；规范权威由TermResolver优先级结果统一投影到evidence和候选，低优先builtin小写不能覆盖人工写法，同级冲突仍拒绝。当前检索版本为glossary-context-recall-v6-canonical-authority，覆盖下方历史v5描述；仅相应文字缓存失效，ASR键保持。当前MOSS Borlin经独立证据仲裁Berlin→本地BerLIN已正确；另两处Sop/sop已送S0pp但原Grok首批超时，新selected2真实返回并采纳。全35新预览15成功/20回退与selected2成功分列，未据此升级折/So的声学结论。

完成页清空队列/启动失败同步清除旧SRT目录、目录action和i18n摘要属性，语言重绘不会恢复上次统计；工程载入异常在折叠外显示完整原因入口。audit按实际报告31处理段/35最终cue与AI/联网维度读取，不硬编码历史32/联网失败。当前根入口原生三卡/折叠/宽窄/状态/五SRT通过，终态回放而非新ASR；[交付](../../releases/local-completion-current-20261004/README.zh-CN.md)。


2026-10-04 瓦罗兰特重叠缺失追踪（仍开放）：当前原工程1599b398保全31段/32cue。原MOSS在10秒未建立第二声部独立行，12秒11.36–12.39与12.41–13.65串行；host_filter保留四标签，桌面SRT与工程一致。生产建段沿MOSS骨架逐行建立，FireRed `best_alternate_window`及`attach_qwen_review_evidence`只给既有段附着局部候选；其context中的“对/哇”没有独立speaker/时间行。原MOSS词时间为均分派生；FireRed邻域窗口clip到MOSS边界±80ms，不能仅以其交叠证明独立同时发声。见[原始阶段证据](../../tmp/valorant-overlap-20261004/raw-stage-audit-r1/raw-stage-audit.json)。

MOSS/FireRed/Qwen/Whisper/SenseVoice分别对3个原混音窗和4个SepFormer流真实推理，共35个ASR输入job；另2个MOSS声学参考拼接（文字/性别/身份提示0），合计37job。原始返回、PCM SHA、连续原音与人工拼接时间域分列。新MOSS12秒窄窗有.93秒重叠，拼接复验仍出现身份合并；5模型词面不一致，ECAPA对原8参考的短流排名不稳定，没有可靠缺失台词。见[35输入对照](../../tmp/valorant-overlap-20261004/local-window-comparison-r1.json)、[37输入及活动结论](../../tmp/valorant-overlap-20261004/overlap-final-evidence-r1.json)。

Nemotron使用固定权重f667ed73/Transformers4b28d51：已有缓存5.18.0.dev0、hub1.32、tokenizers.23.1复制任务tmp三包overlay，不安装或覆盖venv；初次5.14不兼容失败保留。正确运行消费原实际56.2133125秒音频、无补尾，5620个10ms有效帧，78流式块保持speaker_cache，末213samples未评分，socket封网0尝试。12秒channel0/1≥.5连续11.52–12.53、≥.75连续11.69–12.51，支持重叠活动。两原S03参考共同dominant channel2，但10秒该通道低；channel0又同时覆盖S01/S04参考，匿名通道不能直接绑定原Sxx、性别或文字。短“对/哇”各自只有一高活动通道，未建立可靠独立身份，均未新增cue。见[活动逐帧](../../tmp/valorant-overlap-20261004/nemotron-full-r2/activity-analysis-r1.json)、[固定运行回执](../../tmp/valorant-overlap-20261004/nemotron-full-r2/nemotron-receipt.json)、[最终限制](../../tmp/valorant-overlap-20261004/overlap-final-evidence-r1.md)。

短ID准入为glossary-context-recall-v5-short-id-evidence / correction-edits-v6-short-id-evidence：模型必须向本次已发送的已确认无歧义规范词提案，同cue有完整有界MOSS名字及两条不同邻段重复ID；So了删除了后须全句精确等于仅规范ID后的MOSS原文。普通so/中文复词负例及跨speaker保护保留，单中文折→Zhe仅review_only/.50弱召回，当前两cue依用户确认进入人工保护副本。原真实DeepSeek提案经生产API解析/最终保护离线重放通过；没有新的线上成功返回声明。版本纳入已有polished键，ASR键不失效，97项回归通过。


2026-10-04 全31条追加验证：保全31段原ASR经相同DeepSeek角色真实两次校对，外部已读公开事实通过现有load_content_context→project_context输入任务上下文，独立于provider原生搜索；native unsupported_search31保持。So→S0pp只在任务私有快照由用户确认，整句删除了单列human编辑，品牌名/队名大小写单列公开专名审阅，不改模型安全拒绝或实际用户库。5项真实AI采纳、31逐条检查与32cue派生副本分列，未做新ASR/听音/源码变更。并行审计采集的请求/答案序号按消息结构/checked IDs/SHA关联，不假设同号。见[完成计划](../exec-plans/completed/2026-10-04-valorant-all31-reverify.md)。


2026-10-04 完成页居中补充：CompletionSecondaryBar 将审核左组、当前词库/更多中组、返回右组分别托管；宽栏两侧等stretch，中组紧凑居中，宽度门槛取较大侧组保证不挤压。窄栏左/中/右分行，中组中心继续对齐中间主卡、返回右对齐；不改变信号/菜单/显隐/任务状态。实际源码/冻结/根入口宽窄中心delta0、正常/放大原生验收通过。外部选手/比赛公开核验与原任务逐条网络结果分开，本轮0ASR/AI，31条历史未核验状态保持。[本轮计划](../exec-plans/completed/2026-10-04-completion-center-webcheck.md)


2026-10-04 真实瓦罗兰特链：人工重新添加 self-canonical 大小写更新既存记录及 revision，不再被 casefold 去重忽略；自动学习/导入保持既有人为规范。157 确认映射=81 规范目标+76 别名，分类不排除选手。候选完整 Latin token 的有界近形/0音形只供模型召回；op 不得命中 Sop 内部。只有模型返回、已发送确认候选及安全证据相符才允许 ID 补丁，短 So/混合中文跨度仍拒绝；采纳记录与 HTTP 成功分列，拒绝项标待复核。规范拼写/别名/修订和角色模型影响 polished/grouped，音频/VAD/MOSS/FireRed及 primary 不受词库改写影响。旧 RunOptions 重试固定其 snapshot；Studio 当前词库文字任务另有新 job。实际31条 canonical-only/2次 DeepSeek200 得5处 BerLIN/S0pp，折/So保留，未核验原音或外部资料；见[本轮计划](../exec-plans/completed/
2026-09-28 MOSS显式身份：`apply_new_project_policy`与`candidate_snapshot`把明确MOSS与Nemotron/原生身份一样保留为待确认角色，不再按≤10次阈值自动并成单轨。此条覆盖下文旧低频默认整理策略；人工整理仍可单独执行。`speaker_source=single`保持关闭，独立任务可明确覆盖为MOSS；非MOSS主稿的显式MOSS分支不限于API。worker缺失标签明确报解析失败，数值0有效；主稿缓存依赖含`explicit-identities-v3`。`speaker_identity_stages`记录启用/选择/实际后端、job_id及解析/合并/主稿/最终字幕有界身份计数，配合既有task-input音频SHA与缓存事件。真实48秒原始13段S01=5/S02=8，源码任务最终21字幕S01=7/S02=14，工程/UI/导出保持两身份；显示名S00/S01不是身份ID。详见[验收计划](../exec-plans/completed/2026-09-28-moss-cue-edit-paging.md)、[ADR0077](../adr/0077-explicit-cue-targets-and-speaker-identities.md)。

2026-09-28 Nemotron同素材审计：保持已固定权重`f667ed73`与Transformers`4b28d51`，真实12–60秒样本中生产流式与官方流式近逐值一致，官方离线与流式活动帧分歧4.25%但19条冻结字幕归属一致；MOSS两身份与Nemotron三个活动通道有差异，**无人工标注，质量缺陷仍开放**。不能从接口通过/显示名/轨道数推断准确率。worker回执增加版本、输入PCM SHA/样本数、67块有效长度/形状/缓存连续性、编码器80ms与输出10ms；末尾10ms无流式特征输出显式记录，禁止套Studio帧率。归属产物按冻结文本hash独立保留。新未知身份为UNASSIGNED/待确认，不作为S00；没有换模型或调整质量阈值。详见[真实阶段证据与限制](../exec-plans/active/2026-09-28-universal-tracks-speaker-quality.md)。

2026-09-28 配置/保真：工程打开和主页恢复只读方案书签；显式应用才写设置。RunOptions 捕获设置，polish/group 各持角色快照；完整角色字段优先于全局 AI 服务，缓存带角色/说话人/规则版本。旧设置缺失角色时在加载阶段按已存服务迁移，避免默认值冒充明确选择；显式空端点保持空以便正确诊断，不自动换模型。ASR→对齐/仲裁→独立校对→editorial数字格式与重复保护→只选原文跨度的断句→清理/时间量化→最终内容与数字序列校验→工程/显式导出；新增 corrected-before-editorial/grouped-before-final-timing 阶段证据。数字偏好仅作用新识别，回执写 caption_arbitration，无 schema 迁移。详见[ADR0075](../adr/0075-task-role-snapshots-and-numeric-events.md)。

2026-09-23 发布阻断修复：ProjectProfile 的可选 `llm_config` 保存完整非密钥 polish/group 端点与 unified/use_ai_grouping。切换先验证、一次落盘，再刷新全局 runtime 与 UI；旧 model-only 方案不跨 Provider 回灌。端点发现/检测/登录/连接回调按身份与代次丢弃迟到结果。词库映射抛出真实存储错误，批量回执分别记录 added/duplicates/failed/history_saved；失败候选与显式勾选保留。见 [ADR0055](../adr/0055-release-blocker-ownership-and-resource-boundaries.md)。

2026-09-23 工坊说明层：安装健康仍由 `ModelRegistry/ModelRecord` 管理；`WorkshopModel` 保留能力与 adapter 绑定并增可选 `model_type`。纯数据 `model_task_metadata` 的 `ModelTask` 定义任务、指标、输入/处理/输出、已有文本要求、独立转写能力、对齐场景；`ModelCopy` 定义定位、适用、限制、流程说明与优势。pipeline review 角色不会把 Qwen3-ASR 变成纯文本模型。卡片和详情共同消费任务语义；纯英语模型显示有来源的英语指标，对齐固定对齐场景，缺数据隐藏空条。旧 `model_benchmarks` 数字/来源/估算及 `model_evaluation_metadata` 官方数据继续独立，不改识别管线、下载或用户 schema。

2026-09-21 日志语义：配置/环境检查不代表模型执行。通用审计阶段使用 `MODEL_STAGE_ENTERED`；非MOSS主稿使用实际backend的 `MODEL_PLANNED` 和 `MODEL_RESULT_AVAILABLE`。`asr._run_isolated_asr_worker` 仅在真实Popen成功后记录 `MODEL_STARTED`，附真实runtime、entrypoint、PID、model/backend和role；未确认加载时 `loaded=null`。缓存命中不伪报worker启动，汇总同时区分entered/started/completed。封面模块仅使用冻结帧和本地图片，不调用该管线；本轮日志回归均离线。

2026-09-20 本轮默认策略：非 MOSS 主识别统一为 `single` 编辑轨，原生接口标签只保留为证据；不隐式启动 MOSS/ECAPA。原生标签分离、ECAPA、MOSS、Filetrans 均为显式高级选项，新偏好键不恢复旧 auto 分离设置。显式分离时以完整原始任务去重发言数严格 >10 为主要候选，其余保留字幕并归一个游戏背景声组；短样本统一轨。人工主要/主播优先。整理、合并、身份删除及恢复复用最新人工文字/样式，可一步撤销。详见 [ADR0047](../adr/0047-editorial-speakers-range-and-frame-snapshots.md)。先前默认 auto/ECAPA/MOSS 策略已被本轮替代；原生标签仍不是真人身份结论。

2026-09-16最终独立包0108cca验证：原任务同路径空工程→完整1127条交接、正常编辑保存、新进程重开、实际原生播放通过；恢复副本幂等。源码真实GPU前74秒首批48.407秒显示临时证据，worker52.096秒退出，非等全部结束才显示；该探针只启动stage4，不能当整任务百分比或API重叠证明。FireRed整片batch1旧209.581→新208.084秒、结果hash完全一致；batch2 146.362秒但3窗口文本变化，默认仍1。完整外部API比较用户跳过；旧CPU/RSS测量无效。冻结stage9旧离线模拟契约不兼容仍失败，证据保留。

2026-09-16识别交付修复：可选stage6显式skipped；degraded_success与成功共用工程交接，stage11包含工程落盘。Studio热缓存以路径+文件身份校验，避免同路径后台写入后仍显示空对象。报告恢复以原工程优先，恢复副本由报告hash寻址，不覆盖后续编辑；完成页提供恢复入口。API音频转写现在拥有独立进程、有界HTTP队列与取消后的子树退出。API与独立FireRed可通过原parallel_gpu_asr开关重叠，准入观察GPU/CPU负载、显存及RAM；强制对齐与全文处理保留文字依赖。实际API重叠比较本轮按用户要求跳过，不能宣称完成性能验收。FireRed默认batch1完整覆盖80窗口；实测batch2虽快但存在文本差异，未设为默认。批次进度发布真实临时文本、稳定ID与音频范围，最终字幕仍经全流程汇合。

2026-09-15 CLI 预算收口：provider_input_budget 分开记录输入字符/UTF8、序列化大小、输入与输出 token 预留及经过 processes.canonical_subprocess_command 的实际 Windows UTF16 命令长度。Grok prompt-file、agy 单 user event stdin、Codex stdin 复用 CLIProvider 进程边界。broker 每个 CLI 请求独立适配器进程/诊断状态，Windows Job Object 绑定进程树，退出后清理短输入目录。polishing/grouping 按最终 messages/schema 装箱，整条异常仅局部回退，子批次沿原外层并发池顺序执行，共用线程安全重试池。polish-v32 / correction-edits-v3-coverage 要求完整同序 checked_ids，版本化失效旧成功缓存，不删除旧数据。成功子批次独立复用、取消后不得写入阶段或批次缓存。联网必须有完成的搜索工具结果及逐条检查ID；候选引用当前完整证据，保留全局频率而不重复抄上下文，全局合并拒绝矛盾映射。百炼由同一HTTP边界使用同host/模型的官方DashScope来源元数据，不把模型自述当检索证据。核验/校对汇总写入报告与既有 generation_metadata，完成页默认展开并提供复用成功工作的重试。真实Grok正常UI完成6批搜索与6批/96条校对，保存新进程重开通过；失败重试复用全部已成功校对，详细证据见本轮计划。

2026-09-10追加：caption_arbitration按cue中文字符做最小编辑对齐，将FireRed/Qwen双路局部支持与争议首字分开。原短同音安全规则保留、数量不自动替换；候选/时间/对齐/来源/理由经SpeechSegment进入asr_evidence。模型刷新不能覆盖studio_state.manual_caption_text。文本共识不等于声学验证，详见ADR-0023。

> 深入转写/仲裁/断句/输出时读本文。总览见根目录 `ARCHITECTURE.md`。
> 本文事实源：代码 + 2026-08 各轮工程报告（已归档于 `docs/reports/archive/`）中仍被当前测试锁定的部分。

## 运行入口与队列接口

2026-09-10人工确认修订：`select_host_speakers`的`MOSS_HOST_MIN_SPAN_RATIO`从.80改.60，只控制自动候选的全片持续跨度；日志记录`raw_moss_label`、`timeline_span_ratio`、`candidate_min_span_ratio`、`identity_confirmed=false`。人工恢复不经过跨度/段数/FireRed/host_priority/置信门或旧人数提示，不因其它未确认候选阻断已选标签。原始缓存speaker不改，独立显示编号持久化于speaker_recovery.display_labels。

**2026-09-10 候选恢复**：Stage 5 前保存完整 MOSS 原始段至任务 context，输出工程时写入既有 generation_metadata 字典。AUTO=0 保留原含义；多个持续标签需要确认，筛选结果不是真人身份结论。Studio 从报告指向的缓存核验媒体身份后可导入旧候选，人工选择仅恢复后续字幕轨道，不调用 ASR/声纹/Provider。已有 S02 文字与样式复用，仅在原始声学证据支持时缩短显示尾巴。最终时间保护还在 final_timing 缓存回调之外执行，使旧缓存命中也经过同一安全门；不改变缓存签名体系。见 [ADR0022](../adr/0022-moss-candidates-and-display-timing.md)。

**2026-09-10 Stage8/9配置所有权**：任务开始由`service.run_media_queue`解析active profile为不可变`ProviderSnapshot`并存入`RuntimeContext`。Stage8、Stage9、预检、可选二轮校验与grouped缓存消费同一指纹；不能重新读取旧flat settings或默默改走CLI。HTTP只有真实批次请求，无额外readiness请求；快照请求queue预算不消耗connect/read_idle/total预算。新grouped缓存仅收逐字符/边界验证AI结果，整阶段按signature另存，保留旧缓存。参见[ADR0021](../adr/0021-asr-provider-snapshot.md)。

```text
2ByteASR.bat / 2ByteASR.exe
  → quick_start.py                （环境探测、启动跟踪、PySide6 主窗口）
  → twobyteasr.ui.MainWindow      （PySide6；tkinter 仅作启动失败兜底弹窗）
  → twobyteasr.service.run_media_queue   ← UI 与字幕核心之间的唯一队列接口
  → moss_firered_pipeline.process_media  （11 阶段媒体流程）
```

**边界规则（不可破坏）**：`service.py` 是 UI 与字幕核心之间唯一的队列接口。未来更换界面必须继续调用服务层，
不得从 UI 直接调用模型或字幕规则。UI 只消费 `PipelineEvent` 结构化事件，不得解析控制台文字判断状态。

## 模块职责（转写/文本核心）

| 模块 | 只负责 |
|---|---|
| `twobyteasr/service.py` | 队列、取消、失败隔离、覆盖策略和结构化事件（headless 编排） |
| `twobyteasr/runtime.py` | 每批任务唯一的 `RuntimeContext`、作用域与旧变量兼容镜像 |
| `moss_firered_pipeline.py` | MOSS/FireRed/声纹组合及 11 阶段媒体流程（根目录大模块，冻结历史布局） |
| `twobyteasr/pipeline_runtime.py` | 通用并行调度、最终阶段调用顺序、事务输出与报告收尾 |
| `twobyteasr/asr.py` + `asr_schema.py` | FireRed-AED 与 Qwen3-ASR 文字证据；结果 schema 契约（见下） |
| `twobyteasr/temp_audio_storage.py` | OSS 临时音频中转（Qwen filetrans 专用）：上传/V4 预签名/删除/连通测试/>48h 清理；凭据只走 DPAPI，预签名 query 进日志必须 `?[REDACTED]` |
| `twobyteasr/correction.py` / `correction_safety.py` | 校对门面、多 ASR 共识、数字保护与编辑裁决 |
| `twobyteasr/polishing.py` | 云端受限校对（只读提示词约束：不改说话人/时间戳/词序） |
| `twobyteasr/segmentation*.py` / `grouping.py` / `cue_cleanup.py` / `text_rules.py` | 断句、对齐、孤字清理、文本规范 |
| `twobyteasr/domain_terms.py` / `glossary_*.py` | 游戏术语发现、多词库合并、学习候选（仅从稳定人工编辑学习） |
| `twobyteasr/timing.py` / `output.py` | 时间轴量化、最终校验与 SRT/TXT/分轨/复核轨输出 |
| `twobyteasr/cache.py` / `reporting.py` | 媒体身份与阶段缓存（签名含影响输出的参数）、任务报告 |
| `subtitle_core.py` | 兼容门面：共享只读常量与旧公开 API；**新算法不得放这里** |

## 性能依赖图

```text
统一 16k 音频
  ├─ MOSS（GPU，长素材最多双路分块） ─┐
  ├─ FireRedVAD（CPU，与 MOSS 并行） ─┼─ 主播主稿
  └─ FireRed-AED（GPU） ───────────────┘
          └─ Qwen3-ASR（与 FireRed 并行，VAD 短块 batch=8；API/本地 1.7B 可选）

主播主稿 → 云端模型受限校对 → 云端模型全文断句 → 本地时间轴保护 → 事务输出
```

MOSS 与 FireRed/Qwen 不全部重叠运行：四个 GPU 负载同跑虽未超 14GB 显存，但争用使墙钟时间比两组顺序更长
（结论以真实墙钟基准为准，不做纯单阶段速度优化）。

### API 主力的两种时序语义（三十六/四十轮）

- **短块通道**（openrouter_word/azure/openai/dashscope 同步协议）：FireRedVAD 先行 → 10s 短块
  （切缝不互 pad，gap>1s 不合并）并发转写，块内 verbose_json 段/字时间戳展开为行。
- **filetrans 通道**（dashscope_filetrans，四十轮）：**整段上传**用户 OSS（`asr-temp/{日期}/{uuid}`，
  无本地文件名）→ V4 预签名 URL 提交异步任务（submit≠完成，轮询到终态）→ sentences/words ms→s
  转 verbose_json 同构结构复用同一行展开（speaker_id 继承三十八轮语义）。主力缓存签名含协议
  （`vad_10s_v3`+`api_protocol`），两语义不互访缓存。
- 不变量：临时对象成功/失败/取消都删（取消先尽力 cancel 云端任务）；Qwen 只收预签名 URL，
  绝不收 OSS 凭据字段；filetrans 退出增量主力集合（与 API 短块一致，全量先 VAD）。
- **连接探测 URL 端点剥离（四十二轮）**：ASR 设置保存的"API 地址"是**完整转写端点**
  （如 `…/api/v1/audio/transcriptions`）；`llm_config.models_url()` 做 `/v1/models` 探测前
  必须先剥掉已知端点后缀（`/audio/transcriptions`、`/transcriptions`、`/transcription`、
  `/chat/completions`、`/responses`、`/embeddings`）还原挂载点，否则拼出
  `…/audio/transcriptions/v1/models` 404（用户实录 MAI"连接失败"根因；转写本身正常）。

## ASR 结果 schema 契约（P9A-R7.2 起冻结）

- 转写结果走 `asr_schema.py` 的显式 schema；FireRed 证据与 Qwen 复核各占 canonical 计数，
  不允许管道中途静默吞掉一路结果（历史 bug：frozen Qwen 在 finally 中吞结果）。
- 四个根文件 `quick_start.py` / `subtitle_core.py` / `moss_firered_pipeline.py` / `auto_asr.py`
  通过构建 ID 互相校验一致性（启动横幅形如 `2026.08.10-v7.18-asr-result-schema-v2`）。
  改任何一个文件的契约时必须同步四文件与横幅版本。
- 会话复用：同一队列内本地 ASR 模型（Qwen3-ASR）会话懒加载、跨素材复用、队列结束统一释放；单素材不保留。

## 修改边界（长期约束）

- 模型阶段只返回证据，不直接写最终字幕文件。
- 云端模型不得改动说话人、时间戳或原文字序；本地保护失败时回退 ASR 原文。
- 会改变模型输出的参数必须进入对应缓存签名。
- 新增并行必须有串行回退，并验证真实墙钟时间。
- 性能开关入 `twobyteasr_settings.json` 并写入任务报告快照。
- `RuntimeContext` 是每队列唯一事实源；`subtitle_core.py` 的 `RUNTIME_*` 同名属性仅为旧入口兼容镜像，
  新代码不得从门面复制这些可变值。

## 主稿去重与断句可用性不变量（2026-09-03 召回质量轮起）

- **同说话人重复段必须在主稿入口剥除**：`_drop_redundant_cover_segments` 的全有全无
  分块去重之后，`_strip_partial_duplicate_covers` 再按“同说话人 + 时间重叠 ≥0.25s +
  LCS≥6 连续字 + 映射时间与短段相邻（≤10s）”逐对剥掉长段被短段覆盖的字符区间；
  ≥85% 被覆盖时长段整段删除。漏剥会让下游同说话人 cue 碰撞被 `normalize_cue_times`
  推成 0.35s 阶梯串（当单实测 42.9 字/秒）。新增去重形态必须补
  `tests/test_recall_quality_round.py` 的真实形状案例。
- **断句批次上限与预算**：`GROUP_API_BATCH_MAX_CUES=10` /
  `GROUP_API_BATCH_MAX_CHARS=1800` / `GROUPING_API_TIMEOUT_SECONDS=120`。
  数字boundaries协议保留。快照默认connect10、read_idle120、total120、queue120秒，分开计算；诊断场景另设90秒取消。当前实证不能将102字批次失败归因为回显过长。
- **管线内一切 LLM 调用点必须按传输分派（2026-09-04 起）**：CLI 账号会话
  （grok_cli/antigravity_cli）及HTTP在Stage8/9统一由快照绑定`provider_for_stage` broker；HTTP适配器仍用兼容协议。其余调用点保留既有路由。现存调用点清单：polish 主体、
  全文断句、**联网全局术语表决（domain_terms）**、**断句二轮校验
  （validate_grouping_boundaries_with_llm）**。新增调用点照此分派，否则登录
  用户会在识别收尾报“缺少 API 密钥”整轮作废（t=0 预检只覆盖已分派路径）。
  UI 侧给 broker 的临时 settings 必须“live settings 拷贝 + activate_ai_service
  覆盖层”（`EndpointEditor._cli_settings/_provider_settings` 同构）——裸平铺
  dict 会让 group 编辑器回落默认 `grok_account`，模型发现拉错厂商列表。
- **断句长度的双轨制（2026-09-03 追加轮起）**：云端模型返回的 13-16 字完整成分
  语义优先、本地不硬切；本地回退路径 `FALLBACK_COMFORT_MAX_CHARS=12`——13-16 字的
  MOSS 原句走词感知 DP 重切（`comfort_max_chars` 罚项），保证单行不折行。
  prompt 目标：中位 8 字、常见 5-10、软上限 12。
- **词中切点"挪字修复"跨换气间隙也要做**：`repair_mid_word_adjacent_cues` 把
  挪切点（词整体归左或归右，不合并）与真合并解耦——前者允许 ≤
  `MID_WORD_MOVE_MAX_GAP_SECONDS`（2s）间隙，后者仍受 0.75s/5.05s 原门；
  说话人重叠锁定段不动。漏修症状=下一句首字挂在上一条末尾（"…抵抗面｜对对…"）。
- **normalize 的最短可读时长按字数放宽**：量化与碰撞推挤两处均取
  `max(0.35s, min(5s, 字数/12字每秒))`，防阶梯串兜底；改动需过
  `test_normalize_push_respects_reading_rate`。


## 术语库统一列表 / AI 联网更新 / 识别记录根（2026-09-18 IV）

- **术语库主列表**（main_ui_glossary）：builtin 参考 + learned 确认词条合并为单张 QTableView
  （术语/分类/来源/状态/操作）；同规范词去重、来源标签叠加（"已确认 / 内置参考"）；分类一律中文
  （`_REFERENCE_CATEGORY_LABELS` 映射 profile/lexicon 英文 key）。筛选=搜索+分类+状态；空态区分
  "没有符合筛选条件"与"还没有词库"。删除折叠内置参考区后，原 108（去重）/152（原始和）口径分裂已统一
  为去重词条数，并单独标注原始资料记录数。
- **隐藏参考词**：`learned_game_terms.json` `games[identity].hidden_reference_terms`（增量字段）。
  `subtitle_core.load_active_game_lexicon_names()/builtin_reference_terms_for_game()` 默认排除隐藏词
  （`include_hidden=True` 仅供管理界面浏览）——识别弱候选、计数、AI 更新（glossary_skill.diff 的
  excluded 守卫）都不再使用隐藏词，更新不会复活。
- **AI 联网更新 Skill**（glossary_skill.py + glossary_skill_ui.py，SKILL.md 在 .agents/skills/
  game-term-search，.agents 不入库）：能力探测（grok/antigravity CLI、bailian=服务端搜索；其余如实报
  unsupported_search）→ `structured_complete`（JSON Schema 契约 + enable_search/forced_search）→
  `search_evidence` 门槛（无实际检索证据整次中止）→ 差异分类（新增/别名补充/与确认纠错冲突/暂不能
  核实）→ 勾选预览 → `add_learned_mapping` 幂等入库 → `glossary-update-history.json` 会话可撤销。
  页面 AI 选择器对 settings 深拷贝做**仅本次**覆盖，绝不改全局配置/密钥。批量队列顺序执行、取消即停、
  逐游戏结果互不影响、仅自动应用默认安全项。
- **识别记录根**：`reporting.REPORT_ROOT` 默认 `%LOCALAPPDATA%/2ByteASR/reports`（跨 EXE 重建存活），
  安装树 reports 为只读 legacy 根；`load_recognition_records` 多根并集按 (stem, media.path,
  started_at) 去重——同任务多阶段报告是单文件=单记录，同媒体真识别两次（不同 started_at，旧报告按
  时间戳归档改名）保留两条。`repair_recognition_history` 从 dist-prev 旧包**复制**导入（原件保留）。
  注意 `REPORT_ROOT`/`LEARNED_TERMS_PATH` 是 import 时常量，测试须直接替换属性而非 setenv。

## 已知技术债（摘录，全表见 `docs/KNOWN_ISSUES.md`）

- `subtitle_core.py` 仍是兼容门面；阶段模块经它共享只读常量，目标是最终移除剩余 `import *`。
- `moss_firered_pipeline.py` 约 17 万字符的单文件，冻结历史布局，拆分需专门一轮。


### 2026-09-12 启动与HTTP故障收尾

`subtitle_core.run_startup_self_test`等兼容入口仍保留，具体自检函数由`startup_selftest.py`持有并通过兼容模块读取实时配置；`domain_terms`先定义纯函数再绑定旧入口，避免leaf-first导入循环。HTTP请求在response.close异常时也必须释放完成事件，清理异常不覆盖已经取得的有效正文；length截断保留原分类，交给已有分块逻辑处理。此变更不调整Recognition结果、工程或settings schema。
# 2026-09-20 时间轴输入与说话人证据

Studio 经 `capture_recognition_snapshot` → `RunOptions.recognition_snapshot_json` → 服务层 `prepare_recognition_input`，先生成整段成片音频，再启动任何识别分支。16k 单声道 WAV 保留空白、片段速率及音轨混合；锁定不参与静音。源文件 stat 和音频图参与任务缓存指纹。结果使用独立任务目录保存，迟到结果不覆盖当前编辑。默认管线不再生成 `_剪映文稿.srt` 或 TXT；工程保存成功是完成条件。

`speaker-evidence/` 保存实际请求参数、原始响应、归一化/合并、MOSS 原始、混合、对齐、校对、最终层。MAI 使用 OpenRouter verbose_json 和 Azure diarization；word speaker 是 phrase 标签继承。普通 Flash 丢弃声道伪标签；Filetrans 提交 diarization_enabled。独立请求身份隔离，可选 API 文本 + 完整 MOSS 时间轴；歧义词保留 S00，短换人回应不得被最终语气词清理吞掉。详见 [ADR0043](../adr/0043-timeline-recognition-snapshot.md)。

## 2026-09-23 方案记忆与术语证据

方案选择只记录 last_selected；识别 worker 成功启动后原子记录 last_started 非密钥快照，启动恢复优先使用该配置，端点保存失败不发布新的显示身份。Grok 等适配器的真实 search_receipt 进入术语任务；完整建库按角色目录优先，MediaWiki 保留游戏 API 前缀，逐页发布名称及准确请求 URL，HTTP 回执保存状态和正文哈希。目录核对与页面核对分开；覆盖不足、预算耗尽或来源阻断返回可续跑的部分状态。未核对版本、失败来源、缺失分类可在预览展开查看；无来源或冲突别名不默认采用。见 [ADR0056](../adr/0056-workflow-selection-and-source-evidence.md)。


本轮原生身份最终验证：正常source/最终frozen/实际root各28项，三语言custom名称与实际三角色/队列同源；真实MOSS新短对话与洛克2/1身份贯穿生产合块、断句、save-load和分轨输出。旧单人缓存不生成第二身份。最终本地daily SourceSHA deb63de…5614d3，详细证据见[本轮交付](../../releases/local-studio-workflow-20261004/README.zh-CN.md)。
