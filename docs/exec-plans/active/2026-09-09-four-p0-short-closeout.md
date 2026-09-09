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
入口`49181e9`生产工作区干净，既有未跟踪 dist-prev-8f242df-prebuild/ 保留。已读指定 closeout、KNOWN_ISSUES 和当前架构/验证入口；旧性能门不是本次验收标准。运行代码已提交至`83fe30f`；停止实现，下面只保留交接与未关闭项。`accepted=false`，`USER VERIFIED: NOT VERIFIED`。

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
- 10:45 UTC提前收尾，累计约62分钟；已停止实现与测试，只提交交接。本轮测试/模型/构建进程最终盘点残留0（remaining-test-processes.json），没有新建第二个EXE。
- 已通过：13项管道/阶段/混音核心；11项阴影和样式控制器；19项音频（含真实双轨端点崩溃后当前位置恢复）。单次均不到10秒。
- 扩展进程/CLI/服务/V2回归24过2失败：流完成后不再等stderr的旧测试需更新；known_unauthenticated服务测试疑似存量，限定HEAD对照，不扩展服务健康逻辑。
- 流测试按完整响应后结束的契约更新后25项通过；服务健康单项在HEAD原模块下同样失败，证据`tmp/four-p0-closeout/baseline-service-health.log`，未改其生产逻辑。加真实UI重试按钮1项后，本轮69项不同定向测试通过（重复复测不累加）。
- 源码短流程`headed-/20260909-182023`：225.218秒、19/19；V1阶段active sources=1/generation4；V1+V2=2/generation5；双轨+预览150秒=2/generation8且不变。无音频中断样本、underrun=0；双轨GUI最大94ms，双轨+预览最大281ms；后者PCM写入龄≤47ms、follower帧龄≤119.93ms。使用同一真实FLV的两个AV clip，音频不同长度另由真实WAV回归覆盖。
- 源码首次测试fixture错误使用600秒cue，违反既有Graph≤30秒契约，111.828秒时停止并仅结束确认归属的验收子树；日志及`aborted-invalid-fixture.json`保留。修正为20条30秒字幕后重验通过，未修改生产时长限制/播放参数。
- 六张普通/Graph阴影原生mpv截图及UI图已由本模型读图；第一张冷转LIVE的400ms采样尚无字幕，随后偏移/模糊/不透明度稳定可见，数字输入和Undo/Redo通过；不据此声称严格冷首帧性能达标。
- 唯一真实模型请求：`polar-once/result.json`，grok-4.6，仅所选ski-bump-lockup主题代码；275.5秒工具总墙钟、正文0字符，最后thinking输出约182.27秒，Provider仍未成功。已有三候选保留，没有第二次请求、截断JSON、模型降级或替换设计。
- 唯一构建112秒成功；`dist/studio-p0-closeout-20260909/2ByteASR/2ByteASR.exe`，11,848,720字节，SHA256=`40808719927b4e58758994607d0c0bdf3fcc20834fc6031cb92e2e383283cf18`。元数据文件沿用临时名导致第一次启动身份缺失，仅将本次包内资源重命名为2byteasr_build.json后重验，EXE未重建。
- 包内短测`frozen-/20260909-183420`：59.953秒11/11，双轨+预览GUI最大250ms/PCM写入龄47ms/follower帧龄78.29ms，无音频中断、underrun=0。冻结日志只发现预期主窗口，没有Node/Chrome/认证或系统权限意外窗口。Node PID73256/PPID50360，Chrome PID62724/PPID73256，完整命令见该目录process-summary.json，二者hidden=true。
- `build-truth.json`：460输入/448原文件/235内嵌模块/1spec/2原有主题资产一致、errors=[]；Node SHA256=`d14ba95cdce1ef7dc9ad3ac74949ca5db38b27378ee30f30a23cf26f9e875a11`。最终`final-identity-startup`真实进程INTERACTIVE6324.831ms/exit0，正确加载源码指纹`c6c25c2dfe2e2311a0d7ca85afbf4b16b38aa89c724b2cc7698b86072b09e89b`和83fe30f。旧r8 EXE SHA仍为e0f9e772…f5e3e7。

## Blockers
- 原始弹窗标题、路径、命令、PID/PPID、类别及触发动作尚未捕获，不能用本轮合法Node/Chrome启动替代历史归因。下一次出现时只收集新进程日志；不批量结束Node或浏览器。
- 真实Provider的第二阶段无正文仍未解决。下一步最小操作仅重试保存候选的主题代码阶段/查Provider侧耗时，不重生成concepts，不继续本轮请求或调参。
- 用户亲自操作/扬声器听感未验证；短测不能证明任意多素材或长时间设备稳定。保留active计划，不冒称全部验收完成。

## 修改文件清单

- 进程/渲染：`twobyteasr/processes.py`、`process_diagnostics.py`、`renderer_service.py`、`advanced_renderer.py`、`provider_service.py`、`ui.py`、`login_acceptance_probe.py`；`renderer/process_policy.cjs`；`packaging/2byteasr_main.spec`；`twobyteasr/build_identity.py`。
- 多轨音频：`twobyteasr/audio_engine.py`、`audio_process.py`、`studio_performance.py`、`studio_video_flow.py`。
- 阴影：`twobyteasr/studio_style_controller.py`。
- AI阶段：`twobyteasr/ai_providers.py`、`studio_ai.py`、`studio_ai_flow.py`、`studio_theme_draft.py`、`studio_workspace.py`、`web_theme_compiler.py`。
- 验证：`scripts/verify_short_closeout.py`；`twobyteasr/short_closeout_audit.py`、`studio_acceptance_audit.py`；`tests/test_p0_short_closeout.py`、`test_p0_audio_recovery.py`、`test_p0_shadow_input.py`、`test_p0_theme_retry_ui.py`、`test_cli_probe_continuity.py`、`test_studio_login_process.py`、`test_web_theme_compiler.py`；`tests/fixtures/polar_bear_c40072_concepts.json`。
- 文档：本计划、`docs/PROJECT_STATE.md`、`docs/KNOWN_ISSUES.md`、`docs/VERIFICATION.md`、`docs/architecture/studio.md`、`docs/adr/0017-owned-render-processes-and-stage-recovery.md`、`docs/adr/README.md`。
- 本地准备：仅从旧r8包复制已验证Node到`tools/node/node.exe`供源码验证；tmp保存fixture/失败日志/构建/短测产物，均不入源码提交；未覆盖旧EXE。
