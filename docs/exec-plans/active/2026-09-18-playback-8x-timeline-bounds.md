# 2026-09-18 播放 8x 加速 + 时间轴无限延伸（截图工程实测轮）

## Goal

用户在截图工程（`未命名工程`，project_id `96ed598cf96f42c9b6699cd3a44f89`，素材
`F:\BaiduNetdiskDownload\2026-09-17 19-58-58 玩蓝色星原三测第1天！.flv`，6.40GiB，
0 字幕，时长 5386572ms=1:29:46）上复现两个问题，且上一轮"闭环"结论（38323b4/
ff9f5ba）未被用户实际体验验证：

- **P0**：UI 显示 1x，视频默认 ~8x 甚至更快推进，音频正常速度。
- **P1**：播放头拖到片尾后还能不断往后拖，1.5h 工程可拖到 3 小时。

硬性要求：不能停在"源码测试全绿，EXE 未重建"；必须从用户日常工程库入口打开
截图工程验证。

## 根因（证据链）

1. **用户运行版本不含修复**：dist EXE 构建 sha `786e20d`（2026-09-18 17:11，
   术语库 agent 重建），含 a1c3577（FLV 全链）但**不含 38323b4**（19:35 提交的
   8x 修复）。用户 18:26-19:40 的会话全部跑在无修复构建上。
2. **P0 实测机理（本工程）**：本工程缓存产物
   `seek/v2/3b5f37f6…/optimized.mp4` 视频流 time_base=**1/16000**；a1c3577 生成器
   无 1/1000 规范化，产出的 `continuous.mkv` 容器时长 **336.362s**（应为
   5381.5s，塌缩 16.02x=16000/1000）。mpv 绑定坏代理 → 播放头健康样本实测
   18:40-18:43 出现无 seek 的自发跳变（+57s/s、+108s/s），**11:45:59 obs=
   336346ms 恰好卡在坏代理 EOF**；音频引擎独立读原始 FLV 1x → "UI 1x、视频狂奔、
   音频正常"三分离。素材真实时长确为 1:29:46（19:58 开录、21:28 定稿）。
3. **P1 实测机理**：时间轴全部指针定位入口（scrub 按下/移动/释放、标尺点击、
   选框点击、视频轨/片段点击）都把 `_x_to_time(原始x)` 直写 `playhead_ms`，仅
   `max(0,ms)` 无上界；拖拽超出右缘时线性外推 + 播放头跟随 → 无界棘轮。
4. **P0 残余（修复缺口）**：`playback_source` 采用门拒删坏代理后调
   `sync_map()`，但 sync-map.json 已缓存时**早退不排期重建** → 坏代理删了永远
   没人重建（长洞 FLV 的连续代理功能一次性丢失）。
5. 顺带发现存量 bug：`audio_engine` 的 `_draining`/`_request_generation`/
   `_last_payload` 只在 `set_av_sync_map()` 初始化（7c4fb89 引入），未设过映射
   的工程 `synchronize()` 先到即 AttributeError（test_round30/test_p8a 存量红）。

## 修复（提交 6f1841a）

- `studio_timeline.py`：新增 `_bounded_time_ms()`（0 ≤ t ≤ 工程时长=
  max(序列/片段/cue)；无工程保持原行为），统一作用于全部定位入口与
  `_paint_playhead_at`（解码观测同界）。合法更晚内容（片段超主轨）仍可延长。
- `indexed_media.py`：采用门拒删后 sync-map 缓存命中也排期重建；新增
  `_proxy_failures` 失败记忆（一次会话一源最多构建一次，防无限循环）。
- `audio_engine.py`：三个惰性属性入 `__init__` 兜底。
- 新测试 `tests/test_p0_playhead_bounds.py`（5 项）。
- 新增 `--playback-audit` 自检入口（`twobyteasr/playback_audit_selftest.py`）：
  源码与冻结 EXE 同链路的真实工程验收（代理拒用重建/1x 真速三段/片尾/拖拽边界）。

## 验证证据

- 5 新测试 + 相关回归 95 项 + 音频 48 项全绿（test_p0_audio_recovery 的
  `test_two_lane_endpoint_recovers_at_current_position` 需真实音频硬件出声，
  存量环境门控失败，与本轮无关——1c2ed05 上同样红）。
- **真实字节级**：修复后生成器在本工程真实 optimized.mp4 上 15.5s 重建出
  5381.554s 代理（期望 5381.536s，Δ18ms），双流 1/1000，采用门 PASS；
  真实坏产物 336362ms vs 5381536ms → 采用门 (False, duration_mismatch)。
- [本节待补：EXE 审计/冻结冒烟/Build Truth 结果]

## Non-goals

- 不动 `reports/`、`2ByteASR Projects/`、用户设置；素材只读。
- 不重编码、不 speed=0.125 掩盖、不固定 FPS。
- EOF 行为重构（不自动回零/不 reload 循环）以现有 `_eof_reached` 机制 +
  本轮片尾审计覆盖为准，不另开大改。

## Progress

- [x] 工程锁定+版本核实+日志差分取证
- [x] P0/P1 修复+测试（6f1841a）
- [x] 真实字节级代理重建验证（tmp/p0-verify/rebuild_real_proxy.py PASS）
- [x] dist-staging 构建（6f1841a，dirty=术语库 agent 活动文档）
- [ ] dev 源码 --playback-audit（跑中）
- [ ] EXE 热重建含 --playback-audit + Build Truth + 冻结冒烟
- [ ] EXE --playback-audit（真实工程/真实缓存）
- [ ] swap 入位 dist + 备份旧包
- [ ] PROJECT_STATE/KNI/KNOWN_ISSUES 更新
