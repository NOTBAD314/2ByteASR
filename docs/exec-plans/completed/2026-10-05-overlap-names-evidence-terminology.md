# 2026-10-05 重叠位置、姓名、完成页、ASR证据与术语链

## Goal
按本轮五项需求修复真实生产链并验证独立候选EXE；保留葡萄紫主题、现有剪辑编辑能力、用户原件与日常载荷。

## Non-goals
不提升日常、不发布Release、不推送；不猜写比赛实体映射，不把日志重放当新ASR，不覆盖已有dirty工作。

## Acceptance criteria
1. 初始布局只按实际重叠、时间顺序与文字可见边界计算；人工位置持久化优先，preview/ASS/video同一布局。
2. 姓名Enter/失焦/切行/关闭提交，仅编辑身份；IME预编辑不提交，勾选/焦点保持、一次undo、保存重开。
3. 完成页顶部20–28逻辑像素，两fold通栏，主次共用等宽三列，宽窄和DPI像素验证。
4. 模型别名事件规范归并，独立ASR来源与唯一文本候选分开，局部覆盖/冲突/缺证据保存重开不伪造。
5. 复现stu→Stew拒绝分支，证据限定规范化与普通纠错、召回/写回/实体断句保护；当前词库重校对保留人工编辑并拒绝过期结果。
6. 定向回归与源码/候选正常GUI、真实样式导出和视频验证，记录身份/路径/限制及保护SHA。

## Current state

原五项与新完成页/目标码率最终合并为0.5.0/local-completion-bitrate-20261005，旧r4/r5/r6是中间构建、r7未构建。Source9b280f95…/1039、EXE0fc95ae2…47c760，BuildTruth及六组最终正常入口全部通过；源码115定向+37交叉、NEW48正常source-r3为61主门+3面板，最终EXE各UI67+3。49保护48保持+1分类外部人工增量；两早期诊断/marker写入例外明示。独立候选未提升日常、不重跑推理，最后签收2026-10-06。

## Tasks
- [x] 固定before/source/status及用户输入SHA，定位GE日志/工程/词库/媒体关联。
- [x] overlap代理：初始位置与人工覆盖、统一渲染导出、最新50项离屏回归；正常GUI/候选验收由root继续。
- [x] UI代理：即时单身份改名与顶部三列完成页、回归。
- [x] evidence代理：别名/来源范围/候选支持保留、离线回归（正常GUI/候选验收归root串行项）。
- [x] root：术语召回、安全裁决、最终写回、实体断句与重校对（正常预览窗口/候选验收另记）。
- [x] root串行：正常GUI、截图/视频、最终组合候选freeze/BuildTruth、保护核验。
- [x] 文档、逐项验收与候选路径交付；新完成页要求覆盖旧尺寸描述。

## Verification strategy
Qt逐文件offscreen；GUI/GPU串行协调，正常入口用私有desktop及tmp隔离profile/工程/日志，不抢用户活动程序。原数据只读。先最小失败回放，再生产链、真实像素与EXE核验。未执行的推理、IME或端到端明确单列。

## Findings
- 最新完成页使用完整主体居中与独立较窄次按钮，和本次顶部/同列边缘目标不一致。
- 实际GE job_id=a2e629cc440647d49657f1df7d3aa432，报告48cue/50段；工程37b5582e…10:16建立、10:27修订到43cue，剪辑后素材/字幕时间不同。CHICHOO唯一一处在manual_caption_text['12']，不能计自动采纳。
- revision51快照162条记录合并后86有效规范词；只有CHICHOO规范名、没有球球别名，autumn/Smoggy/PatMen不在快照，未猜映射。原召回3项EDG/nobody/Stew不是数量上限。
- 原37的stu无法通过primary token近形门，而FireRed stw完整同句未作为桥接依据；38重复stu无当前cue匹配，3处建议均拒绝。新有界同句桥/同批重复桥及持续动作同音纠错通过生产API离线回放。
- terminology_applied.segment_count为发生确定映射的段数，不是输入段数；原0表示该pass没有修改。
- 模型大小写key割裂；旧MOSS实际成功但无started事件，不能补造旧PID；新Popen后写真实事件。逐cue证据须按源范围投影，来源卡去重文本不去重模型，缺/局部覆盖诚实标记。
- grouped child缓存用例在本轮与准确before源码均失败，日志baseline-grouped-cache.log，不扩修。
- 重叠位置根因：ASS与snapshot运行期各计算避让offset，人工位置仍可能被后续重排/重复偏移；inspector位置仅写style会输给已有cue transform，批量非位置修改可压平分层位置。现在中央解析采用默认/派生样式→已存initial_layout→人工坐标，生成后运行期只消费同一锚点。临时拖动revision同时覆盖source/timeline DTO，未提交状态不写权威工程。
- 布局七文件定向回归48项通过：persisted layout9、真实offscreen controls3、stacking11、bounds2、pixel cache6、scene10、preset font7。日志与exitcode在[layout-regressions/summary.json](../../../tmp/five-fixes-20261005/layout-regressions/summary.json)，不与broader重复运行累加。
- 正常GUI layout-source-r3暴露真实GE共享Remotion style的当前作用域漏洞：24条S02共享`user-e48744a01f55`的Y1044一起变944，范围选择无误；旧`preserve_advanced`分支跳过scope隔离并重写共享style。已复制部分scope style/recipe、保留原project pristine基底及多cue的rich来源。真实style/recipe fixture的修前current节点1失败/另speaker节点1通过留证；最新七文件50项通过，另style-controller8通过/2准确baseline节点deselected，见[shared-scope-final/summary.json](../../../tmp/five-fixes-20261005/layout-regressions/shared-scope-final/summary.json)。旧48和最新50为重复覆盖不求和；r3仅生成夹具视频已通过，真实GE分支未通过，待root重跑。
- 另外六个失败节点已在准确before源码/测试镜像复现：style-controller标签数/默认all作用域2项、无word证据长句分割1项、highlight高度比例1项、native fallback visibility trace1项、同basename但不同媒体的工程继承1项。baseline对应日志在同目录；只有字体资源补全为两份当前原字体，源码/测试未改，SHA/资源原因在[before-font-resources.json](../../../tmp/five-fixes-20261005/layout-regressions/before-font-resources.json)。未以推测归为既有，也未标绿。

## Decisions
共享数据结构主代理协调；各代理先报告跨模块修改，禁止重叠写同文件。新增字段沿现有扩展机制兼容，不改用户格式版本。保全已有dirty文件再修改，提交仅可精确隔离的本轮增量。

布局持久契约采用既有cue.transform.initial_layout；只在生成/显式重新排版调用allocator，旧工程load/render不自动补布局。新字幕视已排对象为固定障碍，人工位置始终最终优先；重新排版必须明确范围并用一条既有presentation command撤销。见[ADR0087](../../adr/0087-persisted-initial-subtitle-layout.md)。

## Blockers
原媒体、报告、缓存与词库已找到并只读保全；物理Windows中文IME尚未验，协议事件验收不等同真人IME。旧工程部分word对齐范围缺失只恢复现有证据，不编造native对齐。

## Progress
2026-10-06 最终签收：同一0.5.0/local-completion-bitrate-20261005候选16驱动组通过，Source9b280f95…/1039、EXE0fc95ae2…47c760，所有GUI自然exit0/provider0；运行后BuildTruth仍1022raw/541compiled/7inputs/8assets errors0。五组完成页1382/1382/1382/1418/1418，1320×850时主体1128/viewport1284=87.85%、导航下28px、主次同列左右差0、列18/排16；英文共同最低215–216、小窗自然滚动。root实际查看原整窗三语/窄窗/自然DPR1.75和同尺寸最大化before/after。
software/auto各5000→4733.350、10000→9553.570、20000→19141.643kbps，实际libx264/ABR；完整62cue/9manual、159.4秒/9564帧/1080p60、目标10000→10327.760753(+3.2776%)、音频194.491612/容器10535.050kbps，完整解码与偏好保存重开通过。queue132门冻结原revision/10000/40–60，在实时改字/UI5000/41–59后不变。Native无音频3片、透明Remotion3片、编码中取消/同名SHA及retry、混音双轨PCM均真实执行；混音增益.750741480/期望.752375877，误差-.217231%，实际volume/amix脚本原与留存SHA相同。
独立画质candidate-quality-r2通过：源/旧/正常源参考/候选全片packet时长可靠；40/80各8秒480帧1920×800同场景ROI SSIM，旧.989543/.989801、正常参考与候选均.994121/.993733。两处四片完整1920×1080图、Native/alpha1秒原图经root查看，字幕正常粗体描边/画面保持；指标排除不同字幕，不能称无损。r1的相对路径审计cwd失效保留，仅修tmp helper绝对路径后r2，产品不改。
补充只读音频边界发现并纠正先前记录：源码native-copy-edges-r2和最终候选都实际AAC192k，真正流复制没有签收；7处copy→AAC/graph快路/_job捕获分支与本轮before逐字/逐SHA相同，整文件并非未改，原摘要不能作copy证据。本轮没有扩大成既有音频策略修复。Remotion冷渲染135.078s、内层n7.1 ProRes4444/1200帧，保留关闭compositor的EOF警告；后续拼接/Node/子FFmpeg0及最终解码通过，主FFmpeg9.0。后两目标命中SHA核验cache。
最终原五项六组67/67/67/30/279/67，各UI另外3实际面板门；源码61+3单列。首术语目录guard拒绝失败保留，仅复制byte-identical service-r9回执到owned namespace并重绑派生source_receipt路径，新r1b六组pass，候选未改。新16保护原件全部SHA保持；旧49为48原样+1有6项外部人工学习增量/unexplained0，不回滚。物理Windows100/125/150、真人IME、GPU、分段并行、真实音频流复制和全量新ASR仍未签收；受控倍率/自然1.75及协议IME有实证。日常/launcher/Setup未替换，无发布或push。状态、架构、ADR、交付与精确增量更新，计划归档。

2026-10-05 最新用户明确新增范围仅完成页宽幅/字号与目标码率，并覆盖此前减少卡片高度/内留白的模糊要求，见[续接活动计划](2026-10-05-completion-width-video-bitrate.md)。本plan五项其他修正保留；完成页验收以新88%/导航24–32/字号/共享列标准为准，旧r6的160卡/1120上限不是最终。置信度真假0修正源GUI recognition-new48-source-r3通过61+3门，115定向/37交叉；旧r7不构建，最终由续接同一独立候选闭环，当前不提前称完成。
2026-10-05 已读完整请求、AGENTS/项目技能、当前状态与相关验收/架构；开始保全与分工。
2026-10-05 第一里程碑：before源码/用户45输入逐SHA保全；术语14文件定向矩阵仅grouped-child既有1失败，12条本轮回归（含实际3提案/安全反例/词完整与字映射）将复验。布局/姓名/来源代理生产修正和单测已实现；开始正常入口真实GUI串行。日常before完成页正常exit0，source首轮同列像素正确但错误min/max审计门失败；正常i18n对按钮施加文字minimumWidth，与minimumWidth必须为0的审计假设冲突。保留r1失败截图，门改为实际共同列边缘及resize/恢复几何，未为取绿更改生产布局。
2026-10-05 第1项实现里程碑：持久初始布局、人工位置和当前/说话人/全部作用域、临时拖动DTO、ASS/snapshot/cache统一锚点、显式范围重新排版一次undo已实现，48项定向离屏回归通过；六个额外失败精确before回放已留证。`verify_persisted_layout.py --prepare-only`实际读取保全GE43cue工程与真实媒体并成功生成plan，真实重叠取cue8/9的5.232秒；初始2cue/新增第三条使用真实文本/媒体和明示合成时间，非新ASR。生产代码冻结，正常GUI截图、拖动/scrub/resize/save-reopen和两份真实视频输出由root串行执行，尚不宣称通过或完成。
2026-10-05 第4项离线里程碑：`model_execution` 已知ID归并进入 `_model_stage_summary`；实际 Popen 启动/退出回执补齐新任务入口，旧 MOSS 的 completed 与缺 started/PID 分开。`asr_source_evidence.cue_source_hypotheses` 与 `cue_evidence_slice` 按冻结 caption 来源和原 words 投影，排除派生稿与邻段引用并集；`studio_qc` 候选同文去重但保留独立模型支持者，真实小幅字词分歧仍要求检查。`coverage_summary` / review UI 分别显示 missing、真实单源、局部范围与冲突；`review_evidence_coverage` 按 whole-cue 最小已知覆盖计数，unknown 独立列出。原 source_coverage 通过裁决、保存、重开保留，未改 schema。
2026-10-05 第4项验证：104项定向离线通过（model4、coverage14、QC16、Studio Review7、design7、P8review6、media/ASR11、cancel/Qwen4、independent27、slice4、closure的review/qc子集4）。逐文件命令为 absolute tmp `TWOBYTEASR_TEST_ROOT` 下 `.venv-main/Scripts/python.exe scripts/isolated_pytest.py <file> -q`；完整文件清单与 closure selector 见[识别架构对应段](../../architecture/recognition.md#2026-10-05-模型执行回执与逐-cue-独立来源)。真实GE 43cue/50原记录回放 `(3,3)=35,(0,3)=7,(2,2)=1`，missing0/partial7/范围unknown11/原始文字分歧26；两项roundtrip一致。PID FireRed120312/Qwen119404实录归并，旧MOSS无PID不造。见 `tmp/five-fixes-20261005/evidence-replay-r1/replay.json`，与原50段/48最终cue报告分开。正常GUI及候选 EXE 本项尚未签收，审计 hook `asr_evidence_audit.review_ui_checks` 已交root。
2026-10-05 第4项失败边界：closure整文件初测4失败，其中context本项已修并在子集通过；provider自动换模型与两个external audio-clock剩3用例未做准确before回跑，不冒称已证实基线。speaker_task_closure中3个已退役Nemotron import失败，before/current均无模块，整文件未计通过。grouped-child原/新同失败仅已有 `baseline-grouped-cache.log` 可证实；这些不包含在104 passed中，不将定向结果扩成全库通过。
2026-10-05 第2/3项实现与离屏验证：`studio_speaker_manager` 按Enter/失焦/切行/关闭单身份边界提交姓名，分离checked集合、当前行与稳定ID，IME preedit阻断，空名就地保留，typing不刷新/不堆undo，同名不合并；批量颜色/样式与原破坏操作确认保留。完成页去前置弹簧，顶部22逻辑px，两fold通栏，主次共用`CompletionActionGrid`等宽3列/12间隔/50高次按钮，<960单列滚动；更多箭头居中、摘要真实显示accepted包括0。姓名5+完成网格2+既有动作16/姓名7/管理1共31项定向通过，命令及原失败边界在`ui-agent-test-results.json`。localization初测16pass/1fail为46条源字符串缺en/ja，不纳入31pass；本轮新增姓名/摘要/避让范围键已补齐，未将初测整文件写成通过。
2026-10-05 第2/3项正常源码GUI：`five-ui-source-r2/result.json` passed，实际DPR1.0、61checks/10张正常窗口截图；Home导入GE43、真实审核一致/冲突面板、溢出菜单、单身份Enter/IME commit失焦/切行/关闭、多勾选保持、undo/redo/save/reopen、完成宽窄布局全部通过，provider0/gui_shutdown/原件SHA保持。此前five-ui-source-r1受审核后隐藏工具栏按钮阻断，审计改走正常overflow菜单，不把失败删除。中文仅QInputMethodEvent协议，不声称物理Windows IME。`completion-source-r2/result.json` 独立1292checks/36截图通过保留JDG报告的三语、fold、resize/最大化/窄窗与新顶部同列契约；同尺寸before在`completion-before-r2`，不混GE/JDG统计。最终候选和100%/125%/150%真实DPR由root继续，尚未写冻结通过。
2026-10-05 第5项GE43生产服务链：仅tmp独立脚本`ge-studio-preview-replay.py`从保全当前43cue副本/原snapshot51(86有效词)经生产`preview_glossary_correction`与`call_correction_api`，retained proposal adapter将旧22/37/38映射当前20/35/36、显示15/30/31；差异3处，规则ongoing_aspect_spelling/reference_bridge/batch_entity_bridge，manual CHICHOO12未回滚。r2文字apply单undo/redo、save/reopen与正常43cue SRT/ASS读回通过25门，但其word_overrides为空，不作为词映射签收。只读`ge43-word-before.json`证明当前域原词12/8/12可用；command丢弃AlignedWord后错用源时间过滤被定位。root修优先当前域映射后r4加强检查揭示原词外界overhang(10/67/7ms)仍被派生继承，保留失败；root仅裁派生外边界并标回执、不创造内部锚点。最终`ge43-service-r5/result.json` exit0/63checks通过：三目标非空、文本完整、时间域cue/范围端点、裁边明确、derived pending、原词/ASR/位置/时间/身份/库SHA不变、undo恢复原词流、save/reopen和两格式导出一致。模型提案是保留响应重放，非新调用/新GPU/声学校验；successful_cues43为重放checked IDs覆盖。Qt离屏生产StudioSession+最小非可视page facade不替代正常术语预览窗口。最终accepted-current-ge43.2byteproj与导出位于r5目录，原件未写。
2026-10-05 第5项审查/环境边界：batch桥局部同批、匹配当前文本，无全局持久猜映射；明确当前ASR PatMen反证已否决。只读r2复审先发现逗号/“了”省略使2字符槽错过反证，root修去标点/可选助词后15回归通过。FireRed st仅partial_identifier_only，acoustic_verified=false。restricted服务r1在字幕导出阶段未完成，r3按准确自有PID停止；其20秒faulthandler真实卡点为tempfile._mkstemp_inner→studio_subtitle_export._atomic_text_write:154，而非字体计算。approved escalated隔离r2/r5正常数秒通过；中止/失败证据保留，不宣称restricted通过。
2026-10-05 源码真实布局验收：layout-source-r4 正常入口/真实HWND及mpv像素，245门、2份生产x264视频与全片解码通过，GUI自然exit0，原件SHA不变。初始2/3条按出现时间布局，Alt拖动+inspector交换位置，play/scrub/font/resize/save/reopen、真实GE单cue作用域、SRT/ASS/JSON读回均通过。r1为审计2ms门与帧定位2.805不符；r2导出range未保存而挡在正常dirty guard；r3真实共享Remotion样式串改24cue。全部失败保留，前两项修审计操作，第三项修实际production scope；native drag None recipe异常也有实际日志并作一行guard修正。
2026-10-05 源码100/125/150%实测：five-ui-source-r2、five-ui-source-1.25、five-ui-source-1.5均passed，实际DPR分别1.0/1.25/1.5，而原native1.75×scale不能冒称这些DPI。姓名/审核/完成宽窄正常窗口每组61门；Qt禁用自动native倍率后用请求scale并记录实际DPR，不改用户系统缩放。completion-before-r3-100捕捉真实旧EXE1320×850像素，但旧audit要求先前DPR1.75基线而失败，不能称100%旧audit整组通过；其failure.png可作为当前真实同尺寸before，完整旧审计r2已通过。
2026-10-05 最终术语安全复审：reference_bridge与batch_entity_bridge都复用当前语法槽的明确不同ASR-ID反证门；同句两路PatMen会阻断Stew桥，亦不让坏anchor传播。16项实际提案/反例通过ge-term-final-r4.log，仍采纳原22/37/38三提案；r5当前工程服务63门的正常原证据不受新反证门影响。本轮新文件里程碑28f53a15及反证修正64952df7已本地commit，无push；继承dirty未整文件提交。build-r1/r2为前置快照证据，最终以包含最后guard的build-r3为准，未替换日常。
2026-10-05 build-r3 冻结验收边界：源指纹4f64d794…/1035，EXE0f82dc07…/BuildTruth1018原文件、538编译模块、7构建输入、8资源errors0。three-DPR正常GUI各61门、正常术语窗口30门通过，未据此称全候选完成。layout-candidate-r1重开时generation10已在2.8秒渲染/发布3cue，但actual paused=false且playing=true；50ms审计先看到pending，下一次媒体已越过±40ms，最终failure图已到67.6秒。审计需正常播放按钮暂停、等待mpv/Clock确认，再seek核对实际媒体和像素；不强制renderer，不放宽正确性门。旧layout-source-r4取图碰巧及时，补做同一严门。
2026-10-05 最终安全门生产服务再验：ge43-service-r6/result.json 63 checks通过，实际当前工程三提案经最终同句/同批反证门仍采纳，undo/redo、完整非空当前域字流、保存重开及SRT/ASS保持。ge43-gui-replay-input-r2从该receipt与SHA重建原86词快照，正常窗口只验事务、不冒称GUI重复执行安全裁决；r5输入与前次GUI结果保留。
2026-10-05 保护偏差已向用户说明：早期源码导入未指定启动追踪路径，向仓库reports/startup-trace.jsonl追加诊断。没有本轮精确初始前缀可安全恢复，保留文件，不宣称strict_all_repo_reports_unchanged；后续全部trace明确写tmp。49项原工程/应用任务报告/输入/词库/媒体/日常EXE保持，根launcher保持；保护receipt单列该诊断例外。
2026-10-05 最后源码布局279门通过：layout-source-r5每次正常播放按钮暂停，mpv/Clock真实paused且200ms稳定，13次seek明确区分project/clock/decoder时间，真实逐cue非空alpha和期待集合一致；生成与真实GE的两份x264输出全片解码，GUI自然exit0。真实工程point5232对应source16158/decoder16155.062，三域未混；source-r4的早前245门仍留存。自有两个审计文件f42d6a36已分块提交，无生产渲染强制/放松容差；最终build-r4正从此快照封存构建。
2026-10-05 独立新工程来源前半链补验：recognition-to-new-project-r2以保全speaker-evidence/polished.json的真实50段、final_timing.data的48cue（与final.json一致），经生产create_studio_outputs建立不同project_id的新48工程，14门通过原source时域/全部真实引用/原三路字典和裁决保留、事件归并、不造MOSS启动、save-reopen和四原输入SHA。无新推理/网络/GUI，Qt offscreen仅字体测量。新48统计为3模型记录48、missing0、unknown0、whole-cue三源6、partial42、原字分歧30，不能套当前剪辑43统计；42条外边界量化超出词证据只说明局部范围，不否定模型存在。同文候选保留三支持者也可能需审局部覆盖。r1过强要求同文必须full范围导致失败，r2分开票与覆盖后通过。正常新48审核窗口验收还待root串行。
2026-10-05 新48揭示第4项剩余真缺陷：cue48 Current含末尾“情况”，三路投影均缺此尾词，却因comparison_text匹配自身primary片段把模型norm升级为整个Current，并用完整裁窗start/end称full3/agree/无需复核。这不是审计时序，须修生产来源投影/整cue比较并补实际失败夹具。build-r4已通过原六组（61/61/61/30/279/1288）及BuildTruth，但被此实际新48缺口撤销最终资格，保持中间证据；下一次以修正后build-r5为准。原43的既有“球球”两cue拆分不会由三处术语事务自动重写，新断句完整性规则与其旧产物分开，不称旧43全体已重新断句。
2026-10-05 真实入口第二个来源缺口：source NEW48正常GUI-r1通过61门但仅2个ASR面板case，尾词专项未触发；receipt cue3为full，与离线partial不同。只读复现同一内存项目仅调用ensure_independent_captions后，cue时间/全文不变，而timeline投影用selected_original全词65810..67600扩过冻结receipt65817..67233并压满cue，尾词“情况”又变full3/noReview。没有把GUI总体绿扩成尾词已验；r5冻结源e3e1e1ea…/1035、df72246f仅中间，保留构建，ASR代理正补生产timeline修正/前后失败回归，最后以r6重验。此前109为coverage19/QC16/Review7/models4/independent27/design7/P8review6/media11/cancel4/slice4/closure selector4；37交叉为caption17/word10/term10。normalized untimed三路全文共识仍抑制重复低置信风险，但unknown范围单列要求复核，旧失败tail-reg-1保留。
2026-10-05 正常入口来源闭环：窄修_timeline_row_observations使用原native词时钟锚点及冻结source边界，停止字符比例补齐时间空档。coverage新增两实际前后/move+ripple用例21通过，其余相关组重跑合111，交叉37。NEW48-r4生产ensure/save18门，normal partial44/unknown7/原模型分歧29，Current43-r4 partial38/unknown11/原模型分歧26；源域旧full数与normal分类分开。source NEW48-r2 exit0，61主门和三审核面板通过：同文cue3局部0–3、真冲突cue1、尾48投影前10/Current全文12且modelconflict=false仍需复核。生产代码窄修61d7239e本地commit，build-r6正在构建。
2026-10-05 术语服务与并发数据保护：r8文本/undo/映射/导出通过但最后SHA门失败，因全局SubtitleStudioPreview/glossary-learning.json有另一洛克工程12:56–12:57 UTC人工编辑增量，服务开始与结束之间变化；无本轮tmp来源。只读concurrent-learning-audit逐条证明6候选变化均新外部user_edit/search_replace证据，旧证据及accepted状态保持，保全快照，不写/回滚原文件。该pending journal不参与本次confirmed snapshot校对，tmp脚本改核开工捕获副本并由独立live保护审计分类。最终r9生产服务63门通过，GUI输入r5从其实际receipt/SHA重建。最终保护49对象为48unchanged+1外部更新验证、launcher保持、unexplained0，不能写最终49全SHA保持；早前49全保持仍为当时事实。
2026-10-05 r6包内BuildTruth零差异（959624af…/1035、1018原文件/538模块/7输入/8资源；EXE09dd3241…/14698458bytes），七组正常GUI已自然全部通过61/61/61/30/279/1288/61，NEW48另3来源面板。截图复审仍发现用户要求内QC旁路：模型hyp3confidence=None，但原row50 confidence=.78/FRalignment=.889/Qwenconf=0默认无available，_confidence_values遍历全部confidence键将占位0与boolFalse元数据当声学0；界面错误显示主识别0%。原始保存数据不改，代理窄修QC收集器/真实0回归及tail正常hint门。r6中间资格保留，最终改为r7重建并完整重验；不以七组泛通过掩盖未验confidence缺口。
