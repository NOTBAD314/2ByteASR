# 2026-09-17 · FLV 无损 Remux + 波形渐进加载/LOD 联动

## Goal

1. FLV 导入后自动建立 **无损 remux 优化副本**（优先 MP4，不兼容 fallback MKV，再失败用原文件），
   Preview / Seek / 缩略图 / 波形全部优先消费优化副本；原始 FLV 永不修改。
2. 波形生成改为**渐进**：开头快速可见 → 整段粗略轮廓 → 全量解码边解码边提交，
   尚未加载完成时缩放时间轴**已生成区域立即响应**（数据与显示彻底解耦，已有 LOD 架构继续复用）。

## 根因（代码定位，2026-09-17）

- **FLV seek/预览慢**：`indexed_media.py`（第51轮）已对**主轨预览**做 FLV→MKV remux 索引预载，
  但 **filmstrip 缩略图**（`studio_timeline.py` collect → `video_filmstrip.py` PyAV 随机 seek）
  仍直接读原始 FLV（libavformat FLV 无索引 → 每格缩略图线性扫描）；overlay 轨走 re-encode 代理不变。
- **FLV 波形慢**：`waveform_cache.py::generate_progressive_waveform_cache`
  1. coarse 阶段 `max_duration_seconds=120` → 长视频只有**前 2 分钟**有波形；
  2. full 阶段整文件顺序解码期间**无任何增量发布**（staging 完成后才一次性 publish）；
  3. full 解码与 remux 索引构建**并发读同一多 GB 文件**（磁盘双顺序读竞争）；
  4. 原始 FLV 解调开销高于 MP4。
- **加载完成前 zoom 波形不动**：coarse 只覆盖 0–120s；envelope 缓存键含 pixels/width（zoom 会重算），
  但可见范围超出 coverage 的部分 read_window 返回空 → 用户缩放整段时间轴时只有开头一小段有波形。

## Non-goals

- 不动 ASR 管线 / MOSS / FireRed / LLM 校对 / Studio 大布局 / 字幕特效。
- 不改 overlay 轨 re-encode 代理策略（四十七轮按 codec 判定，独立体系）。
- 不做 HEVC/AV1 转码兜底（默认 `-c copy`，失败只降级容器或回退原文件）。

## Acceptance criteria

- [ ] A：合成 ≥30min FLV → 导入 → remux MP4（stream copy，`frame_count` 与编码器不变）、
      duration/A-V start 校验通过、第二次打开 cache hit 不重跑、seek/缩略图明显快于原 FLV。
- [ ] B：MP4 mux 失败（注入）→ 自动 MKV；MKV 也失败 → 用原文件 + 明确日志，无崩溃。
- [ ] C：长 FLV 波形：首段可见 < 数秒、整段轮廓（outline 级）出现、全量渐进填满，不再"长时间空白→突然整条出现"。
- [ ] D：波形 20% 时反复 zoom in/out/滚动，已生成区域立即重绘（无新解码）。
- [ ] E：加载完成后多级缩放走 LOD（envelope stats level 随 zoom 变化），无重新解码。
- [ ] F：重开相同工程：波形/优化媒体 cache 直接命中（日志 cache_hit=true）。
- [ ] G：快速导入/删除/关项目：无崩溃、无残留 ffmpeg 进程、无损坏 cache。
- [ ] 性能日志：`[MediaOptimize]` / `[Waveform]` / `[WaveformLOD]` 事件进入 studio trace。

## Current state

- 已读：AGENTS/PROJECT_STATE/studio 架构、waveform_cache.py、indexed_media.py、media_service.py、
  studio_media_flow.py（_generate_waveform）、studio_timeline.py（envelope/read_window/paint）、
  video_filmstrip.py（PyAV 路径解析）、processes.py、runtime_trace.py、test_waveform_cache.py。
- 实现未开始。

## Tasks

1. `indexed_media.py`：remux 升级 v2——MP4 优先（codec 门控：v∈{h264,hevc,av1} 且 a∈{aac,mp3,ac3,eac3,flac,alac}）、
   MKV fallback（沿用现役 `-copyts -start_at_zero -c copy` 命令）、ffprobe 校验（duration/流相对 start 容差）、
   `-progress pipe:1` 解析进度、可取消（popen+poll+kill）、`wait_optimized()` 阻塞式供波形 worker、
   legacy seek-v1 缓存继续有效。
2. `waveform_cache.py`：full 解码改**增量发布**——lod0 边写边算 bucket，多级 LOD 追加式同步增长，
   每 tick 原子写 metadata（coverage_end_ms/frames）发布快照；崩溃/取消后**续算**（-ss 从 coverage 续）；
   新增 **outline 采样级**（优化媒体上多输入 -ss + concat 单进程采样整段）。
3. `studio_media_flow.py`：FLV 波形等优化副本（可取消，失败回退原文件）；coarse→outline→partial→full
   四段发布；`[Waveform]` 日志；LOADING 文案带进度。
4. `studio_timeline.py`：filmstrip 路径经优化媒体解析；`[WaveformLOD]` 低频日志。
5. UI 文案：正在优化媒体 / 正在生成音频波形（不暴露技术词）。
6. 测试 + 合成 FLV 验收脚本实跑（Test A–G）。

## Findings

- `-f mkv` 不是合法 muxer 名（ffmpeg 报 "Requested output format 'mkv' is not known"），必须用 `-f matroska`；v1 代码靠输出扩展名工作。
- Windows 下读者持有 np.memmap 时对目录做 staging→os.replace rename 会失败 → 增量发布直接写最终 target 目录 + metadata 每 tick 原子替换。
- choose_level 只有分辨率启发、无覆盖判断：partial 时细层级够不到窗口返回空 → 这就是"加载完成前 zoom 波形不动"的直接机制之一（另一机制是 coarse 只覆盖前 120s）。补覆盖判断后，完整缓存选择行为不变（coarsest-suitable 优先，带 ≤50ms 尾部容差）。
- 增量金字塔的续算陷阱：中断时各层"未归约尾行"只在内存，直接按 frames 续会在 resume 边界留永久空洞；resume 时从盘上重建每层尾行（frames[i-1]-frames[i]*4 行）后结果与一次全量解码**逐位一致**（测试断言 np.array_equal）。
- 8s AAC 素材解码覆盖 8034ms > 容器时长 8000ms（priming/尾样本），属真实覆盖非损坏。
- `test_page_accepts_ingest_then_schedules_waveform` 在干净 HEAD 即失败（worktree 复核），同媒体 `_generate_waveform` 被调度两次；inflight 去重兜底无双解码。记 KI-35，本轮不改。
- 页面级测试必须先 `timeline.set_project(project)`，否则 `set_cache` 的 asset 映射（挂在 timeline.project 上）不生效——测试坑，非产品问题。

## Decisions

- 波形 cache key 仍按**原始 FLV** 身份（路径+size+mtime）：remux 无损，音频内容一致，
  MKV→MP4 换代不使波形失效；metadata.source_path=原文件，与 timeline `waveform_cache_for_source` 匹配。
- 增量发布直接写**最终 target 目录**（不做 staging→rename：Windows 下读者持有 memmap 时目录 rename 会失败）；
  metadata 每 tick 原子替换，读者只读 frames 声明范围内数据；进程内单例由现有 `_waveform_inflight` 保证，跨进程由 single-instance 保证。
- 续算只在解码源为优化副本（有索引）时启用；原文件 partial 直接重来（FLV 输入 seek 是线性扫描）。
- 首个 partial 快照在覆盖超过 coarse 覆盖（≈120s）后发布，避免换入精度更高但覆盖更小的缓存造成回退观感。
- filmstrip 时间域与 mpv 预览一致（同用优化副本自身时间域，不额外平移）：与第51轮已验收的播放行为保持一致。
- outline 采样只在优化媒体上进行（FLV 随机 seek 贵）；失败静默跳过（可靠性优先）。
- ASR 继续读原始 FLV（顺序全读，无随机 seek，无瓶颈）。
- remux 取消时机：页面关闭 cancel_all（杀 ffmpeg、partial 清理）；切换工程放行完成（与第51轮行为一致，缓存留给下次）。

## Blockers

- 无。

## Progress

- 2026-09-17 根因定位 → 计划落盘。
- 2026-09-17 实施完成：
  - `indexed_media.py`：v2 优化副本（MP4 优先/MKV fallback/进度/取消/legacy 复用）。
  - `waveform_cache.py`：`_decode_audio_buckets`（on_pairs 钩子）、`_LivePyramid`（追加式 LOD + 尾行重建续算）、
    `generate_waveform_cache_incremental`、`generate_outline_from_media`、`append_outline_level`、
    `choose_level` 覆盖判断、编排器四段发布。
  - `studio_media_flow.py`：resolver 等优化副本、`[Waveform]` trace、partial 进度文案、`waveform_progress_signal`。
  - `studio_timeline.py`：filmstrip 经优化副本、LOADING 文案绘制（泳道背景之后）、`[WaveformLOD]` 变化日志。
  - `studio_ui.py`：信号声明/接线/init、关闭链路 `GLOBAL_INDEXED_MEDIA.cancel_all()`。
- 验证（全部通过）：
  - 单测 `tests/test_flv_optimized_media.py` 12 项（真实 ffmpeg：remux MP4/cache 命中/MKV 回退/codec 门控/取消/legacy/增量=legacy 逐位/续算/outline LOD/partial zoom/编排器阶段/页面级端到端）。
  - 相关回归 183 passed：waveform_cache、p72、p73c、audio_graph_contract、p62（1 失败=KI-35 HEAD 既有）、timeline_resize、studio_visual_performance、p9a_r6、cue_boundary。
  - `scripts/verify_flv_optimized_media.py`（32min FLV）17 项检查全过：remux 1.0s/498MB/s、packet 数一致、二次打开 0ms、PyAV seek 38ms→1ms、coarse 146ms、full 1.5s、暖开 1ms、五档 zoom 0.01–14ms、取消无残留 ffmpeg。
  - `scripts/verify_flv_waveform_timeline.py`（offscreen 真绘制）7 项全过：partial 20% zoom 重绘 11.5ms、LOD 0↔6 切换、LOADING 文案像素可见。
- 文档：studio.md 新增 2026-09-17 节；KNOWN_ISSUES 记 KI-35；本计划更新。
- 2026-09-17 冻结与入位（用户授权"冻结当前功能修改，按现有正式打包流程重建 EXE"）：
  - staged 构建 188s（.venv-main/PyInstaller 6.22.2，dist-staging）；Build Truth 630/334/1/4 零差异；
  - 冻结验收 `scripts/verify_flv_frozen_smoke.py` 三跑全绿（staged×2 + 默认路径）：包内 remux 0.53–0.58s、
    全量波形 1.42–1.47s、trace 落 studio-open.log、无残留 ffmpeg、优雅退出；冒烟写入包目录的
    startup log/settings 已清回构建原貌（16295 文件与 staging 一致）；
  - 旧默认包 8cd1730 备份 `dist-prev-8cd1730-prebuild`；`swap_staged_build.ps1` 入位，EXE SHA 与 staged 一致；
  - 坑：Git Bash 下 robocopy 参数被吞出空备份目录，改 Python copytree；Build Truth 需 .venv-main。
- 未做（明确）：真屏用户验收待反馈（默认入口已可直接试用）。
