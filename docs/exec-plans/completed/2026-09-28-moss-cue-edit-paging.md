# MOSS分轨、字幕快捷键与越界分页（2026-09-28）

## Goal
定位MOSS结果首次退化为单轨的阶段；恢复明确字幕目标的Q/W边界编辑、E离开播放范围编辑，以及关闭跟随后的越界左对齐分页。验证日常根EXE实际产物。

## Non-goals
不改正式工程、设置、模型、系统显示/音频设备，不重做UI、不伪造说话人或强制人数；保留通用V1/V2、关联音频、数字正文和模型选择行为。

## Acceptance criteria
- 明确关闭保持关闭，明确启用MOSS实际执行MOSS；任务快照、输入SHA、缓存、原始/解析/过滤/字幕/轨道/导出身份数量可追溯，错误阶段明确。
- 同一真实多人短音频进行模型级、工程链与最终EXE比较；名称与身份分离，单轨原因以最早差异为证。
- 明确字幕上下文Q/W以播放头设置单条边界，四个10–12秒样例、最小时长/锁/多选/撤销/导出一致；视频上下文保留全未锁视频轨波纹。
- E优先明确选中cue_id，其次播放头命中；空白不清有效选择，进入编辑冻结目标，播放跨cue仍提交原目标，无seek/重载；输入q/w/e和输入法不触发剪辑。
- follow关闭时仅越界分页，内容区左对齐、滚动条和所有绘制同源，允许尾部空白，不争夺滚动条拖动；1x/2x、缩放、左右、三页、末尾及编辑期间验证。
- 分别记录命令测试、真实键盘焦点、真实模型和实际EXE GUI证据；保护此前修复，构建指纹/根启动器/最终包一致，缺口明确。

## Current state
入口HEAD 46372e0；251个既有修改文件已保存到tmp/moss-cue-paging-20260928/entry-worktree.zip，逐文件SHA、staged/unstaged补丁及CRC检查完成。现有.venv-main可复用；旧48秒同PCM MOSS/Nemotron证据可读。

源码51项、候选EXE51项、日常根启动器62项均通过。日常子进程PID120760实为`dist/2ByteASR/2ByteASR.exe`，SourceSHA `070075948ca91ee37492683c66297c63a23564a422c1a41d2ace7a570894619f`、EXE SHA `332ec033df7872f9edc87102d8ed4c128713bbfe1c90e4dead9df2da6d173589`，构建Git99ce499/dirty。旧包完整移至`dist/previous-moss-cue-paging-20260928/2ByteASR`，根启动器未改，Setup未重建。最终EXE多素材37项、按住预览28项、配置/MP3首次29项及重启20项均通过。

## Tasks
- [x] 保护入口修改，读取当前状态、活动计划导航和相关验证边界。
- [x] M1 MOSS配置/模式/解析/过滤/缓存链定位、修复、真实同输入诊断。
- [x] M2 Q/W/E目标解析和输入保护、回归测试及真实事件验证。
- [x] M3 follow关闭越界分页、同源视口/拖动/编辑交叉验证。
- [x] M4 定向防回退、构建、候选与日常根入口验证、文档及提交。

## Verification strategy
tmp工程与配置隔离；逐文件offscreen测试；正常入口私有桌面QWindow键鼠与真实播放器推进；本地短模型调用保存有界原始结果及身份链；GUI/重模型/构建串行。源码与冻结包证据分别记录。

## Findings
- 同一48秒真实PCM新调用MOSS：13段，S01=5/S02=8，无空标签；合并全局身份与主稿仍为2。入口原`apply_new_project_policy`把两者因发言≤10且非人工主播合为SUBTITLES。原策略回放=1，本轮策略=2，保存重开与分轨导出=2；不是模型原始单说话人。证据`identity-trace/trace.json`。
- UI/任务已有独立speaker_source，无共享enabled字段；普通主力模型选择不应自动重启分轨。Studio本次识别的明确MOSS覆盖继续保持任务级作用域。另发现MOSS辅助分析仅在API主稿触发，扩到其它非MOSS主稿，避免明确选择被忽略。
- Q/W控制器无条件调用视频波纹；E先按播放头查候选且gap直接返回。使用已有手动选择标记与轨道目标分流，普通文本编辑复用既有review锁保存cue_id。
- 视口滚动被follow复选框整段门控；滚动上限为工程尾减视窗宽，阻止末尾左对齐。新增同一坐标系越界分页及仅视口的尾部空白范围，不改工程时长。

## Decisions
复用现有cue_id、选择/模式、边界命令和时间像素映射，不改用户数据schema。

## Blockers
四项修复无剩余阻塞。真人归属准确率无独立人工标注；不认领此项。仓库发布卫生仍有两条既有问题，详见下方限制。

## Progress
- 入口备份完成，开始MOSS处理链排查。
- 首批32项测试通过；补充9项明确E目标测试。源码GUI r2已通过真实QWindow的列表/时间轴选择、空白E、qwe/IME、编辑中自然分页、提交/取消/撤销重做、四个Q/W样例和保存重开。导出断言发现审计脚本把artifact对象当路径，修正后续跑，原失败证据保留。r1受限环境私有桌面未进入Python；已结束本轮自有进程，获执行权限后r2正常，不更改系统设置。
- M1真实普通识别按钮任务`source-full-r5`通过11项模型/配置/工程/UI/导出检查。48秒13源段，S01=5/S02=8；最终21字幕S01=7/S02=14；展示名S00/S01，ID未合并。任务MOSS、全局single、无云端；r3测试纯音频工程遗漏hydrate_media_contract，r4测试venv未处理editable .pth，均已修复测试夹具。一次自动审批因配置残留云端阶段拒绝；关闭云端开关并增加外部socket/ProviderService硬阻断后获准本地重跑。
- M2/M3正常源码GUI`source-gui-r8`39项全通过，1x/2x自然跨三页、左右越界、尾部空白、连续跟随对照及编辑中分页有时间序列和像素证据。r6点击不可视V1、r7点击视频把播放头定位5秒是测试前置问题，修正为可视V2并明确seek后通过，不伪称产品回归。
- 14文件逐进程回归130项通过，额外解析空标签5项后专项46项通过（与130重叠，不能相加认领176）；待最终补验和EXE。
- 源码最终GUI `source-gui-final` 51项通过；E八种播放/位置组合、无选择空白提示、真实滚动条按住/释放亦通过。1x视口起点0/3015/6023/9025ms，2x为0/4042/8052/12055ms；编辑跨页后target与焦点保留，截图和每tick数据已落盘。进入独立候选构建阶段。
- 里程碑commit `99ce499`提交独立代码/测试和可独立应用的局部补丁；与入口修改重叠的MOSS管线等文件继续保留工作区，不把旧代码批量混入本轮提交，最终源码与增量另归档。
- 候选Build Truth为906输入/895原文件/473编译模块/7主题资源，零差异；候选GUI51项通过后保留旧包并提升日常目录。根启动器62项通过，0供应商调用。最终1x页起点0/3015/6026/9049ms，2x为0/4002/8024/12036ms；33秒尾部左对齐后工程仍34秒。
- 数字正文44项补验通过，合计15文件179个不同自动测试通过（130初始+5新增解析+44数字；重跑不累加）。最终日常多素材37项、按住预览28项通过。

## 实际输入与身份链

所有证据位于`tmp/moss-cue-paging-20260928/`。原录音副本为48s，普通Studio识别会先渲染时间轴混音；16k→48k→16k重采样使它与原WAV不是逐样本相同。为消除此比较差异，已复制最终EXE实际送入MOSS的`timeline.wav`到`model-exact/input.wav`并重新运行最小worker；WAV SHA `7bda82ed1e9ed227f1e49480407098bcc71d1fcfc39dbe580d1799b71ffe0842`，16k单声道768000样本PCM SHA `e9a9efed463cd8c58c9a1ac70f86d43fdac0cc79e91531c67f482ef54a1affcc`。与任务`audio_16k.npy`逐样本完全相等，最小调用与最终EXE的raw_text亦完全相等，见`exact-input-comparison.json`。原始WAV对照仍保留，不把重采样前后误写为相同PCM。

最终任务ID `8b63358e37e741339966bd94541f335a`；任务speaker=moss、enabled=true、实际backend=moss；全局speaker_source仍single。主力MOSS，timeline/review/云分组关闭；模型完整转写与分离，do_sample=false、max_new_tokens=2048，未强制人数。本次新隔离缓存：MOSS CACHE_REJECTED/missing_artifact后真实执行并cache_write；非旧单轨缓存。任务入口、原始解析、稳定ID、过滤/字幕与导出分别保存。

| 阶段 | 身份与数量 | 证据 |
| --- | --- | --- |
| 最小worker原始标签及解析 | S01=5、S02=8，共13段、2身份 | model-exact/worker.json |
| EXE原始/分块全局映射/主稿 | S01→S01，S02→S02；5/8，2身份 | daily-root缓存moss.json、result.json |
| 入口旧工程策略回放 | SUBTITLES，1身份 | identity-trace-exact/before.2byteproj |
| 修复后同输入工程回放 | S01/S02，2身份，正文不改 | identity-trace-exact/fixed.2byteproj |
| EXE常规断句后 | S01=7、S02=14，共21字幕、2身份 | daily-root/recognized.2byteproj |
| UI与分轨SRT | ID S01显示S00，ID S02显示S01；2条含字幕轨、2份导出 | daily-root/moss-tracks.png、moss-export/ |

身份数量正确传递不等于真人归属准确率已通过。该真实录音保留轮流发言，尚无逐段人工身份真值；不认领MOSS/Nemotron质量优劣或DER指标。旧Nemotron质量计划仍active。

## 修改位置与回归分层

| 范围 | 文件与关键入口 |
| --- | --- |
| MOSS | `moss_worker.parsed_speaker_label`；`moss_firered_pipeline._merge_moss_chunks`与主流程的任务统计/辅助MOSS/缓存依赖；`speaker_organization.apply_new_project_policy`；`speaker_recovery.candidate_snapshot`；`speaker_evidence.label_summary` |
| Q/W与上下文 | `studio_cue_controller.explicit_edit_target`/`trim_to_playhead`/`table_selection_changed`；`studio_ui._cue_table_clicked`、选择清空；`studio_workspace`列表点击连接；`studio_project_controller`换工程释放目标；`studio_shortcuts`说明 |
| E | `studio_canvas_edit._edit_subtitle_at_playhead`/`_begin_canvas_inline_edit`/`_flush_edit_preview`，复用进入编辑时的cue_id锁；`studio_playback_flow._seek`与跟随开关保留明确选择 |
| 分页 | `studio_timeline.page_playhead`/`_viewport_manipulated`/滚动上限；`studio_playback_flow._position_changed`分流continuous follow与overflow page |
| 测试与审计 | 3份新tests与`test_playhead_edit_target`扩充；`scripts/trace_moss_identities.py`、`scripts/verify_moss_cue_paging.py`、`moss_cue_paging_audit.py`及现有审计入口路由 |

命令/状态测试覆盖4个Q/W样例、负/零/不足50ms、锁和多选拒绝、一次Undo、映射与输入保护。正常入口审计使用QWindow真实键盘/鼠标，而非直接调用编辑方法冒充快捷键通过；位置/缩放前置可调用方法，自然推进由真实播放器提供。列表和时间轴选中、E八种播放/位置组合、gap无选择、qwe与IME、编辑跨下一条/分页、提交取消Undo/Redo、保存重开和SRT均通过。视频点击后即使存在自动字幕高亮，Q/W仍对V1/V2统一波纹。

分页每tick记录播放头、visible_start、内容左右边缘、像素、滚动条、speed、选择、edit_lock与焦点。截图同时保留Qt全窗和原生视频区域；实际内容起点228逻辑像素，33秒尾部截图中播放头位于内容起点，34秒片段后保留空白到37秒，工程/导出范围不变。拖动滚动条按住时保持用户视口，松开后恢复越界分页。开启follow仍沿用35%位置连续跟随。

## 最终证据与限制

- `regression/result.json`记录14文件130项；新增解析5项在专项复跑中通过，`extra-regression.log`包括数字正文44项，共15文件179个不同测试。编译门通过；包装器总状态因发布卫生失败为false，不能说整个runner通过。既有失败为`assets/diagnostics/speech_en.wav`和`audits/2026-09-23-pre-release-01/evidence/design-export-tests-transcript.md`，未为本轮删除或改写。
- `source-gui-final/result.json`51项、`candidate-gui/result.json`51项、`daily-root/result.json`62项；`daily-multisource/result.json`37项与`daily-held/result.json`28项。测试组有重叠，不将其相加当独立覆盖数。
- `daily-audio/initial-result.json`29项、`restart-result.json`20项。初次目标音频PID53664，1x RMS0.011988557、2x RMS0.005100533；重启PID104528，两档亦有有效回采。10个样本sink_error=NoError/underruns=0。仅进程级WASAPI回采，不冒称物理扬声器听感已人工验收；未改变系统设备/音量。
- `build-truth-daily.json`核对最终日常包906输入、895原文件、473编译模块、7主题资源，零差异。`exact-input-comparison.json`与`identity-trace-exact/trace.json`闭合真实输入和最早合并点；MOSS运行库版本记录在`model-exact/runtime.json`。
- 入口251份未提交文件均未丢失；仅列明的本轮修改文件与入口不同。所有测试工程/配置/缓存在tmp，正式工程、设置、模型保留。`entry-worktree.zip`为入口恢复卷；最终修改全文、相对入口补丁和SHA清单保存在`final-changes.zip`/`final-changes.patch`/`final-changes.json`。混合旧改动文件保留在工作区，未批量暂存旧修改。
- Setup仍为此前版本；没有执行全仓库测试、长4K项目性能或新一轮Nemotron真人质量测评。非MOSS主稿辅助MOSS分支已修正路由，但本轮真实模型验收以MOSS主稿为准，不宣称逐一跑过其它主力后端。
