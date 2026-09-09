# ADR-0015：follower 使用独立 libavcodec 进程与真实帧时间戳

日期：2026-09-09。状态：已实施，长时与冻结验收待完成。

## 背景
ffmpeg rawvideo+fps 管道只能以请求时刻加帧编号推算 PTS。速率调整重启进程、固定半帧拒收在真实1440p60长录播三轨4×实测造成只显示首帧。需要读取真实 PTS/DTS，先丢弃过期解码帧再做BGRA转换，并在热切速时保持codec。

## 决策
保留唯一 PlaybackClock、ClipTimeMapper、V1/mpv 和独立音频架构。每条follower由常驻私有子进程持有PyAV/libavcodec容器；收到项目映射后的source demand才推进，不创建播放时钟。仅显式seek/path/generation不连续触发容器seek，速率变化改变取帧节奏。

stdin命令单槽替换，stdout长度明确的JSON+BGRA包；两端各一张待交付图像，native解码提前队列最多16帧。转换只发生在子进程，只发布不晚于目标的最新真实帧。GUI接收只包裹不可变owned bytes。原始PTS/DTS/timebase、容器origin、首解码/接收/发布时间一并记录；原始帧只减容器origin，不能重复加stream start或clip in。

PyAV17.1.0作为小型工作台视频运行依赖打包，不引入ASR引擎。默认软件解码8线程；没有测量过完整download/convert/upload成本前不启用硬件路径。进程坏死有界恢复，损坏媒体明确FAILED并等待新epoch，不反复重启同一坏源。

## 证据与限制
真实源 raw PTS17ms、container origin17ms，首source PTS0；两个冷进程首帧约166ms。实际headed三轨4×从两个各1帧变为36.0/35.4fps，p95间隔41.9/44.2ms，见active plan原始数据路径。原FLV约一小时冷随机seek仍约1.1s（容器seek约1.0s）；已完成无损索引的路径另测，不能隐去此失败。显示器扫描不等于GUI收到帧，后续验收需要上传ack和原生画面。

补充（2026-09-09）：原生视频RGBA采用文件映射双槽，收到mpv完成/取消ACK后才能复用，epoch变化不提前释放读取中的槽。2ms有界合并同轮V2/V3，避免首到轨同步合成抢占后到轨；性能按每clip真实PTS去重ACK计，start等待和运行窗口分列。用户明确授权音频预览仅复用当前项目视频已启用的无损索引副本路径，无ready时原样返回，不触发新的音频索引或修改canonical graph。严格PCM边界差异见当前报告。
