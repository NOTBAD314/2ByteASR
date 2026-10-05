# Studio NLE Productization / Professional Editing Pass — 交接报告（给 Astra）

> 类型：exec plan（交接/审计基线，非本轮实施记录）。
> 产出背景：2026-09-05，由 GLM 以「产品架构师 + NLE UX 审计员」身份对 Studio 做
> 代码审计 + 真实窗口截图验证（真实用户工程，含可见性断言）后撰写，作为下一轮
> 大型修改（执行者：GPT-6 Astra）的范围与约束文档。
> 证据方法：源码走读（file:line 引用）+ `tmp/nle_audit/` headed 截图（QT_QPA_PLATFORM=windows，
> 真实 autosave 工程 61min FLV 主轨 + 1080p60 MP4 叠加轨；每张截图前断言 isVisible）。
> 本文档的审计基线不改动产品代码；后续实现进度记录在 §14。

---

## 1. Executive Summary

Studio 的**编辑能力内核已经相当完整**（剃刀/合并/拖拽/跨轨/吸附/波纹/轨道头/多选 marquee/
说话人轨/自动剪气口/素材效果预览全部存在且有测试与 headed 验证），但**产品形态落后于能力**：

1. **信息架构与用户真实用法相反**：用户自己的持久化布局把左侧字幕列表、右侧工具抽屉、
   中央 cue 编辑卡**全部收起**（`studio_state.layout: cue_list_visible=false, context_collapsed=true,
   editor_visible=false`，2026-09-05 实测读取），日常只在「预览 + 时间线」里工作。默认三栏
   IA 没有赢得用户——编辑实际发生在时间线 inline editor 与视频画布上。
2. **「不回 Premiere」被导出链硬性阻断**：叠加视频轨（V2+）、transform、混合模式、绿幕抠像
   **只存在于预览合成器**；压制/导出链（`studio_render.py` / `ExportWorkspace`）完全不消费
   `project.video_tracks`（grep 实证：video_tracks 只出现在预览/UI/模型模块）。ADR-0005 决策 3
   （ffmpeg chromakey/blend 导出）**设计已定、尚未实施**。用户在 Studio 里做的多轨剪辑今天
   导出即丢失。
3. **时间线交互是"半个 NLE"**：高频操作缺最后一块——播放头拖拽 scrub（现在拖标尺=平移视图，
   `studio_timeline.py:1997-2010`）、吸附开关（恒开启）、J/K/L 默认键、时间码输入框、In/Out 点
   UI（模型有字段从未绘制）、轨道高度调节。而 ruler 对比度低到刻度不可读、时间码无小时位
   （61min 工程显示 `06:28.651`）。
4. **视觉系统三套并存**：`studio_theme.py` QSS 字面量（~110 个裸 hex、11 种字号、~20 种 padding
   模式）+ `qss_retheme` 运行时**字符串替换**换肤（新增字面量会静默保持暖色）+ `design/tokens.py`
   令牌几乎无人消费；右侧抽屉里「样式」tab 用 styleSection 卡片体系、「视频」tab 用原生
   QGroupBox——同一个 Inspector 两种视觉语言。33 个可见工具按钮中 4 对图标复用（含
   上一帧/下一帧 与 波纹合并前后 完全同图标）。
5. **播放路径仍有可感知性能余量**：每 20ms 播头刷新触发全高度重绘（paintEvent 开头全量
   fillRect + 波形 envelope Python 逐像素重建 + 字块字体度量重跑）；advanced cue 激活时每 tick
   两次全量 `stable_hash()`（deepcopy+json+sha256）；多层合成每 tick 解析两遍。剃刀/合并/撤销
   的稀疏 splice 优化（2026-09-03）**不可回退**，但 selection 全量刷新、SpeakerStateCommand
   ×4 全量 deepcopy、QC 全量扫描遗留触发点仍是欠账。

**结论**：不需要推翻任何稳定内核。需要的是一次**以时间线为重心**的产品化 vertical slice
（交互补齐 + 视觉统一 + 播放路径节流），随后补上**导出效果链**兑现"不回 Premiere"。

---

## 2. User Goal

用户原话目标（2026-09-05）：

1. Studio 整体 UI 更有高级感、成熟感，摆脱"普通 PySide6 工具软件感"；
2. 操作反馈接近 Premiere / Resolve / CapCut 桌面版；
3. 能在 Studio 内完成越来越多的视频剪辑，**识别完字幕不必回 Premiere**；
4. 保留 2ByteASR 最有价值的 AI 字幕、说话人、自动剪辑、特效字幕能力；
5. **不为重构漂亮而破坏**已稳定的播放、时间轴、Undo、字幕与渲染链路。

对 Astra 的含义：这是一个**产品化/打磨型任务**，不是重建型任务。所有改动必须带着
"用户每天会摸到吗"的判据；每一条稳定不变量（§4）优先级高于任何 UI 改进。

---

## 3. Current Studio Capability Map

布局装配（`studio_workspace.py:StudioWorkspaceBuilder.build`，92 起）：

```text
顶部工具条（back/文件名/保存态 + 打开/导入/undo/redo/字幕列表/工具面板/审核模式/
        说话人/双语/查找替换/剪辑助手/导出/压制…）
workspace_splitter (Vertical)
 ├─ upper_splitter (Horizontal, 默认 [320, 680, 440])
 │   ├─ cue_list_panel      左：字幕列表（过滤卡/搜索/表格/跳转）
 │   ├─ center_splitter (Vertical)
 │   │   ├─ video_stack      视频画布（mpv 原生 + 叠加合成器 + overlay）+ 空态/恢复卡
 │   │   │                    + review 候选条（review_summary_strip）
 │   │   └─ cue 编辑卡（editor_title/speaker/start/duration 字段行）──用户隐藏
 │   └─ context_panel       右：QTabWidget#contextDrawer 六 tab
 │        0 AI设计  1 检查  2 样式(Inspector)  3 视频(素材效果)  4 剪辑助手  5 素材(媒体池)
 └─ timeline_host           底：时间轴工具条(~25 控件) + WaveformTimeline
```

关键量化（2026-09-05 实测，窗口 1627×940，工程=用户真实 61min 双轨工程）：

- 可见 QToolButton 共 **33** 个；时间轴工具条一行 **~25 控件**（工具+单 cue 操作+transport+视图混杂）。
- 右抽屉默认宽 440 → tab 标签**纯图标无文字**（`_update_context_tab_labels`，studio_ui.py:1320-1352，
  阈值 460/510）；即便拉到 460-510 也只有两字缩写。
- 样式 tab 完整内容 **1444px**，视口 213~395px ≈ **4-7 屏滚动**、10 张卡；视频 tab 922px；
  剪辑助手 974px；AI 设计 658px。
- 用户持久化布局：`upper_sizes=[0,1723,430]`、`workspace_sizes=[784,320]`、context_tab=3（视频）。

时间线能力现状（`studio_timeline.py` + `studio_video_track.py`，详细清单见 §6 对照表）：
标尺+自适应刻度、播放头+时间 chip、按说话人派生的字幕泳道（自动高度 52/68/84/96）、
多视频轨（V1 恒最底=Premiere 语义）+ 联动音频泳道（只读波形）+ AI 候选泳道 + 标记、
字幕块拖拽/边缘 trim/跨泳道改说话人、剃刀（按住拖动预览=提交）、合并（点选+方向）、
波纹合并 Q/W、视频片段拖拽/trim/跨轨/剃刀、轨道头（启用/静音/锁定/更多/重命名/拖拽换序）、
marquee 多选、Ctrl/Shift 修饰选择、inline 文本编辑（Tab 跳相邻）、双击、吸附（播放头/邻边/
语义边界/波形静音，恒开）、Ctrl+滚轮缩放、适应窗口、跟随播放头页翻、缩略图（单中帧，异步
ffmpeg）、30+ 快捷键（可配置）。

Inspector：样式 tab（预设/文字/外观填充描边背景阴影发光/动效+高级 9 字段/应用范围/位置对齐/
当前字幕，`studio_style_controller.py:213-1045`）；视频 tab（运动 8 个 ScrubDoubleSpinBox/适配/
混合/绿幕抠像 Ultra Key/音频块，`studio_workspace.py:1298-1480` + `studio_video_flow.py:277-478`）。

AI/识别：Studio 内识别弹窗→后台芯片（四十二/四十三轮）、AI 设计面板、AI 字幕工坊（对话式
二修+演示带+档案）、特效字幕库、剪辑助手（弹幕聚类+语义双路召回+自动剪气口）、说话人管理、
复查 Review、查找替换、双语、术语。

导出：SRT/ASS/剪映文稿（`studio_subtitle_export.py`/`export_presets.py`）；压制成片 =
`ExportWorkspace` → `studio_render_queue` → `studio_render.run_render_job`（Remotion/ffmpeg，
主视频+ASS 字幕）。

---

## 4. Stable Invariants / DO NOT BREAK

以下每条都有历史事故或多轮验证背书（见 `docs/architecture/studio.md`、ADR-0001/0002/0003/0005、
PROJECT_STATE）。Astra 可以在**外围**优化它们的调用方式，但不得推翻设计本身：

1. **播放单一真相源**（ADR-0002）：`playback_clock.py` 唯一时钟权威；transport 从 active service
   派生；UI 不得维护第二份播放状态；源死亡要 revive 不只停 UI。
2. **源时间域播放不变量**（三十轮七修）：主轨播放时 mpv 画布时钟/seek/钳制/EOF/seek-ack 种子
   全在**源时间域**；画布时长=源时长；非线性序列禁止用时间轴总长 override；
   `_position_changed`/`_seek`/`restore_source_seconds` 负责双向映射。改时间线显示层时
   严禁把这些映射搬进 UI。
3. **mpv 承载主轨、永远最底层**；叠加轨走 QMediaPlayer(WMF) 合成器按 z 序绘制；
   **泳道几何与渲染 z 序同向**（reversed，V1 最底；p74d 断言锁定）；轨道换序=重写
   z_index+泳道同步、可撤销；音频行映射回所属视频轨。
4. **叠加层可见性判据**（四十六轮）：播放态=**帧龄**（age≤600ms 且 delta≤1500）而非 pts 硬
   容差；WMF 暂停态 seek=播放至目标帧自动暂停（0ms play/pause 对不渲染）。
5. **EditSequence 是时间线唯一事实源**；`edl://` 协议可播；sequence mapper 管 timeline↔source；
   删除区间经 `delete_timeline_range`/`ripple_cues`。
6. **统一 Undo 栈 + 稀疏 splice**（2026-09-03 剃刀/合并轮）：`SpliceCuesCommand` 只拷贝受影响
   cue + `StateTransaction(snapshot_cues=False)`；退化形态自动回退 `ReplaceCuesCommand`。
   **不得以"统一漂亮"为由把交互编辑改回全量路径**。
7. **剃刀预览=提交单一源**：release 一律发射 `_razor_preview()` 的 split_ms；`split_at` 无二次
   snap；`resolve_split` 共享解析（有不变量测试）。
8. **QC 分域**：≤64 受集结构编辑走 `analyze_incremental`（±2 邻域）；全量扫描只给打开工程/
   切筛选/批量。350ms 延迟链是当初 1.3s 冻结的修复，别拆。
9. **视觉双渲染**（ADR-0003）：LIVE 无条件立即发布；overlay 所有权重建单帧完成；ASS 与
   Advanced 前景互斥；web-live 会话门（迟到帧拒收）；publish 侧媒体门（换工程清场）。
10. **Web theme 条带预渲染范式**：record-once→replay；`WebStripStore` LRU；`GLOBAL_PAGE_LOCK`
    串行录制；生成期时间轴铁律（禁 infinite/锚 --wt-dur/CSS 括号配对硬门）。
11. **效果契约 ADR-0005**：`VideoClip.effects`（blend 6 值+chromaKey 全钳制，旧工程兼容）；
    `normalize_clip_effects` 是唯一进出通道；预览=numpy 色键+CompositionMode（≤720p 代理）。
12. **识别后台语义**（四十二/四十三轮）：启动路径不得残留盖住 overlay 的模态；取消必须有
    原地可见反馈；完成时 autosave 代次对比 + final cue_delta 基线替换（保留编辑分支）。
13. **代理管线**：非主轨层 FLV 等容器优先 mp4 代理（GLOBAL_MEDIA_SERVICE，5s manifest 记忆）。
14. **子进程纪律**：一切子进程经 `twobyteasr/processes.py`；Studio 模块禁直接 subprocess。
    QImage 解码在 worker 线程；waveform 后台线程；拖拽经 `set_dragging` 资源治理。
15. **用户数据契约**：`.2byteasr` 工程格式、识别结果 schema、settings schema 改动需任务明确
    要求；`reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR` 绝对不动。
16. **autosave/save/undo 归属**：save/autosave 必须留在 `studio_ui.py`（拆分轮约定）；
    说话人/样式/工程结构变更共享统一 Undo 并原子刷新时间轴/列表/工程。
17. **EXE Build Truth**：UI 结论必须 headed 真窗口+截图（合成测试≠用户所见）；发版 EXE 需
    staging 冒烟+swap+frozen identity 复核。

---

## 5. UX & Visual Diagnosis

（每条都来自 2026-09-05 真实窗口截图 + 代码定位；截图在 `tmp/nle_audit/shots*/`，临时产物不入库。）

### 5.1 信息架构

| 观察 | 证据 | 判定 |
|---|---|---|
| 用户把三块面板全收起，只留预览+时间线 | 工程 `studio_state.layout`：`cue_list_visible=false`、`context_collapsed=true`、`editor_visible=false`、`upper_sizes=[0,1723,430]` | **默认 IA 与用户重心倒挂**：时间线是真正的工作重心，两侧面板是"按需查阅"而非"常驻工作区" |
| 时间轴工具条 25 控件一行混四类职责 | `studio_workspace.py:726-812`：选择/剃刀/合并工具 + 拆分/合并/波纹×2/删除 + 智能修轴/循环 + AI 优化/重识别/更多 + 上一帧/播放/下一帧/时间码/倍速/音量 + 缩放×2/适应/波形/跟随 | NLE 惯例是**工具左/transport 中/视图右**三分区；单 cue 操作（智能修轴/循环/AI 优化/重识别）不该占常驻位 |
| 顶栏+时间轴工具条共 33 个可见 QToolButton | 实测计数 | 认知负荷高；主操作（播放、剃刀、导出）不突出 |
| 右抽屉 6 tab 里有 2 个不是 Inspector 性质 | 素材=媒体池、剪辑助手=分析工作流；视频 tab 只在选中视频片段时自动切入（好事） | tab 语义混杂：属性检查器 vs 工作流面板 vs 资产浏览器混在一列 |
| tab 标签默认纯图标 | `studio_ui.py:1320-1352`（宽<460 图标态，默认 440） | 6 个图标无法建立"样式/检查/AI"的心智映射，新用户靠 tooltip 试错 |
| 中央 cue 编辑卡整卡被用户隐藏 | `editor_visible=false` + 字段全关（speaker/start/duration/language 都 false） | 字段行式编辑器没赢过时间线 inline editor；两套编辑入口并存 |

### 5.2 视觉/设计系统

- **主题机制是"事后字符串替换"**：QSS 以暖色字面量写死，`qss_retheme.py:303-317` 运行时把
  ~200 个已知 hex 替换为当前主题 token（`_HEX_TOKENS` 表 23-297）。**任何新增字面量若不在表里，
  深色主题下静默保持暖色**——这是视觉漂移的机制性根源。Astra 若新增 UI，必须走 token 插值
  QSS 模板（`build_studio_qss` 已是 f-string，可扩展），不要再写字面量。
- **令牌存在但没人用**：`ui_theme.py:49-61` 的 RADIUS_*/SPACE_*/CONTROL_HEIGHT 与
  `design/tokens.py` 的 SPACE_SCALE/TYPE_SCALE 基本未进 QSS；实际是 11 种字号、~20 种 padding
  模式、9 种半径散落各规则（studio_theme.py 内计数）。
- **三种字段高度并存**：输入 32px（SECONDARY_SURFACE_QSS）/ `STYLE_FIELD_HEIGHT=38`
  （style controller）/ design 控制 QSS 28-32px。同一屏里输入控件高度不一致。
- **Inspector 两种语言**：样式 tab=styleSection 卡片（QFrame+QToolButton 折叠头，受 QSS token
  规则管）；视频 tab=原生 QGroupBox+QGridLayout（`studio_workspace.py:1311/1383/1400`），
  `QFrame#styleSection` 选择器根本不适用——同抽屉两个 tab 像 two apps。绿幕取色钮是裸
  QPushButton+内联 stylesheet（studio_video_flow.py:311-313）。
- **图标复用与语义冲突**（`studio_workspace.py:743-772`）：剃刀工具与"拆分当前字幕"同为
  `fa5s.cut`；合并工具与"与下一条合并"同为 `fa5s.link`；**上一帧/下一帧（fa5s.step-backward/
  forward）与波纹向前/向后合并完全同图标**——四个按钮两对撞脸。
- **轨道头**：`_paint_video_track_header`（studio_video_track.py:173-238）先画 `track_id`（粗体
  10pt），再画 `track_name or track_id`（8pt）——**未命名轨道渲染成 "V2/V2" 双写**；音频泳道
  头 18px 高里图标列放不下（截图见截断）。
- **标尺**：34px 条带内刻度对比度过低（视觉评审原话"几乎不可见的灰色幽灵"），61min 工程
  时间码 `06:28.651` 无小时位、无帧位。
- **空态/工程库**做得好（吉祥物+品牌区+最近工程，vision 评审正向）——说明团队有能力做
  polished 表面，问题在系统化而非能力。

### 5.3 高级感判据（对照用户给的清单）

| 维度 | 现状 |
|---|---|
| Typography hierarchy | 弱：11 种字号无 1-2-3 体系；meta 字 10-11px 与正文 13px 差异不足；"AI 设计"标题 27px+机器人 emoji 是唯一强层级，但风格跳脱 |
| Spacing rhythm | 无比例：padding 字面量 ~20 种模式；卡片内 4/6/7/8/10/13px 混用 |
| Density | 时间轴工具条与样式 tab 两极：前者过密（25 控件），后者过疏（1444px 长卷只有 10 卡，大量留白+折叠组嵌套） |
| Surface hierarchy | 样式 tab 卡片体系尚可；视频 tab 无体系；时间线面板与上方预览区分隔弱 |
| 状态设计 | hover 有局部高亮；**pressed/selected/disabled 系统性缺失**（样式 tab 一批行是纯文本+数值，无 hover/选中态，vision 抓到"外观"表头加了已废弃的 v2 chip） |
| Icon consistency | FontAwesome 全线（好），但复用冲突（坏） |
| Empty state | 工程库好；视频画布空态（拖拽导入区）尚可 |
| Toolbar hierarchy | 无分区、无主次、无 stretch 分隔语义 |
| Professional NLE feeling | 时间线区域已具雏形（暗色泳道/波形/块配色克制）；**chrome（工具条/抽屉/表单）还是"管理后台"气质** |

---

## 6. Timeline / NLE Gap Analysis

以 Premiere/Resolve/CapCut 桌面版为参照（**不照抄外观，只对齐交互语义**）。
"✅"=已有且有验证；"⚠️"=部分；"❌"=缺。

### 6.1 已具备（不要再重复实现）

| 能力 | 位置 |
|---|---|
| 多视频轨 + z 序（V1 最底）+ 轨道头换序（拖拽，可撤销） | studio_timeline.py:437-484/2391-2410；studio_media_pool.py:432 |
| 轨道头启用/静音/锁定/重命名/更多菜单 | studio_timeline.py:2046-2053/2265 |
| 字幕轨=说话人泳道（自动高度、跨泳道拖拽改人） | :804-844/2516-2541 |
| 音频泳道（波形，联动视频轨、只读） | :1036-1183 |
| 标尺+自适应刻度+播放头+时间 chip | :1387-1416/1677-1692 |
| Zoom（Ctrl+滚轮锚点缩放）/适应窗口/横向滚动/跟随页翻 | :2737-2749/623-635 |
| 吸附（播放头/邻 cue 边/词边界/VAD/波形静音，含 tooltip） | :937-970；studio_timing.py:233-246 |
| clip selection 单/多/Ctrl/Shift/marquee（字幕+视频轨） | :2172-2238/2655-2716 |
| 字幕块拖拽/边缘 trim/最小 50ms/预览即结果 | :2533-2541 |
| 视频片段拖拽/trim/跨轨重挂/主轨拒绝 | :2124-2140/2601-2624 |
| 剃刀（按住拖动实时预览卡=提交值；空白锚定；跨字幕重锚） | :2361-2379/2552-2566 |
| 合并（点选+方向拖/两点配对；波纹 Shift+Q/W） | :2202-2216/2567-2588 |
| 删除/波纹删除（自动剪气口=VAD→delete_timeline_range+ripple_cues 可撤销） | studio_autocut.py；studio_edit_sequence.py:754-828 |
| inline 文本编辑（Tab 跳相邻） | :2280-2350 |
| 缩略图（单中帧，异步+磁盘缓存） | studio_video_track.py:66-153 |
| source/timeline 时间映射（剪头后内容正确） | 三十轮七修 + sequence mapper |
| 标记（ painted）/倍速/音量/循环 cue/智能修轴 | :1300-1309 |
| 快捷键体系（30+，可配置对话框） | studio_shortcuts.py；studio_ui.py:848-900 |

### 6.2 缺口（按"每天会碰"排序）

| # | 缺口 | 现状证据 | 用户感知 |
|---|---|---|---|
| G1 | **播放头拖拽 scrub** | 标尺 drag=middle/ruler **pan**（:1997-2010），点击才 seek（:2628-2647）；无 drag handle | NLE 肌肉记忆第一件事；现在拖标尺视图平移，直觉全错 |
| G2 | 吸附开关（S 磁铁）、波纹模式开关 UI | snap 恒开（:937）；ripple 隐含在操作里 | 想临时关吸附/区分波纹删除只能盲操作 |
| G3 | J/K/L shuttle 默认键 + 时间码输入框（go-to TC） | shuttle 存在但是可配置序列非默认 JK/L（studio_ui.py:875-877）；无 TC 输入 | 高频导航全靠鼠标 |
| G4 | In/Out 点 UI | 模型有 `in_point_ms/out_point_ms`（studio_edit_sequence.py:325-326）**从未绘制**；I/O 快捷键只喂给剪辑助手候选 | "标一段导出/循环"无处落 |
| G5 | 轨道高度调节（拖分隔条/预设档） | 高度全是常量/自动档（:157-165/832-844） | 长工程想要大波形/小字幕轨 |
| G6 | 时间码格式与双显示 | 单 chip `mm:ss.mmm` 无小时位（61min 工程）；无 timeline/source 双 TC（映射存在但不显示） | 定位沟通成本高 |
| G7 | ruler 可读性 | 刻度对比度过低（截图评审）；主刻度无背景条 | 时间轴不像"专业工具的刻度尺" |
| G8 | 音频独立编辑（gain/fade/独立音乐轨/keyframe） | 音频泳道只读（:1124-1180）；无 gain UI | 加 BGM/调音量必须回 Premiere |
| G9 | 基础转场（交叉溶解） | 无 | 成片感断层 |
| G10 | 片段速度/不透明度 keyframe | effects 是常量值（ADR-0005 故意不做 keyframe） | 高级运动效果出不去 |
| G11 | per-clip 上下文工具条（选中浮条） | 无；属性全在右抽屉视频 tab | 选中→改参数动线长 |
| G12 | 源监视器（source monitor 双视图） | 无 | 粗剪范式用户会想念，但可后置 |

### 6.3 导出链断层（单独强调）

`project.video_tracks` 的消费方 grep 全集：`audio_playback_graph / studio_media_commands /
studio_media_pool_ui / studio_project / studio_media_flow`（+运行时审计模块）——**没有任何
render/export 模块**。即：叠加轨片段、transform（位置/缩放/旋转/不透明度）、混合模式、
绿幕抠像，预览可见、**导出全丢**。ADR-0005 决策 3（ffmpeg chromakey/blend + 离屏 alpha
中间轨 + overlay 进主轨，复用分段并行框架）已设计未实施。这是"不回 Premiere"目标的
**最大单点阻断**。

---

## 7. Interaction & Performance Diagnosis

（热路径已由代理逐行核对；以下是 Astra 需要知道的清单，**优化时不得违反 §4 不变量**。）

### 7.1 播放每 20ms tick 的成本链

`_flush_pending_playhead`（studio_playback_flow.py:101-115，20ms 常驻 timer）→ `_apply_project_playhead`（:117-171）：

1. **时间线重绘**：`set_playhead` 已做 92px 双窄条失效（studio_timeline.py:737-747，好），
   **但 paintEvent 第一行 `fillRect(self.rect())` 全量清底**（:1185-1189），且播放头条带全高，
   早退分支（V1-only/header-only）全不适用 → 实际全路径重绘：视频轨、标尺刻度、全部可见
   cue 块（每块 QFontMetrics 重跑，:1625-1637；`_text_layout_cache` 建了**从未读**=死缓存）、
   **波形 envelope 每次从 memmap 读窗+Python 逐像素 min/max+QPainterPath 重建**（:1154-1176）。
2. **advanced cue 激活时**：每 tick 两次全量 `live_snapshot.stable_hash()`（deepcopy asdict+
   json.dumps+sha256；studio_advanced_flow.py:1932/1971）。
3. **多层合成**：`_multitrack_preview_layers` 每 tick 解析两遍（video_flow.py:1070-1119 与
   set_compositor 的 :1293）+ 每层 append ClipTimeTrace（deque 4096）。
4. 位置 label/slider 更新（便宜）；follow-selection 只在 cue 边界变化触发（好）。

**低风险优化方向**（不动数据模型）：paintEvent 去全量 fillRect（用 dirty region 内清底）、
波形 envelope 按 (track, window, zoom-level) 缓存 QPixmap、字块文本布局缓存真正启用、
stable_hash 传引用复用、层解析合并为一次。

### 7.2 选择→刷新扇出

- 时间线框选 `set_selection_scope` = **全量 update()**（:774-782；对比单选 `set_selected` 是
  partial invalidate）。
- cue 表格单击：`_table_activated`（select_cue+精确 mpv seek）**叠加** `selectionChanged`→
  `table_selection_changed`（scope+全量时间线 update+`_load_style_inspector`）→ **一次点击
  inspector 可能跑两遍 + 一次 seek**（studio_ui.py:1768-1770；studio_cue_controller.py:150-166）。
- `_load_style_inspector`（style controller:2426-2589）in-place 更新 ~45 控件（好），但每次
  deepcopy 样式源 + VisualDesignGraph 解析 + 混合值全选扫描 + StyleRecipe 重建。
- **播放期间 follow-selection 每次换 cue 都 `scrollTo(PositionAtCenter)`**（cue_controller:424-432，
  在 playing_follow 守卫之外）——表格持续滚动抢注意力+开销。

### 7.3 Undo 深拷贝欠账

- `SpeakerStateCommand` 家族（Set/Merge/Assign/SetHost/Visibility）**init ×2 + apply ×2 全量
  cues deepcopy**（studio_commands.py:616-624）；AssignSpeaker 是时间线改说话人路径——高频。
- `ReplaceCuesCommand` 仍是合法回退路径（非相邻/乱序/导入/安全修复）——保留，但注意别让新
  操作误入。
- `EditSequenceCommand`（media graph）sequence deepcopy ×3；cues 仅变更时拷贝（razor 已走零拷贝）。

### 7.4 遗留全量扫描触发点

QC 增量路由存在（consume_state_delta），但 legacy `changed()` 兼容提交仍标 CUE_MODEL 全量
（cue_controller:553-579），BatchTimingCommand、时间偏移、若干样式流程走它 → 350ms 后
`analyze_all` + `build_safe_fix_plan`（内含 `copy.deepcopy(project.cues)`，studio_qc.py:1132）
在 GUI 线程。350ms flush 还做 O(N) `_refresh_cue_list_summary` 与重叠计数。

### 7.5 其它

- advanced overlay 非 web 路径每帧 GUI 线程：composite+QPixmap+toImage+bbox+RGBA 磁盘写+
  IPC（studio_live_canvas.py:480-552；web-live 已有发布线程路径）。
- 死代码：`_text_layout_cache`、`_waveform_pairs`、`_waveform_track_height`、
  `studio_style_panel._style_panel`（整个 legacy builder）、studio_theme 11px tier。
- hover mouseMove 每 move 重建 `_audio_track_rects/_video_track_rects/_track_layout` 三个
  dict（:2470-2493）。

---

## 8. P0 / P1 / P2 Priorities

### P0（马上做，用户立刻能感到"变高级、更好剪"）

**P0-1 Timeline Professional Interaction Pass**
- 当前问题：G1-G7（§6.2）+ 工具条混杂 + 图标撞脸 + 轨道头 V2/V2。
- 用户感知：拖标尺不能 scrub、不能关吸附、没有 JK/L 和时间码输入、刻度看不清、25 个按钮
  一行平铺。
- 根因：时间线是逐轮按需求长出来的（剃刀轮/合并轮/四十四-四十六轮），从未做一次
  "作为 NLE 中心表面"的整体交互与视觉设计。
- 方案：
  a. **工具条三分区**：`工具组（选择V/剃刀C/合并B/抓手H?） | transport（J/K/L·上一帧/播放/下一帧·时间码 TC 输入框·倍速·音量） | 视图（吸附磁铁开关·缩放滑杆+适应·波形·跟随）`；单 cue 操作（智能修轴/循环/AI 优化/重识别/更多）移入 cue 右键菜单+选中浮条；
  b. **播放头拖拽 scrub**：标尺 press+drag=连续 `_seek`（复用既有 seek 链路与消抖，暂停态走四十六轮"播放至目标帧自动暂停"路径），拖动中显示 TC chip；中键/空格+drag 保留为平移；
  c. 吸附开关（S，状态落 QSettings）、J/K/L 设为默认序列（保留可配置）、时间码输入框（回车 go-to，hh:mm:ss.ms 解析）、轨道高度档位（S/M/L 循环或分隔条拖拽，落 studio_state）；
  d. **视觉**：ruler 刻度对比度+主刻度背景条；时间码加小时位；轨道头默认名（"主视频轨/叠加轨 N"+文件名缩写）消灭 V2/V2；音频头图标适配 18px；修 4 组撞脸图标；选中/锁定态的边框语义统一。
- 涉及文件：`studio_workspace.py`（工具条装配）、`studio_timeline.py`（ruler 交互+paint+头）、
  `studio_ui.py`（快捷键+`_update_context_tab_labels` 邻区）、`studio_shortcuts.py`、
  `studio_project_controller.py`（layout state 持久化扩展）、`studio_theme.py`（token 化样式）。
- 风险：中；scrub 高频 seek 必须走已有 20ms 合并+seek-ack 门控，严禁直连 mpv 命令风暴。
- 碰稳定核心：碰表面（paint/输入/装配），不碰 §4.1/4.2/4.5 的内部；快捷键改动必须迁移存量
  用户自定义（参考四十四轮 M→B 迁移先例）。
- 验收：headed 脚本断言（拖标尺 500ms 内 seek 生效+帧落位；吸附开关翻转 snap 行为；
  TC 输入 go-to；轨道头无重复 id 渲染）+ 像素对比 ruler 可读性 + 快捷键回归。

**P0-2 Playhead Path Performance（含 7.1/7.2 修复）**
- 当前问题：§7.1 全高重绘链 + §7.2 扇出。61min 双轨工程播放期间时间线 CPU 占用可观，
  拖拽时偶发掉帧的用户观感来源之一。
- 用户感知：长工程播放不如 mpv 本身顺滑；点选字幕偶发顿挫。
- 方案：paintEvent 去 fillRect 全清（region 内清底）；波形 envelope QPixmap 缓存
  （key=track+window+LOD level，LOD 选择已有）；启用/删除 `_text_layout_cache`；
  stable_hash 每 tick 复用一次；`_multitrack_preview_layers` 每 tick 只解析一遍；
  follow-selection 播放期不 scrollTo（或节流 500ms）；cue 表单击扇出去重
  （_table_activated 与 selectionChanged 合并）；`set_selection_scope` 改 partial invalidate。
- 涉及文件：`studio_timeline.py`、`studio_playback_flow.py`、`studio_advanced_flow.py`、
  `studio_video_flow.py`、`studio_cue_controller.py`、`studio_cue_table.py`。
- 风险：低-中；全部是显示层，有既有 headed/probe 工具可量化（profile_studio_interaction_latency.py）。
- 碰稳定核心：不碰（纯展示/节流）。
- 验收：60s 播放期间 paintEvent 平均耗时对比（前后基线落 tmp 报告）；点选字幕 p95 延迟；
  剃刀/合并/undo 既有 headed 全绿复跑。

**P0-3 Inspector 体系统一（视频 tab 并入 styleSection 体系 + 状态设计）**
- 当前问题：§5.2 双语言 Inspector；视频 tab scrub 无 undo 宏（仅 valueChanged/editingFinished，
  studio_workspace.py:1317-1326）；样式 tab 1444px 长卷（4-7 屏）无主次。
- 用户感知：两个 tab 像 two apps；调绿幕拖数值不能一步撤销；找参数靠滚。
- 方案：视频 tab 重建为 styleSection 卡（复用折叠头/受 QSS token 管）；ScrubDoubleSpinBox
  统一接 scrubStarted/scrubFinished 宏（对齐 style controller:1016-1017 模式）；样式 tab 做
  **渐进披露**：常用三卡（预设/文字/外观）常驻+「高级」收纳（动效高级 9 字段/位置/当前字幕
  已是折叠组，再进一步）；行 hover/selected 态补齐；绿幕取色钮换 StyleColorButton。
- 涉及文件：`studio_workspace.py:1298-1480`、`studio_video_flow.py:277-478`、
  `studio_style_controller.py`、`studio_style_widgets.py`、`studio_theme.py`。
- 风险：低；纯面板层。
- 碰稳定核心：不碰（effects 契约本身不动，只动控件宿主）。
- 验收：headed 截图同抽屉两 tab 视觉一致性（token 采样像素）；scrub 拖动落一个 undo 步
  （undo 栈断言）；既有 p74d/round45 21 项回归绿。

**P0-4 Design Token 收敛（机制级，一轮做透）**
- 当前问题：qss_retheme 字符串替换机制 + 110 裸 hex + 11 字号 + 3 种字段高度（§5.2）。
  不先修这个，P0-1/3 的新样式会继续制造不一致。
- 方案：STUDIO_QSS 全量 f-string token 化（`build_studio_qss` 已有骨架）；建立字号 3 档
  （meta 11/body 13/title 15-section）与间距档（4/8/12/16/24=SPACE_SCALE）只允许引用；
  字段高度统一 34px；`qss_retheme._HEX_TOKENS` 冻结不再扩充（新增样式必须走模板）；
  死代码清理（legacy `_style_panel`、11px tier、`_text_layout_cache` 若 P0-2 不启用则删）。
- 涉及文件：`studio_theme.py`、`ui_theme.py`、`design/tokens.py`、`qss_retheme.py`、
  `studio_style_panel.py`。
- 风险：中——QSS 全量替换可能引出隐藏依赖；必须四主题（warm/plum/lavender/slate）截图
  全表面对比（`capture_studio_secondary_surfaces.py` 可复用）。
- 碰稳定核心：不碰。
- 验收：四主题 × 主要表面截图对比无暖色残留（像素采样断言）；SECONDARY/STUDIO QSS 内
  裸 hex 计数归零（CI 可 grep 门）。

**P0-5 效果导出链落地（ADR-0005 决策 3）**——若 Astra 第一轮容量允许，或作为 P0 尾
- 当前问题：§6.3，叠加轨/transform/混合/抠像导出全丢。
- 用户感知：在 Studio 里摆好画中画+绿幕，导出的成片里没有——**最伤"不回 Premiere"承诺**。
- 方案：按 ADR-0005 决策 3 实施——叠加轨离屏渲染带 alpha 中间轨（复用代理/分段并行框架）→
  ffmpeg `chromakey`/`blend=all_mode` 滤镜 → overlay 进主轨；transform（位置/缩放/旋转/透明度）
  映射 ffmpeg `crop/scale/rotate/format=rgba/colorchannelmixer` 组合；导出对话框明示
  "含叠加效果"清单与降级路径（某效果不支持时列表点名）。
- 涉及文件：`studio_render.py`（RenderJob 扩展）、`studio_render_queue.py`、`export_presets.py`、
  `studio_export_ui.py`、ADR-0005。
- 风险：高（视频管线），必须小步：先 transform-only 静态导出 → blend → chroma；每步 headed
  像素断言（合成器像素 vs 导出帧像素一致性）。
- 碰稳定核心：**是**（渲染链）——改动必须加在 RenderJob 输入组装层，不动 Remotion 字幕段
  并行框架与段缓存。
- 验收：合成工程（主轨+V2 画中画+绿幕+blend）导出后 ffmpeg 抽帧像素断言四象限；
  现有字幕压制链回归全绿（无 effects 工程输出字节级不回归要求可放宽为视觉等价）。

### P1（下一阶段：NLE 工作流增强）

- **P1-1 In/Out 点 + 区间操作 UI**：ruler 绘制 I/O 护罩（模型字段已在）、I/O 快捷键落时间轴
  （当前喂剪辑助手）、"仅导出 In-Out"/循环播放 In-Out；顺带把标记加拖拽/右键管理。
- **P1-2 音频编辑 lite**：独立音频 gain 控件（轨道头/属性面板）+ 片段淡入淡出手柄（数据面
  需扩展 AudioTrack——schema 变更走工程版本迁移，先在 plan 里定契约）；音频泳道 hit-test。
- **P1-3 Undo/刷新欠账清偿**：SpeakerStateCommand 稀疏化（受影响 cue 集）；legacy `changed()`
  提交迁移 delta 协议；`build_safe_fix_plan` deepcopy 出 GUI 线程。
- **P1-4 时间线上下文浮条**（G11）：选中 cue/片段时画布或时间线浮出 3-5 个最相关动作
  （拆分/合并/循环/AI/属性），把时间轴工具条继续瘦身。
- **P1-5 源/时间轴双时间码显示 + 缩略图条带增强**（cut edge filmstrip）。
- **P1-6 样式 tab 信息架构二阶段**：master-detail（左列表选节/右内容）或查询框，消灭 4-7 屏滚动。

### P2（以后再做的高级能力）

- 转场系统（交叉溶解/黑场，数据+预览+导出三面）；keyframe（不透明度/缩放/位置曲线）；
  源监视器与三点编辑；音频 ducking/自动闪避（主播声轨优先）；速度曲线（时间重映射）；
  轨道预设/布局模板；完整深色专业主题（NLE 全暗 chrome——当前四主题以浅色为主）；
  效果插件接口（用户此前表达过"本项目不支持也可以额外写接口"的开放度，参考 JS 动效方向）。

---

## 9. Recommended Astra First Implementation Slice

**「Timeline-First Professional Pass」= P0-1 + P0-2 + P0-4（先做 token 收敛的前置部分）**

一次大型修改机会的最优切割：**把时间线区域（工具条+标尺+播放头+轨道头+选择反馈）做成
整个应用里最像专业 NLE 的表面，同时把它的播放/交互性能余量清掉。**

理由：

1. **用户自己的布局已经投票**：左右面板+编辑卡全收起，时间线是唯一常驻工作面——把第一轮
   投在这里，"高级感"和"更好剪"同时命中，且不赌用户会不会用某个新面板。
2. **vertical slice 完整**：一个区域（时间线）× 三个层（交互/视觉/性能），不横跨十几个子系统；
   数据模型零改动，EditSequence/Undo/播放真相源全部原样。
3. **不碰最高风险面**：导出链（P0-5）单独成轮——它碰渲染稳定核心，与本轮隔离后各自可回退。
4. **验证协议现成**：剃刀/合并轮的 headed 基建（verify_razor_merge_headed.py 等）、
   profile_studio_interaction_latency.py、四主题截图对比全部可复用。

**范围界定（做什么/不做什么）**：
- 做：时间轴工具条三分区重组+图标审计；播放头拖拽 scrub；吸附开关；J/K/L 默认键+时间码
  输入；轨道高度档位；ruler/轨道头/时间码视觉修复；选择态视觉；playhead 重绘路径节流
  （fillRect/波形缓存/文本布局缓存/stable_hash 复用/双解析合一/表格滚动守卫）。
- 顺带（小）：死代码删除（`_waveform_pairs`、legacy `_style_panel`）。
- **不做**：Inspector 重构（P0-3 二轮）、QSS 全量 token 化（P0-4 主体二轮，本轮只要求新增
  样式走 token 模板）、导出效果链（P0-5 独立轮）、任何 schema 变更、音频编辑。

**建议执行顺序**（每步可独立验证+提交）：
1. 性能先行（P0-2）——先把基线测出来（profile 脚本落 tmp），修完复测，避免后面视觉改动
   掩盖性能归因；
2. 工具条重组+图标（纯装配层，低风险）；
3. scrub+吸附开关+JK/L+TC 输入（交互核心，headed 断言密集）；
4. ruler/轨道头/选择态视觉（像素对比）；
5. 轨道高度档位+layout state 持久化；
6. 回归全量：剃刀/合并 headed、四十四-四十六轮 headed、时间线工具交互单测、快捷键迁移。

---

## 10. Concrete Files / Classes Astra Should Inspect

| 文件 | 关注点 |
|---|---|
| `twobyteasr/studio_timeline.py` | `WaveformTimeline`（:131）全类：paintEvent（:1185+）、`_snap_time`（:937）、ruler 交互（:1997-2010/:2628-2647）、`set_playhead`（:737）、`_speaker_lane_geometry`（:804-844）、轨道头 action 布局（:492-497/:2046-2053）、拖拽提交信号族（:2601-2624） |
| `twobyteasr/studio_workspace.py` | `StudioWorkspaceBuilder.build`：顶部工具条（:146-304）、时间轴工具条（:726-812）、`_video_transform_panel`（:1298-1480）、`_update_context_tab_labels` 的宽度分级邻区（studio_ui.py:1320-1352） |
| `twobyteasr/studio_playback_flow.py` | 20ms flush（:88-115）、`_apply_project_playhead`（:117-171）、shuttle（:562-589） |
| `twobyteasr/studio_advanced_flow.py` | `ensure_active_subtitle_renderer`（:1839-2017，stable_hash 双打点） |
| `twobyteasr/studio_video_flow.py` | `_multitrack_preview_layers`（:1070-1119）、`_sync_video_compositor`（:1257+）、效果控件 round-trip（:277-478） |
| `twobyteasr/studio_cue_controller.py` | follow-selection scrollTo（:424-432）、`table_selection_changed`（:150-166）、QC delta 路由（:499-579） |
| `twobyteasr/studio_cue_table.py` | `CueTableModel.refresh` 全量 vs `refresh_cue` 单行（:180-196） |
| `twobyteasr/studio_commands.py` | `SpliceCuesCommand`（:372-480）**只读不改**、`SpeakerStateCommand` 家族（:616+，P1-3 目标） |
| `twobyteasr/studio_theme.py` / `ui_theme.py` / `design/tokens.py` / `qss_retheme.py` | token 体系与 retheme 机制（P0-4） |
| `twobyteasr/studio_style_controller.py` | `_style_panel_p213`（:213-1045）、`_load_style_inspector`（:2426-2589） |
| `twobyteasr/studio_video_track.py` | `_paint_video_track_header`（:173-238，V2/V2 根因）、缩略图缓存（:66-153） |
| `twobyteasr/studio_shortcuts.py` + `studio_ui.py:848-900` | 快捷键注册与迁移先例（四十四轮 M→B） |
| `twobyteasr/studio_render.py` / `studio_render_queue.py` / `export_presets.py` | P0-5 导出链落点（当前不消费 video_tracks） |
| `docs/adr/0005-clip-effects-subsystem.md` | 效果契约与导出设计 |
| `docs/VERIFICATION.md` | headed 协议、GDI 坑、单文件跑测试纪律 |
| 验证基建 | `scripts/verify_razor_merge_headed.py`、`scripts/profile_studio_interaction_latency.py`、`scripts/capture_studio_secondary_surfaces.py`、`tmp/nle_audit/capture_nle_audit*.py`（本轮审计脚本，可复用可删） |

---

## 11. Acceptance Criteria（第一轮 = §9 slice）

1. **Scrub**：headed 真实工程，标尺按下拖动 → 300ms 内首次 seek 生效、拖动全程播头跟随、
   松开后帧精确落位（暂停态走"播放至目标帧自动暂停"路径，帧龄判据不回退）；
   平移手势（中键/空格+drag）不回归。
2. **吸附开关**：S 键/磁铁钮翻转后 `_snap_time` 行为可观测变化（headed：拖 cue 到非吸附位
   落点差异）；状态持久化（studio_state）。
3. **J/K/L**：默认序列生效（连按 J 两次 2x 倒放、K 停、L 2x 正放）；存量用户自定义键不迁移
   覆盖（有自定义时尊重自定义）。
4. **时间码**：输入框 go-to（hh:mm:ss.ms 与 mm:ss.ms 均可）；显示含小时位；ruler 主刻度
   对比度像素断言（前景/背景 ΔL ≥ 阈值，阈值在实现时以四主题截图定）。
5. **轨道头**：未命名轨道不再出现 id 双写；默认名含语义（主视频轨/叠加轨）；音频头图标
   完整显示；4 组撞脸图标消除（截图对比）。
6. **工具条**：三分区布局截图评审；可见按钮数下降（目标 ≤22）；单 cue 操作入口在右键菜单
   全部可达（动作清单逐一勾验）。
7. **性能**：61min 双轨工程播放 60s，`paintEvent` 平均耗时较基线下降 ≥40%（profile 脚本
   前后对照落 tmp 报告）；播放期间 cue 表不再每换 cue 滚动到中心；advanced cue 工程播放期
   stable_hash 调用频次减半（探针计数）。
8. **回归**：`verify_razor_merge_headed.py` 全绿；round44/45/46 headed 复跑全绿；时间线工具
   交互与 timing 单测绿；快捷键设置对话框可用（存量 bug 已修的不再回归）；四主题下时间线
   区域截图无暖色残留。
9. **不动验证**：EditSequence/undo 行为单测（test_studio_commands/test_studio_cue_controller）
   全绿不改码；`p74d` 泳道/z 序断言不变。

---

## 12. Regression / Risk Checklist

- [ ] 播放单一真相源：任何 scrub/transport 改动只经 `_seek`/playback_clock，不直连 mpv（ADR-0002）。
- [ ] 源时间域：scrub 的 seek 目标经 timeline→source 映射；seek-ack 门控种子仍用源目标（三十轮⑥）。
- [ ] 暂停态 scrub 走四十六轮"播放至目标帧自动暂停"，不得回退 0ms play/pause 对。
- [ ] 泳道/z 序同向不变（p74d 断言）；轨道头改动不破坏拖拽换序+撤销。
- [ ] 快捷键新增/改默认必须带存量迁移（先例：M→B）。
- [ ] `studio_state.layout` 新字段向后兼容（旧工程缺省=现默认）。
- [ ] 性能改动不引入 GUI 线程新同步 IO；波形缓存键含 LOD level 防错层。
- [ ] 删除死代码前 grep 全引用（`_waveform_pairs` 等确认零调用再删）。
- [ ] QSS 改动四主题全截图对比（暖色残留扫描）。
- [ ] UI 结论一律 headed 真窗口+可见性断言截图（截图隐藏面板=评审假阴性，历史教训）；
      本轮 `tmp/nle_audit/` 脚本模式可复用。
- [ ] 提交纪律：每个可验证里程碑分块 commit；临时脚本只进 tmp/。
- [ ] 完成定义：跑测试→headed/像素验证→逐条核对本文件验收→更新 PROJECT_STATE→
      架构文档（studio.md 如涉及）→本 plan 移 completed。

---

## 13. Open Questions Only If Truly Unresolvable From Repo

（审计中无一阻塞项；以下两条是实现期决策，不阻塞开工，列出供 Astra 与用户确认偏好。）

1. **第一轮容量取舍**：P0-5（导出效果链）是否要与 §9 slice 并行开小分支先做 transform-only
   静态导出？用户目标 3 的痛感在导出，但风险隔离建议串行——需用户拍板优先级。
2. **默认布局是否反转**：既然用户自己收起两侧面板，新工程默认是否改为「预览+时间线最大化、
   面板首次使用再展开」？这改变新用户第一印象，属产品决策。

---

## 附：本轮审计产物索引（临时，不入库）

- 截图：`tmp/nle_audit/shots/`（首轮）、`shots2/`（默认布局+用户布局）、`shots3/`（抽屉完整滚动内容）、`metrics.json`
- 脚本：`tmp/nle_audit/capture_nle_audit{,2,3}.py`（可复用的 headed 审计模式）
- 视觉评审结论已吸收进 §5/§6；无独立报告（遵循"默认不写新 REPORT"）。

## 14. Implementation Progress（2026-09-05 continuation）

- [x] 标尺左键连续 scrub；`Shift+左键` 与中键保留时间轴平移。
- [x] 吸附开关（工具条 + `S`）接入 `_snap_time`，并持久化到
  `studio_state.timeline_snap_enabled`；旧工程默认开启。
- [x] 传输区加入可编辑时间码（`mm:ss.ms` / `hh:mm:ss.ms`），播放头显示固定小时位。
- [x] ruler 主刻度标签增加对比背景块，避免浅色主题下刻度融入底色。
- [ ] headed 真机 scrub/吸附/时间码验证；当前环境缺少 PySide6 与 pytest，尚未形成
  `USER VERIFIED` 证据。

---

## 15. 第四十七轮：用户四图反馈批（2026-09-06）

> 用户提供四张真机截图（主页态 / 时间线轨道头 / 工具行 / 素材池+时间线），八项反馈。
> 证据：读图实证（analyze_image 四张）+ 源码定位。

### Goal

1. **图一**：主页（无工程）右上角删掉「双语」「剪辑助手」按钮——只在工程打开后显示。
2. **图二-A**：修 V2 轨道头图标悬停/选中后消失。
3. **图二-B**：Audio master 皇冠可取消；取消=全轨混音（V1+V2 同时出声）。
4. **图二-C**：片段纵向拖拽也能换轨（V1↔V2 双向，不再只限叠加轨之间）。
5. **图三**：「进入审核模式」加图标；工具行图标颜色统一（绿 vs 白）。
6. **图四-A**：删工具面板头「字幕显示」（文A 图标）按钮——与工具栏「双语」重复。
7. **图四-B**：V2 视频显示不出来 → 修叠加轨解码（HEVC/同源文件走 mp4 代理），V1+V2 同屏。

### 根因定位（file:line 为 2026-09-06 工作区）

1. `studio_project_flow.py:154` `_sync_navigation_chrome`：`studio_clip_assistant_button.setVisible(hub…)`
   —— hub 态（无工程）反而显示；`bilingual_toggle_button` 根本没接该函数（恒显示）。
2. `studio_timeline.py:1341-1381` paintEvent 头部列快速路径：清了头部背景后只重画
   音频轨+说话人轨图标，**视频轨（V1/V2）图标不重画** → 悬停/选中局部重绘即被擦除。
   同文件 `:1327` 第一快速路径（视频区 invalidation）只画播放头，命中时同样擦掉泳道内容。
3. `audio_playback_graph.py` 单一 owner 设计（"Resolve exactly one audio sink"）+
   `studio_media_pool.py:587` `audio_master_track_id` 永远回退到 primary → 皇冠永远亮、
   无法表达"全部混音"。
4. `studio_media_pool.py:308` `reassign_video_clip` 拒绝目标=主轨（序列驱动）；
   `studio_timeline.py:2101` 主轨 segment 点击只做选择，不发起拖拽 → 两个方向都不通。
5. `studio_workspace.py:223` review_mode_button 无 setIcon；`:277` 导出字幕 `_icon()` 无色；
   其余按钮 `_icon(..., GREEN)` → 绿白混杂。
6. `studio_workspace.py:676-682` 工具面板头「字幕显示」QToolButton（fa5s.language=文A）。
7. `studio_video_flow.py:1043` `_overlay_playback_path` 仅按容器后缀白名单放行（.mov 直通）；
   用户 V2 素材 IMG_2734.MOV 为 iPhone HEVC → WMF 解不出帧 → V2 恒不可见。
   另 `video_compositor.py:229-237`：叠加层 source==mpv_path 会被当"mpv 已服务"跳过
   → V1/V2 同源文件时 V2 直接不渲染。

### Decisions

- D1 混音模型：`audio_master_mode` 增加 `mix_all`；皇冠再点=取消 master 进 mix_all；
  mix 态 mpv 出 base（V1）+ StudioAudioEngine 出叠加层音频（首个叠加层复用现有单引擎，
  更多层按 track 建池化引擎，上限 3）。solo 语义不变（多 solo=被 solo 的轨全响）。
- D2 主轨双向拖拽：V2 片段丢进 V1 = 序列覆写插入（split@D/@D+L 替换中段为外来 segment，
  cues remap）；V1 segment 拖上 V2 = 删除该段（既有 ripple 语义）+ 原时间位建叠加片段。
  两者都是 EditSequenceCommand + media_graph_command 宏命令，单次撤销。
- D3 叠加轨可播放性按**编码**判（asset.video_metadata.codec 白名单 h264/avc/mpeg4），
  其余（hevc/av1/prores…）或与 mpv 同源 → 走既有 GLOBAL_MEDIA_SERVICE mp4 代理管线。
- D4 图标统一色 = GREEN（多数既有按钮已是绿的 + 2026-09-02 用户定调"同色图标"）。

### Tasks

- [x] 图一：`_sync_navigation_chrome` 双按钮改编辑态显示
- [x] 图二-A：快速路径补画视频轨头图标（两处）
- [x] 图二-B：mix_all 模式 + 皇冠取消 + 引擎池混音
- [x] 图二-C：V1↔V2 双向拖拽换轨
- [x] 图三：审核模式图标 + 导出字幕 GREEN
- [x] 图四-A：删「字幕显示」按钮
- [x] 图四-B：编码感知代理 + 同源强制代理
- [ ] 测试 + headed 视觉验证 + 本地整页截图/真实动画审查
- [ ] 文档收尾

### Verification（2026-09-06）

- 单测：`tests/test_round47_multitrack_feedback.py` 16 绿（mix_all 决策×6 / AudioMasterCommand
  往返 / overwrite_insert 三例 / V2→V1 与 V1→V2 组合命令单步撤销 / 代理决策四例）。
- 回归：`test_p8c_audio_ownership` `test_studio_commands` `test_p8a_multitrack_playback`
  `test_studio_timeline_tool_interaction` `test_p74_media_pool_ui` `test_round30`
  `test_p74d` `test_studio_review` `test_p8c_r4_review` `test_timeline_theme`
  `test_p72_long_media_runtime` `test_p62_media_ingest` 全绿（64+57+61+31…）。
- headed：`scripts/verify_round47_feedback_headed.py` 22/22 绿（hub 态按钮隐藏/编辑态显示、
  审核模式图标、四按钮图标同 tint、无「字幕显示」按钮、V1/V2 四图标在真实
  update(rect)+事件循环局部重绘后保留、V2 泳道整域重绘内容保留）。
  **探针有效性经阴性对照证明**（`tmp/verify-round47/negative_control.py`：禁用两个补画
  入口→同一探针测得图标被擦=复现用户 bug）。注意：`QWidget.render(sourceRegion)` 不会
  产生局部 region 的 paintEvent（全 region 重画），快速路径验证必须真实 update(rect)
  +`QScreen.grabWindow` 抓已上屏像素。
- agy 视觉评审：**8.2/10**（图标一致性 8.5 / 轨道头完整性 9.0 / 信息密度 9.0 / 可读性 9.0 /
  残留缺陷 6.5）。本轮四目标全部确认：审核模式眼镜图标✓、工具行图标统一主题色✓、
  「字幕显示」按钮已删✓、V1/V2 轨头四图标稳定✓。评审中顺手修复：A1 空轨压暗不再
  覆盖轨头列（`_paint_linked_audio_tracks` 压暗矩形起点改 TRACK_HEADER_WIDTH）。

### Deferred（agy 评审点名、非本轮范围，进后续 slice）

1. 00:00 选中字幕块手柄穿模进轨头（选框手柄未按 TRACK_HEADER_WIDTH 裁剪）+ 轨头
   228px 对 `···` 图标只剩 2px（建议 236~240px 或图标左收 6-8px）。
2. 音量滑块残留 Windows 原生亮蓝（QSS 缺 QSlider::handle 主题化）。
3. 字幕轨图标列（150/178/206）与视频轨图标列（132/156/180/204）无纵向栅格对齐。
4. 「批量替换」被收进 overflow 菜单后主工具行不可见（hub 可见性逻辑与 overflow
   机制的交互，需产品确认常驻性）。

### EXE（2026-09-06）

- staging PyInstaller：identity=57c66f7 Dirty=False（398 源文件）、1380MB/15694 文件、增量 189s。
- 冷启动冒烟：argv 开合成工程 120s（24 采样：进程存活、标题 `2ByteASR｜智能游戏字幕工作台`、
  RSS ~350-360MB 稳定、干净 terminate）。
- swap 入位 dist（无运行实例）+ 18s 复验（存活+标题）全过。

---

## 16. 第四十八轮：用户实测反馈四项（2026-09-06）

> 用户跑四十七轮 EXE 后实测：①划过图标依旧消失（A2 音频行）；②拖 V2 到 V1
> "不能换轨"——要的是换轨不是插入；③V2 在上应占满视频层但完全不显示；
> ④主页变丑要回原样。要求用 agy 视觉模型参与讨论。

### 根因与修复

1. **A2 图标擦除（47 轮修复的漏网路径）**：泳道堆叠 [V2,**A2**,V1,A1]——A2 音频行
   夹在视频区联合矩形内部，悬停其 solo/master 图标命中的是快速路径 1（只补视频
   泳道）→ A2 图标被清后无人补画（用户截图实证 muted 在/solo+皇冠消失）。
   修=快速路径 1 补 `_paint_linked_audio_tracks`。
2. **拖拽换轨语义（agy 判定=层级对调）**：用户原话"并不是要插入轨道 而是要更换
   V1和V2的轨道"=画面主次支配权。V2 片段拖到 V1 泳道=两轨 z 层对调（复用四十六
   轮 reorder 命令，可撤销）+双泳道高亮+交界「⇄ 松手交换 V1/V2 层级」指示条；
   撤销 47 轮的序列覆写插入。可发现性：轨道头 ⠿ 抓手+OpenHand/ClosedHand 光标
   +tooltip+角色文字后缀（主画面·底层/顶层·覆盖；不用圆角 chip——见 KI-18）。
3. **V2 完全不显示（真根因）**：`set_composition` 的 served_by_mpv 有
   `elif track==base_id and mpv_source: served=True` 启发式——层列表缺主轨层时
   （播放头在 V1 剪辑空隙/主轨 clips 未物化）叠加层顶替成 base 被误判"mpv 已
   服务"直接跳过 → 永不渲染。修=只认显式 primary_media 或源路径相等。
   HEVC MOV 端到端复现验证（testsrc2→libx265/hvc1）：探针 codec=hevc→mp4 代理
   生成→合成 painted=True（53667 像素）。
4. **主页回滚**：03bd900 的识别方案卡压缩（图标 68→36/等边距/方案行不撑满/内容
   区顶对齐）全部回退到 927fdad 形态。
5. **argv 工程直开（agy EXE 评审发现）**：EXE argv 传 .2byteproj 被
   _supported_paths 丢弃回退识别首页（此前两轮"工程冒烟"其实没开工程）→ 修 +
   延迟 800ms 等 splitter 定型。

### KI-18（dev 布局敏感 Qt AV，重大排查记录）

dev 环境（offscreen+windows 均触发）`open_project` 确定性 Qt6Widgets.dll 6.9.2
偏移 0x43a7d 段错误。**同语义代码不同字节布局结果翻转**（signal+音频补画两种
写法一过一崩；信号声明移位/grip 展开等扰动均改变结果）=布局决定性 UAF，无逻辑
bug 可修。受控 S 系列矩阵：paint 短路→过；单 hunk 全过；组合必崩。**EXE
（PyInstaller 布局独立）argv 开真工程 120s+PrintWindow 抓图全程不崩**（素材
离线标题证明工程链执行）→ 发布裁定通过。影响：offscreen 触发测试 skip
（test_p74_media_pool_ui 单测）；dev headed studio 页面级 verify 受阻，本轮以
单测 67 绿+HEVC 像素断言+EXE 真机抓图替代。长期：PySide6 升降级/WinDbG 符号。

### Verification（2026-09-06）

- 单测：round47+48 文件 67 绿+1 skip（KI-18）；swap 手势信号断言（拖 V2 片段到
  V1 泳道→video_track_swap_requested("V2","V1")，不再 reassign）。
- 回归：timeline_tool_interaction/p8a/p8c/commands/p74 全绿。
- HEVC 复现：tmp/round48/repro_hevc_overlay.py painted=True。
- EXE：staging f30a772 argv 开工程 120s 冒烟+PrintWindow 抓图不崩；swap 入位
  dist+18s 复验过。
- agy：拖拽语义判定（层级对调+整轨级反馈+可发现性四改造）已吸收实现；EXE
  视觉终评受阻于 KI-18/argv 布局（见下），待用户真机反馈。

### Deferred（本轮新增）

1. splitter 布局恢复不做窗口尺寸适配（argv/跨显示器场景时间线被压扁——真实
   用户 hub 主路径自匹配不受影响）。
2. agy 建议：轨道头分界线"⇅ 一键对调"按钮（比拖拽更防误触）、片段右键"设为主
   画面轨"。

## 17. 第四十九轮：时间线白屏根治 + 首页像素级回退（2026-09-06，8beb621）

> 用户跑四十八轮 EXE（f30a772）：①首页"还是一样的 没有回退到昨天的版本"；
> ②"Studio内时间轴甚至完全消失了"。要求 glm5.3-flash 协作并确保完成。

### 时间线白屏（KI-18 真相结案）

- **根因**：四十八轮 `role_label` 实参传给了泳道绘制函数
  `paint_video_track`/`paint_project_video_track`（形参在轨头函数上）→ paint 内
  TypeError；frozen EXE 吞 paint 异常=整片白屏。**EXE stderr 落盘抓到铁证**
  （tmp/round49/exe_stderr.txt 同法取证）。
- **KI-18 "布局敏感 UAF"证伪**：S 系列二分的"同语义不同布局翻转"实为
  checkout/cp 造成 timeline×vtrack 文件版本组合错乱（带参调用×无参实现）；
  paint 内 TypeError 在 offscreen/dev 特定栈下以段错误浮出。三副面孔：
  EXE 白屏 / offscreen 段错误 / dev 回溯。
- **修**：两个泳道函数补 role_label 透传；KI-18 skip 移除，p74 文件 34 绿
  （含原 skip 测试）；dev headed 12 项过；agy 确认时间线完整渲染
  （标尺/播放头/泳道/四图标/⠿抓手/角色文字全在）。

### 首页回退（像素级 0 差异达成）

- **方法**：worktree 双版本抓图（grab_home.py，3840×2090）+ 像素 diff + 提交
  二分。链路：927fdad==64bce08（0px）→ 03bd900=1.549% → hunk 级二分定位。
- **总根因**：03bd900 把 `settingsSurface`（**首页内容宿主**，左栏+方案卡都在
  内）垂直策略 `MinimumExpanding`→`Maximum` → 首页塌缩自然高度+大片空白。
  单行=1.604%/1.614% 全部回归。连带回退 profile_row spacing 8→7、主 CTA/
  压制按钮图标回 `_icon(white)`。
- **误诊排除**：surface_qss.py 的 #recognitionRoleCard 等选择器（app 级 QSS）
  对 MainWindow 恒不渲染（窗口级样式表优先）——摘除前后 0px 差异实证；
  已摘除并在文件内注明首页外观归 ui.py 所有。
- **验证**：工作树 vs 64bce08 基线 = **0px / max-delta 0**（全图 8025600 像素）。

### Verification

- 34 绿（p74+round47+timing，含移除 KI-18 skip）；test_studio_ui 3 失败均为
  存量（KI 表新增行：p237 字段集合/editor_defaults 可见性，5879af0 即败或被
  KI-18 崩溃掩蔽，与本轮增量无关）。
- EXE：8beb621 重建入 dist-staging → 冒烟 → swap；PrintWindow+stderr 验证
  时间线渲染与首页外观（见下方 EXE 验证记录）。

### Deferred

1. test_p237/test_editor_defaults 存量失败集中更新（Premiere 重排测试滞后）。
2. settings.json（用户运行时状态）工作区脏不入提交；长期应 untrack 或迁移。

## 18. 第五十轮：V1/V2 同显残因 + 变换面板/gizmo 三项（2026-09-06，c0fbbff）

> 用户跑四十九轮 EXE 反馈：①V1/V2 依旧不同显（V2 只有声音，仅最底层轨
> 有画面）；②变换面板 XY/缩放控件要统一尺寸；③缩放默认等比+链锁可关；
> ④视频变换只有最上层（V2）可用，下层解锁也不能用。

### 根因与修复

1. **V2 同显残因（暂停态 seek 丢失）**：dev headed 播放态 V2 正常（67/72 帧
   可见）→ 问题锁定暂停态：WMF 在 LoadingState 期间 `setPosition` 被吞——播放器
   从 0 开始 1x 播放（20s 后 pts=19316 vs 目标 33199），而 `request()` 的
   signature 去重把后续同值请求全部早退 → 永不收敛 → delta 巨大恒不可见。
   用户主场景=打开工程即暂停（playhead 381651 在 V2 区间）→ 必现。
   双修（secondary_video.py）：request 同值暂停态不早退（drift>42 且上次
   seek>1.2s 才重发）；`_on_frame` 帧到达路径低频重发 seek（pts 持续不进
   wanted±500 时每 1.2s 重发，6 次失败就近暂停保底）。
   验证：真机工程暂停态 pts 0→33250≈33199 visible=True，不透明像素 0→72225；
   播放态 78 帧持续可见（无回归）。
2. **变换面板**：8 个数值控件 `setFixedWidth(96)` 统一（此前按数值域自适应
   sizeHint 参差）；缩放等比链锁（QToolButton 默认 ON，fa5s.link/unlink 随
   状态切换，改 X 自动带 Y 反之亦然；程序化载入 blockSignals 不触发回写）；
   网格重排 5 列 Premiere 式（位置/缩放双值行 + 中列链锁位 + 适配跨列）。
3. **主轨层画布 gizmo**：compositor 此前只给叠加层画 polygon（mpv 承载的主轨
   层被过滤出 `_layers`）→ 选中 V1 片段无变换框。修：保留 `_base_layer` 引用；
   选中的主轨片段也画框（几何=transform+层自带 source_w/h）；无叠加层但选中
   主轨时保持可见（原来直接 suspend 隐藏）；锁定轨不画不响应（与面板一致）；
   `_video_clip_selected` 重发合成（suspend 态下选择变化需重evaluate可见性）。

### Verification（2026-09-06）

- 单测：round50 新文件 5 绿（统一宽/链锁同步与关闭/主轨 gizmo 存在+锁定隐藏/
  主轨 gizmo 拖拽发 preview/seek 重发不早退）；round47+p74+timing 34 绿。
- headed 真机工程 7/7：暂停态可见+播放器收敛、播放态回归、V2/V1 双层 gizmo
  拖拽均发 transform_preview（V1 position_x 0.5→0.535）。
- p8a/p74b 3 失败为 HEAD 存量（stash 对照复现），与本轮无关。
- EXE：干净 worktree（c0fbbff，主工作树有并行会话未提交改动不可作冻源头）
  构建 → argv 用户工程 PrintWindow 验证 V2 画中画 → swap。

### Deferred

1. gizmo 角点缩放仍是自由比例（未接等比链锁状态）。
2. 并行会话在主工作树的未提交改动（motion/theme 相关）由该会话自行提交，
  本轮构建从 worktree 隔离。

### 18B. 五十轮追加：EXE 叠加层三层根因闭环（2026-09-06，41443af）

> c0fbbff 的 EXE argv 探针 V2 仍不显示 → 加 trace 白盒化逐层挖出三个叠加根因。

**进程内取证**（新增 SECONDARY_PREPARE/MEDIA_STATUS/PLAYER_ERROR + COMPOSITION/
COMPOSITION_PAINT trace 落 studio-open.log）：

1. **判据不一致**：暂停收敛判据 500ms vs 绘制可见 ~42ms——落进 42-500 窗的帧
   暂停即恒不可见。修：暂停只认 42ms + compositor 暂停态 delta≤500 兜底显示。
2. **seek 重试活锁**：固定 1.2s 重发恰在 EXE 冷解码首帧前重启管线（媒体状态
   每秒循环 Loaded→Buffering→Buffered）。修：递增退避 2.5→8s 封顶、10 次上限。
3. **frozen 直通不出帧（终局）**：QMediaPlayer 冻结环境对原始 h264 恒无
   videoFrameChanged（BufferedMedia、零错误、painted=0）；四十四/四十五轮叠加
   走本机 ffmpeg 代理时 EXE 实证可显示。修：`_overlay_playback_path` frozen
   一律强制代理 + 代理生成期间 3s×20 重同步（暂停打开无播放 tick 永不切换的
   缺口，`_sync_multitrack_preview_at` 只管 mpv seek，切换要走
   `_sync_video_compositor` 重建 layers）。
4. **EXE 证据**：19:09 会话（同内容构建）painted=1 持续=代理叠加在冻结环境
   真实绘制；dist=19:13 构建内代理切换生效（MEDIA_STATUS 走 proxy.mp4），
   argv 探针环境收敛 ~40-60s（杀进程时间窗常早于收敛）。真屏验证被用户全屏
   游戏遮挡不可行——**待用户真机裁定**（log 里 COMPOSITION_PAINT painted=1
   可自行核对）。

**构建方法论（重要）**：worktree 构建缺 gitignored 资产（tools/ffmpeg 196M、
tools/mpv 120M、third_party 1.7M）→ spec `if path.exists()` 静默跳过 → EXE
整窗平色(16,23,26)+波形不可用（曾误判为代码回归浪费两轮二分）。主树工作区有
并行会话未提交改动时：`git worktree add` + **拷入三个 ignored 资产目录**后
再从 worktree 构建。

### Verification（五十轮B）

- 单测 48 绿（round50×5+round47+p74+timing+p8a）。
- EXE：dist=41443af 内容（identity c0fbbff+dirty），19:09 painted=1 铁证。
- 残余：EXE 收敛延迟（argv 探针 40-60s）与真屏可见性待用户反馈；PrintWindow
  抓不到 compositor 半透明子层（mpv GL 表面上）——进程内 painted=1 为准。
