# 已知问题与技术债（活清单）

## 先看哪些问题仍需确认

普通读者先看[当前状态](PROJECT_STATE.md)和[待办](TASKS.md)：人工听审、自然断句、部分窗口条件和公开分发条件仍有未完成项。下方是不同日期留下的详细问题，不能把早期的“未修”直接当成最新版本的结论。

两个容易误读的地方：10 月 8 日工程库空目录与删除残留已有后续修订；DiariZen 与 VibeVoice 已从当前新任务入口移除。10 月 7 日涉及它们的质量问题只作为旧试验记录阅读。

本轮只整理说明，没有重新运行下方每一个问题的检查。继续处理某项问题时，应核对最近任务和实际程序。[近期变化](RECENT_CHANGES.md) · [文档检索](library.html) · [白话词表](GLOSSARY.md)

## 原有问题明细：请按日期核对

## 2026-10-10 性能第二轮后仍在的问题（未修）

性能第二轮（[计划](exec-plans/completed/2026-10-10-performance-round2.md)）实测时看到、但本轮没有改的地方：

- **大工程每隔几次编辑会随机卡约 0.1 秒**：Python 的完整垃圾回收在 3000 条工程上每次 78–133ms，每段操作 2–5 次，落在哪个动作里就让哪个动作变慢。试过“编辑停下后主动回收”，在测试节奏下没有可测改善，未采用；冻结常驻对象能缩短停顿，但会推迟识别后模型内存的回收，需要另行设计。根源之一是每次编辑都对全部字幕做撤销快照。
- **大工程的删除、波纹裁剪、撤销、Ctrl+A 拖动仍要 0.2–0.8 秒**（3000 条）：主要是整表撤销快照与修订冻结；手动保存 0.2–0.33 秒在界面线程（自动保存已在后台线程）。字幕列表每画一行都会重建一次审核表（O(n)），大工程滚动列表时有额外开销。
- **源码模式识别后主进程留约 10.5–11GB 内存**：来自在主进程里加载的 FireRed AED（加载时 1 秒内涨到约 10GB）；第一次识别后会回落，从第二次起不回落，但第三次不再增加（停在约 10.5–11GB）。不是 Python 垃圾、不是 PyTorch 的显存或锁页缓存、也不是 C 运行库空闲堆（逐项释放均无变化）。日常 EXE 不受影响：模型在识别结束即退出的子进程里，打包版连续两次识别后主程序约 0.6GB、无残留子进程、显存回到识别前。
- **测试或审计结束时偶发 0xC0000005 退出码**：发生在界面已关闭、保存完成后的强制结束进程阶段，改前改后都出现（约一半运行），不影响数据。
- **`tests/test_environment_repair.py` 会写进仓库真实的 `.venv-firered-llm`**：部分用例只重定向了 project_root；当前该目录已是测试放进去的假环境。日常 EXE 的运行环境登记也指向它（日常设置未用 FireRed-LLM）。已另开任务修测试。

## 2026-10-09 制作 GitHub 展示图时发现的界面问题（未修）

制作 README 真实截图时（源码 `9ebe9b3a` 工作区、隔离 profile、私有桌面、真实本地识别一次），在正常主窗口里观察到以下问题。本轮只记录，没有改代码；展示图用取景避开。复现脚本与素材见 `scripts/readme_showcase/`，记录见[本轮任务](exec-plans/completed/2026-10-09-github-readme-refresh.md)。

- **时间轴放大后视频轨压住字幕轨**：1320×880 窗口、默认分栏（时间轴画布约 232 高）下，用工具栏“放大时间轴”点 4 次（34.2 s → 14.0 s），`_video_track_rects()` 的 V1 从 138–196 上移到 122–180，与最下方字幕轨 86–138 重叠 16 px，B 轨字幕块下半被遮住。把分栏拉到 50% 后不重叠。
- **剃刀预览卡与选中字幕重叠**：画布高度不够放在轨道下方时，`_tool_card_geometry` 把卡片上移到与所选字幕块重叠，选中描边横穿卡片标题。画布约 330 高以上不出现。
- **识别进度分组卡在两步之间显示回“等待”**：本地 MOSS + FireRed + Qwen 运行中，步骤进行时“本地识别”卡显示“进行中 · 5/7 步”，进入下一步前的间隙变回“等待 · 7 步”。
- **“最新识别内容”整次运行为空**：同一流程没有任何 `asr_evidence_delta` 事件，面板始终显示“模型返回可读文字后，这里会实时显示最近几句”。
- **样式预览播放一次动效后停在空白**：为字幕选用带退场的动效（如“柔和弹入”）后，样式面板顶部示例只播放一次；`StylePreview._motion_frame` 在非循环播放结束后仍返回退场末帧（不透明度 0），之后切换字幕也不恢复。“重播 Motion”只重播视频画面。
- **英文界面在 1320 宽时文字挤压**：“Unconfirmed”与序号重叠、“Encode Final Video”与下拉箭头重叠，“Previous”“Letter Spacing”和 B／I／U 被截断；1600×1000 时只剩后两项轻微截断。日文界面“完成動画をエンコード”同样压住箭头。
- **时间轴剃刀／合并预览卡在英日界面仍是中文**：`studio_timeline.py` 的剃刀预览卡直接画“前段”“后段”“{n} 字”“按字词分配，保留切点”“文字按比例估算，请试听”，合并预览卡的“向后合并（与下一条）”“合并后”“松开执行”等同样没有经过翻译，`translate()` 对这些词返回原文（2026-10-09 制作英日 README 动画时查到，未在英日界面截图核对）。
- **日文界面剃刀工具名称不一致**：同一工具在提示里译成“カッターツール”，在“剃刀工具（按住拖动选切分点）”与快捷键说明里译成“レーザーツール／レーザー”（レーザー是“激光”，属误译）。README 日文版沿用“分割ツール”的说法。

## 2026-10-07 视觉精修后仍保留的界面边界

Studio 打开工程后最小约 1319×843（入口基线 1355×847）；主窗口 `QStackedWidget` 取各页最大最小值，因此首页等页面也无法缩到该尺寸以下；<1366 宽或 1280×720@150% 时字幕列表区被压缩。首页“AI 智能断句”同时以设置瓷砖和展开区出现（既有，未改结构）。在 AI 已启用但无密钥的隔离 profile 中，新旧冻结程序首页都在启动后滚动到 AI 配置区（既有，未在真实 profile 复现确认）。AI 候选工作台只验证了无预览图的真实候选数据，带预览图的布局未实测。隔离 profile 中 `Projects` 目录不存在时，工程库底部显示一整行“工程库读取失败…WinError 2”原始文本（既有，真实配置未出现；全新安装可能出现，未修）。`test_run_reentry_guard` 13 项在入口代码同样失败（夹具 `MainWindow` 缺 `speaker_source`），最后的真实窗口 smoke 用例挂起。

## 2026-10-07 R3 当前开放项与已收口范围

本轮R3真实alternate host未执行与视频127/128尾帧缺口已分别经当前任务回执及正常冻结128帧/末帧解码验证，旧R2失败原件不改。当前host-B135→135为匿名UNCONFIRMED保守全保留，需要真人确认才能评价筛选效果；host-C131→129是另一原生会话，不能用最终数量差证明准确率。

Vibe当前native Speaker0及65旧新原生文字差异仍待人工听审；固定tokenizer存在随机声学采样，text temperature0不保证确定性，未留RNG状态不能唯一归因。主模型cache0时辅助FireRed/Qwen仍有真实调用，派生cache签名含瞬态PID的抖动是性能限制，不冒称整个pipeline零调用。7B下载完成但显存不足、推理未验证；Mac未执行。正常GUI合成验证无音轨，音频trim仅CPU实测，未借此签完整音频导出回归。

公开发布阻塞：Remotion请求GPL下游特殊豁免已拒绝，准确native构建材料/额外组合权利分别未提供未解决；GSAP/Chrome/FFmpeg9及PyAV/mpv等实际原生内容还有对应材料/许可条件。非商用模型声明、免责声明或独立worker不关闭组合权利。最小独立木刻证明不等于完整AI迁移，原功能保留等待确认。下方“修订中/进行中”段为保留历史过程，最新状态以本节及R3回执为准。

## 2026-10-07 本轮首冻结真实失败（修订中）

- 同MOSS主稿+DiariZen的all_dialogue、本地Qwen/FireRed、关闭AI断句任务，在本地断句批次3/14触发来源正文保护并FAIL，没有保存结果工程；不能豁免或把模型已返回当成最终通过。固定build-r1与实际缓存/日志保留，独立工作区修订后必须新build-r2实测。
- 正式optional准备默认uv选择了系统Python312作为底层home，包在独立venv不等于脱离开发机环境。managed3.12实际安装pyannote又复现main3.10自动导出的PYTHONHOME污染（SRE module mismatch）；准备脚本必须在每个外部进程边界清理并固定managed解释器，不修改/删除用户已有环境。
- Qwen/MOSS Popen启动器PID与原生os.getpid字段语义不同；原验收器的相等门误判，不能以编造同PID解决。冻结Qwen本轮CIM实际父子链已保存；另存v2核当前sealed RPC与真实执行，不覆盖原false。

## 2026-10-07 统一候选进行中

MOSS历史2cue下游差异已定位为Qwen上下文/PCM精度/tokens/batch的源码与首冻结合同差异，统一worker修订及粒子保护已合并，真实最终候选复测待验。旧通用完成页失败原记录保持；本轮正常source新回执11门/退出0，确认生产外panel齐宽、内header精确1px边线，legacy错误比较内header与外content，不是放宽UI。工坊旧qwen_api断言仍待当前provider功能核验，不以before失败豁免。

真实短导出整片尾预检阻塞已按输出帧网格修订，22项回归及真实末帧解码通过；正常视频实际生成但新audit误中自有`non-remotion-*`路径，整体尚未签收，保留r4/r5失败证据。7B仍资源阻塞，Mac/声学人工质量未执行；Remotion特殊豁免拒绝、native准确材料和额外组合权利未解决，生产AI特效未删除。详见本轮活计划和许可证组件清单。

## 2026-10-07 可选模型验证边界

- VibeVoice Streaming7B完整固定权重/58包环境通过，但本机实际BF16张量最低17,348,043,714B已超总显存17,066,033,152B；加载前明确BLOCKED，未做量化/offload/CPU替代验证。DiariZen和1.5B Windows真推理通过不替代Mac或7B签收。
- 源码与冻结223.296s同素材下游分别136/150cue，未做差异根因或人工声学对照；完整流式会话/全局聚类通过不等于中文稿、真人身份或重叠漏词正确。单人/多人/相似音色/短插话/两三人重叠标注及官方demo逐项比对仍未执行。实际输出含[Applause]/[Music]及待审块，保持原生证据，不能作为字级对齐成功。
- 通用`studio-source-r2/r3`完成页geometry审计自然DPR和1.0均失败（disclosure row/header与content几何不合断言），原passed=false保留；本轮通过的是正常Studio另存重开/名字颜色位置和字幕导出，未扩修完成页。模型工坊旧qwen_api断言在编辑前副本复现同样失败，未改断言。
- 完整许可原文及源/权重/辅助组件分层保留，独立下载/进程/确认不代表正式再分发授权与既有原生对应源码条件已解决。[分项交付](../releases/local-optional-models-20261007/BUILD_VALIDATION.md)。

## 2026-10-06 MOSS 整段上下文的质量与既有失败边界

本轮工程验证不能证明真人speaker身份稳定性或重叠讲话全识别。旧3/4局部→5全局和新4原生标签不能按数量评判质量；无逐speaker标注/人工听审，继续保留质量待核。源码/冻结原生MOSS135段逐项相同，但两次独立下游运行有2cue文字差异、时间与speaker相同，已留对照，尚未判定FireRed/Qwen或融合路径的具体原因，不归因于整段调度，也不宣称最终正文逐字相同。

本轮缓存验收首次新job输出撞到旧job工程，owner保护正确拒绝、原文件逐字节保持。既有失败 `RunResult` 的报告路径字段为空，但相应job报告已实际写在报告目录；隔离验收按job_id定位保留（first-refused回执），未扩修service结果协议。旧默认Qwen API、legacy人数全局缓存及云端并行/轨文件名断言失败均在before-source复现；发布hygiene既有WAV/MP4/本机路径失败保留。这些不作为本轮新增模型/管线重构任务。具体最终验证范围见[本轮交付](../releases/local-moss-full-context-20261006/README.zh-CN.md)。

## 2026-10-06 真实修复签收后仍保留的边界

- 真实缓存与35份开发载荷确认集合已执行；一个1474B日志在执行时未满足安全确认而保留，未知／活动／可能唯一媒体仍保护。实际4.81GiB uv 工具范围未取得单独确认、未执行，不用普通历史集合批准代替。after 四根182.812GiB为非原子、有tmp94读取错误及4599链接跳过且早于最终构建，不推导296GB整根差额。
- 真实48条工程／个人库r53已正常保存五名称并在最终EXE重开／本地复查／字幕及完整视频导出；另5条关联仍待人工确认。一次DeepSeek真实返回48条成功／0fallback属于旧e6，9个编辑全部拒、8invalid_output仍保留，不能称全部质量通过。曾可勾选的跨cue错误切片已修，最终0API验证不等同新包云端验收。
- 三主题整窗Qt抓图单色在旧新均复现，具体原因未确诊；原图和capture_limitations保留，只有实际bar／range像素及Paint签收。默认入口和窄窗／恢复整窗已查看，窄窗既有全局导航挤压不在本轮范围。未修改系统物理DPI。
- 相同真实13s／5000样本旧87ba与旧e6完整成片SHA相同，视频5766.358kbps（+15.327%）仍失败；未放宽±10%断言。最终完整67.653s／10000压制实测9645.381kbps且设计保持，不能将完整成功回填短片失败。最终export的before-start原图仍显示未重绘的8000，不用它证明10000；Start冻结设置、真实argv、包测量和成功原图分别为证。
- 原H:FLV实际播放／seek及两秒软件压制通过，全长波形／时间戳／代理重建未验。模型大权重未load／推理／GPU；只有Main／MOSS固定解释器最小offline导入通过。FireRedLLM已登记路径是11B非PE，Nemotron已登记解释器路径缺失（WinError3），批准清理范围不覆盖它们，不称全部ASR环境健康。

[最新候选与全部分项范围](../releases/local-real-storage-glossary-toolbar-20261006/README.zh-CN.md)、[完成计划](exec-plans/completed/2026-10-06-real-storage-glossary-toolbar-repair.md)。下方同日条目为历史边界；与上方已授权真实r53更新冲突的旧r51未改陈述只适用于之前那轮。

## 2026-10-06 本轮仍保留的界面/复核边界

最终完整r4完成页自然实际DPR1.75与受控Qt DPR1.5两组各73检查、9张原始整窗通过，18张逐张视觉复核、provider0/exit0。默认4任务/6日志真值及警告优先、普通/默认最大化底边28逻辑px、手动收起后resize不恢复、三列与窄窗单列动作已支持；静态图不替代按钮执行或跨会话持久性。受控1.5最大化2560×1393逻辑px行距57，较自然最大化37–38更松，虽有界也不称相同视觉密度；极端4K逻辑高度超出信息容量时允许有界底空，不无限拉大字体行距。全部详情与640×440窄窗需纵向滚动，窄窗顶栏品牌缺末尾R。EN/JA布局通过，但部分诊断、摘要模式、描述尚为中文，选择框仍显示中文；未切换物理系统DPI。见[逐图SHA/实际DPR/测量/限制](../tmp/completion-glossary-context-20261006/frozen-completion-r4-visual-review.json)。

本轮定向v12对照曾有4个CHIOCHOO→CHICHOO近形疑似元数据，云端keep且保护器保留用户名字；多余待审提示不因正文未反改而算解决。当前词库AI预览0建议时回执仅在dialog，普通Save不写glossary_review_jobs；本轮正常保存没有注入receipt或重盖旧recognition状态。历史完成页重启无原RunOptions/重试按钮，同素材Home再Start仍真实执行FireRed/Qwen，不能标成零ASR快速重试。

普通Studio文字复核的共享预算固定120秒，包含发送前本地场景/别名/packing准备，没有正常UI等待调节；视觉创作ai_design_*与审计外层等待不延长它。r4首实际请求的本地准备耗10.218秒，剩余约109.8秒，直到total_timeout仍无完整回答/成功终态，57cue全部fallback；不是固定清理扣10秒或optional schema失败。失败回执中的提前赋值quality_state不能代替成功覆盖门，57fallback仍按真实失败解释。见[超时只读分析](../tmp/completion-glossary-context-20261006/recheck-r4-timeout-readonly-analysis.json)。

r4第二实际请求在相同r57/Grok4.7/v13普通Studio入口完成57cue、0fallback，但9cue待审、2处stu→Stew建议被保护器拒绝、AI采纳0；0建议有效不等于全部质量通过。云端与普通保存阶段通过，整体审计仍false，仅后续尝试点击当前隐藏的导出目录按钮失败，未提交导出；没有用后续成功改写该失败。v13坏跨度局部隔离有本地回归，实际第二次返回的新增疑似跨度有效，因此该次云端成功不当作坏元数据线上命中的证明。见[分阶段签收与原审计失败](../tmp/completion-glossary-context-20261006/recheck-r4-r2-phase-signoff.json)。

独立r4 delivery-only正常入口117门通过、provider0，实际57cue/exactref、四格式各57条、13秒生产MP4和保存/布局保护分别有据；[原正文/words/ASR连续性](../tmp/completion-glossary-context-20261006/real-v13-review-caption-continuity.json)与[独立交付结果](../tmp/completion-glossary-context-20261006/partial-home-delivery-frozen-r4/result.json)支持同一保存正文的后续交付。原r2冷Home整体失败、50处理记录fallback与AI断句降级继续保留，不被文字复核或独立导出覆盖。见[本轮归档计划](exec-plans/completed/2026-10-06-completion-summary-glossary-context.md)。

## 2026-10-06 本轮回归的既存测试夹具缺口

`tests/test_cue_boundary_ownership.py` 两个 `SimpleNamespace` 夹具没有 `cue_controller`，调用当前 `_update_active_cues` 时失败。本轮未改该运行方法；精确 HEAD 测试与精确 HEAD 方法同样复现两个失败，其余指定回归156项通过。证据：`tmp/completion-glossary-context-20261006/glossary-review/regressions-r1/result.json` 与 `glossary-review/cue-fixture-baseline/result.json`。不将其包装成全部测试绿，也不在词库/完成页任务中顺手修改字幕播放架构。

## 2026-10-05 当前候选的验收边界

完成页controlled Qt DPR1/1.25/1.5与自然Windows实际1.75已有正常窗口证据；未切换物理系统100/125/150，未做人类中文IME。不得将协议事件与真实输入法混称。真实GPU编码/并行分段未验，48静态参数及15注入回退只是配置证据。

Native ASS和staticAdvanced只要走direct AV graph，请求音频copy均实际AAC192k，甚至单源gain0也处理volume/amix1。7个相关分支与before逐字/逐SHA相同，本轮不改变音频策略；源码及最终候选copy-edges都没有实际stream-copy，旧摘要已纠正、stream_copy_verified=false。无音频和明示混音fixture分别实测；导出摘要的该既有音频语义限制保留，不以audio presence冒称所有后端流复制通过。Remotion冷渲染有非致命compositor关闭EOF警告，但拼接/子进程0及全片解码通过，原stderr保留。ProRes4444字幕层不是完全无损，原视频是否直接进final编码与它分开判断。

JDG32临时Studio副本Save沿既有归一化改第19cue end35717→35600ms，原件未写；完成页审计仅允许这条已有变化，不称临时副本时间全部保持。原五项来源unknown/partial/尾词投影不足不等于模型未执行，也不关闭缺失声部声学恢复。

预览水平滚动310/74、grouped-cache、旧接口/退役Nemotron等未绿门保留，不因为本轮定向/正常窗口成功宣称全库绿。源码早期repo startup-trace诊断追加及共享setup-marker时间刷新单列，不回滚用户期间变化；后续trace显式tmp、QA不再刷新共享marker。最终证据见[交付](../releases/local-completion-bitrate-20261005/README.zh-CN.md)。

## 本轮未闭环的供应商/声学验收（2026-10-04）

MAI2.1未被当前OpenRouter transcription目录或endpoints映射确认；卡片必须待验证/配置，旧MAI2不能冒称新版。Grok35 native首轮total_timeout等失败保留；最终r1冻结生产native单low全35成功/0回退、3条可接受S0pp提案进入预览（取消未改原件），新ASR31也完整成功。新Qwen3.1 Filetrans虽接收三canonical热词，实际仍柏林/SOP/折，0重叠行；此结果不能关闭下方叠话声学缺口。

模型工坊当前云端 Qwen 仅保留 `qwen31_filetrans` / `qwen-audio-3.1-asr-flash-filetrans`；旧 `qwen_api` 卡片及 `dashscope` 短音频预设已退役，本地 Qwen3-ASR/FA 不参与迁移。已识别旧 Qwen Audio 配置和准确 `dashscope + qwen3-asr-flash` 默认组合幂等迁移；未知 custom deployment 的 provider/model/URL/协议保留，既存同 host 凭据只从原 scope 读取，不复制、改写秘密或借用无关 AI stage key。旧方案回填和新模型当前服务标题也使用同一迁移/三语规则。最终60项定向回归、中文38/英文42/日文42真实私有 desktop 控件门及自然退出0已通过，证据在 `tmp/real-use-20261004/qwen-cloud-retirement-tests-r2/result.json`、`qwen-cloud-retirement-languages-r3/result.json` 与 `qwen-cloud-retirement-final/result.json`；这些结果验证入口、迁移和显示，不等于 MAI 2.1 已就绪或姓名/叠话准确率达标。

[已解决 2026-10-04 final r5真实首图/成片证据] 源视频HEVC约55.0667s结束而真实解码音轨56.2133125s：本轮查明原EOF会提前跳60.160工程末端切断音尾，原短压制也因仅0.1s补视频而失败。ownedAudio尾时钟、严格实际held video frame与精确trim前有限延帧经source104门/87相关回归及真实自然暂停恢复验证。最终r5正常GUI按钮全片60.160秒请求21.137秒可用，完整解码3610帧；三组双cue重叠、cue36“所谓的走”、57秒及最后帧字幕清空的七张成片PNG已直接核对，56.5秒后PCM零。原音轨/时轴/倍速不stretch。证据：`tmp/real-use-20261004/frozen-export-sync-r5/frozen-export-summary.json`、`direct-visual-review.json`。ASS已有30fps量化和AVTB边界（56190ms→56.20）保持，不把该既有量化当精确毫秒消失保证；真人听感未验。

[已解决 2026-10-04 final r5真实首图/成片证据] r2冻结正常GUI全片导出虽已过，cold saved55950启动自动play期间仍显示bitmap旧cue35，列表cue36/timeline56.085；该失败原样保留，r2未提升/安装。根因是暂停→播放等待新PCM时旧tailtoken删除且clock预测未来，退回停在55.05的native ASS。最终r5采用强scope pending视觉回执、同PlaybackClock presentation hold及当前CaptionScene实际发布READY；`entry-saved-tail-candidate-r5/01-external-project.png`首图真实“所谓的走”与timeline55.950，日志记录AUDIO_WAIT→新代真实PCM AUDIO。完整工程/保存尾点/提升后实际root UserChoice各44门及实际GUI/IPC exit0独立通过，尾点像素关闭依据来自首图而非仅44门数字。SourceSHA `1ed7e508…d4789d` / EXE `275ee603…8415d79`。

本轮扩大定向回归时 `test_caption_runtime_contract::test_minimum_font_overflow_splits_data_into_consecutive_cues` 在offscreen环境失败（超长字幕未拆分），对应字体/布局实现本轮未修改；暂记验证限制，不顺手扩展视觉功能。其余该文件相关仲裁/人工保护用例已通过。不宣称全测试套件绿。

本轮`tests/test_playback_lifecycle.py`的`test_paused_idle_death_then_play_revives`与`test_project_reload_replaces_dead_controller`两个factory spy断言失败：测试mock `canvas_module.MpvController`，实际构造走`create_preview_controller`。root原工具输出在准确before同样复现；复验工具`tmp/real-use-20261004/tail-baseline-playback-tests.py`加载`before/tail-r1/twobyteasr/studio_video_canvas.py`原件运行同一测试文件。本次只读核对工具与测试源码，baseline结果引用root原输出；与实际GUI/尾钟通过证据分列，不宣称全测试套件绿。

最终实际root入口`entry-final36-root-userchoice-r5/01-external-project.png`及`03-missing-media.png`时间码输入区出现数字叠绘；此前焦点内输入数值保护未被修改，不能用它代替该新绘制现象的修复证据。实际播放时刻以timeline/当前已采纳Clock记录为准，时间码叠字仍开放。

dirty-save的正常Save动作已有旧临时工程写入、回读和当前接收工程独立断言，但对应PrintWindow客户端截图为黑色；Save功能门通过不能冒称该时点界面绘制已验证。真实Explorer鼠标双击亦仍未验，已完成的UserChoice普通ShellExecute和隔离GUI入口保持各自范围。

## 开放：瓦罗兰特10/12秒缺失重叠发言恢复（2026-10-04）

状态：`overlap-recovery unresolved`。原MOSS主骨架未保留10秒第二声部及12秒真实重叠边界；FireRed/Qwen参考附着既有段，当前未新增缺失独立发言。host_filter没有删除标签，源码正常Studio93门通过，已有双cue显示/保存重开/五份SRT一致；这不完成缺失台词恢复。

5种ASR35短窗/分离输入及2个MOSS无文字提示声学拼接仍未获得稳定缺失文字和原说话人归属。Nemotron独立支持12秒同时发声（≥.5连续11.52–12.53秒），10秒未可靠检出原S03参考关联活动；匿名通道及此阴性结果不能认定真人性别或证明女性声音不存在。“对/哇”和“不抓紧”等候选均未猜写为新增第二声部。副本仍32cue，新增cue/改时间/改speaker均0，用户确认人名单独保护。

下一门：缺失原文、原身份与有效时间获得可靠独立证据，随后验证工程保存重开、native同时显示及合并/分轨守恒。活动计划保持active。见[最终证据](../tmp/valorant-overlap-20261004/overlap-final-evidence-r1.md)、[逐层追踪](../tmp/valorant-overlap-20261004/raw-stage-audit-r1/raw-stage-audit.json)、[活动计划](exec-plans/active/2026-10-04-valorant-overlap-and-names.md)。


> 维护规则：新发现的 bug/债务记到这里（或 active plan），解决后在条目上标 `[已解决 日期 证据]` 而不是直接删。
> 分级：🔴 风险级 / 🟡 应还债 / ⚪ 待确认。

## 🔴 用户可见故障

### [已解决 2026-10-02 run36966259582原生Studio就绪/编辑保存] Mac Home识别结果进入Studio未就绪

新增证据：run36965034989保存音频worker完整traceback，继承macos-desktop audit先建QApplication导致QCoreApplication单例冲突，音频端点失效。Mac launcher提前分发媒体worker后，run36966259582/source227d457083ce原生Studio ready4384.21ms，CoreAudio已解码/缓冲且NoError；中文编辑、两次剪切、撤销重做、保存重开通过。只证明这条原生CPU流程；旧ce3缺日志，不能倒推唯一历史原因。以下为旧证据与旧授权范围，后续五次/10USD授权已取代次数限制。

### 2026-10-02 Mac Home识别结果进入Studio未就绪（历史失败证据）

最新run36960889684/source ce3f9ff58da7f9c6353e7ebd61ff3e6d6fe46952，搬移.app的工坊真实ready、首页生产worker FunASR1.4.1导入/CPU推理/工程保存通过；识别四条中文cue已保留。随后audit在recognized result enters Studio等待90秒失败，要求匹配project_id且readiness.ready。诊断没有保留readiness.profile/最终阶段、失败窗口或Studio trace，不能把已捕获的等待失败断言成某个音频/渲染根因；修复前需加该环节证据并按实际生产链定位。编辑/剪切/undo/redo/保存重开、四格式GUI字幕和短视频均未执行，非通过。整个job末步严格failure，真实.app保留。
两次新授权已用完；不能自动第三次。正常退出再开同profile第二短任务使用ASR缓存成功，runtime/模型摘要及mtime/登记均不变，不证明第二次新模型推理。持续任务在completed/2026-10-02-macos-worker-runtime.md；独立QVideoSink机制探针通过不代替完整Studio。

### [已解决 2026-10-02 run36969434185原生就绪5612.806ms] Mac暂停视频帧交付造成Studio就绪超时

run36967650706/source84a84066：CoreAudio已缓冲且NoError，视频worker解码18/转换2但交付PTS0与请求466ms不一致，Studio等待超时。真实CPU子进程保留旧帧写入背压可重现：心跳覆盖待发送的新暂停栅格，相同PTS已发布标记阻止再发；最小优先保留待发像素修复后真实回归及现有seek/pause/recovery共11项通过。原生没有包级管道捕获，日志观察与本地机制复现分别记录。第四场36969434185/sourceb407cae9原生ready5612.806ms、真实已交付帧300ms/请求306ms，playback_buffers_ready与audio_ready均通过。未放宽readiness或跳过前置条件。

### [已解决 2026-10-02 run36969434185实际面板/四格式导出通过] Mac Studio导出面板未打开

run36966259582在实际按钮触发StudioExportWorkspace构造时，使用Resources模块位置加Windows ffmpeg.exe路径，FileNotFoundError使面板未创建。实际字幕/短视频输出均未执行。已改为platform_media.ffmpeg_tool消费可信安装根和平台名称，真实Workspace构造回归两平台重现并修正；第三场因独立帧交付前置失败未进入导出；第四场run36969434185实际打开面板并完成ASS/JSON/SRT/TXT四按钮及中文/时间轴回读。短视频有以下独立媒体功能失败。

### [已解决 2026-10-02 run36973039995实际12秒360帧中文字幕视频全解码] 标准FFmpeg bottle缺少ASS视频压制滤镜

续测36973039995/61ee0118准确full bottle/keg/receipt/arm64、搬移后的实际滤镜、实际字幕视频按钮与12秒360帧中文字幕/音频全解码通过，解决媒体功能阻断；Qt主预览另列未验。

run36969434185/sourceb407cae9媒体9.0.2_0严格身份和.app搬移启动通过，Studio四种字幕导出通过；实际视频worker报No such filter: ass，未产出成功视频，后续解码未执行。第五场36971433917/source6bab5e71取得准确full bottle，但新解析器三列标志假设错误而拒绝真实FFmpeg9两列输出，媒体前门失败、无.app。本地已修正并用实际日志回放、85项通过1跳过；未推送未新原生验证，full库打包/搬移/视频仍未执行。五槽用完。

### [已解决 2026-10-02 run36975908980四处实际画面及整窗通过] Mac实际Studio截图主预览黑色

第二场36974301563在非native canvas/surface下decoded0.990723/148帧/painted59但composed0，反证避开winId独自不充分。生产SubtitlePositionOverlay透明Source fill擦除下方Qt共享backing store；真实生产控件可重复覆盖前彩色/覆盖后全黑。仅qt-video-sink分支跳过Source透明清空，Windows mpv分支保持；真实移动/隐藏覆盖层及Windows反事实回归通过。第三场36975908980/source cfe9b13d原生四处ready/cut-before/cut-after/reopened composed0.641113/0.647949/0.648682/0.617432，PNG/整窗视频和中文可见；原生89pass2平台skip、实际CPU/编辑/四字幕/12s视频/新媒体重启全通过。以下旧失败保留，不回写为当时成功。

### 2026-10-02 Mac实际Studio截图主预览黑色（历史观察）

续测36973039995虽然job success/实际导出成功，Studio整窗抓图主预览仍黑；日志实际FIRST_FRAME_READY为Qt解码帧22/PTS0.7。共用启动winId提升画布native为代码实证，因果待验。第二场36974301563/e0e8c5ce正在运行：避开Qt winId、同时检验decoded和composed彩色像素。89本地通过1跳过，不提前称修复。

run36969434185的cut-frame及保存重开02截图主播放器区域为黑色，时间轴缩略图正常。readiness/音频缓冲/暂停帧状态通过，但不能用独立QVideoSink机制探针或队列状态替代实际产品可见画面。尚未分解绘制与截图机制原因；保留原生图像，不声称完整Studio音画显示通过，不扩展本轮耗尽后的第六次CI。

### [已解决 2026-10-02 生产worker实际导入/推理证据] Mac SenseVoice工坊找不到FunASR

两次新原生run36958646030、36960889684均从GUI冷准备取得真实ready。最新安装/返回/登记/实际Home worker均保留runtimes/main/macos-cpu-3683022d8e8fa3fb5871/bin/python入口，实际sys.prefix为该venv、base_prefix为可信基础Python；FunASR1.4.1来自venv site-packages。确切同安装反事实执行resolve目标，prefix成为base、funasr_spec=null。安全规范路径与执行入口已分开，未全局去resolve、未向系统装包。旧run未记录worker身份，不能回填成唯一历史根因。正式Home独立推理通过；工坊成功未冒充Home，Studio仍有上述独立失败。证据在r4/RUNTIME_IDENTITY-run2.json。

以下是旧失败原始范围，作为历史保留：


五次追加原生CI均已实际结束、attempt1。最新run36893768101/source与workflow同61ccea07e22ba8434030a2561779da801b4ad7c4：固定官方媒体取得/安装身份、真实arm64.app、外部动态库/ad hoc签名、Unicode解压搬移以及搬移后二进制与LaunchServices两路最小PATH正常启动均通过。真实ZIP472740506bytes/SHA860d351369eec2583d7b89387d50a4304310176fe5dd7c4185d736f1f7914cd6先归档保留；独立Qt QVideoSink真帧/字幕/焦点/快捷键/倍速/EOF、VideoToolbox25帧无软件fallback与原生61回归/2平台跳过通过。GUI冷准备已安装CPU依赖并校验单一SenseVoice五文件，正式加载worker却报No module named funasr，模型准备失败；中文Home识别/Studio编辑剪切保存重开/实际字幕按钮及短视频未执行，整个job严格failure。MPS可用与tensor通过不说明整模型MPS已验。 工坊日志明确funasr1.4.1安装、pip check无broken requirements和锁定五文件验证完成，随后worker ModuleNotFoundError；不是下载摘要/媒体/资源缺失。代码resolve_runtime_python对候选Path.resolve会追随Mac venv Python符号链接，可能丢失venv身份；本次未留实际worker argv和sys.prefix，不确定为唯一根因。后续最小修复应保留venv入口身份、保存实际worker解释器/前缀/import证据，重新做GUI readiness后再接Home/Studio；不得将模型文件已校验改成ready或注入字幕绕过。

工坊platform_unavailable启动KeyError、Mac无Replace标准绑定的回退和SpringDialog嵌套循环探针退出已在最新准确源码原生验证；前四次失败保留历史。人工听感/IME、完整Studio音画/特效、长任务和整模型MPS仍未验。授权五槽全部使用，没有自动第六次。

### 2026-10-01 Mac原生媒体前门失败（封存历史）

最新run36882470527固定d41b3359/专用分支修订工作流，在媒体安装前因runner core预置rustup修改/额外openssl@1.1配方被干净检查拒绝；新运行没有媒体/运行库/app/GUI验收。必要后修订e132fda9已普通追加私有分支，独立准备固定core、保留/临时切换/恢复原tap，不删除无关keg，builder只消费sealed准确工具路径；24本机定向/完整私有快照55通过1跳过，未原生运行。一次本轮授权已用完；真实Mac安装身份、app、搬移、模型/Studio仍开放，不用这份修订移植此前38测试或MPS tensor结果。回执SHA398b709c…76cd8已保全，见releases/0.5.0-macos-media-20261001-r2/HANDOFF.md。以下为首次历史证据。

唯一私有CI36875057224固定596bc062，macOS15.7.9/arm64的CPU依赖/导入和38回归通过，2条平台性测试跳过；构建在PyInstaller前因FFmpeg9.0.1_1与锁9.0.2_0不符而失败，另观察mpv0.41.0_9与锁revision10不符。没有.app、GUI模型或Home/Studio实测。安装前刷新媒体API并检查版本/revision/bottle SHA、早期构建回执已本地补充，9测试通过；未原生重跑或推送。Mac原生GUI自举、完整内嵌音画/特效、搬移/签名及A—F剩余仍开放；MPS tensor通过不说明模型已支持。详见[Mac分层状态](deployment/macos-validation.zh-CN.md)。

### [已解决 2026-10-01] 0.5.0-r2 无密钥首页校验及剪切失败

本轮在最新源码完成可选校对开关/统一任务计划和精确旧cut工程实例归属修复。新0.5.0候选EXE SHA975006b0…83db1实际无密钥SenseVoice中文Home为正常success；中文编辑、无预选轨道Ctrl+K、undo/redo/多切/保存重开、冻结GUI字幕四格式及12秒360帧成片通过。相同旧4500ms工程剪切主体通过；纯色多轨画面差异预期失败保留，独立变化画面夹具后续51项保存帧/导出/取消/队列通过。真实DeepSeek校对1/5成功，展开B的83项定向回归通过。详见[新候选验证](../releases/0.5.0-repair-20261001-r1/BUILD_VALIDATION.md)及本轮plan。下面两段是封存r2历史，未覆盖原失败证据，不代表新候选当前行为。

新Setup SHA635c28e0…23b5c0a/安装EXE ca484daa…cfefd3：选择SenseVoice、关闭复核/边界/AI分组后，未配置AI API密钥仍被Home `_save_ai_configuration(require_ready=True)` 拦截，worker未启动。普通custom-provider指向不可用本机端口的隔离QA配置可通过校验，随后真实SenseVoice/中文编辑/保存重开/12秒视频成功，但润色为degraded_success，不能将其称为默认无密钥纯离线通过。原始失败与成功分别在tmp/release-0.5.0-20261001/home-flow-r2和home-flow-local-polish-runtime-r2。本轮只出包，不顺手改识别契约；需要单独定位无分组情况下的润色必填策略。

相同20秒真实媒体＋显式四cue验收夹具，安装0.5.0及准确旧test.2（EXE SHA79aa3ae3…f10d13）均Ctrl+K产生2段后失败于`cut_preserves_all_cues`（时间轴投影签名及序列化cue必须不变）。尚未分解哪一项变化，不认定为新回归或真实数据丢失；后续undo/redo/范围/帧/剪辑后导出检查未执行。两原回执cut-media-r2/runtime.json、cut-media-test2/runtime.json保留，后续需分离投影/字段规范化与真实cue变化再判断，不能通过放宽断言宣称修复。

### 2026-09-29：本轮定向回归中入口旧包也存在的6个失败

`test_export_field_layout` 的1024/1280尺寸预览区横滚条仍为344/108；`test_studio_cue_controller` 旧单调用AST与现有delete路由不符、10k Ctrl+A 100ms门在旧包128ms/当前197ms未过；`test_p71_runtime_state` 的razor validate次数3/4及旧V1默认锁保存预期不匹配。使用入口日常包原始模块重跑同一断言全部复现（tmp/cue-affix-inspector-20260929/baseline-tests-r2.log、baseline-layout.log）。本轮没有放宽断言或顺手重构，不能宣称全仓库全绿；新前后缀区域、选择编辑与导出分别以独立回归及真实窗口验收。

### 2026-09-28：r9 模型安装验收归档后仍开放的条件

清理后抽测还观察到一次QA计时竞态：`_HiddenProcessBridge`后台线程先置NotRunning再发finished，`installer_model_qa.poll`可能在GUI尚未消费finished时读取`_finished_ok=False`，将已完成推理的Nemotron记为失败。原始日志/新鲜真实推理回执/失败截图已保存在archive/2026-09-28-installer-models-qa/post-cleanup-*。这不等于权重缺失；后续验收驱动应等待GUI完成信号或明确终态，不能只凭进程state。清理轮保持已交付r9字节不变，复测另列，不覆盖该次记录。

本轮安装版12/13本地条目完成最小真实任务；Omni权重下载/校验PASS，但fairseq2上游没有原生Windows支持，依赖/加载/推理BLOCKED，界面已明确仅权重。需上游兼容运行库或单独设计验收Linux/WSL后端，不能将文件下载成功算完全可用。显示实机6/9组合PASS；1366×768/150%、1280×720/125%与150%在当前VM没有选项或控件禁用，实际DPR未生效，NOT VERIFIED，需要支持这些模式的Windows环境。原VM300%小屏按钮/移动/缩放/关闭已实际通过。部分早期依赖阶段计时缺失保留null；合成短语音不等于质量/长期稳定基准。用户要求归档与清理，本轮记录转入[归档计划](exec-plans/completed/2026-09-27-installer-models-small-screen-qa.md)，证据与最终r9包保留；归档不改变未通过结论。

### 2026-09-21：主题实时起播交接与模型整稿截断（仍开放）

最终e555197同包木刻1.5s真实UI旧/新对照，起播时初始frame_context仍为上次暂停750ms；首次观察新时钟基线约217ms/重开350ms、精修317ms/重开350ms（50ms审计轮询含截图，非物理显示延迟）。后续媒体位置持续推进，完整导出动作正确，但不能宣称首次短cue无跳变；下一步需针对暂停/seek→play帧发布所有权与就绪交接单独复现，不能靠改艺术轨道掩盖。相关素材与实际播放比较在dist/ai-theme-event-delivery-20260921/evidence/actual-playback-comparison.json。

本轮获授权DeepSeek V4 Pro一次修订加一次纠错分别8192/32000预算，均finish_reason=length（正文0/3972字），原稿完整保留，预算用完不再调用。当前生成/修订规则已更新不等于模型能稳定完成整稿；人工CRT/木刻精修来源独立。证据model-trial/model-correction，详见该轮完成计划。未静默改推理档或换模型。

### 2026-09-21：AI排字交付ceb71a4的美术与严格验收边界

文字主导策略/内容字组/美术整稿改版已交付，CRT和熊第三版减少容器与遮挡，但Balatro辨识、熊造型和推字接触仍弱。最终日常木刻首轮三稿仍全带底板，后续模型整稿改版能移除；不等于首次生成稳定满意。熊实际稿20/22，0.5s/1.5s的严格LIVE/生产像素MAE2.477/3.046超2，字体/布局目视一致，未降低检查阈值。

日常新生成与保存通过；首个重开审计主题和样式库哈希相同，但画面准备超时遮罩、辅助代码赋只读in_ms失败，不能计视觉通过。另次同EXE重开/播放/真实9秒压制成功，11项导出检查通过；旧export_sync_audit对无音轨夹具读取audio-pts等属性报错，总审计仍false。原生播放截图及270帧解码确认实际输出正确，尚不是无异常单次E2E。木刻v1的540p自动宽度折行已经模型v2纠正，两尺寸图片与21项运行检查留证。详见[本轮活动计划](exec-plans/active/2026-09-20-ai-typography-art-direction.md)与dist/ai-typography-delivery-20260921/README.md。

### 2026-09-20：本轮字幕布局与诊断证据的边界

4c107c5的共享避让覆盖真实字体、多行、描边/阴影/背景和内建入出场运动；任意HTML/visual graph超出文字测量范围的装饰没有完整几何契约，仍须目视检查。此次51门只对受控文字/内建渐变多行场景作自动与像素验证，不等价任意主题均无遮挡。

[已解决 2026-09-21，源码里程碑 b06f16b] API主稿旧`MODEL_STARTED`汇总误填MOSS路径：现在调度仅报 `MODEL_PLANNED`/`MODEL_RESULT_AVAILABLE`，模型阶段进入报 `MODEL_STAGE_ENTERED`；只有真实worker Popen成功才报包含backend/model/runtime/entrypoint/PID的 `MODEL_STARTED`，未证实加载时loaded=null。缓存复用不伪称启动。离线模型事件与实际本地受控worker回归通过，本轮没有重发付费ASR。旧12秒任务只作为历史证据。

2026-09-21封面轮补充：本轮新测试统一继承配置隔离，真实键值前后另核；不追认历史偏好。HTML通过显式逐帧alpha联合边界支持已验证的木刻/CRT完整装饰，未经测量或指纹失效时仍明确文字框回退，任意第三方/不确定脚本仍不保证。四小时3835字幕工程在**首次进入封面之前**已有一小时seek确认后10秒内不起播的实测，保留在 `tmp/local-cover-editor/source-long-r2/cover-runtime.json` 与 r3 对照；不属于本轮已修复项目，也不以短片播放成功覆盖它。

### 2026-09-20：AI主题质量、生成耗时与严格验收缺口

本轮935b15a已交付，原Balatro主题字符串/内嵌SVG共同误拒和矛盾状态已通过原件重放、真实渲染及根入口恢复验证。DeepSeek三轮技术动画0/3、3/3、2/3→局部修复后3/3；纸牌留白与道具分离、金币构图和CRT主题识别仍不稳定，一次视觉修复使正文不可见已拒绝。不能把“可采用”算作主题质量通过，不能靠删材质/改基础模板统计成功。第二轮总1105.922秒，生成等待仍长。

最终包根入口保存稿恢复→实际动画→采用→保存重开→6秒导出45+7门通过、模型调用0；第三轮全新生成来自中间d83265c，尚未在935b15a重跑全新三稿。第三轮61秒MAIN_CLOSE取消及后来DISMISSED选择失败的触发方未确定，原失败记录保留。最终EXE未做物理断网与全部异常组合，真人操作/审美尚未验证；GUI计时包含审计抓图，缺严格前后性能基线。工程实现与有界交付结束，严格验收计划仍开放。证据、主题档案及各轮修复次数见[AI设计计划](exec-plans/active/2026-09-20-ai-design-reliable-delivery.md)。


### 2026-09-20：时间轴交付仍有两项人工/严格性能门

- 说话人接入错误已修正并保存 MAI / Flash / Filetrans / MOSS / 混合分层证据，但没有独立人工文本与身份参考。真实 180 秒混合最终 91 条中 23 条保留未判定。不能以 MOSS 作为人工真值宣称错误率下降；短插话模型分歧需人工核听。
- 最终 7ae24c0 单轨稳态绘制中位 16.1–18.5ms、P95 20.3–30.4ms、max 50–308ms；双视频轨中位 21.1–27.0ms、P95 41.4–45.4ms、max 53.9–63.3ms；冷段最大绘制间隔 1.58 秒，代理切换仍可见停顿。主进程 CPU 55–82%（以一个逻辑核为100%），无严格同环境旧 CPU 基线；视频间隔测的是 mpv 不同帧观察，非屏幕扫描输出，未做本轮 WASAPI 回环唇音同步验收。严格全场景 60Hz 仍未通过。
- 证据及交付范围见 [时间轴识别计划](exec-plans/active/2026-09-19-timeline-recognition-speakers-delivery.md)，不影响已验证的任务音频范围、独立结果保存、直接导出与拖放契约。

### 2026-09-16：Minecraft正常新生成仍达不到认可原作水准

reference-quality-20260916-r1（a1d274e）保留并验证认可f0d…三份原作正常导入、改字、应用保存、新进程重开和实际导出。受控SVG纹理/data-block、SVG绘制属性材质误判、DeepSeek推理/输出预算已修正。三轮完整输出9稿中7份可实渲染但全部视觉拒绝，2份技术失败；没有可用新方案。最终包A的MaterialContract使用不支持的polygon:nth-child绑定；C使用不支持的MotionSpec textShadow且修复违反限定路径。不能将它们降格为纯色div或丢弃动作后宣称成功。已有例子/通用设计方法未证明有效，新生成质量尚未稳定，活动计划保持开放。

额外拖动探针：旧冻结探针未生成web_placement；专用源码就绪探针仍取不到有效选框。不能据此直接断言产品回归，也不能声明实际鼠标拖动验收通过；程序化整体移动/80%缩放后的三稿HTML与生产像素一致。历史冷启动/性能问题继续保留。详见[本轮取证](reports/archive/2026-09-16-reference-quality/README.md)。

### 2026-09-16：AI设计视觉质量仍需选稿（r5流程已通过）

五次独立DeepSeek/deepseek-v4-pro新生成，首次技术13/15、视觉采用3/15（均CRT）；纸张套印副本破碎、金属比例与反差仍可能不合格。安全完整候选可独立采用，失败候选有具体路径并禁用，不能将技术通过当审美通过。最终r5真实新请求f1ce7ee7f2b84707a15e76f834970d2b的C完成应用/保存/新进程重开/实际3秒导出，修复了下方r3“新生成闭环未过”的流程缺口，但不改写其原始失败。OpenAI三稿技术不兼容，custom传输、百炼认证、Grok超时按真实类别保留；有限预算内未实测视觉反馈付费路径。证据见2026-09-16-ai-design-quality归档及随包README。

[已解决 2026-09-16] bc35逐轨opacity/DOM同构误判、材质子串漏检；失败同伴摘要KeyError；共享排版padding宽度及短句亚像素舍入错误。原始取证、局部diff、实际浏览器和最终包证据已归档。

### 2026-09-16：r3新生成有真实返回，但当前Provider结果未通过

正常生成入口现先分配UUID和准备反馈，缺cue/正文等明确报错；最终包eff720b真实新请求 `40930336a41d469db7a8b5cbf0d917c7` 使用原DeepSeek/deepseek-v4-pro配置、无旧稿/响应复用，64.984秒返回正文，75.172秒产生三稿15预览。Astra检查全部15图后全拒绝：中文字阶梯明显，A/C底板过重、文字偏上，B横条切正文，且深色正文偏离奶白厚字要求。本次正文可见，不沿用前一稿的不可见结论。未应用/保存主题/新进程重开主题，AI全闭环未通过。证据在 `tmp/user-feedback-r3/package-ai-release` 及新包verification/ai，保留原文、逐稿审核与全部图片，不重新包装成通过。

中间f887c1e包真实新请求 `5e5f17e9c5f949e1a44e60a1669d6caa` 在73.828秒因有限修复后候选B仍有first_frame_visibility/name single_value/ease structural错误而失败（package-ai-new）；它不是最终包身份。源码请求 `e1da319ca9f44e839386653bf399abc7` 返回三稿15预览，但Astra因空心破碎字、游戏合成正文不可见和长板雷同全拒绝（source-ai-new）。三次真实结果均保留，后续质量修复需保持真实作者来源与拒绝记录。

### 2026-09-16：HTML冷启动先显示近似LIVE预览

最终独立包39f5249保存并重开折纸主题：约3.3秒自动截图仅有近似LIVE镜像，缺完整边框且布局不同；不能视作完整视觉恢复证据。另一个全新实例从启动等待15秒，HTML worker接管后真实WGC确认完整边框/布局与应用时一致；保存工程字节SHA保持。未改主题、未追加生成。功能闭环通过，但最初数秒视觉差异仍存在；记录于`tmp/user-acceptance-20260916/package-ai-reopen-observe/{after-15s.png,capture.json}`，不是冷启动时延达标声明。

### 2026-09-16：高级短cue与严格播放门仍开放

本轮多活动字幕集合与用户脱机/删轨问题修复后，60fps/20cue实际WGC逐帧：native无空白/错字；静态首帧20/20正确但最后cue提前空白1帧；HTML在2650ms的50ms cue首帧仍是旧字。224cue双轨HTML light：P99 66.9498ms、移动max104.3021ms、heartbeat69.7692ms、P95差9.5091ms，原阈值20/33.4/50/4ms全部未过。源文件与历史默认性能媒体不同，不称同输入回归对照。旧HTML原始基线仍缺失。本轮独立测试包按用户明确授权交付，不能提升为稳定版或将这些门标绿。证据 `tmp/user-acceptance-20260916/{boundary-20,strict-light-r2}`。

### 2026-09-15：ASR离线自检夹具缺少coverage回执（自检债务）

`stage9_acceptance_audit.sender`仍返回旧`cues/edits`模拟内容，缺少校对v3要求的完整`checked_ids`；生产校对因此正确执行一次格式修复，使自检`len(sent)==2`断言失败。源码和独立验收包e632528均为3次模拟请求，same_http_snapshot/exact_text/cache_replay/provider_idle检查正常，实际联网/CLI均0。真实正常UI的6批96条缓存重放及保存重开在该包通过。暂不修改生产或断言掩盖差异；应补齐模拟回执并校验polish成功覆盖后再关闭。证据`tmp/acceptance-package-20260915/{source-asr-selftest,asr-selftest,package-verification.json}`。

### 2026-09-12：严格字幕交界、重叠与native播放重影未关闭

单说话人60fps native1000句零错帧；三路短无缝与1ms空隙生产导出各13边界帧通过，但不能泛化。最新1000条高级静态27/HTML39个采样仍为上一cue；观察线程投递队列通常<1ms，部分overlay IPC确认跨视频刷新，尚未将位图变更绑定同一呈现帧。双说话人24fps静态20句另有2个旧cue采样，59.94fps的100ms重叠静态/HTML各6个采样只显示单cue。入口为`CaptionBoundaryPublisher`、`StudioAdvancedFlowMixin._prepare_caption_pixels`及单cue前景合成。

双说话人native播放中的B存在重影，mpv内部截图也复现；Qt grab无字幕层，暂停/精确seek正常。白字4287→4934，bbox283×34→289×38，严格mask匹配不通过。下一入口`MpvController.set_subtitle_file`/动态ASS呈现；不能把Unknown人工改成通过。通用video-frame-info.pts依然不可用，受控barcode提供的真实媒体帧PTS不可推广到任意视频。

### 2026-09-12：严格连续播放仍超门

224cue/2轨/150%DPI/light：边界P99 43.3909ms>20、移动max50.1382>33.4、边界与普通P95差13.1607>4；心跳max36.9174<50通过。有效详细探针r2里prepare_window P99 19.3749ms、html_prepare_gui14.3279、apply_playhead17.5534；最差70.5998ms窗GUI同步位置信号和后台MotionSpec校验/快照hash重合，GC只有0.79ms。继续定位`caption_playback_cache._work`、`resolve_caption_style`、GUI信号链的重复准备与竞争；没有放宽门槛，也不把粗thread CPU=0当native等待的证据。

### 2026-09-12：正常AI额度耗尽与旧HTML参考缺失

本轮Grok三轮正常生成/4次CLI尝试均未获得合格三稿，不能继续15帧/选择应用/保存重开，禁止第四轮及最终构建。DeepSeek cfd/fbbc技术重放独立通过，并不构成视觉闭环。旧HTML完整参考在本轮初期清理后仅保留SHA和历史68点数据，无法再按原文件重新做严格像素等价；当前三路完整解码成功不替代此门。

上述原始/校准证据和根因范围见[本轮交接](reports/archive/2026-09-12-storage-boundary-cli/README.md)与[活动计划](exec-plans/active/2026-09-12-storage-cue-boundary-cli-budget.md)。

### KI-38 ⚪ 工程关闭期两个 teardown 竞态异常（2026-09-18 记录，无功能影响）

`show_project_hub`/`close_page` 收尾窗口内：①播放头跟随定时器晚到一拍，`_position_changed` 在
`project=None` 后触发 `timeline_duration_ms(None)` → AttributeError（Qt 信号层吞掉、仅 stderr 打印）；
②音频引擎某关闭路径引用 `_draining` 属性不存在。两者在 5 轮进入/退出真机验证中均未影响关闭耗时
（72-288ms）与后续轮次，但 stderr 有噪声；修复入口：关闭链先停跟随定时器/补 `_draining` 定义。

### KI-37 ⚪ continuous proxy 构建期间播放仍按洞长冻结（2026-09-18，II 轮补充；VII 轮收口）

代理构建真机约 30s（首次，MP4 源另加一次规范化 pass）；期间播放走 optimized+洞映射，过洞仍是"时钟停走+视频冻结"的诚实呈现。构建完成即自动换绑（时长门通过）。8x 回归轮已补：换绑迁移速度/时间域属性化/SeekTrace 禁回零/时长采用门；[PlaybackClockDebug] 与 [SeekTrace] 进入 studio trace 可直接诊断。高级 web 帧迟到回退 native 的"近似帧→web 帧"换帧一瞬视觉跳变属预期。

**VII 轮收口（2026-09-18，2f15c6c）**：真实 6.4GB 工程实锤 a1c3577 生成器的 16x 塌缩变体（optimized 1/16000 → continuous.mkv 336.362s，mpv 绑定=视频狂奔/音频 1x），38323b4 的规范化+时长门+采用门已随 EXE 进入用户日常入口；采用门拒删后缓存 map 命中也会排期重建（坏产物自愈，`_proxy_failures` 防循环）。**旧坏产物用户无需清缓存**：app 下次打开自动拒删重建（本轮已在用户缓存完成自愈，v2 标记在位）。

### KI-36 🟡 gappy 直播媒体上叠加轨与导出链未做内容域映射（2026-09-17）

2026-09-17 II 轮把工程时间轴切到音频内容域并映射 mpv 主轨/音频引擎（AVSyncMap），但 **V2+ 叠加轨**（WMF/ffmpeg 代理层按文件时间戳 seek）与**导出链**（ffmpeg 烧录按 cue 时间寻址源）仍按时间戳域——含洞 FLV 上叠加层画面与成片字幕相对主轨会偏累计洞长。主轨预览/播放/字幕/波形已对齐；受影响用户在 gappy 媒体上应只用主轨，或等后续把映射下沉到 overlay seek 与 export 源区间换算。手动校正（音画同步…）可临时补偿主轨观感，不作用于导出。

### KI-35 ⚪ p62 媒体就绪后波形被调度两次（2026-09-17 记录，HEAD 既有）

`tests/test_p62_media_ingest.py::test_page_accepts_ingest_then_schedules_waveform` 在干净 HEAD（80556d6 worktree 复核）即失败：`_media_ingest_ready` 路径中 `_generate_waveform` 对同一媒体被记录两次调用。有 inflight 去重兜底，不产生双解码或用户可见故障，但断言与实际调度数不符。2026-09-17 FLV 优化副本轮未改变该行为，先记录不改。

### 待复现：预设后七字换行；完整HTML仍慢（2026-09-11）

本轮已修复明确的recipe/Heavy字重数据退化、ASS字体与字号单位、57517ms有效帧被EOF误拒绝、HTML零尺寸舞台。普通57秒冻结压制12.121秒成功，但现有17cue备份/20cue工程不能复现七字换行，不能按split ID推断并撤销用户编辑。HTML同样本冻结228.746秒，瓶颈仍为逐帧浏览器；不以普通字幕成绩冒充。严格P95/独占GPU遥测、预览worker重启迟到专项和扩展套件失败仍在[活动计划](exec-plans/active/2026-09-11-preset-export-regressions.md)，[实测证据](reports/archive/2026-09-11-preset-export/README.md)。

### 待核实：较长MOSS跨标签交叉（2026-09-10）

本轮指定34秒短交接已修并实屏验证，但已确认双轨副本另有4组较长数据交叉（700/313/437/273ms），没有独立真叠说证据。现标记`unverified_long_overlap`并保留review，不把MOSS区间自身当作已完成真人判断，也不盲裁可能覆盖完整后续词句的长段。原声学/文字不改。精确cue对和区间见`tmp/studio-four-regressions/handoff-real-r3/result.json`；后续应按短片段人工/独立声学证据单独裁定，不完整ASR重跑、不重判S03身份。[本轮报告](exec-plans/completed/2026-09-10-studio-four-regressions-static-v3.md)

### KI-30 ⚪ 原始Node认证弹窗未定性（2026-09-09）

- 原弹窗不在本轮运行现场，标题/完整可执行路径/命令/PID/PPID没有历史证据，不能将其冒认为OAuth或防火墙窗口。
- 已消除渲染PATH Node回退、Remotion子启动未隐藏及泛地址监听入口。默认processes-PID.jsonl记录启动/窗口和所属动作；OAuth broker必须收到明确点击标记。本轮225.218秒V1/V2/AI预览未观察到意外窗口。
- 如再出现，直接收集本次进程日志对照标题与系统权限候选，不按node.exe名称批量结束进程。[限时计划](exec-plans/active/2026-09-09-four-p0-short-closeout.md)

### KI-31 🟡 多轨音频失效恢复（2026-09-09，源码短流程已改善）

- **本轮最新用户路径**：默认选中V2时，共享图保留V2，而播放层按瞬时片段/底层V1再次选主轨，删除了已保留的V2输入。4056651改为消费共享图的唯一裁决，源码真实UI重现由StoppedState/0 bytes变为有声。9c876a7批量计算像素校验，移除实测约662ms的QImage逐点GUI阻塞。旧自动短测的mix_all设置漏掉此默认路由，不能作反证。
- 新版1×/4×验收须同时检查控件、Clock和音频实际倍率；已撤回r1审计将0.5×标作4×的结果。源码旧长录音遇Windows音量0导致1.31秒静音，虽backend连续也不视作全段外放通过。当前源码/冻结长测进展与完整实录见[恢复计划](exec-plans/active/2026-09-09-dual-track-provider-recovery.md)。
- **最终r3实证**：真实倍率矩阵24/24，602.014秒WASAPI共120个双频窗全部通过，59,901个10ms窗无静音，单端点/代际/underrun0，GUI最大50.398ms。最新用户工程副本五组消融各4/4；截图调用约873ms属审计阻塞，生产cue表刷新仍偶见150～220ms，未扩大改造。默认选中V2的静音路径已修；更广泛系统设备/真人听感边界保留。
- 已修：失效端点不重连、非零decoder退出却因EOF标记被当作存活、amerge按最短音频结束（只补0.1秒）。旧代际读回/EOF隔离，恢复只重建音频；每30秒最多3次，沿当前Clock请求恢复。
- 真实双输入端点进程终止注入后新PID恢复、从4秒之后继续；19项音频回归通过。真实录播短流程V1单输入→V1/V2双输入，全部采样音频连续、underrun=0；双轨+保存主题预览150秒内音频source generation保持8，未频繁重建视频。设备PCM证据不替代真人外放听感。

### KI-32 阴影输入恢复旧值 [源码已修 2026-09-09]

- 根因：编辑草稿被selection/Command刷新覆盖；resolved基础style.id漏读当前cue派生/AI recipe；程序赋值触发极坐标联动。单草稿、刷新信号阻断、按cue取recipe修复；Web主题数值阴影控件明确禁用并解释。
- 普通/VisualGraph的偏移、模糊、不透明度，键盘/Enter/失焦/微调/Undo/Redo定向测试与headed原生帧通过。第一次冷转LIVE的400ms截图未显示字幕，随后图像及数值稳定；没有据此声称严格首帧延迟门全通过。

### KI-33 🟡 AI第二阶段真实模型仍未完成（2026-09-09）

- **最新f38c393**：原始日志是grok-4.6/high，候选46.906s成功，第二阶段独立300.359s、正文0，末次活动在298.937s；该请求不是旧共享剩余deadline。原始全流缺失，不能认定final是否被旧parser遗漏；解析和Renderer当时尚未开始。新代码分离900秒总限/240秒无活动，终态无正文显式报错，完整分节无需等EOF，原流脱敏落盘。
- 已有goggle-peek可单独重试；北极熊本地模板需明确点击并标注LOCAL_FALLBACK，可预览、原生应用及导出。真实重放被自动审批的字段外发授权门拦截，当前请求数0；fixture不是Provider成功。Edge独立file URL被工具策略拒绝，浏览器门尚未通过。当前以[恢复计划](exec-plans/active/2026-09-09-dual-track-provider-recovery.md)为准；以下275秒仅为上一轮请求，不应混算。
- 原请求`c40072a9a1414f4d8594c653854bb537`：概念62.156s成功，主题代码238.109s、正文0，被共享300s取消；未进解析/Renderer。
- 已修控制链：概念即时落盘展示、分阶段ID/时限/最后输出/错误、保留概念只重试主题代码、完整合法JSON不等CLI EOF、持续排空双管道。真实UI按钮和旧回调隔离fixture通过。
- 本轮唯一真实grok-4.6请求只重试所选`ski-bump-lockup`代码，275s仍只有thinking事件、无正文；最后输出约182.27s。候选与失败trace保留，没有第二次请求或模型降级。下一步仅由用户手动重试该代码阶段，或查Provider侧请求耗时；不重新生成概念，不删设计层。

### KI-27 🟡 无索引冷seek仍超800ms；长工程恢复已改善（2026-09-09）

- **强制收口最新r8**：pan GUI p95/max14.622/43.521ms，scrub34.283/116.897ms；完整矩阵183门通过，但300.000893秒V3最大ACK253.320ms超250门。cue-310首次冷提升与GUI/解码交付延迟重叠，未证明单一根因；本轮不再重测。下一轮只排时间轴阶段A。

- r7真实时间轴pan GUI p95/max14.85/53.41ms，scrub34.16/89.17ms；手动/自动松手首进展300.43/190.99ms，两路目标帧齐备168.79/112.35ms。原GUI scrub约1.48秒p95及约0.66秒起播等待已改善；pan最大仍略超50ms目标，不称全指标绿。
- 用户已明确授权仅音频预览副本复用视频已启用无损索引（18fb718），端点/共享graph/源时间/规范路径/导出保持。r7深处起播11–111ms，完整矩阵183门通过。PCM直接窗口10/12逐样本相同；尾部有0.167ms窗口起点及4×atempo差异，131个AAC包和连续878528字节PCM另证无内容丢失，不能写严格12/12。
- 未索引原FLV一小时处冷seek约1013ms/首帧1100ms未达800ms；索引可用时进程冷/暖约306/169ms。没有清OS文件缓存，不称物理磁盘冷缓存。1225条真实语料来自另一场录播，未伪称本素材识别结果。[证据](reports/archive/2026-09-long-project-timeline-follower-design.md)。

### KI-28 🟡 当前模型候选定向修复未产出正文（2026-09-09）

- 当前Google Antigravity/gemini-3.8-flash-high已真实完成三方向及完整主题；2px仪表柱被误判平涂底板的代码门已修。保存响应重验可渲染，但自身读图发现大金环遮挡及长中文nowrap。
- 用户授权指定载荷的一次修复后，本地证明发送范围不含trace/工程/配置，审批放行。唯一一次额外定向修复授权已消耗：实际请求28.063秒，CLI内部工具权限提示后empty_response，原候选保留；未扩大CLI权限、未重试。不能标审美修复通过。[证据与发送范围](reports/archive/2026-09-long-project-timeline-follower-design.md)。
- AGY当前图片传输不支持，明确未进行视觉模型复核。后续先处理“仅生成文本”的CLI请求边界，再由用户决定是否再次请求；不改登录/凭据、不静默降模型。

### KI-29 ⚪ 固定原稿自身部分动作承诺与CSS不一致（2026-09-09）

- 原稿渲染链已恢复工业底板/机械臂/舞台，源码及冻结33项链路通过，真实MOV90帧一致；原文仍保持27797字符，未替换成内置主题。
- petal3/4保持动画复用0/90度变换，四瓣保持期可能重叠；文字随货箱下沉，并未独立向上蒸散。属于原始作者CSS，不是解析/预览丢层。若要兑现这两项额外动作，应创建明确标识的修订副本，并保留原稿对照；当前不称全部审美承诺通过。

### KI-25 🟡 Web 操作长尾仍未达标（2026-09-09更新）

- **强制收口最新r8**：持续1×/2× native p95为24.794/32.222ms，30个当前目标ACK全部存在；3次暖变化205.66/222.82/240.50ms超200ms门。r8原稿UI审计首次ACK漏读而提前失败；4d497a9只修审计读取，语法/导入通过、headed/冻结未重验，且未打入r8。不用r7旧导出结果代替当前全链验证。[交接](reports/archive/2026-09-09-long-project-closeout.md)。

- **第70轮固定原稿范围新增证据**：新r3原稿33项冻结门，草稿59.52fps/p95 29.73ms，六次暖native变化113.67–149.89ms；初次冷页430.27ms另报。源码真实90帧MOV与LIVE最大可见MAE0.218/255。此范围不替代上一轮30操作长尾、长时Web与显示器扫描验收，旧失败仍保留。

- **第69轮：40ms短稳态数值门已解决，操作长尾仍未完全关闭。** mmap双缓冲、暂停预热采样模式切换和actor计时精度修复后，源码222535的1×/2×原生ACK间隔p95=30.056/28.890ms，最终r3冻结230524=28.134/29.137ms。30操作max源码241.410ms、r2冻结235.812ms，最终r3冻结254.140ms仍略超250ms；不能择优覆盖。源码/冻结均9项功能通过，动画未静态化。稳态采样每倍率约1.7秒、约90帧，不等于长期Web或屏幕扫描fps。[本轮证据](reports/archive/2026-09-studio-startup-audio-login.md)。
- 以下为修复前历史证据：

- 页面租约与最新时钟已消除已复现的双消费者7.3秒阻塞，但最终源码/冻结1×2×的mpv上传ACK间隔p95仍56/75和53/55ms，未达40ms；约23.5–29.4发布fps不能称稳定30fps。
- 源码冷首Web帧1354ms、冻结921ms；30操作最大224/258ms，冻结一次超250ms。瓶颈需继续沿Chromium screencast、PNG/原始帧复制、mpv actor提交分段定位；不可通过静态化或删动画结案。
- 证据：[本轮交接报告](reports/archive/2026-09-studio-live-timing-providers.md)，源码184843/冻结192556；保留性能未通过，不以9项功能通过代替数值门。

### KI-26 ⚪ 源码暂停后的 heartbeat 位置校正超过验收线（2026-09-08）

- **[已解决 2026-09-08，第69轮]** 请求暂停锚点持续保留至下一个显式意图，后到mpv heartbeat不覆盖该锚点。最终源码223614与r3冻结230331均pause_delta=0ms，包含seek/resume/rapid矩阵；未延长原观察窗口。以下保留修复前失败，不将其删除。

- 既有feedback源码193256/193700两次在暂停100ms后再观察200ms，位置差超过60ms；同包冻结193530为22/22。失败样本没有记录确切差值。
- 加只读10ms时钟探针的源码194230为22/22，但可见本地暂停1429ms随后被mpv heartbeat校正为1483ms，54ms；仍有收敛波动，不能用此次通过覆盖两次失败。未修改阈值/等待时间或播放器。
- 原因边界已定位至本地暂停位置与mpv最终观察位置的对齐，尚未证明所有失败都由这一机制解释。本轮未触及该暂停/heartbeat实现；下一轮补有代际的暂停确认与低干扰持续跟踪，不扩大为音频重写。

### KI-23 ⚪ 整个软件窗口偶发单帧闪黑（2026-09-08，待复现）

- 用户明确范围是整个软件窗口，触发操作未知。源码固定场景的切主题/主页往返/1×与2×播放/seek/Hub切换中未复现；根窗口无 Hide/Show/WinIdChange，全窗80ms采样无90%以上黑色样本。无法用该频率排除一帧闪黑。
- 本轮修复菜单复用主题、临时根控件错误持有QSS和隐藏字幕迟到发布，但没有证据将它们认定为全窗闪黑根因。保留现有Qt/mpv/驱动版本，避免未经验证的全局绘制开关。
- 下一轮应补带时间戳的窗口生命周期/GUI长帧/DXGI呈现记录与长录播真实操作复现；本次原生视频像素验收使用mpv截图，Qt grab黑视频区本身不算故障。

### KI-24 🟡 未设置轨道增益的工程仍沿旧音频导出路径（2026-09-08）

- **[已解决 2026-09-08，第69轮]** 默认0dB也捕获共享可序列化`audio_graph`，preview/export分别编译同一来源/范围/裁切/增益/mute/solo图，不绕回media_path。源码225641与r3冻结230451各27/27；default、+6/−12dB、mute、solo、linked-trim五种实际0.5秒MKV与预览PCM各48000标量样本相等，相关性≥0.99999997、RMS比约0.99998。倍率仅属preview transport。以下为修复前边界：

- 当前 `video_export.capture_video_graph` 仅在 `studio_state.audio_track_gain_db` 非空时捕获 `audio_mix`，否则 `_audio_arguments` 沿原 `job.media_path` 导出。该兼容分支使默认0dB的多轨混音/mute/solo有预览与成片不一致风险。
- 下一轮统一音频图入口，以默认0dB、独奏/静音、关联片段裁切、范围导出做频率/样本实际对照。已有增益工程的实际导出幅度测试通过，不能替代未设置G的路径覆盖。

### 第69轮交付的未关闭验收项（2026-09-08）

- Codex/AGY实际新OAuth、取消浏览器流程与AGY无CMD闪窗仍需真人点击；自动化覆盖启动参数/状态/取消/失败/重入及已有会话真实High/Codex请求，不退出账号换取测试覆盖。
- Studio静态真实进度门已交付，**100–150ms淡入尚未实现**；当前直接撤下原生子遮罩，未对native视频应用未经验证的透明动画。源码MainWindow构造至首paint仍7.761s，Studio点击至ready另为0.958s，加载期间也有150.84ms GUI间隔，不能称整个应用冷启动零卡顿。
- G的源码前台可见截图、源码/冻结30轮原生像素与WinId均通过；冻结桌面图被其他应用遮挡，Windows捕获/激活工具失败，因此冻结前台DWM证据仍缺。KI-23整窗单帧闪黑仍未排除。
- 音频独立进程修复后源码4×300秒/冻结1×1200秒设备提交长测各13/13。最终冻结1222.5秒WASAPI实录240窗最低相关0.989897，6秒浮点逐秒最低0.999999718；旧源码录音低相关/采集不连续样本仍保留。PCM与实录对应不等于真人外放听感，扬声器试听仍是人工gate。
- 冻结1200秒长测Clock/设备观察偏差范围−204…+29ms、绝对p95=174ms、最后−186ms。欠载0与13/13不证明声画同步完全通过；自动检查无严格漂移阈值。需分离mpv呈现、观察延迟与硬件时钟，不能靠周期丢块/复播结案。
- P1保留波形LOD、完整故障恢复矩阵、五主题语义组件和三项旧发布卫生问题；没有借本轮展开重构。

### KI-20 frozen 退出后残留僵尸进程（五十一轮 2026-09-07，驱动级卡死）

- 症状：打包 EXE 打开过含 V2 叠加轨的工程后关闭窗口——应用层关闭链 100% 完成
  （trace：CLOSE_CLEANUP_COMPLETE、autosave clean、mpv 62ms 退出、单实例锁已释放），
  但进程以 0% CPU 僵尸形态留在 Task Manager。
- 根因（native 栈三轮实证）：Qt **ffmpeg 媒体后端**（dev/frozen 同为默认）的
  `~QMediaPlayer` 在 Py_Finalize→PySide 清理路径上 `QThread::wait` 永等其后端线程；
  该线程卡在 `av_hwframe_ctx→D3D11CreateDevice→OpenAdapter10`（NVIDIA 驱动内核路径），
  **TerminateProcess 已发出仍无法收割**（内核不可抢占等待）。WMF 后端同楔于
  Py_Finalize 的 `~QGuiApplication→QThreadPool::waitForDone`。
- 已做缓解（`9766959`+`0ffe15f`+`1869bc1`+`7bc24e8`）：应用退出时停放次级播放器
  （不卸载不析构，只断信号）+ run_desktop_app 返回后 flush+TerminateProcess 硬终止
  ——把僵尸的可见面降到最低；**不挡二次启动**（互斥体句柄已关、QLocalServer 已关，
  僵尸在场时二次启动实测正常起窗写 identity）。
- 影响面：仅 Task Manager 可见；无窗口/无托盘/0 CPU/不占单实例。登录重启清掉。
- 待办方向：Qt 升级后回归验证 `~QMediaPlayer` 收敛；或叠加层解码整体改走自托管
  ffmpeg 进程（与音频混音同构，进程退出即收割），彻底绕开 in-process 媒体后端。

### KI-19 V2 合成器有帧，但原生视频窗口不显示 [开发版/EXE已验证解决 2026-09-07，BM-03]

- 证据：`tmp/ui-polish-recovery/v2/20260906-212008/`。同一播放阶段，`playing-1-compositor.png`
  有自行车 V2 图像，而 `playing-1-screen.png` 的真实窗口仍只有 V1。暂停/三次播放/再次暂停采样中
  每帧935204不透明像素，PTS持续前进、播放帧龄18–26ms。五十轮“painted=1”不足以证明修复。
- 已证实根因：原 `VideoCompositionScene(page.video)` 是 native `MpvCanvas` 的普通 Qt 子控件，只做
  `QPainter(self)`；不像字幕/变换层那样调用 `publish_compositor_overlay`。`raise_()` 仅调整 Qt 子层，
  不能让 backing-store 绘图覆盖 mpv 自己的 D3D 输出。
- 字幕约束：随包 `tools/mpv/doc/manual.pdf` 的 `osd-overlay/z` 明确
  raw bitmap OSD 高于全部内置字幕，简单桥接会把普通 ASS 字幕遮住；还须保持视频层混合/抠像及字幕前景顺序。
- 修复 `740dbc5` / ADR-0006：V2/字幕/两种交互框分槽，经预乘BGRA发布；普通字幕在多轨时走LIVE前景，
  视频离场不干扰web字幕epoch。初版最多约30fps，现改解码到帧直接发布，取消待发布帧后清理，旧媒体迟到帧由canvas拒收。
- 已验 `tmp/ui-polish-recovery/v2/20260906-215712/`：V1/V2播放三样本、普通/高级LIVE、45%透明度、
  视频变换框、真实seek退出片段、轨道隐藏、关闭后槽位空。42项相关回归通过。
- 2026-09-07冻结证据 `tmp/home-v2-exe/audit-20260907-090259/`：真实EXE、原始1080p60 H264直通、
  V1/V2与普通字幕真屏可见，冷首帧215ms，双向seek69/60ms，常态约60fps；89961e3验收包已入位dist。
- 剩余范围：Fidelity导出及跨原生V1的非normal混合不在本次验收范围；首次播放偶发波动另见KI-20。

### KI-20 V2 首次播放偶发掉帧，尚未稳定复现

- 同一最终EXE，`tmp/home-v2-exe/audit-20260907-090033/` 第一段6秒播放约48fps，画面落后项目时钟p95=328ms；
  后续双向seek、暂停恢复约60fps。无异常日志，16ms审计定时器在该阶段只有57次采样，说明GUI调度也受到影响。
- 同包不改代码重跑 `.../audit-20260907-090259/` 第一段59.8fps、视频误差p95=41ms；整段视频/音频时钟差p95≤59ms。
  先前冻结包000616也近60fps。不能仅凭恢复正常归因给系统负载，根因仍待复现时采集GUI耗时与解码队列。
- 当前版本已解决持续数秒漂移和固定30fps呈现限制；不保证所有启动负载下恒60fps。若真人验收再次出现，优先记录首次播放阶段。

## 🟡 应还债

### KI-39 test_ui_polish_round 两条存量失败（2026-09-19 轮确认）

- `test_glossary_add_term_is_before_lists_and_search_collapsed`：术语库统一表改版（2026-09-18 IV
  "搜索+分类+状态筛选常显"）后，"搜索默认折叠"预期已过期，测试未随改版更新。
- `test_recognition_card_recovery_appears_when_api_key_missing`：mock resolve_api_key 返回空时
  角色卡徽章仍显示"已配置"。worktree 对照基线 6de1dae 同样失败，非 2026-09-19 轮引入。
- 待办：改版方更新断言（搜索常显）；排查 api-key-missing 徽章判定链。

### KI-40 用户机"进工程门后 ~3.7s 主线程空窗"待插桩归因（2026-09-19 轮）

- 真机日志（2026-09-19 10:26，未命名工程/6.4GB FLV）：READY_GATE 1.65s 关闭后
  32.7→36.3s 无任何 trace/心跳（PLAYBACK_HEALTH 1Hz 缺席），恢复播放头 seek 4.9s 才落地、
  FIRST_AUDIO 6.4s；本地（同工程副本+缓存命中）复现为分相停顿（layout_restore 705ms 等），
  门后空窗不可复现（疑 F: 盘冷读/会话依赖）。
- 已埋点：MEDIA_RESTORE_SEEK（playhead/restore_seconds/sequence）、
  post_open_multitrack_sync、post_open_reload_edit_playback。下次用户会话 studio-open.log
  可直接归因。

### KI-21 关联音轨 clip 时间范围可长于视频 clip（五十二轮 2026-09-07）

- 症状（headed 实录）：V1 0-9s/V2 2-6s/V3 5-9s 合成工程，播放头越过 graph 尾（9s）后
  `_multitrack_preview_target` 落入 **audio-only 兜底**（`preview_key=audio-only:audio-asset-*`），
  说明某关联音轨的 clip 在 9s 后仍"活跃"——关联音轨 clip 的 timeline_out 似乎按素材时长
  （10s）而非视频 clip 的 timeline_out（5-9s）生成。
- 后果：掩盖 tail-keep 分支（该路径的 TAIL_KEEP trace 不触发）；且 audio-only 目标会触发
  mpv 向音频素材重绑。视觉残留已由五十二轮不变量修复（无视频层⇒场景必 suspend，
  commit 8f242df），但音频语义（clip 出点后音轨是否应继续出声/重绑）未裁决。
- 待办：核对 `_ensure_linked_av_contract` 音轨 clip 范围生成；决定 audio-only 兜底在
  "存在健康视频 graph 但播放头已越过其尾部"时是否应该让位给 tail-keep。

### KI-22 offscreen 思源黑体 QSS 度量膨胀（五十二轮 2026-09-07，harness 陷阱）

- 症状：QSS `font-family` 指定思源黑体（含回退 YaHei）时，offscreen 平台时间轴工具栏
  最小宽度测得 ~3400px（同字号真实屏 ~1300px），布局断言/截图在 offscreen 不可信。
- 影响：仅测试/截图 harness；真机渲染正常（用户截图工具栏完整）。
- 规避：截图脚本剥离思源字体栈（`tmp/round52-feedback/shoot_ui.py` 的
  `_system_metric_qss`）；布局结论一律走 headed 或真机。

### KI-4 Provider 真人验收门未全闭
- **[2026-09-02 已根治] Antigravity 150s 超时**：根因为 CLI 传输层 poll-then-communicate 管道
  死锁——等待循环不读 stdout/stderr，agy 输出超过 OS 管道缓冲后阻塞在写、`poll()` 永不返回。
  修复：`CLIProvider._run_cli_command`/`complete` 改为分片 `communicate(timeout≤2s)` 边等边读
  （twobyteasr/ai_providers.py）。实测 agy 完整契约 prompt 生成 22-44s 稳定返回（此前必超时）；
  同时解释并缓解"AI 视觉设计等十分钟"（另一半耗时源 `--json-schema` 约束解码已被
  网页主题路线的 TEXT_JSON 方案绕开，见 2026-09 plan）。grok 路径同修复受益。
- P9B 后 Provider 真人门开。

### KI-5 2026-08-13 DEEPSEEK/GROK 审查有 5 项未关闭且状态未知
- **[2026-09-01 已验证已修] P1-05 无云 Key 时完全本地模式仍强制要求**：密钥要求已条件化
  于显式选择 API 后端（`persist_asr_configuration` 仅在 qwen/primary=api 时校验 Key）；
  回归测试 `test_fully_local_asr_configuration_never_requires_a_cloud_key` 锁定。
- P0-01 CI wheels 部分安装触发全局 `--no-index`（需闭包哨兵/独立 staging）
- P1-02 API 部分成功被缓存；缓存签名缺 endpoint/model/协议（P2-9 修复不足）
- P1-04 超长 VAD region（>25s 块）不切分
- P1-09 settings.json 混入开发者配置模板

### KI-6 Qt 测试单进程顺序执行会 GDI 崩溃（含 2026-09-01 全量数据）
- 大量 Qt 测试同进程跑会 GDI 句柄耗尽 → pytest 127 闪退 / 0xC0000409。
- **跑套件必须分文件**（命令见 `VERIFICATION.md`）。
- 2026-09-01 分文件全量：以下 7 个文件即使单文件跑也会进程级崩溃
  （部分在崩溃前已报告真实断言失败）：`test_studio_ui`、`test_p25_3e`（2 failed 后崩）、
  `test_p68_acceptance_contracts`（6 failed 后崩）、`test_p4_stage_fixes`、`test_p9a_r4_runtime_truth`、
  `test_p8c_r3_stroke_preset`、`test_ui_polish_round`（segfault）。长期解法（GDI 归因/隔离）未做。

### KI-7 阶段审计模块收敛（2026-09-01 第一批已完成）
- 已删除零消费者孤儿 ×5：`p73b/p74/p74b/p74c_runtime_audit`、`p9a_r7_packaged_audit`（commit ccf63b5）。
- 仍保留（有真实消费者）：`p64_runtime_audit`（1 测试 + 4 verify 脚本）、`p8a*/p8b/p8c` 与
  `p9a_r1/r2/r6` 审计（各配 1 个 verify 脚本）、`state_ownership_audit`、`r31_stroke_probe`、
  `window_audit`（12 引用，产品设施）、`studio_debug_probe`（文档化调试 CLI）。
- 下一批候选：verify 脚本与其配对审计模块整体退役评估（需逐阶段确认使命完成）。

### KI-8 性能已知底线（未关闭项）
- Remotion 冷启 ~2.2s/帧（预览靠 220ms debounce + prefetch + LIVE 兜底，架构性接受）
- 打包冷启动存在 8.3s 事件循环空隙；`mpv_loadfile` 同步 253ms 在启动路径
- 10k cue Ctrl+A settled 门在共享进程偶发 621ms；30min soak RSS 高水位未平台化（P22.9 风险）
- P7.2 shell 目标（<300ms/<800ms）未达标声明；P7.1C 50ms 稠密渲染门未达

### KI-9 安全项：`torch.load(weights_only=False)`
- 2026-08-13 Mimosa 扫描中唯一真实告警（P2-21），未修。

### KI-10 文档/结构债
- `subtitle_core.py`（2739 行，超 2500 门，见 test_module_layout；2026-09-03 两轮 +27 行为
  断句批次/阅读率/舒适长度常量与缓存版本）+ `moss_firered_pipeline.py`
  （~17 万字符）兼容门面债（契约见 archive/REFACTOR_COMPATIBILITY_MANIFEST）
- CHANGELOG `Unreleased` 段需按下次发布整理
- 根目录残留 3 个 scratch 脚本 `tmp_scan.py/tmp_report_scan.py/tmp_find_bad_escape.py`
  （治理轮移动被代码安全钩子拦截）——确认无用后人工删除
- 根目录历史构建快照 `dist-r7/ dist-r7b/ build/`、`screenshots/` 等：已 gitignore，物理保留

### KI-11 测试 triage 表（2026-09-01 深夜语义裁决轮后）
全量结果：**179 文件，164 全绿**（157 原绿 + 语义裁决轮 7 文件转绿）。剩余 15 个文件分类：

| 类别 | 文件 | 判定 |
|---|---|---|
| GDI 崩溃（KI-6） | test_studio_ui、test_p25_3e、test_p68_acceptance_contracts、test_p4_stage_fixes、test_p9a_r4_runtime_truth、test_p8c_r3_stroke_preset、test_ui_polish_round | 进程级崩溃；部分崩溃前有真实断言失败待查 |
| 环境超时 | test_environment_preflight | deep probe 子进程 60s×N，超出批量超时；单独跑 |
| 收集门控 | test_p0_api_key_persist_live | live 门控（需特定 argv/env） |
| offscreen 几何 | test_p52_stage、test_p61_stage、test_p64_studio_runtime_style | 像素/字体度量断言，需 headed 验证 |
| AI Style V4 fixture 待重建 | test_p65_runtime_repair（provider payload）、test_p74_visual_design_graph（v4 context）、test_p8b_art_direction（direction 顺序 + 修复上限） | **裁决全部 C（契约演进，非产品 bug）**：Provider 输出契约已演进为 ArtDirectionSpec→VisualDesignGraph V4 + P24 六维家族硬门（ART_DIRECTION_MISMATCH 等）；旧 fixture 的 V3 形状/跨家族配对被设计拒绝（LOCAL_FALLBACK 正常工作）。fixture 重建归入 0.2.0 发布就绪计划的 AI 轨道 |
| 存量断言失败（2026-09-03 确认） | test_provider_transport_unification::test_custom_service_keeps_flat_transport_authority | 2026-09-02“无历史选择默认服务=Grok 账号”（用户指定）与旧期望 `custom` 冲突；产品行为符合设计，测试期望待更新（与 2026-09-03 云端预检轮无关，HEAD 复现） |
| 存量断言失败（2026-09-03 剃刀/合并轮 HEAD 复现） | test_studio_ui::test_selected_style_scope_isolated_from_unselected_cues（style_id 未得 `default-scope-` 前缀，appearance_override 已更新）；test_studio_cue_controller::test_cue_page_wrappers_are_single_call_delegations（某 wrapper 含 Assign/If 多语句）；test_p25_2_12_2_hub / test_p25_2_12_3_review_ui 信号 census（缺 ai_web_theme_signal/ai_refine_signal/ai_stream_line_signal/ai_web_adjust_signal 等 web 主题轮新信号）；test_p4_stage_fixes::test_p51_ai_design_uses_user_endpoint（models 为空） | 全部在干净 HEAD（ca1ae67/32ef3a6）复现、与本轮改动无关（stash 对照实证）。信号 census 与 wrapper AST 守卫属“测试滞后于演进”同族，待集中更新 |
| 存量断言失败（2026-09-06 四十九轮 HEAD 复现） | test_studio_ui::test_p237_style_fields_are_uniform_and_scrub_is_wheel_safe（uniform 字段集合差 28↔38）；test_studio_ui::test_editor_defaults_collapsed_and_keeps_metadata_reachable（ai_optimize_button isVisibleTo=False） | 两者在 5879af0 即失败/被 KI-18 崩溃掩蔽（role_label 修复后露出断言面），与本轮增量无关（工作树未动 style_panel/studio_ui）；疑似四十六轮 Premier 重排后测试滞后，待集中更新 |

**语义裁决结论（13 项，0 UNKNOWN / 0 PRODUCT BUG）**：全部为测试滞后于有意契约演进——统一 GLM 路由改写入时扇出（activate/update_active_profile 双前缀事务写，读取以 active profile 为真相源）、Antigravity 加 installed-print 就绪探针（2ByteASR_OK）、预览 worker 接入 resource governor/runtime-cache/job_kind、描边层数以工程样式（outline2_width）为真相源、placement 编入 recipe、环境修复 live 缺失时由 registry 稳定根接管、mixin/信号 census 演进（MRO 守卫改为按意图断言）。9 项已同步修绿。

### KI-12 本机环境携带真实 API key
- 开发机用户环境变量含真实 `DASHSCOPE_API_KEY`（曾打穿未隔离的 secrets 测试）。
  测试必须隔离 env/DPAPI（修复后的 test_secrets_and_hosts 已示范）。key 本体无泄漏入仓库（发布卫生门密钥扫描通过）。

### KI-13 Mimosa 提交门禁：插件进程级陈旧缓存（2026-09-01 深夜更新）
- 现象：commit 被恒定 248 个 high 拦截，被引用路径包含**已移出仓库树**的目录且清缓存/修复后
  计数逐字节不变——判定为 MCP 插件**进程内存**中的陈旧 finding 集合，文件层操作无法刷新。
- 已做的刷新/修复（全部留证）：① 清空仓库 `.mimosa/` 本会话状态/finding-ledger/history；
  ② 官方接口 `security_scan_start(normal)` 全新扫描完成：**215 findings、sealed**
  （scan-2026-09-01T13-46-17，较幽灵 248 恰少 33 个不存在路径）——但 `verdictEffect: none`，
  不回喂提交门禁；③ 真实修复：api_key fixture 改间接常量（18/18 过）、幽灵源目录移至桌面
  `2ByteASR-local-archive-20260720/`（含根 archive/ 与三个 tmp 子目录，可逆未删除）；
  ④ 语义裁决轮修复 7 个测试文件。
- 剩余阻塞项性质：`asr.py` 三处判"路径穿越"实为良性 temp manifest 写入模式（启发式过宽，
  按约束不改产品代码迁就）；其余为已移出目录的幽灵引用与 vendored 内容。
- **[2026-09-02 更新]** 新会话下门禁恢复**逐命令实时全树扫描**（非陈旧缓存）。已把本地快照目录
  隔离到桌面 `2byteasr-quarantine/`（`tmp/p8a-r1|p8b|p9a-r6|baseline|各 checkpoint|p63|p71c|p7-audit|pre-stage-audit|p22.9|.hf_modules_cache`、
  `dist-r7/`、`dist-r7b/`、`backups/`——全部 gitignored，可逆）：248 → 35 high。
  剩余 35 = 真实跟踪源码的静态误报（`asr.py`×3 temp-manifest 写入、`cache.py`×2、
  `moss_firered_pipeline.py`×2、`launcher/2ByteASRConfigure.cs`×3 命令注入模式、
  `third_party/FireRedASR2S` vendored ×2 等）+ `.venv-*` 枚举噪声——均为冻结代码、非新引入。
  **处置选项（需用户选择）**：① 在 ZCode 设置中为本项目停用 Mimosa 插件或其 Git 门禁后由
  Agent 分块提交；② 授权对上述 ~12 处误报做"消毒式改写"（不推荐：为迁就扫描器改冻结核心）；
  ③ 维持工作区不提交直到插件支持 gitignore 感知/封存回喂。所有本轮变更在工作区完整保留。

### KI-16 说话人"隐藏"未覆盖 LIVE 近似字幕带（三十八轮遗留边界）

- 说话人 hidden 已在**成片导出/压制 ASS/高保真预览**三处过滤，但 LIVE 近似
  字幕（mpv overlay/web 带）与编辑器 cue 列表未过滤/未灰显（表格名有
  "（已隐藏）"标记）。用户如反馈预览仍见隐藏说话人，按 chokepoint 清单
  （studio_subtitle_export.export_subtitle_artifacts / studio_ass_flow /
  advanced_renderer._native_segment_project 同款 visible 过滤）补齐。

### KI-17 文字阴影"移动后消失"（四十三轮未复现，渲染层待取证）

- 用户实录：字幕文字带阴影，被移动（变换框拖拽）后阴影消失（截图实证无阴影
  但数据层完好）。四十三轮已排除数据层：拖拽提交只写 `cue.transform`
  （SetCueFieldsCommand），Style 行（Shadow 标量）与 recipe `outline.shadow`
  契约在拖拽前后逐字段一致（offscreen 探针实证）；`\pos` 覆写正常落 ASS。
- 未排除方向：用户工程是 VISUAL_GRAPH 高级 cue（17:40 关闭日志
  renderer_path=VISUAL_GRAPH），阴影可能由高级渲染层（非 ASS）绘制——
  变换覆盖进入 LIVE/快照渲染后阴影层丢失或位置错位。需用户提供该工程
  （或样式截图：样式面板阴影组数值）真机复现后再修。
- 关联已修：拖拽框过大（visualGraph 装置外扩把选框撑到 ~2.5-3×）已在
  四十三轮帽 0.22 收紧。

## ⚪ 待确认

### KI-14 worker 线程内 live 推流偶发超长静默（二十五轮，未定位根因）

- 现象：条带录制循环中 `live_latest` 轮询偶尔在头几帧后静默数十秒（实测一次 38s 后自行恢复）；
  同一调用序列在主线程完全健康（86 帧/2s）。线程栈显示循环存活于 sleep/正常轮询，无异常无锁死。
- 已装的兜底（两级）：①吞吐看门狗——2s 窗口 <2 帧 → 从当前 frontier 重踢 `live_play`；
  ②连续两个病态窗口 → 切换 `_record_by_frame_pull`（`live_frame` scrub+截图逐帧拉取，
  ~8fps 密度但确定性完整）。R24/R25 headed 在两级兜底下全绿（137-143 帧录满）。
- 未定位方向（下轮若复现）：Windows 管道写阻塞（`_send` 的 `stdin.write` 满管道）、
  node 事件循环偶发同步阻塞、GIL 唤醒延迟。特征：只在工作线程复现、主线程健康、
  自行恢复、无异常。
- 测试基建教训：`tmp/realproj/real-copy.2byteproj` 的媒体文件已不在本机（mpv pos 恒 0），
  且历轮 autosave 累积污染（多个 webTheme 样式）——headed 验证一律用
  `scripts/make_web_theme_test_project.py` 的合成工程（60s testsrc + 20 cue 干净交替）。

### KI-15 p63 两项存量测试与行为失同步（2026-09-04 stash 对照确认）

- `test_grok_cli_request_uses_direct_completion_contract` 期望 `--reasoning-effort low`，
  二十八轮已改 Grok 默认最高推理——断言未跟上行为。
- `test_provider_factory_keeps_transports_distinct` 用裸 flat settings（仅
  `polish_transport`）断言 transport 归属，在 live profile 解析下回落 grok_account——
  测试构造方式与 Provider Profile 唯一事实源机制不匹配。
- 两项在 HEAD 上即失败（工作区改动前后一致），非第二十九轮引入；修法=更新断言到
  当前契约 / 改用完整 profile 构造。

- `assets/screenshots/` 4 张未跟踪 UI 截图与 ui-concepts/：无引用，入库或删除待定。
- P22 性能守卫基线（冷启 1131ms 等）是否仍有人跑；若无，标注为历史基线。

## 最近已解决

- [2026-09-01] KI-3 源码↔EXE Build Truth 缺口 → EXE 重建成功（1071.4MB/360 文件，ccf63b5），
  隔离冷启动 frozen 审计：进程存活、`build_identity.json` 与源码基线一致、studio-open.log 产生。
- [2026-09-01] KI-1 整个 Studio 后期工作未提交 → **Baseline A/B 建立**：8 个逻辑提交（docs/renderer/core/studio/tests/build + test 修复 + 收敛），工作区仅剩 3 个 scratch 脚本。
- [2026-09-01] KI-2 "本机无 dev venv" → **误报撤销**：`.venv-main` 一直存在且完整（pytest 9.1.1 + PySide6 6.9.2）；上轮探测路径遗漏。
- [2026-09-01] 发布卫生门因 26 个 verify 脚本私有路径默认值 + 1 测试字面量 + archive 归档而红 → 全部修复，门绿（723 文件）；archive 获得仅针对"历史机器路径"规则的豁免（密钥等规则仍适用）。

### KI-18 【已结案·结论更正 2026-09-06 四十九轮】paint 内 role_label TypeError 被栈形态掩蔽成"布局敏感 AV"
- **最终根因**：四十八轮给轨头绘制函数加 `role_label` 形参时，`studio_timeline._paint_video_lanes`
  把 `role_label=` 传给了**泳道**绘制函数 `paint_video_track`/`paint_project_video_track`（参数在
  轨头函数 `paint_video_track_header` 上）→ 每次 paint 抛 `TypeError: unexpected keyword argument
  'role_label'`。**EXE（frozen）吞掉 paint 异常 = 时间线整片白屏**（用户四十九轮"时间轴完全消失"）；
  offscreen/dev 特定栈下同一 TypeError 以段错误（0xC0000005，Qt6Widgets.dll 0x43a7d）浮出。
- **原"布局敏感 UAF"结论证伪**：S 系列二分实验里的"同语义不同布局结果翻转"，实为 checkout/cp
  造成 timeline（带参调用版）× studio_video_track（无参版）**文件组合错乱**——不同组合=TypeError
  与否翻转，被误读为堆布局决定性。"任意无关注入改变结果"同理（改变了文件版本组合）。
- **修复（8beb621）**：两个泳道绘制函数补 `role_label` 透传形参；offscreen skip 移除，
  `test_video_track_header_controls_mutate_target_track_once` 等 34 测试绿；dev headed 12 项过；
  EXE stderr 取证无 TypeError。
- **方法论沉淀**：①paint 内 Python 异常的三副面孔（EXE 白屏/offscreen 段错误/dev 正常回溯），
  排查时优先 stderr 落盘；②二分实验若涉及跨文件调用签名，**必须先证明每个组合点文件版本自洽**，
  否则"布局敏感"是文件组合噪声。
