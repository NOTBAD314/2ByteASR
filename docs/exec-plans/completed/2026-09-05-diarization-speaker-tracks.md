# 2026-09-05 主页配置修复+旧通道删除+diarization 说话人轨（第三十八轮）

## Goal

用户三项指令：
1. **主页「选择主力转写模型」弹窗点卡片红字"配置"无反应**——修复。
2. **字级通道已验证可用 → 删除旧 openrouter multipart 通道**（含设置迁移）。
3. **Speaker diarization 与字幕轨分离**：完整保留 speaker metadata（parser/
   normalization/segmentation 不得丢失）；speaker change 为最高优先级强制字幕
   边界（无静音也切）；每个 SubtitleSegment 保存 speaker_id；word speaker 缺失
   时按所处 segment 继承；说话人面板支持 显示/隐藏、试听、重命名（已有）、
   设为主播、仅保留；预留 SpeakerIdentityResolver；**不假设 Speaker 0 恒为
   同一人（file-local ID，跨文件无身份含义）**。

## 实现

1. **主页配置修复**：`ModelPickerPanel._build` 漏接卡片 `api_configure_requested`
   信号（工坊页有接、弹窗没有）→ 转发 controller 同名信号，MainWindow 打开
   对应服务商密钥窗。
2. **旧通道删除**：ASR_API_PRESETS 去掉 `openrouter`（multipart）；工坊删
   `mai_transcribe_2` 卡，`mai_transcribe_2_word` 成为唯一 MAI 卡（文案去"手动
   选用"，改为默认描述）；settings 加载器把存量 `provider=openrouter` 迁移为
   `openrouter_word`+`openrouter_verbose_json`（带 warning）；round32/33/34 测试
   与 headed 脚本同步迁移。
3. **diarization 数据链**：
   - `_normalize_speaker_id`：int/str → `S{nn}`（与 MOSS 命名一致，file-local）。
   - `_extract_transcription_segments/words` 保留 speaker；`_inherit_word_speakers_
     from_segments`：word speaker 缺失按时间中点所处 segment 继承（不丢弃）。
   - `_api_transcription_rows` 重写为 speaker 感知：组=segment∩speaker 连续段；
     **行内绝不混合说话人**；行携带 speaker；越界组丢弃（不造 0.02s 垃圾行）。
   - `build_alternate_primary_segments`：行 speaker → `SpeechSegment.speaker`
     （经 SpeakerIdentityResolver 缝隙）；无 speaker 行保持 S00。
   - 序列化/工程契约不变（speaker 字段本就存在），说话人自动出现在工作台
     说话人管理（按 cue speaker_id 派生）。
4. **SpeakerIdentityResolver**（twobyteasr/speaker_identity.py）：Protocol +
   Passthrough（不推断身份）+ set/get 全局；契约注明 file-local、禁止无证据
   合并、不假设 index 0 身份。
5. **说话人面板扩展**（SpeakerManagerDialog）：
   - `在成片中显示此说话人的字幕` 复选（SetSpeakerCommand hidden）；
   - `试听代表性语音`（跳该 speaker 最长 cue 并播放）；
   - `设为主播`（SetHostSpeakerCommand，唯一 ★，可撤销）；
   - `仅保留此说话人的字幕`（SetSpeakersVisibilityCommand 一步隐藏其余）；
   - 表格名称列显示 ★主播/（已隐藏）标记。
6. **隐藏语义的 chokepoint**：`SubtitleProject.visible_cues()`/`hidden_speaker_
   ids()`；`export_subtitle_artifacts`（combined+per-speaker）、`studio_ass_flow`
   预览/压制 ASS、`advanced_renderer` 高保真原生段——三处统一过滤；**编辑器内
   保留可见可改**。

## Acceptance criteria（全过）

- [x] 主页弹窗卡"配置"点击 → controller 信号带 openrouter_word（guard）
- [x] 旧 preset/卡删除 + 存量 provider 迁移（guard：merge 迁移+warning）
- [x] word speaker 缺失继承段 speaker；已有不被覆盖（guard）
- [x] 同 segment 内零间隙 speaker 切换 → 两行两段（guard + 端到端仿真）
- [x] 越界 segment 丢弃不造垃圾行（round35 回归暴露后修复）
- [x] build_alternate_primary_segments 携带 speaker + resolver 缝隙可插拔（guard）
- [x] resolver passthrough/file-local 契约（guard）
- [x] StudioSpeaker hidden/is_host 序列化往返 + visible_cues（guard）
- [x] 导出排除隐藏说话人（guard：SRT 内容断言）
- [x] 设主播唯一+可撤销（guard）
- [x] 回归 120 绿（round32-38+workshop/settings/studio project/export/review）
- [ ] EXE 换入 dist：staging 已构建（identity=3cd3677 Dirty=False、1343MB/15638 文件）；
      **构建时用户端 2ByteASR 在运行（两进程）**，swap 需完全退出后执行
      `scripts/swap_staged_build.ps1` + 18s 复验（下轮 Agent 接手或用户自行执行）

## Findings

- ModelPickerPanel 是主页弹窗与工坊共享的卡片宿主——**给 ModelCard 加信号时
  必须枚举两个宿主的 connect 点**（同 round34"角色字典调用点"教训）。
- 删 preset 的涟漪：ASR_API_PRESETS 消费者（display/persist/弹窗）走键查表，
  删键后旧字符串回退为裸 provider 名——测试与迁移必须同步。
- `SubtitleProject` 构造第一参是 media（StudioMedia），project_id 是默认工厂。
- 说话人轨的"隐藏"语义定位为**成片/导出/高保真预览排除**；LIVE 近似字幕带
  与编辑列表本轮未过滤（记 KNOWN 边界，见下）。

## Decisions

- S 命名（S00/S01…）与 MOSS 说话人机制一致，复用颜色/分轨/导出全套；明确
  file-local 不跨文件。
- "设为主播"本期只做人工标记（★+元数据），不做自动身份推断、不改变导出
  内容（主播过滤导出留待用户后续指令）。
- 行级 speaker（不往 WordUnit 加 speaker 字段）：行已按 speaker 切分，字随行走。

## Known boundaries（记入 KNOWN_ISSUES 候选）

- LIVE 近似字幕（mpv overlay/web 带）未按 hidden 过滤——成片与导出已过滤，
  预览中的 LIVE 近似通道遗留。
- 编辑器 cue 列表对隐藏说话人无灰显标记（表格名有"（已隐藏）"提示）。

## Non-goals

- 不做 speaker embedding/voice profile（只留 resolver 缝隙）。
- 不做跨文件身份映射 UI。
