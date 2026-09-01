# ADR-0002 Studio 播放单一真相源

- 状态：Accepted（P25 系列收敛，2026-09-01）
- 影响范围：Studio 所有播放位置/传输状态消费者

## 背景

历史上播放状态有三份来源（mpv 属性轮询、UI 本地状态、定时器回调），产生过 "idle 假 Playing"
（mpv 进程死亡 → timer 静默停 → UI 永远显示播放中）与 playhead 恢复竞态（loadfile 后 seek 丢失）。

## 决策

1. `playback_clock.py` 是**唯一**的呈现时钟权威；时间轴、overlay、波形、cue 高亮全部从它派生。
2. transport（播放/暂停/seek）状态从 active service 派生，UI 不维护第二份。
3. 源死亡必须走 source-dead 检测 + revive 路径（恢复），不允许只静默停 UI。
4. playhead 恢复用 loadfile + start 参数的原子路径。

## 后果

- 新增播放消费者只订阅 clock，不直接读 mpv。
- mpv 封装层（`studio_mpv._send`）在进程未运行时抛错是**契约**，调用方必须处理，不许吞。

## 证据

- `twobyteasr/playback_clock.py`（"Single presentation-clock authority"）
- 测试：`tests/test_playback_clock.py`、`tests/test_playback_lifecycle.py`
- 归档报告：GLM_P9A_R8（原子 playhead）、P25 系列轮（idle 假 Playing 根因）
