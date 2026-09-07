# ADR-0006：多轨视频经 mpv 位图呈现

## 状态
Accepted — 2026-09-06。

## 背景
Windows mpv `--wid` D3D 输出绕过 Qt backing store。`VideoCompositionScene` 即使有真实帧、
成功 paint/grab、调用 raise，也不能证明用户窗口看得到 V2。20260906-212008 真屏复现了这一缺口。
mpv 随包 manual.pdf 的 overlay-add/osd-overlay 文档同时规定：位图高于内置 ASS，像素为预乘 BGRA。

## 决策
- Qt 合成器继续拥有次视频解码、变换、色键与命中测试；主播放时钟和源时间映射保持原边界。
- Qt 合成生成视频与变换框两张透明图，分别送入既有 mpv bitmap bridge。
  2026-09-06验收修订：新解码帧直接触发原生发布，不等待WM_PAINT；暂停编辑仍通过Qt重绘更新。
  WM_PAINT即使收到60fps帧也会合并至约38fps，故撤销旧33ms发布限速。不创建透明顶层 HWND。
- 槽位按最终层级统一定义于 studio_mpv：0 次视频、1 字幕前景、2 字幕交互、3 视频交互。
  actor 的优先队列跟随字幕常量，视频帧合并在 deferred 队列，不抢字幕显隐命令。
- 普通字幕在合成器实际拥有次视频层时复用 LIVE 前景提升；即使 V1 处于空隙、只有一个 V2 层也成立。
  非多轨时恢复 native ASS；普通样式的数据及导出路径不因此改为高级样式。
- 所有 bitmap bridge 输出采用预乘 BGRA；视频隐藏时取消定时器并清理自己的两个槽位。
  清理视频不作废独立的 web 字幕 epoch。媒体卸载继续由 MpvCanvas 拒绝迟到发布。

## 后果
次视频需要一次 Qt 图像合成及文件桥接，actor继续按槽位合并最新待发帧。
真实1080p60素材完整Studio测得不同帧发布约58.6–60.2fps，p95桥接约3ms；
显示器实际扫描帧率仍受硬件与负载影响。没有新增线程队列或改变工程 schema。
QPainter 的跨原生 V1 混合模式能力不因接线扩大；本次验收为 normal、透明度和字幕叠放。

## 证据
脚本 `scripts/verify_v2_native_presentation_headed.py --project <两视频轨工程副本>` 隔离配置及工程，
同时保存 Qt 图、真实屏幕和 mpv 原生截图。普通/高级 LIVE、45%视频透明度、轨道隐藏、离场和关闭覆盖。
语义验证见 test_video_native_presentation、test_studio_mpv、test_round27_web_live_fast_publish、
test_round50_overlay_transform 和 p68/p74b 的相关回归。
2026-09-07冻结进程内验收 `tmp/home-v2-exe/audit-20260907-000616/`：
真实1080p60次视频不同帧发布约60fps，mpv实际提交58.4–60.3fps，冷首帧223ms、双向seek50/55ms。
无需强制代理；源码首帧归因和frozen实际表现均已核验。显示扫描/声卡外部端到端延迟不在该指标内。
