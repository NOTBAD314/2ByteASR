# Studio 实时时间编辑、阴影、网页动效与 CLI 交接（2026-09-08）

本轮已实现并构建独立测试包；A/B、透明边界、Balatro 六帧对照和两家真实 CLI 请求具有源码及冻结证据。**Web 持续帧率未达目标，源码暂停位置收敛仍有波动；新 OAuth 交互未验证。** 本文是本轮证据记录，后续现实以 PROJECT_STATE 与当前运行行为为准。

## 1. Baseline 与保护范围

入口为 `feature/subtitle-studio` / `b8c3cd5`，tracked clean，仅 `dist-prev-8f242df-prebuild/` 未跟踪。用户引用的 `d572f94` 是上一轮入口；上一独立包为 `dist/studio-polish-20260908/2ByteASR/2ByteASR.exe`，运行提交 `f9c8ac3`、421 个源码文件。

已按入口导航阅读 AGENTS、总览、状态、active plan、上一轮 completed plan、用户附件全文、三图和 HTML。旧包、备份、用户工程、配置与输出未作为修改目标；原 `Balatro_CRT_Mult.2byte-theme/theme.html` 保留，另交付新主题。未更换 Qt/mpv、工程或识别数据契约。本轮只读源码及隔离测试数据，真实 CLI 仅提交测试设计/测试图片。

用户现状：[Home](assets/2026-09-studio-live-timing-providers/user-home.png)、[Studio 超时](assets/2026-09-studio-live-timing-providers/user-studio.png)、[旧 Balatro](assets/2026-09-studio-live-timing-providers/user-balatro.png)。Home 截图明确还有未保存修改，因此不能把图中所有模型差异都归咎于缓存。

## 2. 已证实根因与未复现部分

| 问题 | 运行证据与根因 | 本轮修订 |
|---|---|---|
| A 时间轴 | `161525` 中拖 100 px 应改变 549 ms，实际 483 ms；mouseMove 直接改变工程 cue。该简单场景确实有移动，未复现所有场景都等松手，不能虚构“完全冻结”的根因。坐标包含非内容区，工程/临时状态与绘制缓存混用。 | 独立 CueInterval；按内容区坐标换算；latest-value 绘制合并；静态底图缓存与局部重绘；边界、标签、引导线、播头处显隐共用临时值；release 单事务。 |
| B 阴影 | LIVE 动画输出反过来当作输入绑定，几何同步可重发旧 raster，异步结果缺少完整代际。175% DPI 原生连续帧进一步发现：缓存把物理 bbox 原点在带 DPR 的画布上再次放大，阴影移出画布；第一次 tracking 重画仅恢复了文字。 | 输入/输出身份分离，generation 拒绝过期结果；共享 snapshot；物理像素下还原所有图层后再设 DPR，字距重画同时包含 effects；临时/正式前景原子交接。 |
| C 长冻结 | 原双 worker 用同一页面，Card 整段录制占据页面锁，视频第一帧 7297 ms、暂停图像在 11703 ms 被覆盖。单页约十秒冻结未复现。冷 LIVE 还曾等待与实时链无关的 Remotion bundle。 | 共享浏览器、消费者独立页面租约；移除生产整段录制，LIVE 独立预热；单在途最新 PlaybackClock、可取消、帧带 worker/content/generation。 |
| C 动画疑点 | 附件确有逐动画 capped ready 和 3400 ms clone/replay；实际生产导入已剔除 demo，**demo 不是本次生产冻结的已证实原因**。 | 正式 seek 不再逐动画串行等待；安全 DOM 替换文本/时长，页面不重载；有限/无限动画共用 cue-local time。 |
| C 黑边/残帧 | mpv 600×460 逻辑窗口适配 16:9 得到 `[0,61,600,338]`。上下 61 px 是视频 fit 留白，不能全称 Web 黑条。Web 原尺寸未按 DPR 匹配实际视频；全透明终帧与异步上传可留旧图。 | composition/theme 同矩形，Web 使用 1050×591 物理像素（175%）；透明终帧真实清旧像素；上传前验身份、mpv ACK 后才复用缓冲；牌体外 alpha=0，不裁视频遮问题。 |
| D 视觉 | 旧筹码造型近似汉堡，普通圆角条缺少牌体/机械结构；安全解析还会破坏 SVG viewBox 大小写。 | 新 Dealer Press 配方、明确红蓝筹码与 ×4 火焰、铸造边框/滑轨/收纳爪；保留 SVG 属性大小写及预览/导出 box-sizing 一致。 |
| E 状态矛盾 | Studio 把 `models` 失败当作会话失败，UI 的缓存、选择与运行时身份不一致；CLI 空模型还能被通用 API 默认 Qwen 回填。 | 共享 ProviderService、实际 endpoint/model 身份与模型注册表；目录和认证分离，缓存先显示、后台刷新取消；CLI 空模型保持官方默认，禁止走 API 凭据分支。 |

双 worker [修订前记录](assets/2026-09-studio-live-timing-providers/web-worker-before.json) / [修订后记录](assets/2026-09-studio-live-timing-providers/web-worker-baseline.json)：同探针首帧 7297→844 ms（从共同启动点计算，视频在 300 ms 时请求），修订后暂停不再被 Card 覆盖。该数字不等于最终 EXE 冷启动，最终值见第 5 节。

## 3. 修改模块和调用链

- A：`timeline_cue_gesture.py`、`studio_timeline.py`、`studio_timing_preview.py`、`studio_commands.py`、`studio_workspace.py`、cue controller。移动/左右 resize、临时显隐、autosave 延期、单次 Undo 共用同一事务。
- B：`studio_live_canvas.py`、`studio_advanced_flow.py`、`advanced_live_renderer.py`、`live_layer_cache.py`、`studio_canvas_edit.py`。Card 与 Studio 仍共享 `compile_live_scene()`；Applied Graph 的暂停与播放仍属于 LIVE。
- C：`renderer/service.mjs`、`live_web_preview.py`、`renderer_service.py`、`studio_video_canvas.py`、`studio_mpv.py`、`WebThemeSubtitle.tsx`。PNG 解码/写入在后台，Qt 截图镜像复用结果；原生帧不因镜像采样被降档。
- D：`balatro_theme.py`、`web_theme.py` 与 `assets/themes/Balatro_Dealer_Press.2byte-theme/`。六个实体参与真正动画，原主题档案不覆盖。
- E/P1：`ai_providers.py`、`provider_service.py`、`llm_config.py`、`codex_cli_provider.py`、`provider_diagnostics.py`、`studio_ai_flow.py`、`studio_ai.py`、`ui.py`；`jsonschema==4.26.0` 入冻结依赖。

```mermaid
flowchart LR
  Home[Home EndpointEditor] --> Registry[ProviderRegistry / 有效配置]
  Studio[Studio AI 面板] --> Registry
  Registry --> Service[共享 ProviderService]
  Service --> Cache[会话缓存 / 独立模型目录缓存]
  Service --> Client[AIClient]
  Client --> Agy[Antigravity adapter]
  Client --> Codex[官方 Codex CLI adapter]
  Agy --> Diag[七阶段脱敏诊断]
  Codex --> Diag
  Client --> Schema[原生 schema / 本地校验 / 现有主题安全管线]
```

## 4. A/B 验收

最终源码 `tmp/theme-track-playback/headed-/20260908-191404/` 与冻结 `frozen-/20260908-192201/` 各 **102/102**。六组手势为移动/左 resize/右 resize × 两种视口，覆盖多选、多轨、缩放与滚动、吸附、50 ms、重叠、Esc、一次 release/undo、恢复边界。真实 autosave worker 落盘并载入核对；没有宣称覆盖断电、全文件系统损坏等完整恢复矩阵。

| 120 个指针帧统计 | 源码 | 新 EXE | 目标 |
|---|---:|---:|---:|
| 输入到 Qt paint p95 | 4.721 ms | 3.884 ms | ≤16.7 ms |
| 输入到 paint 最大 | 5.083 ms | 4.086 ms | 记录 |
| 拖动期间工程磁盘写 | 0 | 0 | 0 |
| 正式 ASS 提交 / 完成 cache miss | 0 / 0 | 0 / 0 | 0 |
| 正式 LIVE 编译 | 0 | 0 | 0 |
| 每次 release 正式命令 | 1 | 1 | 1 |

这是 Qt 绘制完成时间，**不是显示器扫描延迟**。阴影验收使用明显偏移+模糊的 Graph，20 次空间拖动/seek/play/pause/undo/redo，采集立即交接和播放的连续原生 mpv 帧；不只验证收敛末帧。125/150/175/200% DPI 的独立图层像素回归也通过。

修订前同一组交接：[0](assets/2026-09-studio-live-timing-providers/shadow-before-0.png) → [5：阴影缺失](assets/2026-09-studio-live-timing-providers/shadow-before-5.png)。冻结修订后连续帧：[0](assets/2026-09-studio-live-timing-providers/shadow-after-0.png)、[1](assets/2026-09-studio-live-timing-providers/shadow-after-1.png)、[2](assets/2026-09-studio-live-timing-providers/shadow-after-2.png)、[3](assets/2026-09-studio-live-timing-providers/shadow-after-3.png)、[4](assets/2026-09-studio-live-timing-providers/shadow-after-4.png)、[5](assets/2026-09-studio-live-timing-providers/shadow-after-5.png)。全部 20 组原图保留在上述 tmp 目录；归档 [源码 JSON](assets/2026-09-studio-live-timing-providers/source-live-edit.json) / [冻结 JSON](assets/2026-09-studio-live-timing-providers/frozen-live-edit.json)。当前场景未观察到双 owner 或旧阴影复活，不保证任意第三方配方均通过。

## 5. C/D：真实帧、透明边界与性能缺口

设备：Windows，Ryzen 9 7950X，RTX 5070 Ti（驱动 32.0.16.1656），另有 AMD 核显及 Virtual Desktop Monitor。本机 175% DPI，6 秒三轨合成素材；Web 持续采样窗口约 1.7 秒/倍率，另执行 30 次操作。没有进行显示器光学采样、20 分钟长录播或声卡外录。

最终配方串行测量；功能源码/冻结各 **9/9**，数值门单独判定：

| 指标 | 源码 `184843` | 冻结 `192556` | 判定 |
|---|---:|---:|---|
| 第一张真正 Web 原生帧冷启动 | 1354.0 ms | 921.2 ms | 源码未达 1 s；冻结该次达标，不能称稳定达标 |
| 暖首变化 1× / 2× | 80.0 / 159.8 ms | 64.6 / 139.6 ms | 均 ≤200 ms |
| 发布帧数/1.7 s，1× / 2× | 49 / 40 | 50 / 45 | 约 28.8/23.5 与 29.4/26.5 fps；未达稳定 30 fps |
| 发布间隔 p95，1× / 2× | 47.1 / 63.7 ms | 52.1 / 57.8 ms | 均未达 ≤40 ms |
| mpv 上传 ACK 间隔 p95，1× / 2× | 56.3 / 75.3 ms | 52.7 / 55.3 ms | 均未达 ≤40 ms；ACK 不等于屏幕呈现 |
| mpv ACK 最大间隔，1× / 2× | 58.2 / 179.0 ms | 83.3 / 56.5 ms | 记录 |
| 30 次操作最大响应 | 224.0 ms | 258.2 ms | 冻结 1 次超 250 ms，未达标 |

采集链为 PlaybackClock→worker seek/play→Chromium CDP 帧→Python PNG 解码/复制→原始图写入→mpv actor 上传确认。冻结冷样本 page_load=584.3 ms、首 seek=272.1 ms；play 执行约 2–3 ms，逐帧传输多数 0.6–9.5 ms。剩余瓶颈在 Chromium screencast 节拍、PNG/原始帧复制和跨进程提交；不能据此断言 GPU 算力不足。完整阶段数组见 [源码](assets/2026-09-studio-live-timing-providers/source-web-clock.json) / [冻结](assets/2026-09-studio-live-timing-providers/frozen-web-clock.json)。DOM 换 cue 与页面持有由同页检查验证，未将函数耗时冒充最终视觉延迟。

黑边：真实 [16:9 原生画面](assets/2026-09-studio-live-timing-providers/web-native-paused.png) 与 [4:3 叠加素材](assets/2026-09-studio-live-timing-providers/web-with-4by3-native.png) 已自身读图。composition/theme 与视频 content rect 一致；保留 fit/crop，矩形外原视频留白没有用放大裁切掩盖。Web 背景完全透明，CRT 纹理集中牌体；透明末态清除旧帧。

新 Balatro 的筹码为有面值的红蓝椭圆切边叠片；倍率区域为 ×4 火焰，小丑帽与铃铛、foil、压板滑轨、金属压铸牌体均可辨。入场洗牌/砸入/压缩回弹/锁死，出场机械爪倒卷收纳。短 cue 100/300/500 ms、长中文与横竖画幅已经截帧。可导入档案为 `assets/themes/Balatro_Dealer_Press.2byte-theme/`，内置 key 保持 `balatro-joker`。

真实透明 ProRes 4444 MOV（yuva444p10le）由成片渲染路径输出，再 ffmpeg 解码六帧；与 LIVE 同一配方比较：

| 时点 / 30 fps | LIVE | 实际 MOV 解码 | 可见像素 MAE /255 |
|---|---|---|---:|
| 入场早期 f3 | [图](assets/2026-09-studio-live-timing-providers/live-003.png) | [图](assets/2026-09-studio-live-timing-providers/mov-003.png) | 0.6873 |
| 砸入 f8 | [图](assets/2026-09-studio-live-timing-providers/live-008.png) | [图](assets/2026-09-studio-live-timing-providers/mov-008.png) | 0.4320 |
| 锁死 f14 | [图](assets/2026-09-studio-live-timing-providers/live-014.png) | [图](assets/2026-09-studio-live-timing-providers/mov-014.png) | 0.5641 |
| 持续 f48 | [图](assets/2026-09-studio-live-timing-providers/live-048.png) | [图](assets/2026-09-studio-live-timing-providers/mov-048.png) | 0.5631 |
| 出场开始 f110 | [图](assets/2026-09-studio-live-timing-providers/live-110.png) | [图](assets/2026-09-studio-live-timing-providers/mov-110.png) | 0.6279 |
| 出场末尾 f119 | [图](assets/2026-09-studio-live-timing-providers/live-119.png) | [图](assets/2026-09-studio-live-timing-providers/mov-119.png) | 0.4731 |

四边 alpha=0。MAE 非零来自视频编码/色彩转换，未伪称像素完全相同。独立 MOV 对照在源码工具链完成；新 EXE 实播相同字节主题，包内资产另逐文件核对，并未在冻结包再重复一套六帧 MOV 导出。自身视觉通过，用户主观视觉接受程度**未验证**。[可播放预览 MP4](../../../tmp/balatro-frames/20260908-185822/Balatro-Dealer-Press.mp4)，完整 MOV 保留于 `tmp/balatro-frames/20260908-185822/Balatro-Dealer-Press.mov`。

## 6. Antigravity / Codex 与唯一人工 gate

本机 agy 1.1.27；实际 High 请求：最小响应 8.312 s（首字节 8.074 s），完整 HTML/CSS 设计 95.875 s、source=ai、通过现有主题契约。最终源码 High 设计意图 schema 请求 29.319 s、冻结 12.322 s。源码初始 20 s readiness 曾超时，完整设计随后成功；该失败保留，成功后 Home/Studio 同一健康缓存转 READY。没有静默改为 Medium，也未把上游耗时称作本地连接优化。

源码 `190721`、冻结 `192707` 各 **13/13**：High 选择、保存、磁盘重开、Studio 再开、共享健康对象、刷新取消、七阶段剪贴板、真实模型与设计结果。冻结取消模型目录约 205 ms。新版 [High 界面](assets/2026-09-studio-live-timing-providers/studio-high-ready-after-design.png)。缓存时间/后台阶段与真实 response 时间分开，未运行的诊断阶段记 not_run。

Codex 使用本机官方 `C:\Users\12\AppData\Local\Programs\OpenAI\Codex\bin\codex.exe`，实际 0.147.0；PATH 中另一个 codex.cmd 是第三方转发，未选它。命令、模型与能力依据本机 `--help`、`login --help`、`exec --help`、features 和 app-server 协议；未臆造 `codex models`。模型来自真实 `model/list`，inputModalities 的省略值依据该 CLI 生成的协议 schema 默认解释，并经实际图片请求验证。

官方已有登录会话可在正常用户进程使用；受限工具进程曾报未登录，不能当成用户 EXE 状态。gpt-5.6-sol 真实设计意图请求源码 8.402 s、冻结 7.886 s；单独图片请求 7.345 s，识别测试牌体中文、250 筹码与 ×4。原生 schema 和本地校验通过。**完整长 HTML/CSS** 的 Sol 两次 120 s 超时保留；从官方目录显式选 Luna 的隔离测试最终 223.75 s 成功（包含首稿平板背景被拒、第二稿修复）。没有更改用户默认模型或延长生产超时，不能把短 schema 请求耗时称为完整网页生成耗时。

exec 位于空临时目录，stdin 传提示，read-only / ephemeral / ignore-user-config / ignore-rules，关闭执行命令、浏览器、扩展和 agent 工具；应用不读取、复制、保存 CLI 凭据。参数为数组，stderr/stdout 进入日志前脱敏；保留 request ID、退出码和 schema 失败。未安装/未登录/失败分支由定向测试覆盖，**没有为了验收而卸载本机 CLI 或退出真实账号**。

**唯一人工 user gate：在新 EXE 的 OpenAI Codex CLI 服务项，由用户主动点击“登录 Codex”，完成官方可见 OAuth；按自身需要验证取消→重新检测及退出登录。新的交互登录链未验证。** 现有会话的真实设计、图片与目录调用已验证，不能替代上述新 OAuth。登录控件存在不代表真人流程已验收。[Codex 面板](assets/2026-09-studio-live-timing-providers/studio-codex-manual-gate.png) 是切换模型时的未探测状态截图，不伪标为登录成功图。

## 7. 测试、独立 EXE 与完整性

19 个文件共 147 项定向断言通过；按文件隔离进程。round14 最初 5 个断言通过但退出 0xC0000409，定位到两处直接创建的 Studio page 未加入关闭 fixture；补齐清理后该文件 5 passed、退出码 0。保留 [初次记录](assets/2026-09-studio-live-timing-providers/regression-initial.json) 与 [正常退出重测](assets/2026-09-studio-live-timing-providers/regression-ui-clean-exit.log)，不把断言完成当成进程通过。

正式 `run_tests.bat` 编译门通过，pytest 到6%后在90秒预算处终止该入口自有进程树，没有宣称全量完成。单独 `test_accuracy_consensus` 为2失败4通过，与入口前已记录的两个fallback断句失败相同，相关测试和识别实现本轮无差异。发布卫生最终仍3个存量问题：旧备份EXE、旧备份round46脚本私人路径、仓库round46脚本私人路径。新增归档MP4曾触发一条卫生门，已移除该副本并把报告链接指向tmp中可播放原件，没有修改检查规则。日志保留 `tmp/studio-live-formal-gate/`；`node --check renderer/service.mjs` 与定向语义门通过。

真实多轨/主题/适配/G/1×2×PCM/增益成片：冻结 `193530` **22/22**；源码 `193256`、`193700` 两次在 `pause_stationary` 失败，带只读时钟探针的 `194230` **22/22**。有效追踪显示本地暂停 1429 ms，mpv heartbeat 随后校正到 1483 ms（54 ms）；之前失败日志没有记录准确差值，不能编造。没有改阈值或增加暂停等待掩盖。**因此源码暂停收敛稳定性未通过**，见 KI-26。冻结成片 −12 dB 幅度比 0.250269，1×/2×提交 1152000/576000 PCM 字节，首尾有信号、trim=0；这仍非外部声卡录音。

独立 EXE：`C:\Users\12\Desktop\2ByteASR\dist\studio-live-20260908-r1\2ByteASR\2ByteASR.exe`。

| 项目 | 值 |
|---|---|
| 运行源码提交 | `810dad7d66d6cb98908b7327c50955862a1b95a1` |
| 构建时间 | 2026-09-08 19:16:29 CST / 11:16:29 UTC |
| source 文件计数 | 431 |
| Source SHA-256 | `dd2eddeb5837fdf94bd9a4b61e053be824382e599809cb0f3974944f85ff6c79` |
| EXE 字节数 | 9,432,703 |
| EXE SHA-256 | `048507e9fd50af5872cc1e6ac6d7d2f7bfb00fa3cba7b4ff5ccb094d40f1a570` |

431 包含 419 个原始源码文件（逐字节一致）、11 个 PYZ/CArchive 模块（递归 code object 比较，忽略机器路径）、1 个构建输入 spec（独立 hash）。不是“431 个原始 .py 全复制”；2 个新主题资产额外逐字节一致。冻结进程 BuildIdentity 与 metadata/source hash 一致。包目录总计 15,825 文件；构建后原始合计 1,571,956,427 字节，运行审计会追加启动日志，因此目录总大小不是固定发布校验值；EXE hash 不变。[校验清单](assets/2026-09-studio-live-timing-providers/verified-build.json)。元数据 dirty=true；构建器把入口已有未跟踪备份也计入 dirty，最终运行源码指纹已另验证，不以 dirty 标志代替内容核验。

测试/文档收口提交会晚于 EXE 的运行提交；最终新增测试清理与文档不改变生产源码指纹，无需冒充重建过的运行版本。独立 work/dist 目录未执行 clean 或覆盖旧 EXE。

## 8. 提交、风险与下一阶段排序

| 提交 | 内容 |
|---|---|
| `898f771` | 时间轴临时边界、跟手、多轨单事务 |
| `24e3139` | 前景绑定与过期结果拒绝 |
| `f2507a7` | 独立页面租约、最新时钟、去整段录制 |
| `38ebc4b` | Dealer Press 六对象与成片像素 |
| `0cb6e65` | Antigravity 会话/模型缓存、High 实测 |
| `994aa64` | 官方 Codex CLI、只读设计与 schema |
| `80224fb` | 高 DPI 缓存原点及阴影/字距原子更新 |
| `a3dd0bd` | 共享场景预热、局部绘制、恢复验收 |
| `40bd560` | Web 物理视口、透明清帧、上传确认 |
| `0a50d60` | CLI 空模型、API 凭据隔离、真实图片 |
| `810dad7` | 实际模型贯穿运行时、ASS 完成计数 |

本轮交付有明确缺口：Web 30 fps/40 ms 和冻结 250 ms 门未达，源码冷启动有波动；源码暂停 heartbeat 校正需进一步收敛；Codex 长网页生成模型差异大；新 OAuth 和用户主观视觉未验证。失败证据与最终成功样本并存，不以多数通过掩盖。

重新排序的五项工作：

1. **P0：Web 稳定呈现与暂停收敛**：先量化 CDP→解码→mpv 队列的长帧，解决 KI-25/26，再评估可验证的 GPU 合成原型；不能降为静态主题。
2. **P0：预览/导出统一音频图（KI-24）**：默认 0 dB、多轨 mute/solo、裁切、范围导出逐样本验证；已有 −12 dB 通过不覆盖该缺口。
3. **P1：长录播与真实呈现/声卡采样**：20 分钟 1×/2×、热切速/seek、显示器呈现与 loopback、窗口闪黑 KI-23；加入 CLI 长设计延迟与取消稳定性。
4. **P1：波形 LOD 与完整批量编辑恢复矩阵**：多选跨轨、崩溃/故障注入、恢复冲突和撤销保存一致性。
5. **P1：五主题语义组件与发布门**：收敛组件/字体，修复存量发布卫生；将普通 assets、依赖和实际启动文件写入可复验发布清单。

可复查摘要：[summary.json](assets/2026-09-studio-live-timing-providers/summary.json)。本轮执行计划见 `docs/exec-plans/completed/2026-09-studio-live-timing-providers.md`。
