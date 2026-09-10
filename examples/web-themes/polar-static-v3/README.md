# 北极熊字幕 V3 — 资产门阻塞

后续规则已更新：用户取消资产硬门，当前编译器会省略不可用角色继续生成。已完成的无角色三稿见`../polar-static-v3-no-character/README.md`及本轮four-regressions计划；下文保留此前阻塞记录，不代表当前规则。

这三份是静态设计计划，不是已生成的英雄帧，不可作为视觉通过或用户选择候选提交。

- `design-options.json`：同一句“啊感觉他就是你看”、相同1920×1080与底部安全区，三个不同的底板/熊位置/字体材质计划；`selected_concept_id`始终为空。
- `cryo-ledge-DESIGN.md`：左侧熊掌承台，黄油体与深色冰岩。
- `alpine-slab-DESIGN.md`：右侧侧身熊、互扣雪板，得意黑与刻纹。
- `frost-crest-DESIGN.md`：中央伏框熊、徽冠轮廓，快乐体与冰瓷细霜。

内置图像生成调用在2026-09-10返回`http 404 Not Found`，没有输出图像。仓库未找到合格透明北极熊滑雪镜资产；近期生成文件实际为兔耳角色精灵，不能替代熊。`motif_asset=null`，`asset_source.kind=pending`，技术计划保留，不生成SVG/emoji/白块占位。

参考按实际HTML标题确认：正面`Balatro CRT Mult`与负面`雪坡探看`，位于`tmp/caption-audit-20260910/visual/A-audit-copy.html`和`B-audit-copy.html`；已亲看各自`*-game-1500.png`，只参考完成度，不复用旧运行时。游戏背景冻结文件同目录`game.png`。

`web_theme_compiler.prepare_static_v3_options`验证完整三稿后消费V3视觉字段，先检查全部资产再生成本地静态HTML。资产必须是指定根目录内的PNG/WebP、SHA256相符、有真实透明通道和足够像素；缺失立即报错，不生成部分候选。产物保持单独placement外层、本地字体、纯静态HTML/CSS；不调用Provider、不创建MotionSpec或GSAP动画。

本轮没有合格英雄帧，所以全画面/1:1裁切/contact sheet/多背景视觉验收均未完成。`checked=0`明确失败；单元测试的RGBA色块只是技术夹具，不是熊、不是设计候选。取得合格资产后，仍需真实浏览器三背景、实际尺寸熊/滑雪镜辨识、渐变/层边/轮廓及正面完成度逐项验收。不得凭技术测试自动放行或开始动画。

已读取2byteskill、subtitle-theme-aesthetics、HyperFrames/core/determinism、GSAP、Remotion captions/display/markup/interactivity。用户本轮静态停止门优先：不建空动画时间线、不跑Remotion视频、不替换共享paused GSAP运行时。Remotion未来仅做最终合成；不采用同时叠加useCurrentFrame与GSAP两套动作的方案。
