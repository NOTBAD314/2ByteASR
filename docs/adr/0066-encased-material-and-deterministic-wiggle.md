# 0066 — 共享冰体材质与确定性轻颤

Status: Accepted · 2026-09-26

## Context
v6 透明渐变字继承实色 text-shadow，主体中心横向展开，前霜位于字下。阅读期扫光没有带动文字；程序化 onUpdate 在既有 `seek(t, true)` 下不会运行。只重做导出 HTML 无法让下一次 AI 实现使用这些能力。

## Decision
- 继续 WebTheme / MotionSpec v2 / GSAP 3.15.0 及原资源预热、时间线注册/卸载。没有第二渲染器、独立时钟或任意作者脚本。
- v7 冰组件一次展开为普通可保存源码。十二片共享整句/冰体空间坐标，每片包含厚度、内部纹理、独立阴影/倒角、字面、前壳及裂纹；组装/脱离携带真实文字。v6 转入 `caption_ice_legacy.py`，旧已展开作品不迁移。
- MotionSpec v2 允许 track.wiggle 与 minCueMs；上限64轨，breathe上限仍8。wiggle必须指定 X/Y 平移、旋转、frequency、固定 seed、intensity、渐入/渐出毫秒；selector沿用现有目标协议。字段是2ByteASR自有协议。
- GSAP写入驱动属性的setter按绝对cue时间、seed、参数采样连续噪声，`suppressEvents=true`保持不变。采样时刻归一到整数微秒，边界精确回零，避免正反seek极小浮点误差触发不同SVG栅格路径。布局、组微动、短颤及片组入退场分层。
- minCueMs不足时build取to阅读姿态，其余取from。冰在短句删次要位移/反射/短颤，不把长演出机械加速；≤700ms使用既有稳定阅读策略。最终可见退场在resolve前半完成，保留实际最后编码帧清场。
- `caption_effects`向真实实现提示提供材质填字、独立阴影、局部覆盖、通用wiggle/短颤与携字片组可执行示例；v7组件是便捷选项，完整HTML/CSS/MotionSpec作者路径与其他组件仍可用。解析失败报错，不静默丢弃参数。
- 真实服务原响应、原始展开/预览和本地修订分别记录。已保存源码永远不因组件更新被自动重新展开。模型原参数的显式本地重编译须使用新主题身份并留来源收据。

## References and rights
读取 HyperFrames commit `2be82f00999569e2e2d462a9f3eab57bd36d371e` 的 frost-sequence-camera-orbit、glass-shard-title、caption-texture、camera-shake 实际代码；独立目录用 CLI 0.8.77 安装取得文件。借鉴共享空间、霜层密度、字形遮罩/外阴影、属性setter绝对时间方法。没有复制WebGPU/Three/相机/粒子系统；不增加依赖。

上游仓库Apache-2.0，GSAP有自己的Standard License。本次冰纹理为程序生成SVG，不分发官方CREDITS标为待确认来源的matcap-1、shards-atlas、ice-inclusions-generated、bluenoise64，也不使用caption-texture六类非冰贴图。详细固定源与读取范围在本轮计划/交付说明。

## Consequences
十二个片组复制完整材质以保证真实携字碎裂，比单块背景更昂贵；只对本机实际生产预览/导出取证，不外推低端硬件性能。独立RGBA只包含内部合成，不能折射未知后方视频。通用wiggle支持任意有效选择器，调用者仍须用独立wrapper避免同属性竞争。
