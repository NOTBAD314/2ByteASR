# 0023 — 字幕外观与人工审核所有权

状态：2026-09-10 接受；运行验收见 caption-runtime 活动计划。

RenderCueDTO/持久化必须保留 base_preset_id、appearance_generation 与手动覆盖。ResolvedCaptionStyle 以不可变 JSON 保存嵌套样式，读取器取得副本；ASS、VisualCueSnapshot 与生产导出共用解析和测量。优先级为主题默认、完整预设、工程样式、cue 手动覆盖。度量缓存按文字/字体/字号/安全宽度/缩放区分，播放不重新决定字号。最小字号仍溢出的编辑/预设应用在数据层拆 cue；不足100ms无法安全拆分时保留 requires_split。

浏览器显式 document.fonts.load 后才测量，不能仅靠过早完成的 fonts.ready。每个DOM实例锁定一次字体/布局，失败固定fallback。VisualGraph与Web语义文字强制单行，各描边/阴影层共享布局。

ASR片段共识来自独立转写，不能称为声学概率或润色事实。两路同位置支持的有限差异可采纳；争议首字与数量保留。记录候选、时间范围、对齐、置信来源和理由。人工编辑/选稿在 studio_state.manual_caption_text 持久保护，模型无权覆盖，Undo恢复原人工状态。

审核Enter先提交内存与选择，seek/检查器带project与generation校验异步执行。普通Enter提交并前进，Ctrl+Enter额外播放。确认不重建整表/ASS；编辑渲染仍由既有debounce/actor发布。本轮尚未增加下一条视频帧解码预取。
