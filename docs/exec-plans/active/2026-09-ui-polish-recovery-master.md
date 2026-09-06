# 2026-09 UI Polish Recovery — 主交接报告（recovery-master）

> **最新执行状态（2026-09-06 Session 6）**：本文旧审计段落按历史背景阅读；当前事实以 worklog 尾部与
> PROJECT_STATE 为准。Chunk A 已提交49cafc8，按钮层级2d47242、导出表单/固定底栏9734f2e，30项回归通过。
> 用户授权选择性采用建议并以原生视觉评审；本轮不采用 agy，也未照搬密度/全局重排建议。
> BM-03 已修复开发版呈现边界，提交740dbc5；视频经原生bitmap桥接，字幕前景与变换框分槽。
> 普通/高级LIVE、播放、透明度、轨道隐藏、seek离场、关闭均由真屏和mpv截图复验，累计67项不同测试通过。
> EXE尚未重建；本轮两份实施计划已completed，未将全面视觉重排或原有未决diff强行纳入。

> 角色定位：本文是「UI 恢复审计」的唯一主报告。任何后续执行者（GPT-6 或其它模型）接手前必读：
> 1. 本文 → 2. `2026-09-ui-polish-bug-matrix.md` → 3. `docs/design/2026-09-ui-polish-guidelines.md`
> → 4. 持续进度只看 `2026-09-ui-polish-recovery-worklog.md`（append-only，最新在尾部）。
> 配套既有计划：`2026-09-05-application-ui-ux-motion-polish.md`（改偏的那轮 polish 本体，保留作历史证据）。

## 1. Executive Summary

2026-09-05~06 的 Application-Wide UI/UX/Motion Polish（提交 `927fdad` + `03bd900`，plan 见
`2026-09-05-application-ui-ux-motion-polish.md`）建立了 design token / 统一按钮 QSS / 应用设置重构等
**值得保留的地基**，但其中三类决策与用户期望相悖，造成本轮"明显偏差与回退"：

1. **字重体系被整体压平**：新 `design/control_qss.py` 把所有按钮（含主 CTA）统一为
   `font-size:13px / font-weight:500 / min-height:28px`，且该 sheet 在应用级样式表里**追加在最后**
   （`theme_manager.py:243-250`），同特异度下直接覆盖首页老主题的
   `QPushButton#primary {15px/750/padding 11px 28px}`（`main_ui_theme.py:790`）。
   首页最重要动作「开始生成字幕」视觉权重塌掉，正是用户"CTA 太小不醒目"的直接机理。
2. **思源黑体 Heavy 被设计性禁用**：`typography.py:33` 明文"不再使用 750/800/850 级
   Heavy/Black 做正文与标题"，字重上限压到 700；而用户定调"主视觉字体以思源黑体 Heavy 为主"。
   这是**方向冲突**，不是单纯 bug——需要按用户方向恢复，而不是继续"现代化"。
3. **工作区还压着 15 个未提交文件**（+135/-82，HEAD=e22b082），是 polish 轮的延续改动：
   多数是小步收敛/修 bug（可保留），少数是密度压缩与一刀切字段加宽（需回议，见 §3 分流表）。

另有两条**独立于 polish 轮**的主线问题：V2 叠加轨真屏显示（四十四~五十轮五连修后 EXE 进程内
painted=1 但真屏待裁定，用户最新反馈"播放时只显示 V1"= 裁定结果可能仍为负，需 trace 取证）；
以及三套视觉体系并存的历史债（首页暖色 QSS / Studio 暗色 QSS / design tokens）。

**恢复方向（用户已定调）**：不推翻大布局。保留当前整体布局骨架，只修字体、轨道显示、
CTA 层级、字段比例、按钮一致性、视觉系统小元素。

## 2. What Went Wrong In Recent UI Polish（时间线 + 机理）

时间线（git 顺序）：

| 提交 | 内容 | 影响 |
|---|---|---|
| `64bce08` | 四十六轮（叠加帧龄判据/轨道换序/面板重排），用户满意的最近基线之一 | 首页像素基准 |
| `927fdad` | **UI foundations**：design/ 语义 token 体系、`build_control_qss`（全按钮统一状态机 13px/500）、应用设置页重建、`ui_motion`（atomic_layout/reveal_cue/settle_layout） | 字重压平的引入点 |
| `03bd900` | 图标 themed 迁移 + 控制/表面 QSS 统一；`settingsSurface` 垂直策略误改 Maximum | 后者被 `8beb621` 实证为首页塌缩总根因并回退 |
| `57c66f7`~`41443af` | 四十七~五十轮：Studio 功能修复（轨道/叠加/图标/代理），与 UI polish 并行 | 无 UI 方向争议 |
| `8beb621` | 四十九轮：首页像素级回退 64bce08（0px 复验）；摘除 app 级 surface_qss 的首页选择器 | 首页布局复原，但**字重/按钮覆盖未回退** |
| 工作区（未提交） | 15 文件 polish 延续（见 §3 分流表） | 未验证、未提交 |

四个机理层面的"错法"：

**M-1 级联覆盖压掉页面级按钮规格。** 应用级样式表拼装顺序
（`theme_manager.py:243-250`）：
`retheme_qss(APP_QSS) → _global_qss → build_secondary_surface_qss → build_control_qss → build_surface_qss`。
`build_control_qss` 为每个角色生成 `QPushButton#primary / #studioFooterButton / #outline / #softAction …`
选择器（`control_qss.py:302-313`），**与老主题同选择器同特异度、位置在后** → 后者赢。
app 级样式表里 `QPushButton#primary` 共出现三条（2026-09-06 子代理穷举证实）：
①`main_ui_theme.py:790` 15px/750/padding 11×28 → ②`theme_manager.py:135`（_global_qss）
750/11×28（无 font-size）→ ③`control_qss.py:308` **13px/500/padding 0×12/min-height 28**。
③最后出现 → 生效。首页「开始生成字幕」CTA（`ui.py:5090-5102`）无 widget 级样式表
（AnimatedButton 不设样式表；MainWindow 被 theme_manager 显式排除在窗口级样式表之外，
`theme_manager.py:270-278` 注释"the main window never does — its theme comes from the app
sheet alone"）→ 只能吃 app 级裁决 → 13px/500。Widget 级 `setMinimumHeight(52)` 保住高度，
但**字号/字重/内边距全塌**。`_global_qss` 里 650 字重的 `#studioFooterButton` 同样被
control_qss 的 secondary 规则（500）压掉。
注意：**8beb621 提交说明中"MainWindow 窗口级样式表优先"与代码事实不符**——全仓库唯一
窗口级 `retheme_qss(APP_QSS)` 副本挂在 SpringDialog 系对话框上（`main_ui_dialogs.py:120`，
对话框内的 #primary 因此反而是 15px/750）。这同时解释了 OPEN-Q1 的矛盾来源。

**M-2 字重体系无治理。** `design/tokens.py` 的 `TYPE_SCALE` 只有字号（display 28 … caption 11），
**没有字重维度**；字重以字面量散落三处：老首页 QSS（750/800/850）、`_global_qss`（650/850）、
新 design QSS（400-700）。polish 轮把"统一"实现为"向 500 看齐"，而不是"按角色分级"。

**M-3 字族/字重解析链本就脆弱，polish 轮没修反而绕开。** 随包字体只有
`assets/fonts/SourceHanSansSC-Heavy.otf`（无 Regular/Medium）；`typography.py` 的
`UI_FONT_FAMILIES` 以 "Source Han Sans **SC**" 开头，而 `font_system.py:69-79` 的别名表以
"Source Han Sans **CN** Heavy" 开头（CN/SC 两族名混用）；QSS 字族栈又各自声明
（`main_ui_theme.py:545` 等）。Heavy 面是否被命中取决于 Qt 对 OTF typographic family 的解析，
从未被运行时证据钉死。`typography.py` 的 docstring（"标题优先思源黑体 CN Heavy"）与实现
（标题与正文同栈、字重≤700）互相矛盾——该文件自 P22（00eeb1f）就没改过，是**存量方向债**，
polish 轮的新 QSS 让它显性化。

**M-4 一刀切语义化。** 例：导出工作台对所有 `QLineEdit` 无差别 `field_width(field,"expanding")`
+ 所有 `QFormLayout` `WrapLongRows`（工作区 `studio_export_ui.py:_apply_workspace_theme`）；
模型卡/首页卡密度统一压缩（176 高、320 宽）。"统一"吞掉了"按语义分级"。

## 3. 工作区未提交改动的分流表（GPT-6 直接按此处理）

| 文件 | 改动 | 分流 |
|---|---|---|
| `design/presentation.py` | 按钮别名 +workshopPrimary/hubToolbarButton/workshopSecondary | ✅ 保留（低风险语义收敛） |
| `design/surface_qss.py` | shortcutSettings 弹窗 + workshopCardUninstall QSS | ✅ 保留 |
| `main_ui_dialogs.py` | SpringDialog 退出淡出（`done()` override + `_exit_pending` 守卫） | ⚠️ 验证后保留（模态/动画竞态需 headed 实测） |
| `model_workshop.py` | 卡高 192/202→176、边距 13→8 | 🔶 回议（密度压缩，需与用户 A/B） |
| `studio_ai_flow.py` | AI 状态徽章中文化 + 徽章/健康行显隐 | ✅ 保留 |
| `studio_export_ui.py` | assets 路径修复（`parents[1]/assets`）；success 按钮 `text_on_accent`；**全字段 expanding + WrapLongRows** | 路径/前景色 ✅ 保留；字段一刀切 🔶 回议（违反 guidelines 字段宽度规则） |
| `studio_hub.py` | 网格卡宽 356/300/460→320/280/380 | 🔶 回议 |
| `studio_project_controller.py` / `studio_project_flow.py` | `open_project` 的 atomic_layout/trace 从 flow 挪进 controller | ⚠️ 验证后保留（宣称行为等价；trace 条件从 `project is not None` 变为 `_project_view_state=="open"`，语义有差，需确认意图） |
| `studio_shortcuts.py` | 快捷键弹窗 → SpringDialog+DialogSurface 壳 | ✅ 保留 |
| `studio_style_widgets.py` | `StylePropertyRow` 渐变底色删除（paintEvent 只剩 super） | 🔶 回议（视觉扁平化，与"样式行可读性"权衡） |
| `studio_ui.py` | 导出工作台打开时 `workspace_host.hide()`+settle/reveal；resizeEvent 同步紧凑命令显隐 | ⚠️ 验证后保留 |
| `ui.py` | CTA/压制按钮图标 `_icon(white)`→themed `on_accent`；API key 弹窗加标题+关闭钮 | ✅ 保留（注意：`on_accent` 目前固定白，见 BM-07） |
| `ui_widgets.py` | SwitchControl 禁用态取主题 token + 尊重 reduceMotion | ✅ 保留 |
| `2byteasr_settings.json` | OSS 默认字段（四十轮功能的默认值镜像） | ✅ 保留（仓库内测试 fixture） |

✅=直接进入第一个恢复提交；⚠️=先 headed 验证再定；🔶=按 guidelines 回议，可能回退。

## 4. Confirmed Current User Complaints（用户确认的问题清单）

1. 字体体系被改坏：主视觉字体（思源黑体 Heavy）的"主字体感"消失，视觉层级破坏。
2. 轨道显示：语义应为 V2 叠在 V1 上层；现在播放时只显示 V1 主画面。
3. 方向：保留大布局，只修小元素排版/层级/比例/强调/按钮体系/CTA 权重/字段宽度/留白。
4. 首页/识别页视觉权重失衡：「开始生成字幕」是最重要动作但太小不醒目；其它页面同样主次不分。
5. 要求可持续接力：每完成一部分写入 worklog，换模型/断额可续。

注：用户提到"最新两张截图"，本会话未收到附件。CTA 权重/字体观感的**像素级对标**待截图
或 GPT-6 自行 headed 取证（§11 验收方法）。

## 5. Current Stable Invariants / Do Not Break（恢复期间的保护线）

- 用户持久化布局（四侧面板收起、时间线为主重心）——绝不动 splitter restore 逻辑。
- mpv 唯一主画面所有者 + 播放单一真相源（ADR-0002）；`active_video_clips` z 序自底向上
  （`studio_media_pool.py:484`）与时间线泳道 reversed 分配的方向契约（四十五轮 p74 断言）。
- EditSequence/Undo/autosave 契约、`.2byteasr` 工程 schema、settings schema、识别结果 schema。
- `ThemeDefinition` 字段集是冻结契约（`tests/test_theme_manager.py::TOKEN_FIELDS`），
  语义别名只能进 `design/tokens.py` 或属性，不能加字段。
- 首页像素基准 64bce08（`8beb621` 0px 复验链路）——本恢复**有意突破**其中 CTA/字重部分，
  但布局结构（settingsSurface=MinimumExpanding 等）不得回退。
- 四十九/五十轮修复：role_label 透传、frozen 强制代理、暂停重试退避——不得顺手动。
- 每改必测：PySide6 offscreen（`QT_QPA_PLATFORM=offscreen`）+ headed 真窗口取证 +
  分块 commit（AGENTS.md 完成定义）。

## 6. UI Recovery Priorities

**P0（第一轮，可见收益最大）**
- P0-1 CTA/按钮层级恢复：主 CTA（首页「开始生成字幕」、识别完成「压制字幕视频」）字号
  15-16px、字重 ≥700、padding ≥11×24；primary 与 secondary/ghost 在字号/字重/高度三维度拉开。
  修法=给 `build_button_qss` 加 `controlSize="large"`/CTA 变体维度或让页面级 #primary 规则
  放到最后（见 guidelines §Button），禁止字面量。
- P0-2 字体体系恢复：标题/展示类恢复思源黑体 Heavy 主视觉（QSS weight 800+ 或显式
  Heavy family），正文保持常规字重；统一 CN/SC 族名别名表；运行时 QFontInfo 探针钉死解析。
- P0-3 V2 轨道显示取证闭环：拿到用户真机 run 的 `COMPOSITION/COMPOSITION_PAINT/SECONDARY_*`
  trace（五十轮已白盒化），区分"层没进合成/播放器无帧/画了但被挡"三态，再定修法。

**P1（第二轮）**
- P1-1 按钮前景/图标 token 单源化（`on_accent` 图标色==`text_on_accent`）。
- P1-2 字段宽度语义落地（默认 preferred，numeric→numeric，只有真自由文本/路径 expanding；
  撤导出工作台一刀切）。
- P1-3 工作区 🔶 项回议（卡密度/网格宽/样式行渐变）+ ⚠️ 项 headed 验证后入位。

**P2（第三轮起）**
- P2-1 settings/dialog/popup 壳收敛（SpringDialog+DialogSurface 全量迁移清单）。
- P2-2 局部 spacing/alignment/density 失衡清单逐项修（bug-matrix 逐行销号）。
- P2-3 视觉三体系（首页暖色/Studio 暗色/design tokens）长期归一——只做控制语言归一，
  不合并两个主题世界。

## 7. Current Visual System Diagnosis（视觉系统诊断）

- **三体系并存**：①首页暖色宣纸系（`main_ui_theme.APP_QSS` + `_global_qss` retheme，
  字重 750/800/850、radius 8-14、按钮 padding 大）；②Studio 暗色系
  （`studio_theme.build_studio_qss` + `build_secondary_surface_qss`）；③design 语义层
  （`design/control_qss+surface_qss`，13px/500/28px/radius 8）。③以"追加最后"的方式
  覆盖①②的同名选择器——这是当前大部分"字体表现不对/按钮变小白条"的结构性来源。
- **字重词表**：实际在用 400/500/600/650/700/750/800/850 八档，无 token 化；TYPE_SCALE
  无 weight 维度。恢复时在 `design/tokens.py` 增加 `WEIGHT_SCALE`
  （regular 400 / medium 500 / semibold 600 / bold 700 / heavy 800）并让三处 QSS 引用。
- **图标前景**：`install_themed_icon(btn, icon, "on_accent")` → `themed_icons.icon_role_color`
  当前**固定白**（M1 审计已证），而 accent 按钮文字走 `theme.text_on_accent`，hub QSS 还有
  `#1F1408` 硬编码——三个来源必须收敛为一个 token。
- **密度**：polish 轮方向是"更紧"（176 卡高/320 网格/8px 边距），用户观感是"小、挤、弱"。
  恢复基调：**容器收紧、强调元素放大**（对比度来自反差，不来自整体缩放）。

## 8. Current Studio Preview / Track Order Diagnosis（轨道显示诊断）

语义基线（用户确认）：**V2 在 V1 上层**。实现链：

1. `studio_media_pool.active_video_clips()`（:484）按 `z_index` 自底向上返回活动片段
   （V1 最底）——语义正确且有多轮断言保护。
2. `_multitrack_preview_layers()`（`studio_video_flow.py:1255`）：主轨且源==工程主媒体的
   片段标记 `primary_media`（mpv 承载，画布底层）；其余层进叠加列表，且与主画面同源的
   叠加层强制代理（否则 compositor 按"mpv 已服务"跳过，四十七轮根因）。
3. `video_compositor.set_composition()`（:195）：只按 `primary_media` 标记或源路径相等判
   mpv 服务（四十八轮修复）；其余层建 `SecondaryVideoSource`（QMediaPlayer/WMF）。
4. `paintEvent`（:371）帧龄判据：播放中 `age≤600ms 且 delta≤1500` 可见；暂停态 pts 精确
   匹配 + 500ms 兜底（四十六/五十轮修复）。叠加层按 layers 顺序绘制在 mpv 之上，之后
   `scene.raise_()`（`studio_video_flow.py:1630`）。
5. frozen(EXE) 一律强制 ffmpeg 代理 + 3s 重同步定时器（五十轮；`_overlay_playback_path`
   :1162 与 `_schedule_overlay_proxy_resync`）。

**当前状态**：dist EXE=41443af 进程内 `painted=1`（COMPOSITION_PAINT trace），但
PrintWindow 抓不到合成器半透明子层，真屏一直"待用户裁定"。用户最新反馈"播放时只显示 V1"
意味着裁定很可能为负。候选残余根因（按取证优先级）：
- R-a 代理视频在真机 WMF 上仍无帧/黑帧（frozen 直通已禁，但代理本身可能因 ffmpeg 缺失/
  路径/尺寸失败——worktree 构建缺 gitignored 资产的前科，见五十轮构建铁律）。
- R-b 层被 alpha/透明度/混合效果吃掉（PrintWindow 抓不到=无法排除）。
- R-c WMF 播放态 seek 丢帧重试在长视频上退避失效（五十轮暂停态修了，播放态 tick 重建
  layers 是否重新 request_frame 存疑）。
- R-d 用户工程特定：V2 片段 `enabled/offline/播放头窗外` 等数据态。

**取证路径（不需要新代码）**：用户复现一次播放，取
`%LOCALAPPDATA%\2ByteASR\logs\`（或 studio-open.log / stderr 落盘）中 `SECONDARY_*`、
`COMPOSITION`、`COMPOSITION_PAINT` 三类行 + `proxy_manifest` 结果，即可三分支定位。
**修 V2 不在本恢复 UI 轮内盲改**——先证据后修（§10 执行顺序 Chunk D）。

## 9. Typography Recovery Plan（字体恢复计划）

目标分层（细节见 guidelines）：

- 展示/页面主标题（display/heading1）：**思源黑体 Heavy 面**（随包
  `SourceHanSansSC-Heavy.otf`），QSS `font-weight: 800`；family 栈显式含
  `"Source Han Sans SC Heavy","思源黑体 Heavy","Source Han Sans CN Heavy"`。
- 区块标题/卡标题：semibold 600（或 bold 700 于强调位）。
- 正文/按钮默认：regular/medium 400-500——**不把 Heavy 当正文**（typography.py 的原始
  警告这一条是对的）。
- CTA/主按钮：bold 700+，15-16px（这是用户"主字体感"的载体之一）。
- 落点：① `design/tokens.py` 加 `WEIGHT_SCALE`；② `control_qss.build_button_qss` 按
  角色/尺寸出字号字重（primary large ≠ secondary）；③ 老首页 QSS 里 750/800/850 字面量
  逐步换 token（可分两步，先保证生效值正确）；④ `typography.py` docstring 与实现对齐，
  CN/SC 别名表统一（与 `font_system.SOURCE_HAN_FAMILY_ALIASES` 同源）。
- **验收探针**（必须有，防"改了没生效"）：headed 真窗口 + `QFontInfo(widget.font())`
  打印实际 family/styleName/weight；对 hero 标题截图像素放大对比（Heavy 的横竖笔画粗细差
  肉眼可辨）。offscreen 单测断言 `resolve_source_han_heavy().weight ≥ 800`。

## 10. Recommended GPT-6 Execution Order（每轮一个 coherent chunk）

### Session 0 完成 / Chunk A 开始（2026-09-06，完全访问权限恢复后）

- ✅ checkpoint=`6adf5a8`（8 文件，66+/35-）；⚠️/🔶与导出字段扩张仍保留未提交。
- 两个指定基线文件独立进程通过：presentation 6/6，theme_manager 4/4。
- 五表面 before 完整：`tmp/ui-polish-recovery/before/warm/run-20260906-201657/`。
  `inventory.json.completed=true`；真实 Windows Qt，字体注册顺序同生产。
- **纠正前轮仅从 weight 推断字面的结论**：app/正文 requested=400，但 QFontInfo
  family=`Source Han Sans SC`、style=`Heavy`；只随包 Heavy 面时，正文族首选 SC 也会命中 Heavy。
  首页 CTA requested=500/style=Heavy/13px/**实际高度30px**（并非52px），交给 Chunk B。
- agy 已实际读识别/设置截图：字体层级4.5、正文可读性5、整体字体5/10。
  原文 `tmp/ui-polish-recovery/agy-before.txt`。本轮问题是 Heavy 扩散正文与层级缺失。
- 探针修正：去掉额外 QRawFont/exactMatch 查询（该查询在本机发生 native AV），保留
  QFontInfo family/style/weight/pixelSize；补齐合成工程必填 media。故障不是产品启动失败。
- **Chunk A 实施边界**：统一 Source Han 别名；页面标题显式 Heavy；正文使用 Windows
  Microsoft YaHei UI 常规面，避免只有 Heavy 的 SC 族优先级污染；字重 token 化；
  标题/正文/密集时间线/主题切换验证。CTA 尺寸、卡密度、V2 均不在此 chunk。
- [ ] Chunk A：字体语义与调用点落地 → 独立 offscreen 回归 → 同设置 headed 对比 +
  QFontInfo/密集区验证 → agy ≥8 → 文档与分块提交。

**Chunk A 实施进度（2026-09-06）**：字体代码与测试已完成，headed after 已采集并通过原生
视觉检查；新增测试 4/4（需沙箱外 Qt）。测试验证后的分块提交尝试再次被自动审批代理拒绝
（stream disconnected），所以 Chunk A 代码仍在工作区，尚未形成 commit。不要将工作区状态
误认为已提交；Session 0 的 checkpoint 仍为 `6adf5a8`。

### 2026-09-06 执行状态（Session 0 → Chunk A）

- 用户已明确授权按 Session 0 与其建议继续。入口 HEAD=`83dcdaa`，仍为 15 个原有修改文件
  （+135/-82），暂存区为空；不回退任何原有修改。
- [x] 核对分流表与当前 diff；✅ 实际为 7 个完整文件 + `studio_export_ui.py` 的路径/前景色
  两个 hunk。该文件字段扩张 hunk、全部 ⚠️/🔶 改动留在工作区，不混入恢复快照。
- [x] 原有 15 个修改保存完整补丁、逐文件副本与 SHA256 清单；✅ 项补丁单独拆出，
  见 `tmp/ui-polish-recovery/session0-entry/`。Python AST/JSON 解析与 `git diff --check` 通过。
- [ ] ✅ 项独立 checkpoint commit：补丁就绪，但写 `.git/index.lock` 被沙箱拒绝，
  暂存区仍为空、HEAD 未变；只表示保存现有工作，不表示通过 runtime 验收。
- [ ] 独立进程运行 `test_application_presentation.py`、`test_theme_manager.py`。
- [ ] 真实启动字体注册路径下，采集工程首页/识别页/设置/导出/快捷键五张 before 图与
  QFontInfo（requested/resolved family、style、weight、pixelSize）、窗口/DPR/源码身份。
- [x] 探针已准备：`scripts/verify_ui_polish_recovery_headed.py --phase before --theme warm`。
  配置、QSettings、合成内容全部隔离到 `tmp/ui-polish-recovery/`；AST 通过，**尚未运行**。
  导出使用真实 widget + 无媒体合成 cue，不作为视频像素/V2 或端到端导出验收。
- [ ] 基线完成后进入 Chunk A；此轮尚未修改产品字体，也没有进入 Chunk B–E。
- **验证阻塞**：现有 `.venv-main` 存在，但沙箱内 `PySide6.QtCore` 导入因 Shiboken DLL
  拒绝访问而失败。沙箱外隔离测试申请被自动审批拒绝：CC Switch 审批代理 HTTP 403，
  当前 API key 无权使用 `codex-auto-review`。不以替代执行路径绕过；需恢复审批后再执行。
- **当前代码纠正历史判断**：`themed_icons.icon_role_color("on_accent")` 已返回
  `active.text_on_accent`，`test_application_presentation.py` 已有全主题断言。
  因此本文 §1/§7 与 guidelines 中“目前固定白”只代表前次审计判断，不能作为本轮改代码依据。
  `studio_theme.py:419` 的 `#projectCardOpen` 普通态仍硬编码 `#1F1408`，BM-04 保持 open；
  本轮尚无测试通过或 headed/EXE 结论。
- **字体资产静态证据**：直接读 OTF name table，name 1=`Source Han Sans SC Heavy`
  /`思源黑体 Heavy`，name 2=`Regular`，name 16=`Source Han Sans SC`/`思源黑体`，
  name 17=`Heavy`。不能用 name 2 的 Regular 推断实际是正文字重；Qt 解析仍待 QFontInfo。
- **旧探针缺口**：`tmp/application_polish_inventory.py` 仅设 Microsoft YaHei UI，未调用
  `_register_bundled_fonts()`；本轮新探针匹配生产启动顺序（注册→`_app_font()`→主题）。

- **Session 0（半小时，纯取证）**：工作区分流表落袋（✅ 项单独一个 commit）；headed 抓
  首页/识别页/设置/导出/快捷键弹窗 5 张 before 截图入 `tmp/ui-polish-recovery/before/`；
  跑 `tests/test_application_presentation.py` + `test_theme_manager.py` 确认基线绿。
- **Chunk A：Typography recovery**（§9）。验收=QFontInfo 探针 + headed 截图对比 + offscreen 绿。
- **Chunk B：CTA / button hierarchy**（P0-1 + P1-1 一起做，同一文件族）。验收=真窗口截图：
  「开始生成字幕」显著大于同行次级按钮；图标色==文字色 token 断言。
- **Chunk C：Field width / density 回议**（P1-2 + 🔶 项）。每项独立小 commit，headed 截图
  留档，用户裁定后销号。
- **Chunk D：Track V2 取证与修复**（独立 UI 轮）：先收 trace（§8），三分支定位后修；
  修完 EXE 重建走 dist-staging+swap 流程（VERIFICATION.md）。
- **Chunk E 起**：P2 清单按 bug-matrix 优先级滚动。
- 每个 chunk 完成动作（缺一不可）：worklog 追加区块 → bug-matrix 状态更新 →
  （若有稳定结论）master 对应节更新 → guidelines 若有新规则补充 → 分块 commit →
  需要 EXE 的 chunk 重建入位。

## 11. Acceptance Criteria（本恢复总验收）

1. 首页「开始生成字幕」在 headed 真窗口截图中为**视觉第一权重**（字号≥15px、字重≥700、
   高度≥48px、图标色==文字色），与次级按钮差异肉眼一档。
2. 页面主标题以思源黑体 Heavy 渲染（QFontInfo 证据 + 截图放大对比）；正文非 Heavy。
3. `grep -rn "font-weight: 7[5]0\|font-weight: 850"` 收敛到 token 引用或显式豁免清单。
4. V2 叠加轨：用户提供的一次播放 run 的 trace 显示 `painted≥1` 且真屏可见（或定位到
   残余根因并立修复 plan）。
5. 工作区 15 文件全部处置完毕（提交/回退/回议后入位），git status 干净。
6. 全程 append-only worklog 可复现每一步的证据路径。

## 12. Regression Risk Checklist

- control_qss 是全应用最后一块 sheet：**任何**新增选择器都可能覆盖页面级规则——新增前
  必须查同名 ID 在 APP_QSS/_global_qss/页面 QSS 的既有声明（本恢复 BM-01 的教训本身）。
- `ThemeDefinition` 不得加字段（TOKEN_FIELDS 冻结）；语义进 tokens.py。
- 首页 settingsSurface 垂直策略（MinimumExpanding）与 profile_row spacing 不得回退
  （03bd900 的前科，一行=1.6% 回归）。
- 按钮统一改动会波及 Studio 工具栏/窗口控制钮：toolbar/icon 角色保持 28px 紧凑档，
  不要把 CTA 尺寸扩散给它们。
- SpringDialog `done()` override 的动画路径与模态 exec 交互需真窗口验证（双击关闭/
  Esc/回车各一次）。
- 字体改动后必须重验时间线波形/密集文本区域（Heavy 全局铺开会糊小字，只放大标题位）。
- EXE 重建必须拷 gitignored 资产（tools/ffmpeg+mpv+third_party），spec 静默跳过=整窗
  平色假回归（五十轮铁律）。
- 不动：splitter restore、mpv 所有权、role_label 透传、frozen 代理强制、settings schema。

## Open Questions（交接时未决）

- OPEN-Q1（已基本裁决 2026-09-06）：`8beb621` "首页 0px vs 64bce08" 与 control_qss 覆盖
  CTA 机理的矛盾——子代理穷举证实 MainWindow 从无窗口级样式表、8beb621 提交说明的
  "窗口级优先"论据不成立；0px 复验的取证方式存疑（可能比较区域/基线树含 design sheet）。
  GPT-6 Session 0 headed 截图直接量 CTA 字号即可终裁。
- OPEN-Q2：用户两张最新截图未随会话提供——CTA/字体观感对标缺像素基准，GPT-6 Session 0
  自行取证或向用户索取。
- OPEN-Q3：`open_project` trace 条件改动（`_project_view_state=="open"`）是有意收窄还是
  笔误——验证时看 UI_READY trace 是否仍发。
