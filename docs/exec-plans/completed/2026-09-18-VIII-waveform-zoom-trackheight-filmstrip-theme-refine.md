# 2026-09-18 VIII · 波形缩放失真 / 三轨独立调高 / FLV 缩略图 / 并行框主题 / AI 断句句内空格

## Goal

用户五项反馈全部闭环（复现素材：`F:\BaiduNetdiskDownload\2026-09-17 19-58-58 玩蓝色星原三测第1天！.flv` 6.40GiB / 1:29:46 / 工程 `未命名工程` 96ed598c…，播放位 01:09:25.362）：

1. **波形跨缩放失真**：缩小后大量区域近平线（像静音），放大后正常。同一段声音在不同缩放下必须呈现一致的强弱关系。
2. **三轨独立调高**：视频/音频/字幕轨各自可调高度，右侧易见控件 + 分界线拖动双入口，持久化 + 恢复默认。
3. **FLV 缩略图长期不显示**：勾选后只有底色/文件名/占位。全链路定位卡点。
4. **识别页"并行运行中"框主题不适配**：深紫主题下仍是浅米白底。
5. **AI 断句质量**：「对对很不错啊嗯」→「对 对 很不错啊 嗯」——重复应答/独立语气词/语义单元句内空格 + 真实停顿证据；空格必须活到导出/渲染。

## Non-goals

- 不重写播放器、ASR Runtime、整套时间轴架构。
- 不动 Recognition 结果 schema / .2byteasr 工程格式的既有字段（只允许 additive 扩展且需论证）。
- 不顺手重做识别页布局、不改 ASR 并发策略。
- 波形不靠整体增益/关闭波形掩盖问题；缩略图不靠重转码整段大文件解决。

## Acceptance criteria

- [ ] 波形：同一时间区间在整段/中等/局部放大下强弱关系一致（同 gain 标尺）；可控测试音频（持续信号/短促峰值/弱信号/真静音/分块边界）显示桶与真实峰值核对正确；低轨高/高轨高都正确；缩放/平移/播放无跳位、无新增卡顿。
- [ ] 轨高：右侧控件 + 分界线拖动都可调 V/A/SUB 三类轨高，实时反馈；最小/最大钳制；恢复默认入口；studio_state 持久化重开恢复；命中测试/拖拽/吸附/撤销不回归；轨高变化不触发整段波形/缩略图重生成。
- [ ] 缩略图：当前 FLV 真实出现缩略图（开头/中间/结尾）；冷缓存首批可见耗时、热缓存恢复耗时、生成时播放/拖动表现记录；失败格可重试；媒体源就绪后自动重收集。
- [ ] 主题：浅色/深紫主题、任务进行中切换主题、状态更新后颜色正确；切换主题不重启任务/不清进度；右侧轨高控件同样接主题。
- [ ] 断句：当前素材代表性前后对照（重复应答/独立语气词/附着语气词/长停顿/普通连续句/游戏专名）；空格在 Studio 列表→预览→保存重开→SRT/ASS 导出→渲染存活；重复处理不叠加；AI 结果不标手动、不污染学习记录、可撤销。
- [ ] 既有能力保护：1x 实速、seek 不回零、波形/画面/字幕同工程时间、播放头无新增卡顿、拖拽/裁切/吸附/撤销不回归。
- [ ] staged EXE 构建入位 dist/2ByteASR，旧包备份；三层验证证据落档。

## Current state（调查结论，2026-09-18）

### ① 波形 RC 候选（按可能性）
- **RC1 主因：逐视图峰值 AGC** `studio_timeline.py:1459-1462`：`gain=min(4.0, 0.72/可见峰值)`。缩小视图必含全局峰值（≈1.0）→gain 0.72→0.1 振幅语音≈1px"平线"；放大安静段→局部峰小→gain≤4→"正常"。数据层（金字塔 min-of-min/max-of-max 全保极值）无罪。
- **RC2/RC3：covers() slack=min(ms_per_frame,50ms) 上限 50ms** `waveform_cache.py:1029`：音频流略短于容器时长时（FLV 常态），整段视图 lod 级恒判不覆盖→永久跌回 outline 级（每 ~56s 一桶、仅 0.5s 真实采样）→多边形插值≈平线。测试 test_flv_optimized_media.py:268 锁定该 fallback 行为（部分覆盖场景合法，完整缓存被判不覆盖不合法）。
- RC5：部分覆盖前缀被 x_scale 拉伸铺满整个 clip 宽（1464+read_window 钳位）→错位（非平线）。
- 已排除：细→粗合成平均化（157-158/272-276 全保极值）；绘制二次平均（reduceat 保极值）；波形链 AVSyncMap 双重映射（查询全程源域）。

### ③ 缩略图 RC 候选
- **RC-t1 主因：failed 键永久化无重试** `video_filmstrip.py:131,216,289-291,316-319`：一次超时/EOF/异常→该格整会话占位；唯一清空途径=复选框 off/on 或重启。
- **RC-t3：remux 未就绪期直接线性扫原始 6.4GB FLV**（studio_timeline.py:1255-1262 回退 original）+ `av.open timeout=(1,1)`→remux I/O 风暴下大批 failed。
- **RC-t2（历史态）：坏代理时代 336s 后全 EOF-failed**（VII 轮已修根因，代理已自愈 v2；但 failed 永久化机制放大了那场事故的可见寿命）。
- **RC-t4：媒体源就绪无重收集信号**：好路径就绪后无 delivery→无 update()→需用户手动 pan/zoom 才 collect。
- 实测痕迹：`%LOCALAPPDATA%\2ByteASR\logs\studio-open.log` 18:28-20:34 完整时序；filmstrip-v3 缓存 3845 格（proxy identity d04c9f5b… 492 格全 exact）。

### ④ 主题框根因（定案）
`ui.py` MainWindow 定义了**两个同名 `refresh_theme_palette`**（5612 与 5951），后者覆盖前者——刷新 `active_tasks_label` 样式的版本（调 `_style_active_tasks_label`）是死代码。建页时拿到当时主题（默认 warm 米白 `#f7f3eb`），切深紫后无人再刷。取色本身已走 theme token，无需新颜色。

### ② 轨高现状
- 常量：VIDEO_TRACK_HEIGHT=58（studio_video_track.py:24，studio_timeline 别名:189）、AUDIO_TRACK_HEIGHT=36、SPEAKER/TRANSLATION=48/44（timeline:185-186）；说话人轨已有视口自适应量化 `_speaker_track_height()` 52/68/84/96 四档（992-1004）。
- 几何唯一源：`_pinned_bottom_height()`(477-484) / `_video_track_rects()`(501-528) / `_audio_track_rects()`(530-555) / `_track_layout()`(964-987) / `_track_viewport()`(630-637) / `_sync_scrollbars()`(639-670)。命中测试/拖拽/吸附全部消费这些 rect → 轨高参数化后自动跟随。
- 持久化：`project.studio_state`（studio_ui.py:2045-2074 capture / studio_project_controller.py:648-667 恢复）已有 zoom/scroll_ms/playhead_ms 先例。
- 右缘现状：仅 vertical_scrollbar（timelineTrackScroll，665-670）；轨头按钮 `studio_track_header.py` 按 row.center() 垂直居中，天然自适应高度。

### ⑤ AI 断句现状
- 两套独立实现：批次 grouping.py（group 槽位，有 pause_hints 证据）vs Studio sentence_refine.py（polish 槽位，无停顿证据）。用户工具栏入口走后者。
- REFINE_SYSTEM_PROMPT（sentence_refine.py:19-38）space 动作只覆盖"句首语气词"；护栏白名单 INTERJECTION_CHARS(17) 已比 prompt 宽（"对"在列）→ 质量瓶颈在 prompt 覆盖面。
- 词级证据"读取端在、写入端无"：`_word_evidence_for_cue`(137-169) 读 `asr_evidence[*]["words"]`，但 `create_studio_outputs`(studio_project.py:1897-1922) 不写 words → 拆分恒走占比估算。
- 停顿证据未传 LLM：refine_payload(290-308) 只有 cue_id/时间/speaker/text/前后 24 字 context。
- **空格杀手（1 处真凶 + 2 处结构风险）**：`studio_qc.py:1120 normalize_safe_text` 删中文间空格（一键安全修复触发）；718-725 QC 规则把句内空格标 INFO"多余空格"；1174-1219 重复/碎片 cue 合并会把拆出的「对」「对」无空格合回。
- 空格存活面：列表直出/预览 ASS+live/换行排版/SRT/ASS/TXT 导出/导出校验断言/karaoke（空格不计时不打标签，文本锚定）全部安全，有测试。
- 幂等：processed_cue_ids 持久化；但护栏不拒绝"已有空格前再插"与"尾字符后插"。

## Tasks

- [ ] T1 波形：稳定标尺（解耦 zoom）+ covers() 宽容 + 部分覆盖不拉伸；可控音频回归测试。
- [ ] T2 轨高：三类轨高实例化（getter 化全部几何）+ 右侧 rail 控件 + 分界线拖动 + studio_state 持久化 + 最小/最大/恢复默认 + 主题接入 + 回归。
- [ ] T3 缩略图：failed 有限重试 + remux 期不扫原始 FLV（等待态）+ 媒体就绪重收集 + 失败日志；真实 FLV 验证。
- [ ] T4 主题：合并重复 def refresh_theme_palette + 主题切换回归测试。
- [ ] T5 断句：prompt 三类位置扩写+例句 + 停顿/词级证据进 payload + evidence 写 words（additive）+ 护栏硬化（已有空格/尾随空格拒）+ QC 空格豁免与结构合并豁免 + 重复处理不叠加；代表性素材前后对照 + 导出存活验证。
- [ ] T6 三层验证：自动回归 / headed 真机（当前 FLV 工程）/ staged EXE 构建入位。
- [ ] T7 收口：PROJECT_STATE / 架构文档 / plan 归档。

## Findings

- **① 波形双根因实锤**：(a) `studio_timeline._waveform_envelope` 逐视图 AGC（gain=0.72/可见窗口峰值）——缩小视图必含全局峰值→普通语音≈1px"平线"，放大安静段又最多放大 4 倍，同一声音在不同缩放下强弱关系漂移 5.5 倍；(b) `WaveformCache.choose_level` 的 covers() 以容器时长为请求终点、slack 上限 50ms——真实 FLV 音频比容器早结束 5036ms（实测 5381536 vs 5386572），整段视图 lod 级恒判不覆盖→永久跌回 outline 稀疏级（57304ms/桶、仅 0.5s/56s 真实采样）。数据层金字塔 min-of-min/max-of-max 全程保极值，无罪。
- **③ 缩略图四层卡点，最深一层是身份错位**：collect() 侧把视图路由到 optimized/proxy 身份建 key 与解码，paint 侧（`paint_project_video_track`/`paint_video_track`）用 canonical 原始 FLV 路径查询——**两侧身份永不相等，解码出的格子永远画不上**（此前 III 轮"4.3s 23 张送达"只验证了送达、没验证画上；本轮 headed 视觉审查+paint 口径查询抓到）。叠加三卡点：failed 键一次失败永久化无重试；remux 期直接线性扫原始 6.4GB FLV（1s 超时批量失败）；空图泄漏进 completed。
- **④ 主题框根因**：`MainWindow` 定义两个同名 `refresh_theme_palette`（ui.py 5612 与 5951），后者覆盖前者——刷新 `active_tasks_label` 内联样式的版本成死代码。取色本身走 theme token。
- **⑤ 断句现状**：space 动作/护栏/守恒构造/导出存活在 III 轮已建好；缺口=prompt 只覆盖句首语气词一种位置、停顿证据没传给 LLM、evidence 不写 words（词级时间分配恒走占比估算）、QC normalize_safe_text 会删句内空格+结构合并会拼回拆出的逐字应答。真实工程确认含原句「对对很不错啊嗯」（cue 263, 921467-923600ms）。
- **构建/环境**：并行会话期间在本分支追加了两个术语库提交（b7c3230/1b9ee7c），与本轮文件无冲突；轨高轮一次 stash/恢复经基线 worktree 对照干净还原。p8a `test_dynamic_base_switch` 单跑失败为存量测试债（假 Controller 缺 set_speed，8x 轮遗留），已补；`test_studio_ui` 3 失败为存量（基线复现）。

## Decisions

- D1 波形标尺采用**绝对 dBFS 显示标尺**（`waveform_db_heights`，下限 48dB）：同一振幅在任何缩放下同一视觉强度；数字静音仍平线、-20dB 弱语音清晰可见；不引入 per-view 增益。落选方案：稳定参考峰 AGC（安静语音在 36px 轨上仍过小）。
- D2 choose_level 分相钳制：**完整缓存**把请求终点钳到音频实际覆盖（finest.frames×ms+1 桶）+ 整桶 slack（尾数舍入语义）；**未完成缓存**保持原始请求+50ms 紧 slack（真不覆盖仍回退 outline 剪影——设计行为保留，测试锁定）。部分覆盖前缀按时间定位不拉伸铺满。
- D3 轨高持久化走 `project.studio_state["timeline_track_heights"]`（沿用 zoom/scroll 机制），未设置时保持既有默认（常量/说话人量化档位）——默认布局逐像素不变。
- D4 断句 evidence 增 `words` 键为 additive 扩展（显式 start_ms/end_ms 键=毫秒、start/end=秒的既有约定；旧工程无键走占比路径行为不变）。
- D5 缩略图身份统一按 **canonical 原始路径**（paint 查询口径），FLV 优化副本解析移入解码 worker（`_decode_source`：未就绪 1s 退避不计失败、remux 失败退回原始文件）；proxy 不再参与缩略图（内容域寻址语义错误+重建连锁换 key）。
- D6 主题修复=合并重复方法定义为唯一 `refresh_theme_palette`，无新颜色、无布局改动。

## Blockers

（无）

## Progress

- 2026-09-18：四路探查完成，根因画像落档。
- 2026-09-18 深夜：五项修复全部落地并分块提交——71ac0f2（主题）/83c4c74（波形 dBFS+choose_level 分相+前缀时间定位）/d2afa13（缩略图重试+等待+超时+trace）/b600b09（三轨独立调高+轨头自适应+持久化+误删常量恢复+p8a 测试债）/802bd1b（断句 prompt 三类空格位+停顿证据+words 持久化+护栏硬化+QC 豁免）/23de965（缩略图身份对齐终局根因）。
- 自动回归：新增/扩展 7 个测试文件共 39 项全绿；时间轴相关宽回归 67+9/9；波形/FLV/工坊批次无回归。`test_studio_ui` 3 存量失败（基线 71ac0f2 复现，与本轮无关）。
- headed 真机（真实 6.4GB FLV 工程 496 cue，工程副本只读驱动）：`scripts/verify_viii_round_headed.py` 三轮 **10/10 ALL PASS**——A 波形整段视图 lod4 真实级（旧=outline 57304ms/桶）、三档 zoom 峰值高度一致（12.96/12.96/12.95px，Δ≤0.02px）、整段包络非平线；B 缩略图头/中(01:09:25)/尾 paint 口径 7/7 命中、0 永久失败；C 轨高独立生效+rail 三段对齐+grape 主题。视觉证据：tmp/viii-round-20260918/*.png（视觉模型确认缩略图游戏画面 ~90% 填充、波形起伏、V/A/字 rail；像素级带方差 53-67 印证）。
- 断句真实验证：真实工程原句「对对很不错啊嗯」在列；管线级典型样例（对对很不错啊嗯→对 对 很不错啊 嗯）+ SRT/ASS 导出+保存重开空格存活实测；**真实 LLM 调用待用户真机（dev shell 无已配置密钥，与 III 轮同口径）**。
- EXE：正式构建入位 `dist/2ByteASR`（Git 23de965，Dirty=True 仅并行任务 docs 未提交，Build Truth 644 原文件/346 编译/4 主题/0 错误，SourceSHA 03756e2b 与当前源码一致）；EXE 12,775,659B / SHA256 8a42124f…；冻结 FLV 冒烟 5/5（隔离 env 冷 remux 24s/波形 34s/无残留 ffmpeg）；`--playback-audit` 全 PASS（中段 1x 实速 0.9977、片尾不回零不循环、拖拽钳界 12607501→5386572、无速度失配）。旧包 dist-prev-837f9e1-prebuild。
- 收口：PROJECT_STATE VIII 条目、studio 架构文档追记、本 plan 归档 completed。
