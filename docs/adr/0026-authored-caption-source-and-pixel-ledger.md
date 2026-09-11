# 0026 — 字幕创意源码所有权与像素账本

状态：2026-09-11 接受。替代 ADR-0024 的正常生成路径与本地对照回退规则。

2026-09-11物件返修修订：保留契约/规格的明确主题身份与作者所声明材质selector必须落入实际HTML/CSS的门；删除“所有Balatro必须同时包含chips-stack/mult-flame/joker-mark/foil-shimmer/card-slider/crt-local”的隐式六件套。该约束会强迫纸面金属光扫、金币CRT纹，违背最新用户要求。signature_elements来自作者各稿vocabulary；实际主题表现仍由绑定源码的像素审查判定，不把类名存在当成审美合格。新请求版本source-3隔离旧缓存，既有主题和账本可继续读取；MotionSpec/runtime协议不变。

用户明确指定 Balatro 后，旧链路仍用只有六个结构枚举的 DesignSpec，把创意约束在统一 HTML 骨架内；正常入口还在一份 Provider 规格后补雪脊、远征、赤岩两份本地对照。原稿的主体关系不能控制最终 DOM，错误不能归结为模型审美。旧三份用户评分统一为3/10、accepted=false。

所有新请求走 caption_creative_pipeline：冻结未经strip/scope追加的raw_user_prompt；优先级固定为当前原始要求、当前正例、明确认可历史、素材字幕、技术约束、通用美学、默认。一次创作回应先保存原文，再读取三份艺术契约、独立设计和作者自有HTML/CSS/MotionSpec。第二步安全适配只验证并规范化空白/HTML空元素，不重新选择结构、材质或布局，不静默删减。旧编译器仅用于已存在的旧设计恢复。

ThemeLedger记录prompt/hash、带内容hash的参考、正负例、艺术契约、设计、构图族、生成源码/hash、预览/hash与各阶段语义保留。cache_key包含原始prompt、所有参考内容、主题版本和正负例。Balatro要求同时存在于契约、规格与实际HTML/CSS层；缺失即停止，无旧稿回退。Crystal额外检查透底、折射、切面、色散、洁净字芯声明与表面反光动作，不在本轮生成Crystal。

Provider自有DOM可不同，禁止三稿同DOM换色。技术边界仍是本地安全主题格式：任意受支持标签层级、静态CSS、有限class MotionSpec与透明画布；目前没有新增任意JS执行或图像资产协议。Joker图像端点404时本轮使用明确标注的JOKER排印字标，不用SVG假装插画。

同一GSAP编译器由HTML/LIVE、Remotion逐帧时钟、HyperFrames暂停时间轴消费。rotationX/Y与多个独立有限保持动作允许，不强套“一次呼吸”的house规则。字体预加载后按最窄实际祖先容器统一测量，三层字芯/内圈/外圈不可各自缩放。共面字层先flat合成再旋转整张卡，避免preserve-3d的GPU叠层争用。

真实三帧、游戏全图与1:1预览保存后，Studio处于VISUAL_REVIEW。必须有明确实际看图记录、主题≥8和色彩/材质/构图/字体分项评价，且当前源码、原始要求、参考、预览文件均与审核哈希一致，才开放选择器。没有已授权视觉审核服务时保留待审草稿，可由审查工具填写账本后点击“检查视觉审核结果”；不伪造自动评分，不自动应用工程。当前助手完成的主观审核不等于用户认可。

本轮没有进行Provider排行榜；Astra直接读取实际图并创作。Agy外发图片请求被自动审批拒绝，未执行、不声称看图。真实生产ProRes/解码帧、Studio原生窗口、HyperFrames通用检查分别保存。HF对三层描边/渐变透明字芯存在通用遮挡误报，须保留原始结果，不将其整体通过与像素审核混为一谈。
