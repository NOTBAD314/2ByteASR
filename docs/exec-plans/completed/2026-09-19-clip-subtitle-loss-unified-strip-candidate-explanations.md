# 2026-09-19 · P0 生成剪辑丢字幕 / P1 右侧控制区整合 / P1 候选解释真实化

## Goal

用户三项（复现素材＝VII/VIII 同工程 6.4GB/1:29:46 蓝色星原 FLV + 企鹅带带北极熊弹幕 XML）：

- **P0**：生成剪辑（02:00–05:00）后视频画面无字幕；返回完整录播后片段外字幕消失（496→15 条）；播放器总时长仍 3:00。
- **P1**：右侧轨高控件与纵向滚动条整合（去红色大把手与"字/V/A"常驻文字）。
- **P1**：剪辑候选真正说明"发生了什么/为什么值得剪"，统计口径统一（422 vs 137 等）。

## Non-goals

不重写播放器/ASR Runtime/完整剪辑器架构；不动用户原工程文件；保留 VIII 轮 FLV 缩略图/波形/独立轨高。

## 数据安全与恢复结论

- **先备份后动手**：整个工程目录复制到 `tmp/clip-round-20260919/proj-backup-20260919-0140/`（14MB：主工程+2 autosave+previous+字幕/报告）。
- **磁盘受损评估**：主工程 `.2byteproj` **未受损**（496 条、S00/S05/S06、edited=0、mtime 22:16 早于剪辑会话）；**autosave 边车 d485 被污染**（15 条=剪辑子集、02:05.367–04:57.067、01:11 写入）。用户看到的"只剩 15 条"＝恢复逻辑默认采纳了较新的污染 autosave。
- **恢复动作**：污染 autosave 移入 `autosave/quarantine-clip-overwrite-20260919/`（保留原件，另有 tmp 备份）；dd53 autosave（496 条、早于主文件）不会被采纳；打开工程即加载完整 496 条。无人工修改丢失（两版本 edited=0）。backup/previous 的 1713 条是更早识别代（S01–S06 旧说话人），非当前真相。
- **根治**：本轮非破坏式投影后，autosave 永远持久化全集，不可能再被片段视图污染。

## 根因（全部实锤，离线+真机复现）

1. **生成剪辑=物理破坏**：`generate_edit_command`/`restore_full_sequence_command`/`delete_video_segments_command`/上移叠加轨经 `remap_cues` **改写 `project.cues`**——区间外 cue 丢弃（实测 496→15）。"返回完整录播"只是把幸存 15 条加回 120s 偏移（首条 00:05.367→02:05.367 与用户截图逐字吻合），全集只在撤销栈。autosave 持久化捕获 `project.cues` → 片段子集覆盖工程。
2. **剪辑模式视频无字幕**：remap 后 ASS 事件是**序列时间**（00:05.367），而 mpv 在 mapped 模式时钟恒在**源域**（02:05）——事件永不命中。
3. **候选解释**：用户截图那条是 **LLM 失败的本地回退**（`hl-local-000-120000`：title=首句截断"可以了我预感受到超怪马上"、event/clip_reason 全空、底部 137/1.71x/93/1 与 signal 逐字对应）；统计口径分裂=卡片底部用 best 单窗 raw/命中次数、文案用簇累计有效条数（`_cluster_evidence` 422/2.5x vs `_danmaku_signal` 137/1.71x 两套对象两种过滤）；"惊叹93"是模式**命中次数**（单字符"?"重复计数）非条数。
4. **轨高 rail 外观**：VIII 轮独立 rail（红色大把手+V/A/字常驻文字+与滚动条并排两列）用户否决。

## 修复（commits 834a82a / 2769f3d / 8c0a300）

- **P0 非破坏式投影**（`studio_edit_sequence.projected_cues`）：`project.cues` 永远全集+源时间；剪辑=纯视图——timeline 域投影（列表/时间轴/active 查询/导出）+ **source 域投影**（mpv 原生 ASS，时钟恒源域=视频字幕可见的根）；派生 id `源id#段id` 可解析回源（同一来源多实例区分）；跨界 cue 只裁边不改源。生成/返回/删除段/上移叠加轨不再触碰字幕（`after_cues=None`）。编辑回写：`cue_by_id` 派生 id 解析回源 cue + 计时域映射（裁边 cue 保持源计时）+ 持久化脏标记用源 id。revision store：render=source 域投影（identity 零开销直通 `_cues`）、persistence=全集；序列结构变化重捕获。导出=当前活动序列（timeline 域）。`visual_snapshot` 派生 id 解析+预热器 None 守卫。
- **P1 统一控制区**：`TrackHeightRail` 退役删除；右缘只留纵向滚动条一列（无溢出常驻可见）；分界把手=3px 直绘滚动条列与实际边界对齐（低对比常态/悬停拖动播放头色强调）；画布分界线拖动共享 `_track_height_overrides`；悬停提示+双击恢复默认。
- **P1 候选**：`cluster_stats` 簇级唯一统计对象（卡片/详情/文案同源；笑/叹改真实条数 `funny_count/chaos_count`）；本地回退诚实化（标题=时间范围+待核实、发生=台词摘录标注来源、理由=热度证据+待核实声明、origin=local 徽标）；LLM 输入提额（transcript 24→40 全量/120 采样+簇级 payload）；`subtitle_context` 信号范围全量字幕随候选持久化（详情可见+修 evidence 永不可见存量 bug）；prompt 增补（主播话语 vs 观众弹幕/画面未知勿臆测/统计只进底部/待核实条款）；重生成保留用户 status（时间重叠>50%）；卡片行数放宽。

## 验证

- 单测：新增 `test_clip_nondestructive.py` 8 项（非破坏/往返×10/编辑保留/保存重开/多片段跨界重复/导出域/revision 源域）+轨高重写 8 项+候选新增 3 项；合计本轮触面 104 passed。
- **dev headed 真机审计** `scripts/verify_clip_roundtrip_headed.py`（真实工程副本+真实 mpv）**22/22**：剪辑模式 mpv `sub-text` 探针="接下来是绷住挑战"（视频字幕真实可见）；seek 域换算误差 5ms（125872 vs 125867）；生成/返回 496 条始终；局部时间 125367→5367；时长 180000↔5381536；10 次往返稳定；剪辑态保存重开可返回；导出 15 块 00:00 起/496 块。
- 轨高像素验证：右列高饱和（旧红色把手）占比 0.000；把手低对比可见 (167,167,160) vs 背景 (247,243,235)；滚动条常驻；轨头 V1/A1/S00 不受影响。
- 候选真实对照：截图簇新形态=「04:30–08:00 弹幕热区 · 待核实」+台词摘录+簇级 361 有效/478 原始/5 窗/2.5x/叹 104 条/笑 4 条（旧=截断台词+137/1.71x/93/1 两套口径）。
- **EXE（8c0a300，Dirty=False）**：Build Truth 644/345/4 **零差异**（SourceSHA 6dfdd0c9 一致）；冻结 FLV 冒烟 5/5（remux 19s/波形 27s/无残留）；`--playback-audit` 全 PASS（中段 1x 实速 mpv speed 恒 1.0、零回零、拖拽钳界、无速度失配）。旧包 `dist-prev-23de965-prebuild`。
- 存量失败（非本轮）：p66 2 项（结构编辑期缩略图开关标志，基线复现）、p8c 1 项（图标像素探针，71be4ef 已败）。

## 未验证/限制

- 候选 **LLM 侧真实调用**待用户真机（dev 无已配置密钥；本地回退路径已真实验证=用户截图实际路径）。P1 修复后 LLM 失败时不再产出冒充事件的文案。
- "播放器总时长 3:00"在旧破坏链里由 remap 后 15 条 cue 末端决定时长上限（_project_duration_ms 取 cue 末端）+时间轴/时长标签分源；新架构下返回即 5381536（审计 B_timeline_duration_full），冻结 playback-audit 亦确认总时长正确。
