# ADR-0007：叠加视频的解码进程所有权

状态：Accepted，2026-09-08。

## 决策
- 默认 SecondaryVideoSource 是 GUI façade + VideoDecodePipe；解码完全在自托管 ffmpeg 子进程。GUI 不创建 QMediaPlayer/QVideoSink，不持有 WMF 帧/会话。
- ffprobe 给出尺寸/采样信息，ffmpeg 按明确 fps 时基输出 BGRA rawvideo。管道反压 + 单完整帧 mailbox 限制内存；源时间由项目 PlaybackClock/ClipTimeMapper 请求，不另建自由播放时钟。
- seek/换源/变速用 epoch 使旧读回失效；子进程启动和阻塞读取属于控制线程，GUI 只轮询完成帧。暂停无解码推进，倍速降低源采样密度以限制呈现负载。
- cancel/关闭直接 kill 所拥有子进程、join 有界控制线程；读回/探测超时看门狗和最多三次失败防止重启风暴。释放后拒绝迟到帧。
- 旧 Qt 实现迁入 secondary_video_legacy，仅供旧回归及开发性能对照；生产入口没有自动回退到它。原 WMF codec 白名单代理路由退出默认播放路径。

## 影响与验证
原 mpv 主时钟、音频路由、原生 bitmap 呈现接口保持。预览解码限 1920×1080，完整分辨率离线导出可显式关闭该上限。
真实 ffmpeg 测试覆盖 seek/latest epoch、暂停、子进程被杀、无效源有界重试与回收。
headed `tmp/pipeline-headed/20260908-103058/`：原生 mpv 三轨/抠像可见，1×/2×持续发布，双向 seek 62/78ms，关闭297ms且子进程回收。该数据为源码运行证据，不等于显示器扫描帧率或 frozen 验收。
