# 0044 — 导出工程域快照与单次编码

日期：2026-09-20。状态：采纳。

## 决策

导出入口必须从 `projected_cues(domain="timeline")` 捕获隔离字幕快照；不能把供单源 mpv 播放使用的源域 ASS 当作成片字幕。字幕内容、片段实例和时间域仍由既有公共投影规则决定，原工程不迁移、不增加补偿偏移。导出范围起点只在滤镜边界参与一次项目域评价和最终 PTS 归零。

无重叠、默认几何、无额外混合/抠像效果的片段图使用 FFmpeg 连续解码、精确映射、硬切/空白拼接、libass 和一次最终编码。所有片段端点在输出有理数帧格上量化，复用公共 `project_to_source_exact` 与同一音频混合图。其他图保持已有光栅合成；复杂字幕保留生产渲染。带烧录字幕的画面不走码流复制。

预览取实际处理结果：光栅阶段回传合成图，编码阶段对最终滤镜输出分支取 2fps 缩略图，经本机 loopback NUT 管道传入最新帧邮箱。UI 不使用墙钟播放器冒充导出位置，不排队积压。特殊渲染路径共用同一编码预览传输。任务总进度基于阶段工作量的固定估算权重，编码完成后仍等待完整文件校验与发布，才能到 100%。

## 代价及边界

FLV 的关键帧索引在接近零的 seek 上可能跳过首 GOP，再被 fps 的开头补帧掩盖。FLV 因此从容器头连续解码，在实际 PTS 上精确 trim；非零范围可能额外解码前段。其他容器使用10秒预滚后精确裁切。真实原工程首段与有索引 FLV 运动回归均逐帧核对，不能只用静态画面或总帧数验证。

直接滤镜路径只接受已经证明等价的图；多轨重叠/变换/特殊效果仍可能较慢。没有修复已有 gappy FLV 次轨/导出内容时钟边界（KI-36）。画面预览增加少量缩略和进程间传输，但没有额外完整解码。人工声音身份和唇音验收独立保留。

依据：[FFmpeg trim/atrim](https://ffmpeg.org/ffmpeg-filters.html)、[FFmpeg streamcopy 与 progress](https://ffmpeg.org/ffmpeg-doc.html)、[NVIDIA FFmpeg 指南](https://docs.nvidia.com/video-technologies/video-codec-sdk/13.0/ffmpeg-with-nvidia-gpu/index.html)。本机候选实测选择保留 libx264 CRF20 medium，而不是仅凭硬件存在改用 NVENC。
