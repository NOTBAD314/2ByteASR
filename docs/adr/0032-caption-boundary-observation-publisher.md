# 0032：已准备字幕首帧的媒体观察线程交接

状态：已采用；外部 mpv IPC 的严格逐帧同步限制仍开放。

## 决策

一次字幕选择与可见性提交固定使用同一个有理数帧样本，不能把视频帧选出的 cue 再拿平滑 UI 播头判断是否过期。普通 ASS 保持原生时间轴求值，真实间隙不填补。

对于 source 模式、不重叠且已经准备好像素的高级字幕，CaptionBoundaryPublisher 在现有 mpv 观察线程中按区间选择首帧。它只接收不可变 cue 区间、实际 BGRA 文件和整数几何，最多保留八项。工程、样式、映射、视口、seek 和关闭使旧任务失效；重叠及交互沿用既有 GUI 选择规则。后续动画仍由原渲染器产生。同一 cue、代际和几何下完全相同的 PNG 不重复上传。

媒体事件产生的首帧任务优先于心跳；执行 GUI 位图请求前先消费已到达的媒体事件。旧 cue 的提交和清场均在 actor 执行时核对身份，文件持有至 ACK。

## 验证与限制

native 1000 条测试经同帧事务修正后零像素失败。高级 1000 条最新测试为静态 27、HTML 39 个首帧旧 cue，均实际采样到全部 1000 条；1 秒边界及精确 seek 通过。排队通常小于 1ms，但部分 overlay-add 确认耗时 1–18ms 跨过视频刷新。此通路降低延迟，不能承诺外部 IPC 与呈现时刻严格同步，也不能把 time-pos 称为已获得的原生逐帧 PTS。

下一处边界是 mpv 原生视频合成/呈现接口；不得用提前显示 B、延长 A 或放宽像素门来掩盖残余误差。代码入口为 caption_boundary_publisher.py、studio_mpv.py 的事件排空与 post_raw_overlay。证据位于 docs/reports/archive/2026-09-12-storage-boundary-cli/evidence/source-acceptance。
