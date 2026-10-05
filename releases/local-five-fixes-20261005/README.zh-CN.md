# 兔白字幕：重叠位置、姓名、完成页、来源状态与术语校对

本轮修订初始重叠字幕的位置、说话人姓名提交、完成页版式、三路来源展示及当前词库校对写回。最后的文字／时间投影和置信度窄修后115项定向、37项交叉及18门生产建工程重放通过；源码NEW48正常61主门及3实际来源面板门通过。原五项已在下面同一**完成页／码率组合候选build-r1**完成六组正常GUI验收。旧 `tmp/five-fixes-20261005/` 的build-r4撤销最终资格，r5/r6只作中间证据，旧r7未执行；与新命名空间build-r1分开记录。组合16驱动组、独立画质/混音和材料保护及运行后BuildTruth已通过，物理DPI/IME、GPU/分段并行和实际stream-copy未签收，详见新交付说明。日常目录和根启动器未替换，不发布 Setup 或远端 Release。

## 原五项最终候选身份与签收

| 项目 | 最终值 |
|---|---|
| 版本 / channel | 0.5.0 / `local-completion-bitrate-20261005` |
| 最终 EXE 完整路径 | `C:/Users/12/Desktop/2ByteASR/tmp/completion-bitrate-20261005/build-r1/payload/2ByteASR/2ByteASR.exe` |
| 构建时间 / Git SHA / dirty | `2026-10-05T15:09:25Z` / `bd0024253b2881d3c906397224c39f92c250902c` / true |
| Source SHA256 / 产品输入数 | `9b280f95f950fcc328c2ec5d6e596a7c4ee0eb7252afbc57402e0b0415db981e` /1039 |
| EXE SHA256 / bytes | `0fc95ae2cb5d01d234d36ec71841ec5263ec2def0bae8354fdbe28270547c760` /14732886 |
| Build Truth 原文件 / 编译模块 / 构建输入 / 资源 / errors | 1022 /541 /7 /8 /0；[实际回执](../../tmp/completion-bitrate-20261005/candidate-r1/build-truth.json) |
| 保护范围 | 原49项口径为48项SHA未变、1项外部人工pending journal更新，另有早期诊断追加例外；最终新14原件加daily/root共16逐SHA保持，原49为48原样+1分类外部增量/unexplained0 |

| 原五项最终正常窗口验收 | 实际回执 | 状态 |
|---|---|---|
| 姓名、来源审核、完成页，实际 DPR1.0 | [five-ui-1](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/five-ui-1/result.json) | 67主门及3独立来源面板门通过 |
| 同流程，实际 DPR1.25 | [five-ui-1.25](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/five-ui-1.25/result.json) | 67主门及3面板门通过 |
| 同流程，实际 DPR1.5 | [five-ui-1.5](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/five-ui-1.5/result.json) | 67主门及3面板门通过 |
| 当前 GE43 正常术语预览、应用、undo、保存重开 | [ge43-retained-terms](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/ge43-retained-terms/result.json) | 30门通过；保留提案重放 |
| 人工位置、当前作用域、重开、SRT/ASS、两份生产视频 | [persisted-layout](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/layout-result.json) | 279门通过；实际DPR1.75，两视频全片解码 |
| 真实50记录经生产生成的NEW48正常审核窗口 | [recognition-new48](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/recognition-new48/result.json) | 67主门及3面板门通过，含tail范围与禁止假0 |

六组回执位于 `tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/`，[matrix.json](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/matrix.json) 核对同一包内身份、准确EXE路径及SHA、实际provider计数0、正常入口、driver与app自然exit0、gui_shutdown。分组门有重复覆盖，不相加。更新后的完整完成页另在组合候选正常入口通过JDG实际DPR1/1.25/1.5各1382门，以及洛克DPR1／自然DPR1.75各1418门；[组合结果](../../tmp/completion-bitrate-20261005/candidate-r1/result.json) 已列出的16驱动组全部通过；实际音频流复制等限制单列，不将门计数扩大为全部环境验收。组合新功能见[交付说明](../local-completion-bitrate-20261005/README.zh-CN.md)。

旧build-r4原六组正常GUI确实通过61/61/61/30/279/1288门，Build Truth为1018原文件/538模块/7构建输入/8资源、errors0；Source SHA `f77c94cd238d87fb2cc32f77482e5690a715d8db81749219d20849a3b9ad23d1`，EXE SHA `81337fe046224966ecb4a9a558e6f7763a936bb5663d9a9e87756bcaeda7a608`。这些回执保留为中间证据，覆盖范围没有包含后发现的NEW48尾部投影缺陷，不能用于最终组合候选签收。见 [build-truth-r4.json](../../tmp/five-fixes-20261005/build-truth-r4.json)、[r4布局279门](../../tmp/five-fixes-20261005/layout-candidate-r2/layout-result.json)、[r4完成页1288门](../../tmp/five-fixes-20261005/completion-candidate-100-r2/result.json)。旧build-r5不含后发现的正常窗口时间轴范围修正；旧build-r6不含最后发现的QC置信度旁路修正，其7组GUI继续仅作中间证据。

## 五项修改与根因

**1. 重叠字幕初始位置与人工位置。** 原 `subtitle_stacking`、ASS 和 snapshot 在运行期分别计算避让，人工拖动后仍可能再叠加偏移；inspector 只改 style 又会输给 cue 已有 transform，批量非位置修改也可能压平分层。现在 `subtitle_stacking.initialize_project_layout` 只在生成或显式重新排版时按真实时间重叠、出现顺序和实际字体可见边界分配位置，写入既有 `cue.transform.initial_layout`。`style_resolution.resolve_cue_visual_from_records` 统一默认/派生样式 → 已存初始布局 → 人工坐标的优先级；预览、ASS、snapshot 和生产视频消费同一锚点。新字幕把已排对象作为固定障碍，不按说话人 ID 或轨道顺序排列。显式 `rearrange_subtitles_command` 有范围并可一次撤销；旧工程载入不偷偷重排。

真实 GE 验收还发现 `studio_style_controller._apply_style` 的 `preserve_advanced` 分支跳过部分作用域隔离：24 条 S02 共用一个 Remotion style，改单 cue 的 Y 会串改其余 cue。现部分范围复制相应 style/recipe，保持其他 cue 的 rich 来源及位置；临时拖动同时更新源/时间轴 DTO，但未提交时不写权威工程。实际 native 无 recipe 的拖动异常另有一行空值 guard 修正。测量覆盖字形、换行、缩放、描边及支持的装饰范围；空间不足或缺少可靠 HTML 边界仍显示限制，不静默缩字。

**2. 姓名即时提交。** 原管理器把底部当前姓名编辑与勾选集合/批量“应用修改”相连，缺少明确的单身份提交边界。`studio_speaker_manager.SpeakerManagerDialog._commit_name` / `_finish_name_edit` 现按稳定 speaker ID 在 Enter、失焦、切行及关闭时提交一条 `SetSpeakerCommand`。当前行、正在编辑身份和 checked 集合分开；连续输入不刷新整表、不逐字堆 undo，同名不合并。空名留在原编辑器提示，IME preedit 不写入；undo/redo 同步编辑器与列表，保存重开继续显示新名称。批量颜色/样式及破坏操作原有确认保持。

**3. 完成页顶部与同列。** 原主体上下 stretch 使内容垂直居中，次级操作另设较窄固定宽组。首次修订去掉前置stretch、共列；用户后续明确要求覆盖旧较矮卡片目标，最终 `completion_widgets.CompletionContent` 按viewport约88%自然宽度、实际导航下28逻辑像素布局。`CompletionActionGrid` 三主次操作共用等宽列，列距18、排距16；中文主卡196、两fold通栏高50、次按钮52，摘要标题30／主卡标题22／正文15／次按钮16逻辑像素。短窗曾实际压成50/50/52，现由完成页本地 `CompletionSecondaryButton` sizeHint及最小高度承接i18n适配，统一同排52并让scroll承接高度；没有修改全局DPI。长英文按实际字体自然增高同排215–216，窄窗单列且正常滚动；更多文字及箭头居中。三个主操作仍是导出字幕、打开字幕工作台、完成并返回主菜单。摘要使用真实accepted数，包括0，文字检查执行与采纳数量分开显示；洛克59处理记录／62字幕／采纳1与JDG31／32／6分别读取真实报告，不硬编码JDG状态。

**4. 模型状态、独立来源和候选。** `_model_stage_summary` 原按大小写不同的模型 key 汇总，同次 FireRed/Qwen 的启动和完成被拆开。`model_execution.canonical_model_id` / `summarize_model_events` 仅归并明确别名，未知模型保持原 ID；`asr._run_isolated_asr_worker` 与 MOSS streaming worker 仅在真实 Popen 后记录 PID、入口和退出状态。结果存在不反推实际 started，历史 MOSS 没有 PID 如实保留。

`asr_source_evidence.cue_source_hypotheses`、`cue_evidence_slice.cue_evidence` 按冻结来源及当前 caption 的原词时间投影，排除融合稿、当前编辑稿、FireRed LLM 修订及邻段 context 成为独立票。`studio_qc.review_candidates` 同文合成一张候选卡但保留独立模型支持者；真实字词分歧不因相似度高而抹掉。三来源数与一张文本候选卡是不同统计。

NEW48补验发现 `project_row_observations` 将局部 `comparison_text` 与自身primary片段匹配后，错误升级成整个Current；`coverage_summary` 又仅按完整时间窗判覆盖，投影缺末词仍得到full/agree/无需复核。源时间域投影现记录独立primary全文中的唯一规范化文字匹配范围，文字范围与时间范围分开；整cue覆盖取两者共同满足的最小模型数，不创建新声学时间锚点。`studio_qc` 将可确定的Current文字范围缺口列为独立复核原因；Current保留为当前编辑候选，不能成为ASR票。

正常窗口又暴露 `_timeline_row_observations` 在 `ensure_independent_captions` 后按selected原词全部范围投影，并用字符比例压满cue，越过冻结source区间、补掉native词间/边缘空档。时间投影窄修改用已有caption receipt的真实word clock，严格限于冻结source区间；独立移动和ripple后沿已有锚点投影，不能按字数拉满cue。无exact native词流证明时保留冻结范围并标unknown，不能据派生/比例词流证明full。原三路全文、时间锚点、人工全文及确认保持。最后文字／时间及置信度窄修后115项定向和37项交叉全部重跑通过，替代旧111／109而不累加；NEW48的18门重放保存了正常时间轴，源码及最终同一候选的三个证据面板另有正常GUI回执。

**置信度零占位旁路。** 旧NEW48 tail真实面板显示“主识别置信度约0%”，但三个hypothesis confidence均为null；raw row confidence为0.78、FireRed alignment为0.889、Qwen confidence0为旧占位，来源及分值种类不同。`studio_qc._confidence_values` 曾递归扫描所有含confidence的键，把Qwen零占位和availability布尔false当作真实0，绕过已经返回None的 `asr_source_evidence._confidence`。最后窄修按置信度来源／可用性读取，布尔值和占位不作为ASR置信度，仍保留明确有效的真实0及低置信度处理。115项中新增真假0及实际tail回归；源码NEW48-r3和最终候选正常tail面板均核对 `review_reason_label` 为“原始模型文字一致，但按当前时间范围投影后缺少部分字词”、`low_confidence_issues=[]` 及 `no_placeholder_zero_confidence=true`。不是用此前未含此门的61+3或111项替代签收。

**5. 术语建议、普通纠错与写回。** 旧 `stu→Stew` 的 primary 近形门未消费同句 FireRed `stw` 桥，下一句重复 `stu` 又缺当前 cue 匹配；“再往→在往”也缺有界持续动作拼写规则。`terminology_retrieval.retrieve_candidates` 与 `terminology_support.enrich_reference_bridges` 现提供已确认无歧义词的完整同句桥、受限同批重复桥；`confirmed_patch_evidence` 校验当前文本和有界 token，`contextual_spelling_patch` 仅放行“已经/现在”等持续动作槽的“再往→在往”。模型仍须实际提出该 edit，`correction_safety.apply_correction_edits` 继续保护数字、否定、实体和整句内容。两种桥都使用当前语法槽反证门：同 cue 或当前 cue 的明确 PatMen 会否决 Stew，坏 anchor 不传播；标点及可选“了”不绕过反证。FireRed `st` 只记 `partial_identifier_only`，`acoustic_verified=false`。

`studio_glossary_service.preview_glossary_correction` 从当前编辑文本和冻结86词快照生成独立文字 job，`studio_find_replace.PreviewBinding` 在完成和应用时检查工程对象/ID/revision、cue/素材指纹及词库；人工改后过期结果拒绝，不把原稿覆盖回当前稿。`studio_commands.BatchReplaceTextCommand` 优先采用有效当前 cue 时间域的 `AlignedWord`，修正原先丢弃该返回值、再用源音频毫秒过滤剪辑后 cue 而导致空词流的问题。仅裁剪派生词外边界并记录 `word_bounds_clipped_to_cue`，不创造内部声学锚点；拼写/长度变更仍为 `term_local_mapping_requires_acoustic_alignment`。`grouping` / 分词边界保护完整 Latin 实体，保存、重开、后续断句不拆成伪词。

## GE43 的三处有据修订

原任务报告是50处理段/48最终cue；当前43cue工程修订时间为 **2026-10-05 10:27 UTC，即北京时间18:27**。当前项目 ID 为 `37b5582e5eb645778e8e54b8dfc7f98f`，原 SHA `a2f3732e9a9b221f8d36ea75ea789c2b3258038619e4f85599484a0aada421fd`。旧处理段序号、当前稳定 cue ID 和显示序号分别记录，不混用。

| 旧处理段 → 当前 cue（显示序号） | before → after | 采纳规则与依据 |
|---|---|---|
| 22 → 20（15） | 大部队已经**再往**A点退防了 → 大部队已经**在往**A点退防了 | `ongoing_aspect_spelling`；“已经”后的持续动作槽，仅修这两个同音字，不自由改写全句。 |
| 37 → 35（30） | **stu**点掉了一个 → **Stew**点掉了一个 | `confirmed_id_reference_bridge`；Stew 在原已确认库中，FireRed完整同句 `stw点掉了一个` 提供有界参考桥，当前其余来源无不同实体反证。 |
| 38 → 36（31） | panda也收掉了**stu** → panda也收掉了**Stew** | `confirmed_id_batch_entity_bridge`；同批相邻已锚定的同 token 与当前有界来源槽支持，FireRed `st` 仅为截断支持；Qwen `pandaman也收掉了` 不补造末尾名字或完整一票。 |

人工 cue12“而且CHICHOO能奶自己”保持，不计为自动采纳。revision51有162条记录、合并后86有效规范词，snapshot digest 为 `70a8e1b799380eb96b1fa4e73dbb23aa06e8d104beac46923d0e2ef3307ab24e`。库内没有已确认“球球→CHICHOO”别名，autumn/Smoggy/PatMen也不在该快照；本轮不猜写这些映射，不用公开网页身份替代原音证据。原召回 EDG/nobody/Stew 三项不是前三条数量上限；`terminology_applied.segment_count=0` 表示该映射 pass 无修改，不表示未加载输入。

当前43工程中“球球”的cue41/42分界是历史断句产物，三处术语修改事务没有自动合并或重写该分界。新断句完整词界保护加入回归，与旧43产物分开验证；未对现有43条执行整组重新断句，不声称它们已全部重断句，也不把词界保护当作已确认“球球→CHICHOO”映射。

GE43文字服务采用已实际执行的 [ge43-service-r9/result.json](../../tmp/five-fixes-20261005/ge43-service-r9/result.json)，63门通过：3处差异、单 undo/redo、非空当前域词流、完整文本、范围端点和裁边回执、derived pending、原ASR/词/位置/时间/身份/已确认词库不改、save/reopen及全43cue SRT/ASS读回。r9修订副本是 [accepted-current-ge43.2byteproj](../../tmp/five-fixes-20261005/ge43-service-r9/accepted-current-ge43.2byteproj)，用于最终候选布局回归；用户原件未写，r6/r7服务回执仅为历史。三目标原当前域词数12/8/12，原越界10/67/7ms只在派生流裁边；不能因大小写继续编辑把派生依据提升为精确声学对齐。未执行的service-r10不列为最终证据。

[r8服务回执](../../tmp/five-fixes-20261005/ge43-service-r8/result.json) 的文字/映射/导出通过，但末尾总SHA门失败：live pending journal `glossary-learning.json` 在另一工程由实时人工`user_edit`/`search_replace`新增证据，详见下方只读审计。该pending journal不作为本轮86个confirmed词的输入。r9仅将服务脚本中该项原件检查指向开工保全snapshot，并独立审计live文件；生产source、词库快照、请求及安全裁决均未改变。r8失败保留，不改写为模型或词映射失败，也不把snapshot检查冒充live journal字节未变。

**重放范围：** 此服务调用的是生产 `preview_glossary_correction` / `call_correction_api`，provider adapter仅返回保留的三条模型提案，安全解析／裁决仍执行；不是新模型推理、ASR、GPU或联网听音。`successful_cues=43` 是重放checked IDs覆盖。最终正常GUI在 correction adapter重放这份生产服务的已测输出，验证线程、预览、应用和保存事务，不重新裁决安全。既有plan.kind字面值 `measured_production_polish_response_replay` 沿用协议，不能理解为本轮新声学实测。[r5输入范围回执](../../tmp/five-fixes-20261005/ge43-gui-replay-input-r5/input-scope-receipt.json) 固定r9服务SHA `b5a3677120f52241bcfb1296c2245363140612e31cda963016cfd52ecf431aec`，确为最终输入，不冒用未执行的输入6。

**QA目录guard拒绝与续跑。** 首轮组合suite位于新 `completion-bitrate` namespace，plan引用旧 `five-fixes` 的service-r9回执，不符合 `glossary_review_real_audit.py:37` 的owned parent目录边界，审计先拒绝；[原失败](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1/failed-receipt.json) 和[顶层首轮失败](../../tmp/completion-bitrate-20261005/candidate-r1/result-first-run-failed.json) 保留。续跑仅在r1b的provenance字节同一复制service-r9回执，并派生plan重绑 `source_receipt` 路径；原／复制receipt SHA同为上述值，464743 bytes。派生plan SHA为 `1e95559c08cd0a1f8e64dfa73ea03a636d6a8b3a2963e34a59b60f21d7a57728`；唯一变化顶层key为 `source_receipt`，43cue提案 canonical SHA同为 `320ca54e0b9288e0c61e99cdda044beecee815dd113cbfd0a1684884c27ddf7b`，其余内容SHA一致。见[重绑证明](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/provenance/rebinding-proof.json)。仅tmp runner调整owned输入路径，产品、scripts、服务输出及候选EXE未改；这是QA输入路径问题，不能写成术语产品失败或新推理。

## 真实50记录生成NEW48与尾部来源缺陷

[recognition-to-new-project-r4/result.json](../../tmp/five-fixes-20261005/recognition-to-new-project-r4/result.json) 从保全的`speaker-evidence/polished.json`真实50段和`final_timing.data`真实48cue，经生产`create_studio_outputs`生成不同project_id的 [NEW48工程](../../tmp/five-fixes-20261005/recognition-to-new-project-r4/new-recognition-48.2byteproj)。18门验证源时间域、正常 `ensure_independent_captions` 前后文字/时间范围、尾词审核案例实际进入审计选择、真实引用、原三路字典与裁决不改、事件别名归并、不造MOSS started、保存重开及四原输入SHA；保存的工程包含正常时间轴。此为识别阶段保留产物进入生产建工程的回放，无新推理/网络/GPU/GUI，Qt offscreen仅字体测量；它与剪辑后当前43工程、三条术语事务及JDG完成页统计分别记录。[r3源域15门](../../tmp/five-fixes-20261005/recognition-to-new-project-r3/result.json) 保留中间证据，不扩张为正常时间轴签收。

NEW48仍为48cue/50处理段，原48条的三路原文及50条处理证据完整保留。r4的 **source域before** 统计为full4、partial44、unknown0，三模型各48条观察；经正常时间轴转换后的统计如下，两域不能互换：

| 正常timeline统计 | r4实际值与含义 |
|---|---|
| 可投影观察 MOSS / FireRed / Qwen | 48 / 47 / 48；cue23的FireRed原输出仍保存，只是无法投影到当前已选词范围，不能称未执行或丢记录。 |
| partial / unknown / missing | 44 / 7 / 0；unknown7缺exact native word proof，分类可重叠，不相加。 |
| 可信整cuefull / 已知最小覆盖0 | 0 / 41；min0表示整cue没有持续保障，不表示模型记录缺失。 |
| 投影原模型文字分歧 / Current或模型差异 / 确定Current范围缺口 | 29 / 31 / 2；不同判定集合，不相加，Current不作第四路ASR票。 |

修前 [r2的14门回执](../../tmp/five-fixes-20261005/recognition-to-new-project-r2/result.json) 与6full/42partial保留历史；r3源域4full也不是正常timeline的可信full。旧前半链通过只验证建工程及原证据保存，不能否定后发现的投影缺陷。

NEW48 cue48的Current为“他会遇到一个什么样的情况”（65817–67233ms，原处理段50），原MOSS、FireRed、Qwen全文也都含末词“情况”。末尾两字的原词时间在cue范围外，正常投影三路仅支持前10字，Current保留12字全文。r4正常时间轴回执为temporal minimum3、text minimum0、模型conflict=false、requires_review=true；投影局部三路同文不成为Current全文一致，不伪造完整声学票，也不自动删掉“情况”。

**正常窗口发现及修正的时间轴缺陷保留：** 旧 `ensure_independent_captions` 后的timeline投影取selected原词全部范围65810–67600ms，超出receipt冻结的65817–67233ms，再按字符比例压满cue，尾词“情况”被错误算三路全文。[recognition-new48-source-r1/result.json](../../tmp/five-fixes-20261005/recognition-new48-source-r1/result.json) 的61门仅测cue3一致和cue1冲突两来源案例，没有尾词断言，不能称末词已在该轮GUI通过。r4离屏回执验证正常转换后的范围；source-r2的61+3未测最后QC假0旁路，保留中间范围。最后 [源码source-r3](../../tmp/five-fixes-20261005/recognition-new48-source-r3/result.json) 通过61主门及3个实际来源面板：cue3同文局部、cue1模型冲突、cue48尾词缺口与禁止假0。最终组合候选NEW48的67主门及同三个面板另行通过，实际DPR1.0、provider0、原件SHA保持、exit0、gui_shutdown。48×3是保存的原始模型记录数，生产截图是上述三个真实审核面板，不扩张为逐48cue截图验收。

cue3“然后直接打一波”仍可合成一张候选卡、保留三个独立支持者，但native范围为2570–3590ms，cue为2567–3683ms。首尾空档保留，minimum0/maximum3、partial=true、requires_review=true；不能把相同文本拉满整cue后显示无需复核。

当前剪辑43工程另以 [evidence-replay-r4/replay.json](../../tmp/five-fixes-20261005/evidence-replay-r4/replay.json) 验证保存重开后证据及候选不变：`(minimum,maximum)=(3,3)`5条、`(0,3)`37条、`(0,2)`1条，missing0、partial38、unknown范围11、投影原模型文字分歧26条、Current或模型文字差异29条、确定Current文字范围缺口2条。分类可重叠，unknown不自动转换为已知缺口；Current范围缺口触发复核，不是自动认定当前人工稿错误。[旧r2记录](../../tmp/five-fixes-20261005/evidence-replay-r2/replay.json) 的35条full由字符比例补掉空档，不能用作最后正常时间轴统计；它与新增NEW48源域4条full分别保留历史。

实际前半链命令为：

```powershell
& .venv-main/Scripts/python.exe -B tmp/five-fixes-20261005/replay_recognition_to_new_project.py --output tmp/five-fixes-20261005/recognition-to-new-project-r4
```

## 已完成的验证与实际命令

下列结果分层记录，不把多次重复覆盖累加成独立用例数，也不声称全测试库通过。测试工作目录为 `C:\Users\12\Desktop\2ByteASR`；Qt单测采用offscreen、绝对tmp隔离根，GUI采用正常 `quick_start`/候选入口、私有Windows desktop及真实HWND/mpv。重跑GUI必须换新的output目录，不能覆盖既有证据。

| 层次 | 已有结果 | 证据 |
|---|---|---|
| 布局七文件定向回归 | 最新50 passed；另style controller8 passed/2准确baseline节点deselected | [shared-scope-final/summary.json](../../tmp/five-fixes-20261005/layout-regressions/shared-scope-final/summary.json) |
| 姓名及完成页 | 5+2+既有动作16/姓名7/管理1，共31 passed | [ui-agent-test-results.json](../../tmp/five-fixes-20261005/ui-agent-test-results.json) |
| 模型/覆盖/QC/Review最终窄修 | 115定向passed，另37交叉passed；含最后真假0回归，全部修后重跑，非总测试库，不与旧111/109/104累加 | [coverage22](../../tmp/five-fixes-20261005/confidence-final-0.log)、[QC19](../../tmp/five-fixes-20261005/confidence-final-1.log)、`confidence-final-2..10.log`其余74；[独立编辑17](../../tmp/five-fixes-20261005/confidence-final-11.log)、[当前域词10](../../tmp/five-fixes-20261005/confidence-final-12.log)、[术语预览10](../../tmp/five-fixes-20261005/confidence-final-13.log)为37 |
| 术语最后反证回归 | 16 passed /8.79s | [ge-term-final-r4.log](../../tmp/five-fixes-20261005/ge-term-final-r4.log) |
| 当前域词映射回归 | 10 passed | [term-time-domain-r2.log](../../tmp/five-fixes-20261005/term-time-domain-r2.log) |
| 最后只读反证探针 | 5合成语义案例通过；非新声学测量 | [review-veto-final-readonly.json](../../tmp/five-fixes-20261005/review-veto-final-readonly.json) |
| root十文件补充回归 | 80 passed；术语文件当时15项，后由上方16项取代 | [完整命令/exitcode矩阵](../../tmp/five-fixes-20261005/final-regressions/summary.json) |
| 源码姓名/来源/完成页正常GUI | 实际DPR1.0/1.25/1.5，各61门/10截图，exit0、gui_shutdown | [100%](../../tmp/five-fixes-20261005/five-ui-source-r2/result.json)、[125%](../../tmp/five-fixes-20261005/five-ui-source-1.25/result.json)、[150%](../../tmp/five-fixes-20261005/five-ui-source-1.5/result.json) |
| 源码完整完成页矩阵 | 1292门/36截图，实际DPR1.75，三语/宽窄/fold/业务分支通过 | [completion-source-r2/result.json](../../tmp/five-fixes-20261005/completion-source-r2/result.json) |
| 源码实际布局与输出 | 最终279门、6次正常按钮暂停、13次三域时刻/像素检查、2生产x264短视频全片解码、exit0、原件SHA保持 | [layout-source-r5/layout-result.json](../../tmp/five-fixes-20261005/layout-source-r5/layout-result.json)；r4的245门保留历史 |
| 源码GE43正常术语窗口 | 30门，预览取消/过期人工保护/差异/应用/undo/save/reopen/分轨SRT，exit0 | [ge43-gui-source-r1/result.json](../../tmp/five-fixes-20261005/ge43-gui-source-r1/result.json)，输入服务为r5；后续r6/r7独立服务另列，不扩张此GUI回执 |
| 最终GUI采用的GE43文字服务 | r9 63门通过；保留提案经生产安全链重放，r8末SHA外部pending变化因果单列，不冒用未执行r10 | [ge43-service-r9/result.json](../../tmp/five-fixes-20261005/ge43-service-r9/result.json) |
| 真实50记录→生产NEW48 | r4 18门通过，保存正常timeline，含真实尾词投影复核；正常窗口及候选另验 | [recognition-to-new-project-r4/result.json](../../tmp/five-fixes-20261005/recognition-to-new-project-r4/result.json) |
| 当前43正常时间轴来源重放 | r4保存重开证据/候选保持，独立于NEW48；旧r2 full计数不作最后证据 | [evidence-replay-r4/replay.json](../../tmp/five-fixes-20261005/evidence-replay-r4/replay.json) |
| NEW48正常窗口中间证据 | source-r1 61门通过，仅两来源案例，不包含尾词；后查timeline范围实际有误 | [recognition-new48-source-r1/result.json](../../tmp/five-fixes-20261005/recognition-new48-source-r1/result.json) |
| NEW48时间投影窄修正常窗口 | source-r2 61主门通过，另记录3实际来源面板案例含tail48；实际DPR1.0、exit0、自然退出、原件SHA不变；未验QC假0 | [recognition-new48-source-r2/result.json](../../tmp/five-fixes-20261005/recognition-new48-source-r2/result.json) |
| NEW48最后QC窄修正常窗口 | source-r3 61主门及3来源面板通过，含tail禁止假0；DPR1、provider0、exit0、gui_shutdown | [recognition-new48-source-r3/result.json](../../tmp/five-fixes-20261005/recognition-new48-source-r3/result.json) |
| 原五项最终组合EXE正常窗口 | 六组通过；67/67/67/30/279/67主门，四个来源UI组各3面板；各实际provider0、自然退出 | [最终matrix](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/matrix.json)；不把重复门累加 |
| 更新完成页最终同一EXE正常窗口 | JDG实际DPR1/1.25/1.5各1382；洛克DPR1／自然1.75各1418，全部provider0及自然exit0 | [实际组合分组回执](../../tmp/completion-bitrate-20261005/candidate-r1/result.json)；已列16驱动组通过；copy请求均实际AAC，真正stream-copy未签收 |

源码50项布局矩阵的实际运行入口是：

```powershell
& .venv-main/Scripts/python.exe tmp/five-fixes-20261005/run_shared_scope_regressions.py
```

该脚本逐文件调用 `scripts/run_isolated_tests.py -q`，文件为 `test_persisted_subtitle_layout.py`、`test_subtitle_layout_controls.py`、`test_subtitle_stacking.py`、`test_theme_visual_bounds.py`、`test_caption_pixel_cache.py`、`test_caption_scene.py`、`test_preset_font_contract.py`；style controller追加 `-k 'not panel_build_and_selected_cue_control_resync and not scope_switch_to_speaker_reapplies_current_preset'`。七文件50项替代先前48项，不相加。

姓名/完成页的实际独立测试格式为下例，同样逐文件执行 `test_completion_top_grid.py`、`test_completion_actions.py`、`test_speaker_manager.py`、`test_speaker_names.py`，数量见上表：

```powershell
$env:TWOBYTEASR_TEST_ROOT = 'C:/Users/12/Desktop/2ByteASR/tmp/five-fixes-20261005/unit-root'
$env:QT_QPA_PLATFORM = 'offscreen'
& .venv/Scripts/python.exe scripts/run_isolated_tests.py tests/test_speaker_name_editor.py -q --basetemp=tmp/five-fixes-20261005/names-tests-r5
```

来源定向逐文件使用 `.venv-main/Scripts/python.exe scripts/isolated_pytest.py <文件> -q`，closure仅 `-k 'review or qc'`；设置绝对tmp的 `TWOBYTEASR_TEST_ROOT`、`TWOBYTEASR_STARTUP_TRACE`及 `QT_QPA_PLATFORM=offscreen`。最终115项为coverage22、QC19、Review7、design7、P8review6、media11、cancel4、独立证据27、slice4、models4、closure4，依次见 `confidence-final-0..10.log`；其中包括实际ensure前后／move+ripple及真假0回归。另37项交叉为 `test_independent_caption_ripple.py`17、`test_cue_word_alignment.py`10、`test_terminology_studio_preview.py`10，依次见 `confidence-final-11..13.log`。115／37均在最后置信度窄修后重跑，不与旧104／109／111或root十文件80项相加。root十文件补充矩阵记录各实际 `python -m pytest <绝对文件> -q --basetemp=<绝对独立目录>`、环境由 `run_final_regressions.py` 指定。已测术语回归命令及r9服务入口为：

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:TWOBYTEASR_TEST_ROOT = 'C:/Users/12/Desktop/2ByteASR/tmp/five-fixes-20261005/ge-final-tests-r4'
& .venv/Scripts/python.exe -m pytest tests/test_ge_edg_terminology_replay.py -q --basetemp=tmp/five-fixes-20261005/ge-term-final-temp-r4
& .venv-main/Scripts/python.exe -B tmp/five-fixes-20261005/ge-studio-preview-replay.py --output tmp/five-fixes-20261005/ge43-service-r9
```

最终六组由以下tmp串行runner实际执行；每个正常入口driver的完整argv、receipt／stdout／stderr、退出与包内身份检查在 [matrix.json](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/matrix.json)。它使用现存r9服务／gui输入r5／NEW48-r4，未新造词库或重新识别。下列为实际命令，不是待验模板：

```powershell
& .venv-main/Scripts/python.exe -B tmp/completion-bitrate-20261005/run_preserved_five_candidate.py --exe tmp/completion-bitrate-20261005/build-r1/payload/2ByteASR/2ByteASR.exe --tag candidate-r1b
```

UI受控三组分别使用 `--scale 1`／`1.25`／`1.5` 和独立目录，`verify_five_fix_ui.py`关闭自动native倍率后记录实际DPR，未改用户系统缩放；乘原生1.75的运行不冒称实际1.0／1.25／1.5。组合完成页 `--scale natural` 清理继承Qt倍率／字体DPI环境，不施加倍率，实际DPR1.75；未切换物理Windows 100／125／150系统设置。GE43用于Studio、NEW48由旧50记录生产构造、JDG31处理记录／32字幕及洛克59／62为各自完成报告，不能混统计。

## 同尺寸真实截图与生产成片

最终完成页为正常入口整窗PrintWindow，无裁切或合成。下表before使用保留旧五项build-r6、after为页首精确组合候选，同一JDG报告、**1320×850逻辑窗口**及相同实际DPR；旧r6仅作旧版式基线，不作最终候选。

| 实际DPR／整窗物理像素 | before：旧r6 | after：组合候选 |
|---|---|---|
| 1.0／1320×850 | [旧整窗](../../tmp/completion-bitrate-20261005/completion-before-r6-1/01-real-completion-whole-window.png) | [新整窗](../../tmp/completion-bitrate-20261005/candidate-r1/completion-jdg-1/01-real-completion-whole-window.png) |
| 1.25／1650×1063 | [旧整窗](../../tmp/completion-bitrate-20261005/completion-before-r6-1.25/01-real-completion-whole-window.png) | [新整窗](../../tmp/completion-bitrate-20261005/candidate-r1/completion-jdg-1.25/01-real-completion-whole-window.png) |
| 1.5／1980×1275 | [旧整窗](../../tmp/completion-bitrate-20261005/completion-before-r6-1.5/01-real-completion-whole-window.png) | [新整窗](../../tmp/completion-bitrate-20261005/candidate-r1/completion-jdg-1.5/01-real-completion-whole-window.png) |

三组都另有同DPR的最大化与740×620逻辑窄窗整图。比较保持window及DPR一致，viewport因父margin变化由720变732高、窄窗490变502高，不能称同viewport。导航实际距由34降至28；after normal主体1128／viewport1284，即87.850%，主／次同列364×196及364×52、列距18／排距16。窄窗为单列610宽并有683–684逻辑像素scroll范围。最新洛克独立完成态为 [DPR1](../../tmp/completion-bitrate-20261005/candidate-r1/completion-rock-1/01-real-completion-whole-window.png) 和[自然DPR1.75](../../tmp/completion-bitrate-20261005/candidate-r1/completion-rock-natural/01-real-completion-whole-window.png)，后者2310×1488物理像素；真实59处理记录／62字幕／采纳1，不以JDG业务状态代替洛克验收。

最终姓名：[Enter后的管理器](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/five-ui-1/03-manager-enter.png)、[保存后](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/five-ui-1/04-studio-after-save.png)、[重开](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/five-ui-1/05-studio-reopened.png)。最终NEW48三个实际面板：[cue3同文局部](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/recognition-new48/evidence-ui/review-agreement.png)、[cue1模型冲突](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/recognition-new48/evidence-ui/review-conflict.png)、[cue48尾词投影缺口及禁止假0](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/recognition-new48/evidence-ui/review-tail-projection.png)。原50处理证据、48cue及48×3原模型全文保存不变，三张面板截图只证明所列案例。

位置最终以同一候选严暂停后的279门为准：[初始两条](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/01-initial-two.png)、[新增第三条](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/02-initial-three.png)、[人工交换](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/03-manual-swapped.png)、[重开](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/05-reopened.png)；fixture时间明示为合成，非新ASR。真实GE：[操作前](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/06-real-before.png)、[操作后](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/07-real-after.png)、[重开](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/08-real-reopened.png)，输入为r9修订副本。对应 `*-mpv.png` 为实际播放器画布像素，整窗图与画布截图分别记录。

同一候选生产libx264／CRF短视频：[人工交换fixture](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/video/generated-manual-swap.mp4)、[实际GE人工位置](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/video/real-GE-manual-layout.mp4)，分别6s／6.433333s，两者全片独立解码通过；输出帧在 [2.8s](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/export-frame-generated-manual-swap-2.8.png) 和 [5.232s](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/persisted-layout/export-frame-real-GE-manual-layout-5.232.png) 核对。它们验证布局和原五项输出，不等于新目标码率组或整场比赛／全模型端到端验收。

## 失败保留、基线及未验范围

- 完成页 source-r1 的实际主次列365/366/365正确，但`minimumWidth==0`审计与正常i18n文字minimum冲突；门改为实际列边缘和resize/恢复几何，未为取绿改生产布局。r1失败截图保持。
- 源码 layout-r1：2ms门与编码帧2.805s不符；r2：审计导出range留下dirty，导航正常guard阻断；这两项修审计流程。源码r3确实暴露共享Remotion style的24cue串改，是实际产品缺陷，已有生产scope修正和r4完整复验。
- **旧build-r3 的 layout-candidate-r1** 在正常播放步骤等待超时，56门之后没有完整回执；它是候选审计时序失败，不能改写为产品失败结论，也不能据已有拖动截图称布局整组通过。旧build-r4/layout-candidate-r2已按严暂停279门复验，但r4因后发现的NEW48来源缺陷撤销最终资格；旧r5缺timeline修正、旧r6缺QC假0窄修，均保持中间。最终布局由页首组合EXE的persisted-layout重新执行279门及两份视频全解码，不引用未执行旧r7。
- 源码最后r5已补严暂停取证：实际mpv/Clock暂停且稳定200ms，再seek分别核对工程、Clock目标及decoder媒体位置，逐cue非空alpha与期待集合一致，40ms帧容差保持。真实工程5.232s对应原视频约16.158s，不混两域；未强制renderer。279门及两份生产视频全解码通过。
- five-ui-source-r1受审核后隐藏toolbar按钮阻断，后续audit经正常overflow菜单再开管理器。GE服务r2文字25门通过但word overrides为空，不作词映射签收；r4加强检查发现原词外边界overhang，失败保留；r5/r6的63门才验证有意义词映射。
- 布局额外六个失败已用准确before源码/测试镜像复现：style-controller标签数/默认all作用域2项、无word长句split1项、highlight高度比例1项、native fallback visibility trace1项、同basename不同媒体工程继承1项。没有回滚当前实现，也未标绿；资源仅补两份当前原字体，SHA与原因见 [before-font-resources.json](../../tmp/five-fixes-20261005/layout-regressions/before-font-resources.json)。grouped-child缓存用例同样在准确before失败，见 [baseline-grouped-cache.log](../../tmp/five-fixes-20261005/baseline-grouped-cache.log)。
- 初测localization为16pass/1fail，46条源字符串缺en/ja，本轮新增姓名/摘要/避让键已补，但不把初测整文件说成通过。closure剩provider自动换模型及两个external audio-clock未做准确before回跑，不据“未改实现”称已证实基线；3个已退役Nemotron import失败也不计整文件通过。未运行全测试库。
- Windows中文输入只向真实QLineEdit送`QInputMethodEvent` preedit/commit协议并测Enter/失焦；**未操作物理Windows IME**。真人键盘/听感/声纹身份、所有字体及HTML运动边界、所有分辨率/Windows设备兼容性未扩张签收。
- 保留原MOSS/FireRed/Qwen证据和历史状态，不重跑ASR/GPU/联网模型。当前43与NEW48重放分别签收上述覆盖及分歧统计；其源码和最终同一候选的正常GUI均另有回执，不用离屏服务代替窗口。历史MOSS started/PID缺失不补造，Qwen缺末尾名字不伪造支持；cue48原全文有“情况”，缺口在投影，不能叙述为原三模型都没说末词。
- restricted GE服务r3通过faulthandler定位卡在`tempfile._mkstemp_inner→studio_subtitle_export._atomic_text_write:154`，仅停止脚本准确自有PID；批准的隔离复跑数秒完成。受限未完成运行及中止记录保留，不称其通过。

## 用户数据与日常保护

开工保全45项输入，包括原报告、工程/备份、缓存、桌面字幕与截图等；加入日常EXE、真实词库存储、原工程副本及媒体后，较早 [protection-final.json](../../tmp/five-fixes-20261005/protection-final.json) 记录49项SHA一致。**当前口径为48项SHA未变、1项pending journal由外部人工实时更新；不能称最终49项全部不变。** 原实际GE工程SHA见上文；日常EXE SHA仍为 `f359c940b48cec5c58dea3a44a61e023dd40ad2b85671def4472aee7265e4e73`，已确认库`learned_game_terms.json` SHA为 `5cb79febf8b99b816a60e3279abaa61720f4de2125f8967180cb06d173a8ba5e`。根launcher SHA `53772f41ad8c7371b4eccbdbb97240157abf9e1bfdf5fa30578c32de1e78c525`与前轮交付记录一致，未写launcher。候选完整onedir依赖必须一起保留；本轮不提升日常。

[concurrent-learning-audit.json](../../tmp/five-fixes-20261005/concurrent-learning-audit.json) 为只读live审计，2026-10-05 13:00:51 UTC观察到 `SubtitleStudioPreview/glossary-learning.json` 的6个变化条目，新增证据全来自另一工程“2026-10-05 19-22-35 洛克S4开门！8点月下决斗_1”的`user_edit`/`search_replace`。没有删除entry，旧evidences和既有explicit状态保留，`external_only=true`、其他顶层字段不变；不是本轮tmp流程写入。原SHA `e5f393681ca9fe6ae51afb9e491a7e41cf0e7d2afa70969b722f132120d6cd37`，该次live SHA `20310d371bac126ec223b7a07691e6b19a4fe7cbaaaefc86b61d6e0fdab60bf4`。保留用户实时修改，不回滚journal；它与本轮冻结86个confirmed词输入分开记录。

**诊断追加例外必须保留：** 早期源码GUI和test import在没有显式重定向时向仓库 `reports/startup-trace.jsonl` 追加诊断，本轮未事先捕捉该文件精确原始prefix，故 `strict_all_repo_reports_unchanged=false`。这是仓库启动诊断日志例外，与上述外部人工journal更新分别记录；既有保护范围48项逐SHA未变、1项外部更新，不能扩大为“整个reports树字节不变”。后续候选trace全部重定向tmp。原五项六组原输入与候选SHA检查通过；组合所有导出自然退出后的用户原件／live journal／launcher最终材料保护与运行后BuildTruth已通过，相关未测环境仍独立列出。

实现与验收依据：[原五项plan](../../docs/exec-plans/completed/2026-10-05-overlap-names-evidence-terminology.md)、[Studio架构](../../docs/architecture/studio.md)、[持久初始布局ADR0087](../../docs/adr/0087-persisted-initial-subtitle-layout.md)。本文件按实际组合build-r1及原五项最终六组回执更新，组合新完成页／码率的实测签收与保护证据见[对应交付说明](../local-completion-bitrate-20261005/README.zh-CN.md)；本页六组与新16组原始回执分别保留，未测环境仍明确单列。
