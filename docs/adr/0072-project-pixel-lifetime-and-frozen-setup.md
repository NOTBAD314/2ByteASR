# 0072 — 工程像素生命周期与冻结版 Setup

状态：Accepted，2026-09-27。

## 背景

播放器的 overlay 在 stop/loadfile 后继续存在。CaptionBoundaryPublisher 直接向 mpv slot 1 发布，不一定出现在 QWidget 的活动层集合中。真实日志与旧方法回放证明 A 的像素可留在 B 的视频上；字幕文件本身属于 B。另有复制工程沿用 project_id 和初始 revision 导致 ASS 缓存键重用的风险。

旧 Setup 主要安装源码和配置器，无法代表已验收的冻结 Studio 与浏览器渲染运行时。

## 决策

- 工程关闭先撤销 scene、缓存和所有像素发布者，再使队列身份失效并强制清理所有保留原生图层。force 清理不以 GUI 活动层登记作为前提。
- 画布清理必须清掉内部 source/snapshot/图层缓存，并作废后台绘制 generation；隐藏 QWidget 或 QLabel.clear 本身不代表视觉状态清空。同 cue id 不能授权跨工程重用旧图像。
- ASS 编译器进程可复用，内容缓存只在同一工程会话内有效。旧在途结果不能重建新会话缓存；业务 generation 仍控制结果是否可采用。
- 测试版 Setup 以已验证的完整冻结目录为唯一运行载荷，直接安装 GUI EXE、Python 库、mpv、FFmpeg、Node、Chromium 和 renderer。出厂设置由 DEFAULT_SETTINGS 生成，不复制开发机配置；不内置识别模型或个人服务账户。
- 安装不自动配置模型；正常入口提供模型工坊。卸载只移除安装器登记文件，不递归删除模型、工程或用户配置。
- `/AUDIT=1` 使用独立卸载标识且不创建快捷方式，允许 tmp 安装/升级/卸载验收而不污染正式安装记录。

## 证据与范围

见本轮执行计划与 `tmp/project-isolation-20260927`。测试包括 native 像素反例、真实项目副本、相同媒体/相同身份/空工程切换、源和冻结普通 Studio 流程。隔离环境验收不等同于实际另一台电脑；外部服务与新模型推理不在本次离线回归中。
