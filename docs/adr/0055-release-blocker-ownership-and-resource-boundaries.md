# 0055 — 编辑任务、方案与渲染资源边界

状态：Accepted（2026-09-23）；真实桌面发布门仍开放。

## 背景
本轮 A02/A01/G02/D01/D03/G03/G01 的失败回归确认了字幕重复移时、迟到任务写入新会话、导出先覆盖后校验、词库写错被当作重复、方案只存模型名、依赖系统 Chrome、主题外链过滤绕过。

## 决策
- 沿用 canonical cue 和 timeline_recognition 捕获序列协议。Q/W/气口只编辑序列；播放/导出从现存投影入口取字幕，normalize 保留变速段时间长度。
- 编辑辅助请求冻结输入，绑定工程对象、session generation、runtime revision、序列与请求身份。取消即失效；parentless QThread 持有到 finished，关闭有界等待并记录未退出数量。
- 字幕先在同一文件系统 staging、回读，再逐文件 replace。多文件发布不声称原子；失败报告已发布列表与失败目标。词库映射、撤销历史分别报告结果，失败候选保留。
- 方案增加可选非密钥 llm_config 完整端点快照，保持 schema_version=2。完整方案切换先校验、一次写入 settings，再发布运行时与控件；端点异步完成绑定请求代次与身份。
- 渲染器只启动已有本地浏览器，不传 null 触发下载。系统 Chrome 仅可选字体参考，缺失时使用随包默认字体并记录来源。
- 作者 CSS 只接受内部 fragment 和受限静态 SVG data；拒绝 image/image-set/src 等字符串加载函数。SVG 属性仅可内部 fragment。CDP 第二道边界：LIVE 当前文档+嵌入字体/纹理；Remotion 精确 bundle origin+文件清单，禁止 /proxy、任意 file 和额外 origin。LIVE/档案带 CSP。所有 HTML 单段/分段使用相同 runner。

## 后果
缺系统 Chrome 时泛型字体可能不同；指定随包字体仍可用。未发布目标保持原文件，已成功替换的其他格式不回滚。资源限制仅适用于字幕渲染页，不改变模型 API 网络能力。用户数据与日常 EXE 不迁移。

## 证据
见 [修复计划](../exec-plans/active/2026-09-23-release-blocker-fixes.md)、`tests/test_release_blocker_*.py`、`tests/renderer_resource_boundary.test.mjs` 及三个 `scripts/verify_release_blocker_*.py`。离屏证据不作为真实桌面验收。
