# 四项 P0 限时收口（2026-09-09）

## Goal
按用户最新反馈修复意外 Node 窗口、多轨音频失效、阴影输入回退与 AI 第二阶段停滞。

## Non-goals
不改 Timeline/Balatro/ASR/用户数据契约；不做全量 soak、全矩阵或严格 FPS/200ms 门调参。不覆盖旧包。

## Acceptance criteria
- 所有 Node/Renderer/CLI 启动可诊断；OAuth 只由显式登录动作启动，渲染固定私有 Node、隐藏且无 TTY。
- V1→V1+V2→暂停/seek/显隐→持续播放短流程音频不消失，无持续卡顿或数秒冻结；记录代际、端点、队列与最终路由。
- 阴影偏移/模糊/不透明度的真实键盘、Enter、失焦、微调和 Undo/Redo 保持一致；普通/VisualGraph 均检查。
- brief/concepts 独立保存展示，主题代码可单独重试；完整响应和 renderer/provider 状态分开，保留设计。
- 每次测试 <=300秒；真实模型请求 <=1（优先0）；源码不过不构建，构建 <=1。

## Current state
入口生产工作区干净，既有未跟踪 dist-prev-8f242df-prebuild/ 保留。已读指定 closeout、KNOWN_ISSUES 和当前架构/验证入口；旧性能门不是本次验收标准。

## Tasks
1. 09:43:36–10:08:36 UTC：定位与有限复现。
2. 10:08:36–10:53:36 UTC：四项最小实现及定向检查。
3. 10:53:36–11:13:36 UTC：短流程验证、可选一次构建、文档交接；到时停止。

## Verification strategy
现有 dev Python、隔离 tmp 配置/工程、真实 QWidget 事件与 mpv 像素。一次整合约4分钟 V1/V2/Web 流程，另做有限 fixture/失效注入。输出位于 tmp/four-p0-closeout/。

## Findings
- RendererService 当前允许 PATH 中 Node 回退；进程日志仅环境变量开启，不是正常运行默认诊断。
- compiler 当前 brief 与主题代码共用总 deadline，controller 也仅有 PROVIDER 总计时；候选在整体返回后才展示。
- 指定 request ID 已在本机两份 ai_design 日志及 theme-drafts/request.json 定位。grok-4.6 第一阶段62.156s完整返回；第二阶段238.109s、正文0字符，共同300s计时取消；未进入解析/Renderer。原始完整概念已保存 tests/fixtures/polar_bear_c40072_concepts.json，与用户后补JSON对应。
- 阴影：编辑刷新覆盖未提交输入；resolved style.id 指向基础预设，读取时漏掉cue派生/AI recipe；程序刷新还会触发极坐标联动。已修单草稿、信号阻断与cue recipe定位，真实键盘/Enter/失焦/步进/Undo/Redo普通及VisualGraph通过。
- 音频：端点断开无重连；异常decoder EOF被视为存活；独立混音amerge只跟最短输入并仅补0.1秒，短音频可提前结束整个PCM。已修有限恢复、旧代际写入隔离与按最长片段补齐。
- Node/Chromium：PATH回退、Remotion内部spawn未指定windowsHide、渲染服务器存在泛地址监听入口。已加私有Node/preload统一隐藏、回环监听及默认后台窗口/命令日志。原弹窗性质仍未捕获，不把代码风险冒充历史弹窗归因。

## Decisions
用户最新四项 P0 范围覆盖上一轮“只做阶段A”的旧交接。先用fixture验证；最多一次真实grok-4.6主题代码请求（不重生成概念，禁止二次模型修复），运行在tmp隔离输出。

## Progress
- 09:43:36 UTC 开始，11:13:36 UTC 硬停止。
- 已通过：13项管道/阶段/混音核心；11项阴影和样式控制器；19项音频（含真实双轨端点崩溃后当前位置恢复）。单次均不到10秒。
- 扩展进程/CLI/服务/V2回归24过2失败：流完成后不再等stderr的旧测试需更新；known_unauthenticated服务测试疑似存量，限定HEAD对照，不扩展服务健康逻辑。

## Blockers
暂未捕获用户原始弹窗，不能把 Node 名称推断为 OAuth。运行状态枚举走 psutil/窗口 API，CIM 在受限环境拒绝访问。
