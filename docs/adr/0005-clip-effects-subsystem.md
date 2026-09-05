# ADR-0005：素材效果子系统（变换/抠像/混合模式）

日期：2026-09-05（四十四轮设计，下轮实施）
状态：已接受（设计），未实施

## 背景

用户要求（Premiere 操作逻辑）：

1. 工具面板的视频素材参数（位置/缩放/旋转/不透明度）支持**左右拖拽调数值**
   （scrub）与**画布直接拖拽**；
2. **Ultra Key** 式绿幕抠像（色键）；
3. **混合模式**（正常/屏幕/正片叠底等），叠加素材可透明合成。

## 现状盘点（四十四轮实测）

- 数据面已有：`VideoClip.transform`（position_x/y、scale、rotation、opacity、
  anchor、fit_mode）+ Qt 合成器 `VideoCompositionScene` 已按 transform 绘制叠加轨、
  支持画布拖拽/缩放手柄（`transform_preview/committed` 信号已接）。
- 数值 scrub 控件已有：样式面板 `ScrubDoubleSpinBox`（按住左右拖改值）。
- 叠加轨解码：QMediaPlayer（WMF）；FLV 等容器走 mp4 代理（四十四轮已接）。
- 导出：`ExportWorkspace` → Remotion/ffmpeg；多视频轨导出链未含 transform/
  抠像/混合。

## 决策

1. **效果模型**：`VideoClip.effects: dict`（版本化 JSON，进 `.2byteproj`）——
   `{"chromaKey": {"enabled", "color", "similarity", "smoothness", "spillSuppression"},
     "blendMode": "normal|screen|multiply|overlay|softLight|addition"}`。
   transform 留在既有字段（不再包一层）。schema 变更走工程版本迁移
   （AGENTS.md 用户数据契约规则）。
2. **预览管线**：Qt 合成器内实现——色键用 QPainter 逐像素扫描太慢，
   走 `QImage` → numpy（已有依赖）`cv2` 级颜色距离掩码 + 缓存（按
   frame ptr+参数签名 LRU）；混合模式映射 `QPainter.CompositionMode_*`
   （Screen/Multiply/Overlay/SoftLight 均有对应）。逐帧 CPU 处理限制在
   ≤720p 代理上（代理管线四十四轮已接）。
3. **导出管线**：ffmpeg 滤镜链——色键 `chromakey=0x00FF00:similarity:blend`，
   混合 `blend=all_mode=screen` 等；叠加轨离屏渲染为带 alpha 的中间轨再
   `overlay` 进主轨（复用现有分段并行框架）。
4. **UI**：工具面板新增"素材效果"卡（选中叠加轨片段时显示）：
   位置/缩放/旋转/不透明度四行 `ScrubDoubleSpinBox`（双击复位）+
   抠像组（取色吸管+相似度/平滑/溢出抑制）+ 混合模式下拉；画布拖拽
   已有，数值↔画布双向同步。
5. **不做**：钢笔遮罩/跟踪（Premiere 之外的范围）；主轨（mpv 承载）不支持
   抠像——抠像是叠加素材能力。

## 后果

- 工程文件 effects 字段是新增契约（向后兼容：缺省=无效果）。
- 预览性能风险（CPU 色键）由代理分辨率+签名缓存兜底；不足则降级为
  "暂停时精确、播放时 bypass 抠像"。
- 实施顺序建议：scrub 数值行 → 混合模式 → 色键（预览）→ 色键（导出）。
