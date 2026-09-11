# ADR-0027 · 字体原始选择与生产解码所有权

状态：Accepted，2026-09-11。

预览 VideoDecodePipe 是可覆盖的最新帧邮箱，不是逐请求 RPC。真实 3453 帧工程在请求 57517ms 时已取得有效帧，却因 decode-ahead 的 EOF 被合成器拒绝，READY 只是错误消息兜底状态。

生产导出使用独立 SequentialExportDecoder，持有自己的 PyAV container，以 Fraction 时间映射驱动顺序解码；只保留当前/下一帧与一个转换结果。结果同步返回 request/generation/clip/实际 PTS，既不接收预览邮箱，也不消费预览 worker 的启动/迟到消息。重试新建实例，不复用污染状态。首尾完整可解码性在渲染前索引，越界只允许一个实际尾帧间隔；大越界失败。PlaybackClock、预览 worker 与既有 ClipTimeMapper 整数 API 不变。

能证明视频、音轨、时轴与原源完全相同的单 V1 图，直接进入一个持久 FFmpeg filtergraph；普通字幕用 ASS，时间无关的高级图每 cue 生成一次真实浏览器透明层再复用。HTML、动效和不满足证明的多轨仍走原效果路径。多轨中间 FFV1 暂保留，其性能不属于本次单 V1 benchmark。所有成片完整解码校验后原子发布；压缩透明层缓存受渲染器/字体字节身份和 2GiB 预算约束。

字体文件 name/OS2 数据归 font_metadata 读取，既有 font_system 与 resolved_caption_style 共享该结果；SubtitleStyle 增加可选 face/weight/file/index，不改变 ASR 或媒体图格式。只有旧 full-face alias 经实际字体数据唯一证明 Heavy/900、且未指定 weight/style/file 时才补齐身份。缺失字体的临时无衬线 fallback 带警告且不写回项目。预设按原始 JSON 字段覆盖，几何须显式选择；应用样式不能改 cue 文本、时间或自动缩小字号。不同预设选择各占一撤销事务，重复应用无变化。

后果：数字 weight 不再被当作视觉字体匹配的证据；需要字体字节、实际渲染和保存重开共同验证。已有项目内手工/自动 split 无可靠来源标记，不按 ID 猜测合并。见当日活动计划与真实证据目录 tmp/preset-export-20260911。

ASS 边界单独做 em → REAL_DIM 转换：读取同一 face 的 unitsPerEm/usWinAscent/usWinDescent，生成 ASS 字高并补偿 line-box 锚点；作者的90px始终保留，不能为对齐而写回130.32。libass Style Bold 仅布尔解释，所以每个事件另发实际 `\b900`。真实15字ASS与CSS白色墨迹宽1345px相同、上下边界差1px，数字相同不代表单位相同。

HTML同一契约：舞台默认是视频全尺寸，作者文字框几何不由运行时擅改；保留1080p作者单位，LIVE vh/Remotion tokenStyle只换算一次，等待字体加载后测量，溢出不缩字。face weight沿既有appearance可选字段传递。生产先渲染首句/最长句并核验alpha，完整输出仍需活动cue的最终像素检查，文件完整可解码不能代替字幕可见。
