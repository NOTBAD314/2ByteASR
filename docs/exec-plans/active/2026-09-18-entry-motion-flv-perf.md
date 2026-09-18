# 2026-09-18 进入速度/界面动效/FLV 预览流畅度 + 工程库批量删除

## Goal

1. 工程库批量选取与删除（用户截图：大量"未命名工程 4x~6x"空档，0 条字幕 · 00:00 · 无源媒体）。
2. 进入 Studio 主线程阻塞消除（点击→首反馈/可控/视频首帧）。
3. 动效短、连贯、可打断（120–180ms 展开 / 100–150ms 收起起点）。
4. FLV 预览残留微卡顿定位与修复（continuous proxy 已绑定仍卡）。
5. 交付到日常入口（dist EXE）。

## 事实基线（2026-09-18 核实）

- 用户运行 dist EXE = a1c3577（Sep 18 01:31 构建）= 当时 HEAD 070404f，非旧版本；mpv 已绑定 continuous.mkv（proxy 生效）。
- mpv = tools 捆绑 v0.41.0-923-g7b8915bc1（IPC 实测属性有效性）。
- `[PlaybackPerf]` 整场 549MB 日志只发 1 次：旧属性名 `drop-frame-count`/`vo-drop-frame-count` 在 v0.41 **不存在**（IPC 实测 property not found），且从未注册观察 → 恒 None。
- `studio-open.log` 549MB / 663,967 心跳：MEDIA_CLOCK_POSITION+OWNER 每 150ms 两行长行（暂停态持续发射）。
- 用户真实进入时间线（EXE 日志还原）：recovery 339ms → hydration 361ms → mpv_loadfile 341ms → OPEN_FINISHED 1393ms → **review_model_build 1434–2756ms（1322ms 阻塞）** → 首帧 2818ms（被 review 阻塞推迟：mpv 1384ms 已加载完，首帧 IPC 等 GUI 线程）。

## Non-goals

- 不动 Recognition 结果 schema / .2byteproj 主格式 / settings schema（autosave 增加旁路边车文件，不改主格式）。
- 不重做 continuous proxy 本体；不做低分辨率轻量预览代理（实测解码不是瓶颈）。
- 字幕特效播放性能不在本轮（用户明确：动效=应用界面）。

## Acceptance criteria 与结果

- [x] 工程库批量选取/删除：管理按钮→勾选（卡+列表）→选中空工程→确认删除（unlink+清最近记录）；Esc/完成退出；测试 5 项。
- [x] PlaybackPerf：v0.41 有效属性（decoder-frame-drop-count/frame-drop-count/vo-delayed-frame-count/estimated-vf-fps 实测有效；mistimed 情境性→N/A）；播放期窗口持续发射；累计取增量（换源归零重算）；测试 3 项。
- [x] 心跳降采样：heartbeat 1Hz + 语义变化（暂停/倍速/属主/媒体源）立即落盘；非心跳来源全量；测试 1 项。
- [x] 进入路径（dev 源码 5 轮真机，工程副本+真实 18.4GB 代理复用）：recovery 438-710→12-114ms；review_model_build 581-1322→6-24ms（分片总墙钟 ~3.7s 无单段阻塞）；READY/首帧 2.4-3.6s（EXE 上从基线 2.8s 起还会更低）；5 轮无闪退、QTimer 28 稳定、threads 13-14 稳定、close 72-288ms。
- [x] 动效：面板展开 180ms/收起 150ms（原 240 双态）；滚轮无插值（天然可打断）+触控板 pixelDelta 直通维持；对话框淡入 190ms、按钮反馈 120ms 在带内。
- [x] FLV 流畅度（源码真机，复用已有 continuous proxy）：正常区间 120s = 0 停顿/0 解码丢帧/60fps vf/0 underrun；跨洞区间 120s（穿 5902-5908 的 4 个 ~1s 联合洞）= 0 停顿、VO drop 6/delayed 4（边界处）、0 underrun；字幕密集段 60s = 0 停顿、advanced/native 双路由活跃。
- [x] seek：5907/8000/12000/14400 全部 123-393ms 精确到位；**发现并修复"开工程后首 seek 被换绑吞掉"真 bug**（5872→7061/0 两轮复现，修复后五连 seek 全精准）。
- [x] 回归：触及面 141 项全绿（test_studio_ui 3 失败经 070404f 基线对照为存量；p25_2_12_3 的 waveform_progress_signal 断言为上轮遗留，本轮补齐）。
- [x] staged EXE：build_desktop_exe -Clean 188s，Git 7f0b653 Dirty=False，Build Truth 632/335/1/4 零差异 errors=0，EXE 12,629,408B SHA256 97456df2…；带洞 FLV 冻结冒烟 5/5 过；已入位 dist/2ByteASR（旧包备份 dist-prev-070404f-prebuild）。

## Findings

1. **进入两大块**（用户 EXE 日志 STARTUP_OPERATION 还原）：review_model_build 1322ms（QC 全扫）+ project_recovery 339-710ms（每次为指纹比对完整解析 9MB autosave 候选 + recoverable_autosave 还会再 load 官方一次）。
2. QC 热点：`segmentation_equivalent`/`normalize_*` 对相同文本对重复求值（等价判定、votes、冲突分类各一遍）→ lru_cache 后全扫 672→334ms，issue 数逐一致（4047/84/0/16/2/792）。
3. 首帧被 review 阻塞的机制：mpv_loadfile 早已完成，首帧确认走 mpv IPC → GUI 线程被同步 QC 扫描占死 → 分片化（400cue/片 QTimer 链）后无 >150ms 单段。
4. recovery 双重解析：`recoverable_autosave` 内部 load 官方 + 调用方 load 候选比对指纹。修法：官方对象直传 + autosave 写入时落 `.fingerprint.json` 边车（project_id+content_fingerprint，mtime 新鲜性校验），命中即免解析。
5. 首 seek 吞 seek 竞态：开工程若未在 open 期完成换绑（冷缓存/代理晚就绪），首个用户 seek 触发 original→proxy 换绑链，而换绑用的 timeline_ms 是跟随定时器未传播的旧播放头 → seek 目标丢失（复现：seek 5872 落 7061/0）。修法：换绑采纳 `_active_seek_trace` 的挂起精确 seek 目标（不能用 visual_position——画布未绑媒时为 0）。
6. mpv v0.41 属性实测（IPC get_property）：decoder-frame-drop-count/frame-drop-count/vo-delayed-frame-count/estimated-vf-fps 有效；mistimed-frame-count/vsync-jitter 情境性 unavailable；drop-frame-count/vo-drop-frame-count **不存在**。
7. 测量方法论：MEDIA_CLOCK 心跳只在暂停态发射（播放期走观察者路径），不能当呈现帧率；GUI 停顿用 dispatcher awake→aboutToBlock 忙段（awake 间隔会把空闲当停顿）；呈现帧率以 estimated-vf-fps 为准。
8. 用户感知"轻微卡顿"在本轮源码测量中未复现（两段 120s+60s 全零停顿）；与用户 EXE 环境的差异点：心跳日志 I/O（已降采样）、进入期后台负载（已分片）。**待用户在全新 EXE 上复验主观感受。**

## Decisions

- D1: 删除语义沿用现有单删：仅 unlink .2byteproj + 清 recent_projects；不碰媒体/缓存。
- D2: 心跳降采样以诊断不丢为界：位置类逐拍收敛为 1Hz，暂停/倍速/属主/换源立即落盘，非心跳来源全量。
- D3: QC 分片在 GUI 线程（QTimer 链）而非工作线程：QC 是历史敏感路径，token 失效重扫即可保证语义，避免 GIL/并发正确性风险；提供 sync=True 给测试/同步调用方。
- D4: 指纹边车为旁路文件（`.fingerprint.json`），旧 autosave 无边车时回退全量解析路径，格式兼容。

## Blockers / 待验证

- 用户真机主观验收：新 EXE（7f0b653）的进入干脆度/动效/预览流畅度；尤其冷缓存首次会话（KI-37 窗口）的首跳转。
- 帧预算级动效验证（60Hz 16.7ms 停顿统计）未做录屏级审查——本轮以代码时长带+真机无停顿测量代替。
- 2×/4× 与多轨场景未在本轮重测（1× 全绿后按用户优先级后置）。

## Progress

- 2026-09-18：计划建立；版本/播放源/日志证据核实完成。
- 2026-09-18 II：A（批量删除）/D1/D2/B（QC 缓存+分片+recovery 边车+换绑吞 seek 修复）/C（面板时长）全部落地；真机验证（进入 5 轮+播放 3 段+seek 5 点）通过；回归 141 绿；EXE 重建入位（Build Truth 零差异+冻结冒烟 5/5）；KI-38 记录。
