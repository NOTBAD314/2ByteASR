# 通用视频轨、实时关联波形与说话人质量（2026-09-28）

## Goal
按当前代码和日常 EXE 复现并修复 V1/V2 通用片段编辑、拖动中关联音频/波形预览、稳定 S00 展示名；在同一冻结真实音频上对照官方 Nemotron、项目集成与 MOSS，定位首次错误阶段。

## Non-goals
不改正式工程、用户设置、模型或系统显示/声音/全局环境；不换主 ASR，不以命名/轨道数量/接口成功代替身份质量。不外传原音频。不改已有导出文件。

## Acceptance criteria
- A[源30,40)→工程[0,10)、B[源100,105)→工程[15,20)；B移V1的10秒，12秒读取B102秒；双向移动、独立切割/裁边/速度/无声/叠加/锁/碰撞/吸附/撤销保存恢复。
- 按住鼠标时音频及波形与视频同一临时映射，跨轨/边缘滚动/缩放/吸附/取消一致，正式状态零污染，释放原子一次提交。峰值复用、源区间正确、异步过期结果隔离。
- 预览/识别音频/导出按相同片段映射，跨源播放继续到工程尾，保留V2叠加。
- 展示名S00/S01稳定无冲突并持久化；保留原身份、人工归属/名称/颜色/锁/隐藏；界面与新导出一致。
- Nemotron输入、版本、张量/时间尺度、缓存/分块、活动/归属、UI/导出可追溯；真实短素材A/B/C同输入比较，跨边界身份全样本对应，无人工真值不报正确率。
- 上轮Nemotron关闭持久化/断句路由/MP3 1x2x/数字重复/Ctrl+K Q W/吸附波纹/整轴播放不回退；源码和日常根入口最终产物分别验证。

## Current state
入口251个修改/未跟踪文件已备份并验证ZIP CRC，含逐文件SHA与staged/unstaged补丁，位置 `tmp/universal-tracks-20260928/`。M1/M2/M3已修改并通过定向自动测试、正常源码GUI及实际日常EXE验证。M4已完成同输入三路阶段对照和可追溯诊断，但缺少可信真人身份标注，**Nemotron说话人质量未通过**，不把接口/命名成功作为验收。日常根启动器已确认运行本轮包；计划因质量开放项留在active。

## Tasks
- [x] 保护既有修改；读取入口/现状/活动计划导航和相关架构。
- [x] M1 数据、编辑、播放/音频/导出链核验与通用片段修复及回归。
- [x] M2 统一拖动暂态、波形位置和真实按住事件证据及短工程性能。
- [x] M3 身份与展示名稳定分离、安全迁移、全展示/新导出回归。
- [x] M4 官方版本契约、阶段诊断与真实冻结样本三路比较。
- [ ] M4 真人身份/重叠标注、混淆/拆分/合并/跨块换人质量核验与有证据的修复。
- [x] M5 防回退、隔离源码GUI、构建与日常入口、文档与分块提交。

## Verification strategy
采用现有隔离runner、私有Windows桌面/正常启动入口及工程副本；真实QWindow按住拖动事件与中间截图/几何断言；源色/源音频标识的短合成映射用例和真实FLV短片分列；独立解码导出。说话人只在本机推理，先冻结PCM SHA与文字/时间戳，保留原输出、后处理和映射回执，无法核听/无标注明确未验。GUI、重模型、构建串行。

## Findings
- 当前 `reassign_clips_command` 已按clip.asset_id移动单片段，保留已关联音频ID；尚需核实GUI入口、临时状态、播放器及序列兼容投影是否残留按轨选源假设。
- 拖动视频单独覆盖坐标，音频绘制读正式状态；用同一纯事务预演快照绘制视频/音频，松手才redo。源峰值按时间映射截取，跨轨碰撞/音画锁组在预演拒绝；边缘计时滚动、缩放和Escape同一状态。
- 旧媒体池移动函数仍拒绝V1；改用同一事务校验。解除关联后自动补链会复制声音，保留解除关系。AudioClip动态rate/gain未序列化，补可选字段并保留自身enabled。
- 实际深源测试发现暂停mpv源102秒被工程总长15秒钳制并误判EOF；生命周期观测必须先映射工程时间再判断结尾。首次失败r5与修复r6均保留。

## Decisions
复用现有MediaAsset/VideoClip/AudioClip/AVTrackGroup与编辑事务，不新建并行工程模型。先轨道/波形中间证据，再命名和质量。

## Blockers
用户答复没有明确错误时间段/人工身份标注。已有真实问题工程和original.mp3副本可用；三路结果只能比较差异，不能报告人工正确率。

## Progress
- 入口基线保存完毕；正在定位当前真实路径。
- M1/M2源码回归：原编辑/手势45、新预览10、识别输入6、旧拖动6、PCM音频图13、定位/生命周期11通过。合并跑p8c全文件卡在已有模态测试，后续只跑相关测试，不计全文件通过。
- M1/M2提交 `5b43bf6`。追加真实边缘事件发现视口被正式工程尾限制，临时extent修复后 `source-held-r8`28门通过（含3次连续吸附、按住边缘滚动、取消）；`source-core`37门通过Ctrl+K/Q/W、波纹/空白、跨源/空白连续播放与导出。独立解码r6成片：2/9秒绿色440Hz，10.5/12/14秒蓝色880Hz，证明深源片段而非源开头。相关p8c两条通过，109项配置/数字/断句/识别输入/编辑手势防回退通过。
- M3新增`generation_metadata.speaker_names.entries`，身份保持原id，保存name/raw_label/scope/backend/automatic；不按后缀合并，删除后的名字保留，恢复/拖动不按时长重排；新任务从S00分配，旧S00保留；人名/颜色/归属/隐藏不改。`source-fidelity-r2`正常入口29门通过含列表/管理器/新分轨导出/保存重开、关闭Nemotron/供应商与MP3 1x/2x。实际旧工程迁移：S00→S00，NEMO_02→S01，NEMO_03→S02，NEMO_01→S03；四身份未合并。配置/模型/原工程不改，Python会话系统静音，PCM有信号但回环仅1LSB底噪，未声明可闻。
- M4真实原MP3任务PCM SHA与旧receipt一致；重新FFmpeg解码逐样本完全相同（4,007,811 samples）。冻结源12–60秒48秒PCM及19条正文；A官方离线/官方流式，B集成/实际worker/完整diarize，C现有MOSS worker本机完成；无外传。B与官方流式最大绝对差1.19e-7，实际worker与B逐值一致；官方离线与B活动帧差异4.2509%，19/19冻结字幕归属相同。B连续67块携带缓存，跨0.72s流式边界及27.2s官方离线内部边界；官方同样末10ms无流式特征帧，显式记录而不伪造活动。
- M4全样本一次映射：Nemotron通道0→MOSS S01、通道2→MOSS S02，通道1的4.48s未匹配；保留重叠。5/19粗粒度字幕待确认，与MOSS存在差异，不能当成错误率。额外通道区间原录音17.06–18.33、21.58–22.58、23.52–24.45、35.36–35.70、56.21–57.15秒。差异最早已在原始模型活动层出现；不能归因于名称或Studio，也没有人工证据证明谁正确。修复新结果未知复用S00的问题为UNASSIGNED/待确认，未调阈值/强制MOSS/删短发言。
- 阶段证据 `tmp/universal-tracks-20260928/real-comparison/`：frozen.npy/wav/cues、旧任务PCM/活动/refs/final副本、四组logits/activity、67块形状/缓存/有效长度、版本/权重SHA、全样本映射comparison.json和review.csv。完整集成在独立模型副本/venv中校验并二次cache_hit，文本不变。新增worker版本/输入/输出契约回执、按输入文本hash保存归属阶段；任务输入记录真实PCM哈希/工程修订/时间域。官方固定文档已下载，不升级依赖。
- `source-held-r6/result.json`正常入口私有Windows桌面23项真实事件断言通过。左键仍按住时实际源峰值画到A1、正式数据和undo不变；释放一次提交，撤销/重做、保存重开、B102定位、A→B播放到15秒、双向拖动、Ctrl+K拆分、同轨预览和Escape通过。`held-cross-track-ui.png`是中途证据，12次状态更新约1ms；不代表长工程性能或人工听感已验。
- M5定向自动测试最终232项通过（21组，非全仓库）；最后新增异步峰值在取消后/重新链接素材后晚到的两例，验证不恢复旧位置、不套错源。文件计数见`test-counts.json`，末次`test_universal_clip_preview.py`12通过。
- 冻结候选28项按住拖动和29项配置/命名检查通过后提升日常；旧包完整保存在`dist/previous-universal-20260928/2ByteASR`。根`2ByteASR.exe`保持原样，实际启动`dist/2ByteASR/2ByteASR.exe`。SourceSHA `10160b2d9c5f8777b06668cb4d1877e13ad2f3a79774c1ec99ab35fe0a218edb`，EXE SHA `a50ed96c0c1ada177a46129c33941e9f5b8529aaf50c05a2434a8434149c1027`；903输入/892原文件/472编译模块/7主题资源Build Truth零差异。Setup未重建。
- 最终日常EXE `daily-held`28、`daily-core`37、`daily-fidelity`29及重启20、`daily-real`4项分别通过。core覆盖Ctrl+K/Q/W、锁/波纹/空白/同轨三源/全工程尾/生产导出；real仅运行用户双FLV工程副本开头12秒及深源末段至447.204秒，没有反复完整运行长录播。final held12次更新0.6664–0.9907ms，均值0.7661ms；未观测到测试事件更新阻塞，不等同人工长工程交互体验签收。
- 日常MP3目标EXE音频进程WASAPI回采1x RMS0.0014111、2x RMS0.0006014，均为有效输出；系统会话音量0.04/未静音，未改默认设备/音量/静音。正式配置/工程/模型未改。根启动器先退出导致旧runner过早读JSON返回1，临时wrapper等待实际子进程完成；保留原返回值、子进程identity和最终断言，不把runner竞态掩盖为产品通过。

## 四项根因及关键实现

| 项目 | 已证实事实与改动 | 文件 / 关键函数 |
|---|---|---|
| 通用轨 | 原模型已有逐clip的asset_id，非整个模型按轨绑定；旧媒体池入口禁止V1、解除关联后补链会重复音频、音频动态rate/gain未持久化，另有播放器把深源秒数按工程时长截断的实测缺陷。复用事务和片段映射修复。 | `studio_media_pool.reassign_video_clip`、`studio_clip_edit.reassign_clips_command`、`studio_project.AudioClip/_ensure_linked_av_contract`、`audio_graph.capture_audio_graph`、`studio_video_canvas.MpvCanvas._reconcile_position` |
| 拖动波形 | 视频用暂态，关联音频仍读正式快照；波形绘制未按rate取源范围，视口只能滚到正式工程尾。统一暂态快照/目标轨预检/临时extent，峰值只保存源数据。 | `studio_clip_edit.preview_clip_edit`、`studio_timeline.WaveformTimeline._update_clip_drag/_scroll_clip_drag/_paint_audio_tracks`（绘制入口以当前代码为准）、`waveform_cache_for_source` |
| 展示名 | 后端标签直接作默认name；恢复界面按说话时长重新排序编号；导出使用raw ID。持久化display映射，保留稳定ID/来源/自定义状态，未知与真人S00分开。 | `speaker_names.initialize_speaker_names/ensure_speaker_names/default_names`、`speaker_recovery.selected_display_mapping`、`studio_speaker_manager`、`studio_subtitle_export`、`output.write_all_outputs_transactional` |
| Nemotron | 尚未找到可证明解释“几乎全错”的最终质量根因。实际adapter与同版本官方流式逐值近似一致，排除本短样本的输入选错、重复激活、帧尺度/缓存整体错接。发现未知归属曾占用S00，改UNASSIGNED；增加版本/PCM/分块/活动/归属阶段回执。 | `nemotron_stream.probabilities`、`nemotron_worker.main`、`nemotron_diarization.activity_assignment/merge/_diarize`、`moss_firered_pipeline.py`任务输入/归属回执、两份`scripts/*speaker*.py`对照脚本 |

A1/A2为AVTrackGroup下可解除关联的音频轨：关联时按clip ID一起迁移，解除后保留独立编辑关系；字幕仅沿已有显式绑定移动。碰撞规则为拒绝，预览明确无效，不覆盖目标clip。目标静音/隐藏/锁设置遵守原规则。

## 证据索引与复现

以下均相对`tmp/universal-tracks-20260928/`，受保护的原文件不在输出路径中：

| 验收类型 | 实际结果 / 证据 |
|---|---|
| 自动回归 | `test-counts.json`232项；新`tests/test_universal_clip_preview.py`12项覆盖用户A/B深源例、分割裁边再跨轨、音频gain/撤销重做/保存、脱链不重复、按住绘制、碰撞/锁、滚动/缩放/取消、速度源区间、晚到峰值。另新增`test_speaker_names.py`7项和`test_seek_observation_settlement.py`深源暂停定位例。 |
| 真实GUI事件（源码） | `source-held-r8/result.json`28、`source-core/result.json`37、`source-fidelity-r2/initial-result.json`29；Qt QWindow真实mousePress/mouseMove/release事件，非只比前后截图。 |
| 真实GUI事件（日常EXE） | `daily-held/result.json`28；**鼠标仍按住**图`daily-held/held-cross-track-ui.png`、`held-reverse-track-ui.png`、`held-same-track-ui.png`、`held-edge-scroll-ui.png`，含当前pressed button与绘制几何断言。`daily-core/result.json`37；`daily-real/result.json`4。 |
| 播放/重开/导出 | `daily-held/result.json`工程12秒→B102秒、A→B连续至15秒、保存重开一致；`source-held-r6/independent-export-check.json`独立解码成片A绿色440Hz→B蓝色880Hz且非B开头；日常`deep-source-export.mp4`生产导出及core三源生产导出完成。实际输出文件名见各JSON/export目录。 |
| 命名迁移 | `daily-fidelity/initial-result.json`和`restart-result.json`：旧S00→S00、NEMO_02→S01、NEMO_03→S02、NEMO_01→S03，四身份未合并，文字未变；列表/管理器/新分轨文件/重开一致。自动分配元数据随工程持久化，既有旧导出不批量改名。 |
| 防回退/实际声卡输出 | 同上29/20：Nemotron明确关闭后导航/重启保持、实际断句供应商/model快照、81cue正文/数字/重复守恒、1x/2x目标进程回采。`daily-core/result.json`快捷键/吸附/波纹/整轴回归。 |
| 产物身份 | `daily-build-truth.json`、`promotion.json`、各`launcher-child-receipt.json`：根启动器到真实子EXE路径与SHA核对；测试配置均独立。 |
| 真实录音三路 | `real-comparison/input-receipt.json`、`prior-input-verification.json`、`nemotron/receipt.json`、`worker-receipt.json`、`integrated/`、`moss.json`、`moss-version.json`、`comparison.json`及`review.csv`。源码脚本`scripts/diagnose_speaker_paths.py`与`compare_speaker_artifacts.py`。 |

官方契约按固定版本核对：Nemotron权重`f667ed73aee57d40cc39428eb768b4fd87a0a29e`，Transformers提交`4b28d51d0d5f17ec20c23a187d0475a8e68810c8`。实际5.18.0.dev0/torch2.11.0+cu128/Python3.12.13/RTX5070Ti；官方文档快照在本目录`official-*`。输出10ms与编码器80ms是不同层；sigmoid只做一次。MOSS使用用户既有路径、revision`e6d68cdfcddbdad1a7e8454f0cb859cad76e2502`，无共享环境升级。

## 未完成与结论边界

- **真人说话人质量未核验**：用户无明确时间段/标注。48秒真实样本覆盖67个流式块及离线内部边界，但只能验证缓存连续和一次全样本映射，无法证明真实人物跨块稳定。MOSS是对照，非标准答案；无DER/人工正确率，无“超过MOSS”结论。
- 同PCM下A离线/B流式活动差异4.2509%，冻结19条字幕归属19/19一致；B和官方流式差约1.19e-7。B相对MOSS存在4.48秒未匹配通道，差异最早在原始模型活动层，**不能据此判哪一路正确**。粗时间戳5/19待确认；未凭字幕重叠或最近活动强制赋人，未擅自重写/拆正文。
- 官方流式和项目均少最后10ms特征帧，已明确记录未评分尾样本160，不补造活动；是否需要不同特征padding策略仍开放。
- 长工程持续拖拽的人工卡顿/听感、所有声音重叠的真实人声分离、跨独立录音人工身份对应未验；物理扬声器人工听感未验。真实双FLV仅必要短范围，不冒称整段录播重跑。
- 本轮没有重新发起付费断句API调用，provider/model回归验证配置与实际请求构造/既存回执；上一轮真实API证据保留。未更新Setup安装包。
- 本轮独立提交`5b43bf6`、`72f2ed7`、`5d25891`；原251个未提交文件的无关内容保留。既有未跟踪Nemotron文件及已混有前轮修改的pipeline保留工作区，并将入口/结束源码快照与逐文件哈希存tmp，避免把前轮改动冒算为本轮提交。无推送。
