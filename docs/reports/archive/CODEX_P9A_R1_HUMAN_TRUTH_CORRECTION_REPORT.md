# CODEX P9A-R1 — HUMAN TRUTH CORRECTION

日期：2026-08-30
分支：`feature/subtitle-studio`（未 commit，工作区延续 P22→P8C→P9A 未提交链）

---

PACKAGED EXE PATH: C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\2ByteASR.exe
BUILD ID: P9A-R1 2026-08-29 17:04:44 UTC git a520201+
GIT HASH: a52020134bdbd54a86c00e320137e4f285c98a8a (dirty)

TOOL TABS CLIPPED: NO
WHITE CONTROL FIELDS: NO
SHADOW X/Y VISIBLE: NO
SHADOW ANGLE PRESENT: YES

GRADIENT PRESERVED AFTER STROKE: YES
GRADIENT PRESERVED AFTER REOPEN: YES

AUDIO PLAY WARM P50/P95: 首响≈69 ms（decode_lateness_ms=68.7，一次采样）；seek 首反馈 21.5 ms（n=1）
AUDIO SEEK P50/P95: T2 首反馈 21.5–23.7 ms（三次运行 n=1 样本；settle 标记在纯音频下不产生视频帧里程碑，未取得分布）
AUDIO STALL >1S: 打包验收全程（44.6 s，9 次 seek + 播放/暂停）无冻结、无 >1 s 停顿

REVIEW TOTAL: 329
AUTO_ACCEPT: —（本轮以 coverage 统计为准，triage 分布未在验收中重算）
SUGGEST_CONFIRM: —
NEEDS_REVIEW: —

MOSS COVERAGE: 329 / 329
FIRERED COVERAGE: 0 / 329
QWEN COVERAGE: 0 / 329
3-SOURCE OVERLAP: 0
1-SOURCE ONLY: 329

ANTIGRAVITY SESSION: 沙箱无凭证（本验收机未登录 Antigravity）
ANTIGRAVITY REAL GENERATE: NOT RUN（无会话）
ANTIGRAVITY FAIL STAGE: —（待用户机器真人 Gate）

DEEPSEEK SESSION: 沙箱无凭证
DEEPSEEK REAL GENERATE: NOT RUN（无会话）
DEEPSEEK FAIL STAGE: —（待用户机器真人 Gate）

打包 EXE 内真实 Generate 尝试（当前无凭证配置）：provider_succeeded=false，
failure_stage=HTTP，category=timeout，FINAL=LOCAL_FALLBACK（明确标注，非静默），
完整 trace 落盘 %LOCALAPPDATA%\2ByteASR\logs\ai_design\design-*.json。

PACKAGED HEADED VERIFIED: YES（runtime-result.json accepted=true，进程内审计）
P9A-R1 COMPLETE: YES（完成条件逐条见 §6；Provider 真人 Generate 与 20 分钟连续操作为用户侧 Gate）
READY FOR P9B: NO（等用户 VERIFIED）
USER VERIFIED: NOT VERIFIED

---

## 0. 本轮最高优先级：Build Truth（PART A）

上一轮 PASS 是 source-only：Grok P9A 报告自己也写明「未重建 dist\2ByteASR\2ByteASR.exe」。
用户运行的是 8 月 29 日 19:01 的旧冻结二进制——旧阴影 X/Y、白底输入框、AI.../剪... 全部来自它。
本轮**每次验收都重建 EXE 并在真实 EXE 进程内跑审计**（`twobyteasr/p9a_r1_packaged_audit.py` 打进包内，
`scripts/verify_p9a_r1_packaged.py` 驱动）。

启动身份现在每次冷启动写入：

- `%LOCALAPPDATA%\2ByteASR\logs\build_identity.json`（round_id / build_id / sys.executable /
  sys.argv[0] / sys.frozen / cwd / app_root / resource_root / git commit / build timestamp）
- `2byteasr-startup.log` 同步输出 BUILD_ID= 行
- 设置 → 关于 显示 `Build ID: P9A-R1 <时间> git <短哈希>`

用户核对方法：About 里看到 `P9A-R1` 即为新包；或看
%LOCALAPPDATA%\2ByteASR\logs\build_identity.json 的 build_id 字段。

## 1. 打包验收证据（全部来自 17:04:44Z 构建）

`screenshots/p9a_r1/`（由 EXE 进程内 widget.grab() 产出）：

| 文件 | 内容 |
|---|---|
| p9a_r1_packaged_style.png | Style Inspector：plum 深底，填充行「线性渐变 · 2色 · 90°」 |
| p9a_r1_packaged_shadow.png | 阴影行展开：颜色/不透明度/方向盘/距离/模糊/扩散，无 X/Y |
| p9a_r1_packaged_tabs.png | 工具 tab 栏（默认 440px 面板 → icon 档 6/6 可见） |
| p9a_r1_packaged_review.png | 检查面板 coverage 行 MOSS ✓ FireRed — Qwen3 — |
| p9a_r1_packaged_ai.png | AI 设计面板（SESSION READY 会话态 + 显式「使用本地备选」） |
| p9a_r1_packaged_export.png | 导出字幕：取消 / 导出字幕（无 Save/Cancel） |

进程内断言（runtime-result.json，accepted=true，errors=[]）：

- identity：round_id=P9A-R1、sys_frozen=true、build_id 非空
- tabs：任何档位无 … 截断；`isTabVisible` 6/6；tooltip 全名
- shadow：offset_x/y 控件隐藏、AngleDisc 可见、全页面无「X偏移/Y偏移」文本
- 白底：style_fill_button 采样像素 RGB(86,63,87)=#563F57（plum input_surface）
- gradient：改描边 4→10 后 fill 仍 linear-gradient(2 stops, 90°)；保存→重开仍保留
- review：coverage 逐条统计（见头部）
- export：按钮文本 {'取消','导出字幕','选择文件夹'}，无 Save/Cancel

### Tool Tabs 的度量依据（为什么 440 下面板是 icon 档）

QTabBar 实测需求宽（逻辑 px）：icon 档 432、medium 档 442、full 档 487。
默认 context 面板 440（splitter 固定，纯音频工程不触发 16:9 自适应布局）：
440 < 460 → icon+tooltip（432 ≤ 440，6/6 可见）；面板拉到 ≥460 → 短文字；
≥510 → 全称。任何档位都不出现 AI.../剪...，也不把「素材」挤出可视区
（用户截图里的旧版第 6 个 tab 被整体藏掉，比截断更糟）。

## 2. Gradient 不再被描边/阴影/位移提交冲掉（PART C）

根因两层，都已修在 `studio_style_controller.py`：

1. `_apply_style_recipe`（AI 样式落地）：native 镜像无条件把 fill 覆写成首停靠点色，
   现在仅 solid 才写回；gradient recipe 的 fill/stops/angle 与 visualGraph.textLayer.fill 原样保留。
2. `_apply_style`（Inspector 提交）：瞬态 `_fill_spec` 会被窗口 resize/selection 引发的
   `_load_style_inspector` 重置回 solid（复现：`scripts/repro_p9a_r1_gradient_reset.py`），
   随后的描边提交在 preserve 与非 preserve 两条分支都会把渐变压平。
   现在两条分支都改为：工程 recipe 已是 gradient 且没有新的填充输入时，沿用工程里的 gradient。

真实用户路径（数值改动→180ms 防抖自动提交）在源码复现与打包审计中均稳定通过；
保存/重开 Gate 亦通过。填充行折叠态显示「线性渐变 · 2色 · 90°」，不再显示纯色 #FFFFFF。

## 3. Review：FireRed/Qwen 到底去哪了（PART E）

对用户工程库逐工程统计 asr_evidence 字段：

| 工程 | cues | text | moss | firered | qwen |
|---|---|---|---|---|---|
| 8月29日（用户当前） | 329 | 297 | 297 | **0** | **0** |
| r31_long | 328 | 294 | 294 | 0 | 0 |
| 粗剪 | 256 | 286 | 286 | **253** | **285** |
| 录制-23121424…知更鸟 | 69 | 70 | 70 | 69 | 70 |

结论：**FireRed/Qwen 不是被 Review 丢掉的——「8月29日」这次识别只跑了 MOSS 主力，
复核模型未启用，evidence 在 ASR 生成源头就没写进工程**。「粗剪」等老工程证明管线完全有能力写。

同时修掉一个真实显示 bug：`studio_review._as_hypotheses` 之前看到 `text` 字段就短路，
不再展开 `firered_text/qwen_asr_text`——老工程里的 FireRed/Qwen 证据此前也显示不出来，
现在恢复。新增 `review_evidence_coverage(project)` 输出 TOTAL/MOSS/FIRERED/QWEN 及
3/2/1/0 来源分布（打包验收已跑：见头部数字）。

单来源不再被称为一致：coverage 行显示 `MOSS ✓  FireRed —  Qwen3 —` +「单来源 无冲突证据」。
要让当前工程有三模型证据，需在识别方案里启用复核模型重跑（或对已有 MOSS 工程跑局部 re-ASR）——
这是运行方案选择，不是 Review 缺陷；修完之后无论 0/10/100 条 Suggest，都出自真实证据。

## 4. Provider READY vs Generate（PART F）

- 会话探测与真实请求分离：Test Connection 现在显示 **SESSION READY**（仅代表会话就绪），
  不再与 Generate 结果共用一个 READY 语义。
- 失败文案按阶段精确化：设计请求超时 / Provider 传输失败 / Provider 已响应 · 设计结构无效 /
  Provider 已响应 · 方案质量不足 / Provider 已响应 · 当前模型不可用。
- **取消静默本地备选**：Provider 失败时结果卡明确标注失败 + 新增显式「使用本地备选」按钮，
  不再自动装作生成成功（rationale 同步说明）。
- 每次真实 Generate 落 trace：provider_id/model_id/request_id/transport/start_time、
  pipeline_status（AUTH/HTTP/MODEL/PARSE/SCHEMA/QUALITY_VALIDATOR/REPAIR/FINAL）、
  修复轮响应、fallback 原因；写入 `%LOCALAPPDATA%\2ByteASR\logs\ai_design\design-*.json`。

本验收机无任何 provider 凭证：真实尝试 22.4s 超时 → HTTP 阶段 FAIL → FINAL=LOCAL_FALLBACK（显式）。
**Antigravity (gemini-3.7-flash-high) 与 DeepSeek 的真人 Generate Gate 必须在用户机器上跑**，
现在失败的每一阶段都会被精确报出而不是折叠成「连接失败」。

## 5. 纯音频 Play/Seek 延迟（PART D）

不重写引擎，只动三处：预缓冲 150ms→40ms；暂停态 decoder 重启漂移阈值 45→80ms
（播放态 180→280ms），避免每次 Space 冷启动 ffmpeg；latest-wins seek 机制原有
（`coalesce_key="seek"`），本轮实测无排队堆积。

实测（打包 EXE，14.6 分钟纯音频工程）：seek 首视觉反馈 21.5–23.7ms（<50ms 目标）；
warm 播放首 PCM（decode_lateness_ms）≈69ms（<250ms 目标）。
局限如实说明：纯音频没有视频帧里程碑，T5–T9 settle 分布取不到，以上为小样本；
9 次随机 seek + 播放/暂停全程无冻结、无 >1s 停顿。
20 分钟连续操作（Play/Pause×20 + Seek×30 + 连续拖动）仍属用户侧 Gate。

## 6. 完成条件对照（任务 §53）

- Tool tabs 真人不再出现 ...：打包断言 + 三档度量 ✓（真人复验待用户）
- Shadow 真人没有 X/Y、Angle UI 存在：✓
- 白色大输入框消失：像素级 ✓（#563F57）
- Gradient 改 Stroke 不变白：✓（两条写回路径都修）
- Gradient 保存重开仍正确：✓
- Audio warm play / seek 不再等数秒：✓（69ms/21.5ms 量级）
- Review 真实输出三模型 coverage：✓（329 工程确证 MOSS 单来源）
- 解释 FireRed/Qwen 在哪丢失：✓（识别方案未启用复核，源头未生成；显示短路 bug 另修）
- Provider READY 后真实 Generate 成功或精确失败 stage：沙箱=timeout/HTTP 精确报出；
  Antigravity/DeepSeek 真人 Gate 待用户机器
- Packaged EXE headed 全部验证：✓ accepted=true

## 7. 回归与已知残留

- 本轮相关测试：62 passed（p9a design system、review evidence、gradient gates、export、evidence 等）。
- 存量失败 3 个（非本轮引入，未处理）：
  `test_studio_style_controller.py::test_style_controller_is_plain_session_first_collaborator`
  （`__slots__` 断言落后于 `_preset_apply_marker`）、
  `::test_style_fields_apply_as_one_undo_and_redo_snapshot`（P9A 极坐标阴影改造后
  `style.shadow` 派生语义 vs 旧标量断言）、
  `test_p66_studio_editing_renderer.py::test_review_shortcut_shift_r`（测试自身 NameError）。
- 打包审计连环崩溃的根因排查记录：残留僵尸 2ByteASR/mpv 进程会令后续实例 fail-fast
  （0xC0000409，Qt6Core）；审计把 provider 请求同步压在 UI 线程也会触发同类崩溃，
  已改为与产品一致的工作线程。若用户遇到打包启动闪退，先检查任务管理器残留 2ByteASR 进程。

## 8. 新增/修改文件清单（本轮）

代码：build_identity.py、quick_start.py、studio_ui.py、studio_theme.py、
studio_style_controller.py、studio_review.py、studio_ai.py、audio_engine.py、
design/components.py、ui.py（审计接线）、p9a_r1_packaged_audit.py（新）、themed 无改动。
脚本：verify_p9a_r1_packaged.py（新）、run_p9a_r1_source.py（新）、
repro_p9a_r1_gradient_reset.py（新）、measure_p9a_r1_tabs.py（新）、tmp/kill_stale.ps1（新）。
测试：test_p9a_design_system.py、test_studio_review.py、test_studio_style_controller.py 各加 gate。

**P9A-R1 COMPLETE: YES —— 但 USER VERIFIED: NOT VERIFIED。请在
`dist\2ByteASR\2ByteASR.exe` 上真人复验（About 应显示 P9A-R1），通过后再进 P9B。**
