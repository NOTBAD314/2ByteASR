# 2026-09-18 进入速度/界面动效/FLV 预览流畅度 + 工程库批量删除

## Goal

1. 工程库批量选取与删除（用户截图：大量"未命名工程 4x~6x"空档，0 条字幕 · 00:00 · 无源媒体）。
2. 进入 Studio 主线程阻塞消除（点击→首反馈/可控/视频首帧）。
3. 动效短、连贯、可打断（120–180ms 展开 / 100–150ms 收起起点）。
4. FLV 预览残留微卡顿定位与修复（continuous proxy 已绑定仍卡）。
5. 交付到日常入口（dist staged EXE）。

## 事实基线（2026-09-18 上午核实）

- 用户运行 dist EXE（a1c3577=070404f，Sep 18 01:31 构建），非旧版本。
- mpv 已绑定 `%LOCALAPPDATA%\2ByteASR\cache\media\seek\d7e9...\continuous.mkv`（proxy 自动换绑生效）。
- `[PlaybackPerf]` 整场 549MB 日志只发 1 次：计时器暂停即停、仅 seek() 边缘重启；`vo-drop-frame-count`/`drop-frame-count`/`mistimed-frame-count` 读出全 None（mpv v0.41.0-923 属性名待核）。
- `studio-open.log` 549MB / 663,967 心跳：MEDIA_CLOCK_POSITION+OWNER 每 150ms 两行长行（仅暂停态发射，播放期无心跳）→ GUI 线程持续 I/O。
- PLAYBACK_HEALTH 每秒序列化大 JSON（单行 8KB+）。
- 今早 10:59 会话：original FLV 打开 → 1ms 后 proxy_ready 换绑 continuous.mkv；seek_requests_10s=7（暂停态）。

## Non-goals

- 不动 Recognition 结果 schema / .2byteproj 格式 / settings schema。
- 不重做 continuous proxy 本体（已验证包数一致）。
- 字幕特效播放性能不在本轮（用户明确：动效=应用界面）。
- 不做低分辨率轻量预览代理，除非实测证明解码是主要瓶颈。

## Acceptance criteria

- [ ] 工程库：进入选择模式→勾选（卡+列表两视图）→"选中空工程"快捷→确认删除（.2byteproj unlink+最近记录清理）；offscreen 测试覆盖。
- [ ] PlaybackPerf：mpv 0.41 有效属性名（无效→N/A+原因）、播放期窗口持续、累计计数取增量。
- [ ] 心跳/健康日志降采样后 GUI 写盘频率显著下降，且诊断能力保留（窗口汇总）。
- [ ] Studio 进入：点击→首反馈 <100ms；缓存就绪再进（同进程）→稳定界面争取 <300ms。5 轮进入/退出无闪退、无信号/任务叠加。
- [ ] 动效：过渡 120–180ms/收起 100–150ms；连续反向操作从当前状态接续。
- [ ] 1x 连续预览 ≥2min（正常区间+跨洞区间）：可见冻结计数、GUI 长帧统计、音频 underrun=0；对照修改前。
- [ ] 相关回归全绿；staged EXE 重建入位 dist，Build Truth 零差异。
- [ ] AVSync 语义不回退：洞边界（~1:38:22 原始时间）跳播同步正确。

## Current state

- HEAD 070404f，工作区净。用户 EXE=源码同提交。
- 本轮开始：环境检查完毕（H 盘素材在、venv 在、无运行实例）。

## Findings

（随轮次追加）

## Decisions

- D1: 删除语义沿用现有单删：仅 unlink .2byteproj + 从 recent_projects 清记录；不碰媒体/缓存。
- D2: 心跳日志降采样以"播放诊断能力不丢"为界：位置类逐拍日志收敛为异常/边界时发射。

## Blockers / 待验证

- MEDIA_CLOCK 心跳播放期不发射（观察者路径不同）——GUI 长帧测量需自建探针，不能拿心跳当呈现帧率。

## Progress

- 2026-09-18：计划建立；版本/播放源/日志证据核实完成。
