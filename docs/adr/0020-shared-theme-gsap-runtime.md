# ADR-0020：新字幕主题的静态英雄帧与共享 GSAP 时间轴

状态：采用，2026-09-10。最终样例与交付验证仍见当前执行计划。

## 问题

旧生成流程把三个方向限制为组件预设，并以十项平均分放行。用户实图否决了这套审美判断。旧 HTML 的 CSS keyframes/无限动画经 WAAPI scrub，只满足旧兼容格式，不能代表采用了 HyperFrames 的静态设计与确定性时间轴规范。

## 决策

新生成采用 DESIGN → 三个独立静态 HTML 英雄帧 → 显式选择 → 所选稿的有限 MotionSpec。每份 DESIGN 在请求 HTML 前保存；静态帧逐份保存，失败重试保留已完成方向。旧方向缺少 DESIGN 时不能继续新生成，已经保存的旧主题仍可读取、编辑和导出。

MotionSpec 是现有 WebTheme 文档的可选字段。Python 验证版本、内部 selector、有限数值、属性和 easing 白名单，拒绝脚本、宿主 placement 动画、CSS animation/transition/keyframes、同属性重叠；运行时再按实际 DOM 元素检查 selector 别名冲突。空 stage 合法，任意宿主 transform 不由主题接管。

唯一动作编译器为 `renderer/src/webThemeMotion.js`，使用固定 GSAP 3.15.0 创建 paused timeline 并注册 `window.__timelines`。HTML/LIVE 和 Remotion 导入完全相同的编译器。Studio PlaybackClock 与 Remotion frame/fps 仅提供 cue 相对毫秒；Remotion 承担合成/编码，不另写插值动作。旧 CSS 主题通过现有 WAAPI 兼容路径读取。

入场最多占 cue 20%，出场最多占 15%，中间至少 65% 保持阅读；默认 320/180 ms，上限由时长压缩。Breathe 最多一条有限动作。每个元素的每个属性在零时刻显式设置最早的 FROM 值，避免延迟动作开始前先显示完成姿态；首次挂载再初始化 fromTo 并回到零，保证直接 t=0 与逆向 seek 的像素一致。换 DOM/时长销毁旧 context，结束显式清透明。独立档案可带预览播放器，播放器只向 paused timeline 提交时间；生产 LIVE/Remotion 没有浏览器自走动画。

新表现字体为应用持有的 OFL 字体资产；原文件、许可证和 Remotion public 副本一起分发。HTML 将所需字体内嵌，Remotion 从相同字节的本地资产读取，等待字体完成后 seek。思源黑体仅补缺字。模型不能指定任意资源 URL。

## 验证边界

2026-09-10后续用户修订（覆盖此前V3资产硬门）：角色是可选资源；已知404/超时/不可用只记录错误并省略角色，不能阻止静态排版、底板、材质和构图。禁止抽象熊/emoji占位，允许完全无角色的合格静态设计。`optional_motif`保留严格资产读取器的身份/Alpha校验，但将不可用结果转换为omitted状态；静态证据只在character_present=true时要求角色辨识门。默认V2预览也不得因“透明画布”删除局部框体。用户选择门与单一GSAP时间权威保持不变。

2026-09-10 V3静态契约追加：透明画布与局部底板分开，颜色职责必须真实消费至渐变/多层边缘/材质。关键吉祥物先核验本地PNG/WebP及来源、身份、Alpha和最小尺寸；缺少合格资产时保留设计并停止，不用SVG/CSS/emoji占位，不发放静态候选。静态编译不创建空GSAP时间线，动作隐喻仅记录为文字；必须在三背景、实际尺寸及逐项图像硬门之后等待用户选择，再进入既有MotionSpec路径。checked=0或平均分不能替代这些门。此次实现为显式静态入口，未改变已分发的A验收包和旧运行时。

`verify_motion_spec.py` 比较正反 seek、短 cue、硬清除与六张生产 Remotion 帧；`verify_motion_video.py` 比较实际 ProRes 4444 解码帧；`verify_theme_hyperframes.py` 将原始 HTML/CSS/字体与共享编译器交给官方 CLI 的 lint、check、keyframes。CLI 宿主仅登记同一条 timeline，没有第二套动画。

HyperFrames 0.8.20 的 `keyframes` 使用静态脚本解析，不能展开外部通用 MotionSpec 编译器；本例输出空 tween，`--shot` 无法选中动画，不能报作通过。实际运行时 `__2byteMotionMap` 给出七条动作，生产渲染器实采关键帧作为补充。CLI `check` 的透明主题 contrast 检查数为零，浅/深/游戏背景必须人工查看，零错误不等于文字对比度达标。

视觉复核采用逐项通过/失败和图像证据，任何关键失败都阻止放行，不再用分数平均。最多三轮定向返修。Provider 传输未成功识图时必须明示，不能用模型自述或技术测试代替助手实际看图与用户最终判断。
