# ADR0046：AI 设计主题、技术及画面证据边界

日期：2026-09-20。状态：实施中。

用户原始 brief 与哈希是主题/明确约束的唯一来源。作者 art_direction_contract、design_spec 保留原样作为设计证据，不靠重复 theme 字段或英文关键词判定技术有效，更不以补字符串证明主题完成。现有 WebTheme/MotionSpec 继续作为唯一源码与时间协议。

结构/安全、本机试渲、实际视觉质量分别记录。缺少外部视觉评分不阻止用户选择有有效预览的候选；实际核心要求违背须记录 blocking 与帧证据，普通审美建议可供用户选择。用户选择以源码/预览哈希单独留痕，不伪造视觉模型审查或主题分数。

CSS 的资源引用通过 URL 提取和有界 SVG 内容解析验证，不使用扫描整个 CSS 的负向前瞻正则（该表达式误拒内嵌 SVG 的 url(%23id)）。在既有静态 SVG 范围内增加单个 feTurbulence 的有界本地滤镜：最多4个滤镜、单primitive、有限频率/阶数/固定seed、只引用当前SVG的ID。网络、文件、脚本、image/href、DTD、实体和递归图继续禁止。用户原稿保持字节与视觉语义，修复版本另存。

重放入口 scripts/replay_ai_design.py 显式零模型调用；原始响应先落盘，再解析/规范化/验证。检查器或宿主版本变更必须复验旧产物，旧审核不能自动移给新源码。

参考：Hypit 56057fd0c1b6ed6898b0c591d97f85b6e6472e85 的 document.ts/HyperFrames，anything2explainer 735c79c8724e897e8971cd59dde7e5aa11e4d6ce 的构建/QC/动效/帧指标协议。仅研究思路，未复制实现、模板或资产。前者 modified Apache 附多租户/商业再分发条件，后者 PolyForm Noncommercial；参考下载仅在 tmp，不入包。统一时间、字体资源准备、组件隔离、真实帧定位及局部复验适用于现有宿主；不采用参考项目固定风格/画幅/FPS/阈值。Hypit 产物复用为显式复用完成输出，不是自动断点续跑。
