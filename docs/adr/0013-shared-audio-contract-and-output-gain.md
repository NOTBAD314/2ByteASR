# ADR-0013：共享音频图与设备输出增益

状态：Accepted（2026-09-08）；长时硬件验收继续在 active plan 记录。

## 背景

默认 0dB 工程的导出没有进入多轨音频图（KI-24）；修改 gain 会通过音频轨脏标记重建视频，并重启 ffmpeg。QIODevice 自身还有不带播放 generation 的预读队列，暂停预热后播放会消费前一阶段的数据。4× 时按 GUI 到达时间推算 seek，可能把迟到心跳当成源跳变。

## 决策

- `audio_graph.capture_audio_graph` 输出内部版本1的可序列化快照：来源/素材/clip/Vn/An身份、裁切、轨道顺序、增益、mute/solo、已解析的时间段。此版本属于任务快照，不改变工程或 settings schema。
- 实时预览按当前时间编译 segments，最终导出按范围编译同一 segments；默认0dB也必须携带音频图。预览 transport rate 不写入图，clip rate 保留。音调继续使用 atempo 保持。
- 2026-09-09补充：segments 已完成 master/mute/solo/持久化选轨裁决，播放层只能消费已解析输入，不能再按瞬时 selected_video_clip_id 或底层V1二次选主轨。单条解析结果输出该条，多条进入统一混音。源码真实V2选轨静音复现及WASAPI双频证据见本轮 recovery plan。
- 一个 StudioAudioEngine 和一个 QAudioSink 是全部轨道的物理输出所有者。ffmpeg 输出分轨 float PCM；设备线程负责混音、格式转换和5ms增益斜坡。增益改变不重建解码器或设备。
- 自有 ring 是唯一预读队列：QIODevice 使用 Unbuffered，暂停/preroll禁止设备发布。源/clip/明确 seek/速率变化由 generation 使旧输出失效；心跳延迟不触发硬重启。热切速固定共同锚点，等新代际的实际PCM就绪后恢复。
- G 使用不覆盖原生视频的弹窗；临时增益不写工程。应用产生一次 AUDIO_GAIN 事务，取消立即恢复，退出动画不延迟恢复音量。

## 证据和限制

六秒3轨源码1/2/4×设备提交分别1152000/576000/288000字节；G30次原生窗口身份稳定。默认图、linked solo/trim、增益无重启和PCM序列有回归。具体源码/冻结、loopback、长时偏移及未达门性能值以本轮计划/报告为准；设备提交不能冒充实际扬声器输出。

本决策替代ADR-0011中“增益变化使缓冲失效”和“默认0dB维持旧导出行为”两条；其余起播/EOF/单时钟约束保持。
