# ADR-0029 — Validator 数值 patch 与渲染选框所有权

日期：2026-09-12。状态：实现；完整产品验收仍见活动计划。

## 决策

MotionSpec 范围保持原协议。只有 validator 的 `MotionRangeError` 明确列出的有限数字 from/to 叶节点可以进入一次同 Provider 定点请求。私有副本中的验证 witness 只用于继续发现其他错误；它既不是修复结果，也不能进入候选、保存或渲染。完整非数值契约先通过，才允许外部 patch 请求。

Provider 输出必须是严格 patches 对象；逐路径核验索引、类型、有限性、范围、完整覆盖和类型敏感结构差异，再重新跑完整作者契约。修复请求有独立 receipt，关联父请求和当前 operation/generation/stage/cancel。无效、取消及迟到响应不能发布。json_object 不代表服务端执行 strict schema，本地边界对所有 Provider 相同。

字幕选框消费实际渲染主体的 alpha，不再由字符数量/Qt基础字号估算正式变换框。普通字幕使用同一 ASS 编译器、随包字体及 libass 的光栅；已显示的高级 LIVE/Fidelity 和拖动时临时提升的原生字幕使用最终显示光栅；HTML 使用当前 worker 的同一浏览器、字体 ready、两次布局帧、语义文字及局部装饰范围，再取实际暂停 alpha。

坐标链为光栅像素 / 光栅 viewport → video contentRect 逻辑像素 → 原生合成器一次 DPR。letterbox 来自 contentRect，仅加四逻辑像素编辑 padding。HTML 全屏装饰不进入主体裁取范围；没有语义主体时不回退到整个画布。

几何请求在暂停且人工选中 cue 时按真实内容/样式/位置、可见光栅、视口、DPR、worker/config/seek generation 合并失效。后台工作与异步完成信号携带 key，结果过期则丢弃；播放期间不测量、不显示 handles。诊断需显式环境变量启用，正常播放不逐 tick 同步 DOM 或 repaint。

## 约束与证据

mpv 必须通过 `--sub-fonts-dir` 使用与测量器一致的随包字体；仅 Qt 注册字体不能保证 libass 选到 Heavy。
这不改变作者数据格式、字幕换行策略、输出成片、播放时钟或导出协议。
几何包住可见像素不等于超长文本未被画布裁切，也不等于所有作者排版或正常 AI 闭环通过。

实现、实际失败及源/包证据见 [活动计划](../exec-plans/active/2026-09-12-motion-repair-selection-bounds.md)。
