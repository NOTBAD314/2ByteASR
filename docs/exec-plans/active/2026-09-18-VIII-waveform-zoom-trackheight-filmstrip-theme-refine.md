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

（实施中追加）

## Decisions

- D1 波形标尺采用"稳定参考峰"而非逐视图 AGC：gain 由该 clip 全时长数据（outline 级或全量 metadata）推导，缩放不改变；绝对数字保证同一声音同一视觉强度。不采用 dB 重标尺（视觉突变大）。
- D2 轨高持久化走 project.studio_state（沿用 zoom/scroll 机制），键 `timeline_track_heights`；未设置时保持现行为（说话人量化/常量默认）。
- D3 断句 evidence 增加 `words` 键为 additive 扩展（旧工程无该键走占比路径，行为不变）；由任务明确要求"优先利用已有可靠字/词级时间戳"授权。
- D4 缩略图 failed 重试采用"代际内有限次数（3）+ 路径切换/媒体就绪全量清空"，不做无限重试。

## Blockers

（暂无）

## Progress

- 2026-09-18：四路探查完成，根因画像落档（见 Current state）。T4 根因定案（重复方法定义覆盖）。
