# 2026-10-16 字幕里显示数学公式（GitHub issue #4）

## 一句话

用户 InnocentFIVE 在 [issue #4](https://github.com/NOTBAD314/2ByteASR/issues/4)（2026-10-14）问能不能在字幕里用真正的数学公式，而不是 `x^2`、`sqrt(x)` 这样的 ASCII 写法；他要做数学科普视频的字幕，举的例子是 3Blue1Brown SoME1 参赛作品的双语字幕版（B 站 BV1AL411K75J）。贡献者 CODE-A-DUCK 已回复：公式有上下标、分数线、大号积分号，普通字幕排不出来，要接一个公式渲染器；用户建议 KaTeX 或 MathJax。

本计划只写做法和顺序，**还没有写代码**。2026-10-16 先把字幕文字变成画面和导出文件的每条路径查清楚（见 Findings），据此定下分阶段做法；第一步是技术验证和一条决定（ADR），之后才动产品代码。

## Goal

- 在工作台里给某条字幕写 `$\frac{a}{b}$`、`$x^2$`、`$\int_0^1 f(x)\,dx$` 这样的公式，工作台预览、高保真预览、压制导出、单帧导出看到的是同一个排好版的公式，并带上这条字幕的描边、阴影、颜色。
- SRT、TXT、剪映文稿、主播分轨、双语等文字导出得到可读的 Unicode 写法（x²、√2、∫₀¹、a⁄b），JSON 同时保留公式原文。
- 不打开公式功能的工程和导出结果与现在完全一样。

## Non-goals

- 不支持完整 LaTeX 文档、宏包、`\newcommand`、表格与多行对齐环境；只做 KaTeX 支持的行内数学。
- 第一版不做多行“独立公式”（display math）。
- 第一至三阶段不做“听到口述数学自动写成公式”；那是可选的第四阶段，默认关闭。
- 不新建剪映草稿（draft JSON）导出：程序现在只有剪映文稿 TXT，没有草稿导出。
- 不换掉 libass；含公式的字幕改走现有的网页/高保真画面路线。
- 不改识别结果 schema；工程文件只加 D4 那一个可选键（你已同意），不改 `PROJECT_SCHEMA_VERSION`，不给每条字幕加字段。

## Acceptance criteria

1. **默认关闭**：没打开公式功能时，现有工程打开、预览和所有导出逐字节不变（用固定的测试工程比对）；字幕里的 `$5`、`$` 单个符号照原样显示。开关是每个工程自己的，打开一个工程不影响别的工程；用 0.7.3 的工程读写代码打开再保存，开关仍在。
2. **打开后**：issue 的例子与常用写法（分数、上下标、根号、积分、求和、希腊字母、`\neq`、`\leq`、`\infty`）在工作台实时预览、高保真预览、压制导出、单帧导出中都显示为排好版的公式；预览截图与导出帧按现有字幕像素一致性检查的容差比对通过。
3. `\$` 显示为美元符号；写错的公式（括号不配对、未知命令）在工作台标出并原样显示文字，不崩溃、不留空白。
4. 断行和长度限制把一个公式当作不可拆开的整体，按实际画出来的宽度计算；剃刀切分、逐字（卡拉 OK）效果不会切进公式中间。
5. 描边、阴影、颜色、强调与逐字效果对公式生效，且在三种画面路径上看起来一样。
6. 文字导出（SRT/TXT/剪映文稿/分轨/双语）给出 Unicode 写法；JSON 保留原文与 Unicode 写法两份。
7. 识别后整理、AI 校对、术语库校对、本机 MCP 编辑不会删掉或改坏公式里的 `{}`、`\`、`^`、`_`。
8. 打包程序离线可用（不从网上载字体或脚本），Mac 构建同样包含；新组件写进第三方声明与分发材料。
9. 新的界面文字有英、日、韩、繁中。
10. 私有桌面真实窗口按 issue 的例子做一遍：输入、预览、导出、打开导出的视频看画面。

## Current state（2026-10-16，动手前）

- 字幕没有任何公式支持，也没有“一段文字内的富文本”模型：一条字幕只有纯文字（`projects/studio_project.py` 的 `StudioCue.text`，工程文件 `.2byteproj` 是 UTF-8 JSON）；工作台编辑框是纯文本（`studio/studio_workspace.py` 的 `cue_text`）。
- 仓库里没有 KaTeX、MathJax 或任何 TeX 库（`renderer/package.json` 只有 remotion、gsap、react），也没有数学字体（`assets/fonts/` 只有思源黑体、Cubic11、得意黑、站酷两款）。
- issue #4 下贡献者已回复两次，最后一句是“需要一点时间研究”；本仓库这边还没有回复。**对外回复要你同意后才发**。

## Findings（2026-10-16 路径盘点，行号为当天共享工作区）

**画面路径（三条，含公式的字幕都得改走能排公式的那条）**

- 共用排版：`caption_style/resolved_caption_style.py` `resolve_caption_style` → `layout_caption` → `caption_style/caption_text_layout.py:28 wrap_caption_text`。断行宽度用 PIL 按**一个字体**量（`font_metadata.resolve_local_face`），画的时候却有逐字回退字体，字体里没有的数学符号会量错、断错。
- 工作台实时预览（`studio/studio_advanced_flow.py` `_present_caption_scene`）二选一：普通字幕走 mpv 里的 libass（`playback/studio_mpv.py`，`--sub-fonts-dir=assets/fonts`）；高级/图形字幕走 Qt 画好再用 mpv `overlay-add` 叠上（`rendering/caption_scene.py` → `rendering/advanced_live_renderer.py` `render_live_snapshot`，`QPainterPath.addText`）。走高级路线的字幕会从 ASS 里拿掉（`studio/studio_ass_flow.py` `ASS_ADVANCED_SUPPRESS`），这是含公式字幕改道的现成先例。
- 高保真预览与导出（`renderer/`，Remotion）：`rendering/advanced_renderer.py` `compile_composition_data` 把文字交给 `renderer/src/SubtitleComposition.tsx`；`components/TrustedSubtitle.tsx`、`VisualDesignGraphSubtitle.tsx` 用 React 文字节点画（阴影、`OutsideStrokeText` 的 SVG 描边对子元素同样生效，适合放 KaTeX 的输出）；`components/WebThemeSubtitle.tsx` 先 `escapeHtml` 再 `dangerouslySetInnerHTML`（:335）。实时网页页的 CSP 是 `font-src data:`（`renderer/resource-boundary.mjs:6`），KaTeX 字体必须内嵌成 data URI 或走打包页。
- 压制导出：普通字幕用 ffmpeg 的 `ass` 滤镜（`exports/studio_render.py` `build_render_command`，`fontsdir=assets/fonts`）；高级字幕先由 Remotion 出透明 `.mov` 再合成；静态图形字幕用 Qt 画 PNG 再 overlay（`exports/static_caption_export.py`）；单帧导出 ASS + Qt（`exports/frame_export.py`）。分流由 `advanced_renderer.project_requires_advanced` / `split_renderer_cues` 决定。
- 像素缓存：`rendering/caption_pixel_cache.py` 静态字幕用 Qt、网页字幕用无头 Chromium（`renderer_service.LiveRendererSession`、`renderer/service.mjs`），`rendering/live_web_preview.py` 是网页条带缓存。也就是说程序里**已经有一套在本机跑的 Chromium 能给实时预览出图**，KaTeX 可以放进去。

**会把公式弄坏的现有规则（已核对代码）**

- **ASS 的反斜杠转义本身就有问题**：`rendering/ass_compiler.py:74 escape_ass_text` 把 `\` 变成 `\\`、`{}` 变成全角 `｛｝`。libass 没有 `\\` 这种转义，所以用户字幕里写 `\neq` 会显示成 `\` + 换行 + `eq`，`\hat` 变成 `\` + 硬空格 + `at`（`\nu`、`\nabla`、`\not` 同理）；大括号只在 ASS 路线变全角，Qt 与 Remotion 路线显示半角。`tests/test_studio_project.py:148-157` 锁着现在的行为。这是现有缺陷，与公式无关也会发生；本计划第一阶段让含公式字幕离开 ASS 路线，普通文字里的反斜杠单独记一条（Tasks 0.4）。
- **识别完成后的整理会删掉括号**：`subtitle_rules/text_rules.py:51 clean_subtitle_text` 在中文模式删去 `{}()[]《》“”:;,` 等，SRT/TXT/分轨都经过它（`subtitle_rules/output.py` `write_all_outputs_transactional` → `format_subtitle_display_text`）。`^ _ $ \` 留着。公式必须先当作“受保护片段”再整理（`subtitle_rules/punctuation_style.py` 已有受保护片段的做法可借用）。
- **AI 校对看到的是整理后的文字**：`glossary/studio_glossary_review.py` 发给模型前做 `clean_subtitle_text`，`format_only_change` 把只差这些被删字符的修改当作“没改”；公式要先换成占位符再送出，回来再换回。
- **长度限制按字数**：`subtitle_core.py:1927-1930` `PREFERRED_MAX_SUBTITLE_CHARS = 10`、`MAX_SUBTITLE_CHARS = 16`；`text_rules.display_length` 只数中日文、英文字母和数字，所以 `\frac` 的字母会算进去，`∫ ² √` 不算。断行在空白和 `)]}` 后可断，会断进 `$…$` 里；另有 `split_overlong_caption_commands`、剃刀切分（`timeline/studio_timing.describe_split`）、AI 重新断句（`sentence_refine.py`）、逐字效果按字拆（`caption_style/effect_dsl.py`）、质检（`studio_qc.py`）都要认得公式边界。
- 网页主题的占位符是连续替换（`{{text}}` 之后再换 `{{words}}` 等），字幕里本身写着 `{{speaker}}` 会被展开；风险低，顺手记下。

**文字导出**

- `exports/studio_subtitle_export.py`：`compile_srt` 原样写文字、`_compile_json`、TXT（`ass_compiler.compile_txt`）、分轨 `export_subtitle_artifacts`、双语 `layer_cues` / `export_language_layers`，都先过 `punctuation_style.style_cues`（“不加标点”模式会删掉 `,.;:` 等，公式里的逗号也会被删）。
- **剪映只有文稿 TXT**，没有草稿导出（设置项 `output_jianying_txt`）。公式在剪映里只能是 Unicode 写法，或以后另出“公式透明叠加视频/图片”给剪映导入。

**字体与候选组件（许可已查 2026-10-16）**

- 本机有 `cambria.ttc`（Cambria Math）与 `seguisym.ttf`，但都是 Windows 自带、不能随程序分发，用户电脑上也不一定有；Mac 没有。
- KaTeX 0.19.0：MIT，字体仓库 katex-fonts 也是 MIT；运行时只依赖 `commander`（命令行用，浏览器包不需要）。能在 Chromium 里把 LaTeX 排成 HTML，Remotion 和现有无头 Chromium 预览都能用。
- MathJax：Apache-2.0，比 KaTeX 大、慢，留作备选。
- pylatexenc 2.11：MIT，无依赖，能把 LaTeX 转成 Unicode 文字（用于文字导出）。
- unicodeit 0.7.5：PyPI 写 MIT，但 GitHub 仓库另附 LPPL-1.3c，适用范围不清楚，**不选**。
- ziamath 0.13：MIT，纯 Python 把 LaTeX 排成 SVG，不用装 TeX；依赖 ziafont、latex2mathml，需要一款数学字体（如 STIX Two Math，SIL OFL，待核对随附方式）。是第二套排版引擎，只在 Chromium 实时出图太慢时才考虑。

## Decisions

- **D1（建议，待 ADR 确认）只用一套排版引擎：KaTeX 跑在 Chromium 里**。Remotion 导出和现有的无头 Chromium 实时预览共用同一份 KaTeX 与字体，三条画面路径才能看起来一样；不在 Python 里再接 ziamath 或 matplotlib 排第二遍。含公式的字幕像现在的高级字幕一样从 ASS 路线拿掉，改走网页/高保真路线。
- **D2（建议）写法用 `$…$`，`\$` 表示美元符号**。与 LaTeX、Markdown、多数笔记软件一致，用户不用学新语法；不支持 `\(…\)`、`$$…$$`，以免和普通文字冲突。
- **D3（建议）文字导出用 pylatexenc 转 Unicode**；分数写成 `a⁄b`（必要时加括号），转不了的命令保留原文。2026-10-16 试转后细化（见 Progress）：只用 pylatexenc 的解析器与符号表，上下标、分数、二项式等由我们在语法树上转换；它和我们都不认识的命令，整个公式保留原文。已写进 [ADR 0124](../../adr/0124-math-formulas-in-captions.md) 决定 5。
- **D4（2026-10-16 你已决定）开关放在工程里：每个工程单独开、默认关闭，在 `.2byteproj` 加一个可选字段。** 当时的另两个选项（应用设置里的全局开关；不设开关、按 `$…$` 内容猜）不采用。
  - 具体位置：`render_settings["math_formulas"] = {"enabled": true}`，没有这个键就是关闭。核对代码（`projects/studio_project.py`）后定的：`SubtitleProject.from_dict` 只读认识的顶层键，**新加顶层字段会被旧版本在下次保存时丢掉**；`StudioCue(**item)` 遇到不认识的键会直接报错，**所以绝不能往每条字幕上加字段**；`render_settings` 是原样深拷贝的自由字典（`_mapping`），旧版本读进来再保存会原样保留，重新识别时也沿用原工程的 `render_settings`。所以不用改 `PROJECT_SCHEMA_VERSION`，旧版本打开时看到 `$…$` 原文，存回去开关还在。
  - 用字典而不是 `true`，以后要加选项（例如文字导出的写法）不必再动格式。
  - 开关在工作台里切换要能撤销、标记工程已修改，并让画面缓存失效（缓存键要包含这个设置）。

## 阶段 1A（2026-10-16 晚，你决定先做）：转成 Unicode 文字这一级

**目标**：工程开关打开后，字幕里的 `$…$` 在工作台预览、压制成片、单帧导出、SRT/TXT/JSON/剪映文稿/分轨/双语导出里都显示成 Unicode 写法（`∫₀¹ x² dx = 1/3`）；文稿（`cue.text`）不变；开关关闭时一切和现在一样。KaTeX 叠排以后再说。

**做法（决定）**：
- 开关存 `studio_state["math_formulas"] = {"enabled": true, "version": 1}`。这里改了 D4 原定的 `render_settings`：标点样式就存在 `studio_state`，工作台预览用的 ASS 编译数据（`compile_ass_revision`）只带 `studio_state`、不带 `render_settings`；`studio_state` 同样是原样往返的自由字典，旧版本读进来再保存也保留。ADR 0124 决定 2 同步改。
- 转换挂在标点样式那一层（`subtitle_rules/punctuation_style.py` 的 `style_text`、`style_cues`、`style_cues_for_state`、`style_translations`）：先做标点（公式片段受保护，不删里面的逗号句点），再转公式。预览（ASS、Qt、网页主题）、压制、所有字幕导出本来都经过这一层，所以一处接上、处处一致。
- 新模块 `subtitle_rules/math_text.py`（不碰 Qt），从原型整理而来；公式内部的空格用不换行空格（U+00A0），断行规则改为不在 U+00A0 处断开，避免公式被拆到两行。
- 工作台「标点」菜单里加一个可勾选项「数学公式：$…$ 显示为数学符号」，切换是一步可撤销的操作。
- pylatexenc 2.11 加进 `requirements-main.txt` 与 `dependencies.lock.json`，装进 `.venv-main`。

**验收**：
1. 开关关闭：相关测试全过，导出与现在逐字节相同（新测试对照）。
2. 开关打开：ASS 预览与压制、SRT、TXT、JSON（`text` 为转换后，`original_text` 仍是 `$…$` 原文）、双语译文都转换；转不了的公式保留原文。
3. 切换一步撤销；保存再打开开关仍在。
4. “不加标点 / 添加标点”不破坏公式。
5. 新文字有英日韩繁中。
6. 真实窗口：打开工程、勾选、预览与导出看得到转换结果。

**不在 1A**：AI 校对、术语库校对、本机 MCP 编辑对公式的保护；按公式实际宽度计算长度上限；KaTeX 叠排。

**1A 进度（2026-10-16 晚）**：
- [x] pylatexenc 2.11 进 `requirements-main.txt`，已装进 `.venv-main`（离线装核对过的 wheel）
- [x] `subtitle_rules/math_text.py`、标点样式那一层接上、ASS 预览编译、JSON/双语导出、本机 MCP 的 `display_text`
- [x] 「标点」菜单开关（一步撤销）、功能搜索条目、英日韩繁中文字
- [x] 断行不在不换行空格处断开；导出快照与播放缓存只套一次样式
- [x] `tests/test_math_formulas.py` 44 项；相关 75 个测试文件 A/B 对照无新增失败
- [x] 真实窗口 9 项检查；生产压制路径出片抽帧
- [x] 打包进日常（你 2026-10-16 晚决定：只加这一轮；`daily-20261016-math-unicode`，见 Progress）：基底是现日常 = 0.7.4 发布载荷（`tmp/release-074/build-r2/source`，平铺目录）；本轮代码在 `claude/math-unicode-20261016`（`d610e0c1..3d56aad9`），逐文件改回平铺路径后用 `git merge-file` 只带入本轮改动，翻译只加本轮 8 条；暂存目录打包，打包模块与现日常比只许差本轮模块与 pylatexenc；真实窗口用 `--exe` 跑 `math-formulas` 场景与空白工程检查；你关掉兔白后换入，留回退
- [ ] 第三方声明随下次打包补

## 阶段 1B（2026-10-16 深夜，你要求）：AI 功能保护公式 + 术语库“给 AI 的说明”

**你说的**：“AI 校对和术语库校对也添加一下吧，可以给它额外的规则，或者干脆让用户可以自己决定一部分术语库的提示词并提前写好，这样 AI 才更清楚怎么应用。”

**做法（决定）**：
- **公式在 AI 面前换成占位符**（工程开了数学公式时）：每段 `$…$` 换成 `⟦F1⟧`、`⟦F2⟧`……再送给 AI，回来再换回原公式；占位符被删、重复或改动的那一条，不采用 AI 的修改。`⟦⟧` 不在 `clean_subtitle_text` 会删的符号里，校对引擎的整理步骤删不掉它。只有这一批真有占位符时，提示词末尾才多一条“⟦F1⟧ 等是数学公式，必须原样保留”，其余时候提示词与现在完全相同（不改 `POLISH_PROMPT_VERSION`，已有缓存与测试不受影响）。
  - AI 校对（词库校对工作区、查找替换「按当前词库生成 AI 校对预览」、完成页重试，共用 `studio_glossary_service.preview_glossary_correction`）：占位符进出；落在公式里的疑似词不再列为待确认。
  - AI 清理（`studio_text_tools.request_text_cleanup`）：同上，整句建议换不回来就丢弃。
  - AI 断句（`sentence_refine`）：模型只回切点位置，切点落在公式中间的动作丢弃（该条保持原样）。
  - 字幕翻译（`subtitle_translation`）：发给 AI 的原文换成占位符，译文换回原公式；换不回来记为问题，走原有的重试。
  - 本机 MCP：外部 AI 程序直接读写原文，是你明确让它改的，不做占位符。
- **术语库“给 AI 的说明”**：每个术语库可以写一段说明（最多 1000 字），存进 `learned_game_terms.json` 该库条目的 `ai_note`（新增可选字段，不改 `schema`）；内置词库第一次写说明时建一个只有名称与说明的用户条目。快照里放在 `profile_json` 的 `_ai_note`（和 `_content_domain` 同一位置），不改快照的字段约定；没写说明的词库，快照哈希与现在相同。AI 校对的系统提示词在有说明时附上“用户给术语库写的说明”，并写明它是你本人的指引、不能推翻“只做最小修改、按 Schema 返回”等规则。识别时的 AI 校对也用同一份快照，所以同样会带上。
- **术语库页**：标题行多一个「给 AI 的说明」按钮，打开一个内嵌编辑框，可以选范例（数学科普、游戏实况）再改；按钮上标出是否已写。

**打包进日常**（你 2026-10-16 深夜决定：只加这一轮）：基底是现日常 `daily-20261016-math-unicode`（`tmp/daily-20261016-math-unicode/build-r1/source`），本轮代码 `claude/math-ai-notes-20261016`（`3578a194..1ceaf782`）。`1ceaf782` 是打包前补的一处：真实窗口检查原先借用 ai-actions-no-key 检查模块的“只许本机连接”防护，那一轮没进日常，改为 `math_ai_audit` 自带。配方 `tmp/daily-20261016-math-ai/stage_math_ai_daily.py`。

**验收**：
1. 开关关闭或字幕里没有公式时，发给 AI 的内容与现在逐字相同。
2. 有公式时，四条 AI 路线发出的文字里没有 `$…$`、只有占位符；AI 原样返回占位符时修改被采用、公式原样回来；AI 弄坏占位符时那一条不被修改。
3. 术语库说明：保存、重开、改名后都在；只在写了说明时进入提示词；内置词库也能写。
4. 新文字有英日韩繁中；相关测试与对照副本比没有新增失败；真实窗口里写说明、AI 校对（本机替身服务）保留公式。

## Blockers

- 引入 KaTeX（随安装包分发）与 pylatexenc 需你同意；之后要补第三方声明与分发材料。
- 回复 issue #4 需你同意后才发。

## Tasks

**阶段 0：验证与决定（先做，不进产品）**
- [ ] 0.1 在 `tmp/` 里把 KaTeX 接进 Remotion 的 `TrustedSubtitle` 与现有无头 Chromium 预览页（字体内嵌为 data URI，符合 CSP），用 issue 的例子出图；量一条字幕的实时出图耗时与内存。
- [ ] 0.2 核对描边（`OutsideStrokeText`）、阴影、逐字效果套在 KaTeX 输出上的样子；核对 KaTeX 字体与思源黑体混排的基线和字号。
- [x] 0.3 写 ADR：[0124](../../adr/0124-math-formulas-in-captions.md)，状态“提议”；排版引擎（决定 3）等 0.1/0.2 出图验证后改为“采用”。
- [x] 0.4 “普通字幕里的反斜杠在 ASS 路线显示错”已重现并记进 `KNOWN_ISSUES.md`（2026-10-16 一节）；是否单独修还没决定（会改 `test_studio_project.py` 锁住的行为）。
- [x] 0.5 pylatexenc 试转（见 Progress）。

**阶段 1：文字层（还不画公式）**
- [ ] 1.1 新增纯函数模块（放 `subtitle_rules/`）：找出 `$…$` 片段、处理 `\$`、检查括号配对；不碰 Qt。
- [ ] 1.2 受保护片段：`clean_subtitle_text`、`punctuation_style.style_cues`、术语库/AI 校对（占位符进出）、本机 MCP 编辑。
- [ ] 1.3 断行与长度：公式作整体、按实际宽度计；剃刀切分、AI 重新断句、逐字效果、质检认得公式边界。
- [ ] 1.4 文字导出：SRT/TXT/剪映文稿/分轨/双语用 Unicode 写法，JSON 保留原文。
- [ ] 1.5 开关：`render_settings["math_formulas"]` 的读写函数（缺省为关闭）；工作台里切换走撤销、标记已修改、让缓存失效；测试旧版本格式往返（读进来再保存仍保留该键）。编辑框里的公式高亮与写错提示。

**阶段 2：画面**
- [ ] 2.1 `renderer/` 加 KaTeX，`TrustedSubtitle`、`VisualDesignGraphSubtitle`、`WebThemeSubtitle` 渲染公式片段（KaTeX `trust: false`，不允许链接与外部资源）。
- [ ] 2.2 实时预览：含公式的字幕走网页像素缓存与 `overlay-add`；从 ASS 里拿掉。
- [ ] 2.3 压制导出与单帧导出：`split_renderer_cues` 把含公式字幕分到高保真路线。
- [ ] 2.4 像素一致性测试：同一字幕在实时预览、高保真预览、导出帧之间比对。

**阶段 3：输入方便**
- [ ] 3.1 工作台「插入公式」：常用模板（分数、上下标、根号、积分、求和、希腊字母）与即时小预览。

**阶段 4（可选，默认关闭）：口述数学**
- [ ] 4.1 “数学内容”模式下让 AI 整理把“x 的平方”等写成 `$x^2$`；与 `number_fidelity.py` 的数字规则协调；提示词版本进缓存键。

**阶段 5：打包与许可**
- [ ] 5.1 KaTeX 与字体随 `renderer/` 打包、离线可用；pylatexenc 进 `requirements-main.txt` 与 `dependencies.lock.json`；冻结程序与 Mac 构建核对。
- [ ] 5.2 `THIRD_PARTY_NOTICES.md`、`licenses/`、`licenses/DISTRIBUTION-STATUS.md`。
- [ ] 5.3 新界面文字英日韩繁中；架构文档、当前状态、近期变化。

## Progress

- 2026-10-17 01:16：**阶段 1B 进日常 `daily-20261016-math-ai`**（只加这一轮，基底 `daily-20261016-math-unicode`）。11 个改动文件里 8 个日常版与本轮基底一致；术语库页、AI 校对服务、`polishing.py` 的日常版与基底不同（共享工作区里别的未进日常的改动），三方合并只带入本轮改动；`studio_acceptance_audit.py` 直接在日常版上加场景；382 处导入都能解析。103 个相关测试文件：暂存源码与未改日常副本比没有新增失败（唯一差别是 `test_no_cuda_cloud_asr` 一项上传超时测试只在未改那边失败）。打包模块与现日常比只差本轮 11 个，另多 `math_ai_audit`。打包程序真实窗口：math-ai 12 项、数学公式 9 项、空白工程 36 项全过；你 01:11 关闭兔白后 01:16 换入（EXE `f14b3011…`，18,431 个文件 0 个不一致），换入后在 `dist` 上三项再跑全过。上一版留在 `releases/local-daily-20261016-math-ai/previous-daily`。
- 2026-10-16 深夜：**阶段 1B 做进程序（共享工作区源码，未打包）**。AI 校对、AI 清理、字幕翻译在公式开关打开时只发占位符，AI 断句不切公式；术语库页「给 AI 的说明」可写、可选范例、AI 校对时带上（识别时的 AI 校对也带上）。
  - KaTeX：你同时要求开始做，但这次对话里写 KaTeX 出图脚本时曾被自动安全审核中断，系统要求不能再写同样的内容，所以这次对话里没做，仍是待办。
  - 测试：新增 `tests/test_math_ai_protection.py` 12 项（占位符进出与弄坏时拒收、整理文字后占位符仍在、提示词只在需要时多出公式规则与用户说明、快照只在写了说明的库变化、说明的保存清空与内置词库、AI 校对/AI 清理/AI 断句/字幕翻译各路线）。改动涉及的 103 个测试文件与“共享工作区减去本阶段”的对照副本比较：第一次多出 1 项失败（`test_studio_glossary_candidate_spans` 里坏掉的疑似词位置是字符串时，新加的“落在公式里就跳过”判断会报错），已改为只在有公式且位置是整数时判断，复测该文件 13 项通过。修好后 103 个文件整批重跑再比：只剩 `test_glossary_draft_diagnostics.py::test_pending_quick_input_commits_even_alias_editor_had_focus` 一项不同（4 个进程并行时的输入焦点测试），单独在两边各跑 3 次、整个文件跑 2 次都通过，判为并行负载下的偶发，不是本阶段造成。
  - 发现：先导入 `text_rules` 再导入 `subtitle_core` 时，`polishing` 的 `from subtitle_core import *` 拿到的是没初始化完的名字（缺 `clean_subtitle_text`）；程序本身总是先导入 `subtitle_core`，不受影响，新测试文件在最上面先导入它。
  - 真实窗口（`scripts/verify_math_ai_headed.py`，私有桌面、隔离数据、本机替身 AI，结果 `tmp/math-1b/headed-r3/`）：12 项全过——术语库页按钮、插入数学范例、保存后按钮显示“（已写）”、重开仍在；查找替换「按当前词库生成 AI 校对预览」与「AI 清理」、字幕翻译都发出请求；替身记录的三类请求里字幕只有 `⟦F1⟧`、没有 `$…$`，系统提示词带公式规则；AI 校对的系统提示词带“用户的词库说明”与刚写的说明；工程里的 LaTeX 原文没变；只有本机连接。第二次运行时一项误报：检查把系统提示词里你写的说明（范例里的 `$\frac{1}{2}$`）也算进“公式外泄”，改为只查字幕所在的用户消息后第三次全过。
- 2026-10-16 晚（续）：**进日常 `daily-20261016-math-unicode`（只加本轮）**。配方 `tmp/daily-20261016-math-unicode/stage_math_unicode_daily.py`（stage / port / check / freeze），基底 `tmp/release-074/build-r2/source`（现日常 = 0.7.4 发布载荷，EXE `a2208bbd…`）。11 个改动文件里 10 个日常版与本轮基底一字不差，`git merge-file` 只带入本轮改动；`studio_acceptance_audit.py` 场景名单顺序不同而冲突，改为在日常版上直接加这一个场景。脚本补了 `from ..package import module` 的反向映射；改过的文件 296 处导入都能在暂存源码里解析。75 个相关测试文件：暂存与未改日常副本失败名称完全相同（0.7.4 原有 36 项），新测试 44 项通过。打包模块与现日常比只差本轮 10 个，另多 `math_text`、`math_formulas_audit` 与 pylatexenc 9 个。打包程序真实窗口：数学公式 9 项、空白工程 36 项全过。候选 EXE `aad8a503…`；**21:23 换入**（你关掉兔白 5 分钟后，18,429 个文件 0 个不一致），换入后在 `dist` 上空白工程 36 项、数学公式 9 项再跑全过；上一版留在 `releases/local-daily-20261016-math-unicode/previous-daily`（[说明](../../../releases/local-daily-20261016-math-unicode/README.zh-CN.md)，换入记录 `daily-swap.json`）。pylatexenc 许可原文尚未放进程序的 `licenses/`。
- 2026-10-16 晚：**阶段 1A（转成 Unicode 文字）做进程序（共享工作区源码，未打包）**。
  - 开关位置从 D4 的 `render_settings` 改为 `studio_state["math_formulas"]`（理由见上方 1A“做法”，ADR 0124 决定 2 已同步）。
  - 实现中发现：**导出快照会被套两次样式**（`export_project_snapshot` 先套一次，`compile_ass(snapshot)` 又套一次；预览播放缓存同理）。标点样式套两次结果不变，所以以前没事；公式转完后没有 `$` 可认，第二次“不加标点”会删掉公式里的逗号，成片和预览就不一样。改为给这两种快照加 `_cues_display_styled` 标记，之后的样式调用跳过它们的字幕（译文本来就在后一步处理，不受影响）。`test_burn_in_ass_matches_the_preview_with_no_punctuation` 锁住。
  - 转换器第一次写时，逐字符位置对照把整段转换后的公式当成“一个字符”计数，后面的字位置全错（影响 JSON 导出的字级时间对照）；已修，测试检查每个保留字符的位置。
  - 测试：`tests/test_math_formulas.py` 44 项通过（转换 19 例、转不了 4 例、`$` 规则 7 例、断行、三种标点模式、开关关闭时导出逐字节相同、开关打开时 SRT/TXT/JSON/ASS/分轨/双语、压制快照与预览一致、撤销与保存、菜单）。改动涉及的 75 个测试文件逐个跑，19 个有失败；在“共享工作区减去本轮改动”的对照副本里跑同样 19 个文件，**失败的测试名称完全相同**，没有本轮新增的失败。`test_package_layout`、`i18n_locales.py check` 通过，`missing` 为空。
  - 真实窗口（`scripts/verify_math_formulas_headed.py`，私有桌面、隔离数据、合成 12 秒视频，结果 `tmp/math-1a/headed-r2/`）：9 项全过——默认关闭、菜单里有可勾选项、勾选是一步撤销、预览画面显示 `∫₀¹ x² dx = 1/3`、文稿不变、撤销回到原文、SRT 导出、JSON 保留原文、保存后开关仍在。这个工程的字幕走 Qt 叠加层（不经 ASS），截图里可见下标 `₀` 由 Windows 的后备字体画出，比正文小、位置偏低。
  - 生产压制路径（`tmp/math-1a/render_check.py`，按「压制成片」对话框的组法：`write_export_ass` + 快照数据交给 `run_render_job`，libx264）出片 12 秒，抽帧四条字幕都显示转换后的公式，`$5` 保持原样（`tmp/math-1a/render-r1/burned-sheet.png`）。
  - 还没做：打包进日常；第三方声明（pylatexenc，MIT）随下次打包按惯例补进 `THIRD_PARTY_NOTICES.md` 与 `licenses/`；Mac 上的后备字体效果；AI 校对与术语库校对对公式的保护；按宽度计长度。
- 2026-10-16 傍晚：你问“现在能在软件里实现了吗”，并要我多做实验。做了“转成 Unicode 文字”这一级的完整试验（全部在 `tmp/math-spike-20261016/`，没改产品代码）：
  - **转换器原型** `scripts/unicode_math.py`（只用 pylatexenc 的解析器和符号表，结构自己转）：53 个常见公式里 50 个转成可读文字，例如 `\int_0^1 x^2\,dx = \frac{1}{3}` → `∫₀¹ x² dx = 1/3`、`\frac{\sqrt{3}}{4}a^2` → `(√3/4)a²`、`a \equiv b \pmod{n}` → `a ≡ b (mod n)`、`60^\circ` → `60°`、`\log_2 3` → `log₂ 3`、`x \in \mathbb{R}` → `x ∈ ℝ`；另 3 个（矩阵、拼错的 `\fracc`、写一半的 `x^`）按规则整段保留原文。`\$5` 显示为 `$5`，单个 `$` 原样。结果 `results/unicode-cases.json`。
  - **字体覆盖**（`results/glyph-coverage.json`，用产品的 `font_metadata.has_character`）：转换结果用到 46 个非中文符号，随附的思源黑体缺 14 个——下标数字 `₀₁₂`、`₊ₙᵢ`、上标 `⁰ⁿ`、`ℝ`、`ℒ`、`∛`、`ϵ` 和组合用的向量箭头、尖帽；Windows 自带的 Cambria Math 全有（不能随程序分发，Mac 没有），Segoe UI Symbol 只缺 2 个。
  - **真实画面**：把转好的 6 句字幕交给产品的 ASS 编译器，用随附 ffmpeg 压制（导出路线，`results/ass-unicode/sheet.png`），再用随附 mpv 按工作台预览的参数画同一份字幕（预览路线，`results/ass-unicode/mpv/`）。思源黑体缺的字两边都**自动改用 Windows 系统字体画出来，没有方框**；预览与导出两张逐像素相同，第三张只在改用系统字体的几个字上差 1–2 像素。可见问题：改用的字体粗细、大小和思源黑体不完全一样（`∫₀`、`√3` 的间距与上方小横线）。
  - **结论**：这一级不需要 KaTeX，现在的画面路线就能显示，SRT、剪映文稿等文字导出也同样适用；缺点是分数只能写成 `1/3`、求和写成 `∑(n = 1…∞)`，不能上下叠排；Mac 与没有这些系统字体的电脑要随附一款数学字体（SIL OFL 的 Noto Sans Math 或 STIX Two Math，待试）才能保证一样。真正上下叠排的公式仍要 KaTeX（阶段 0.1/0.2 未做）。
  - 建议把实现分两步：先做“Unicode 文字”一级（阶段 1 的文字层＋转换器，所有输出都有效），再做 KaTeX 排版。
- 2026-10-16 下午：阶段 0 续做（你说“继续做还没做的”）。
  - **pylatexenc 试转**（`tmp/math-spike-20261016/scripts/try_pylatexenc.py`，结果 `results/pylatexenc.json`，12 个例子）：希腊字母、关系符号、积分号转得好（`\alpha \neq \beta` → `α≠β`）；但上下标原样留着（`x^2` → `x^2`），`\binom{n}{k}` 变成 `nk`，`\bmod` 被丢掉，拼错的 `\fracc{a}{b}` 悄悄变成 `ab`，空格不稳定（`x ≤ε`、`sinx`），分数后接内容有歧义（`√(3)/4a^2`）。先用正则做上下标会弄坏 `\sum_{n=1}`（变成 `₌₁^(∞)`），所以上下标必须在语法树上做。`try_unknown_macros.py` 证实它的解析器能列出自己不认识的命令（`fracc`、`binom`、`bmod`、`operatorname`），可据此整段保留原文。结论写进 D3 与 ADR 0124 决定 5。
  - **ASS 反斜杠问题重现**（`scripts/repro_ass_backslash.py`，产品 `compile_ass` + 随附 ffmpeg/libass + `assets/fonts`，截图 `results/ass-backslash/`）：`\alpha` 显示成 `\\alpha`，`\neq`、`\nu` 断行，`\hat` 插空格，`C:\new\data` 断行并出现 `\\`，`{a}` 变全角。比计划原先写的更广：不只 `\n`、`\h` 开头的命令，任何反斜杠都会多显示一个。已记进 `KNOWN_ISSUES.md`。
  - 写了 [ADR 0124](../../adr/0124-math-formulas-in-captions.md)（提议）。
  - **仍没做**：0.1/0.2 的 KaTeX 出图验证（预览服务与 Remotion 两条路线的截图对比、耗时、描边/阴影/渐变效果）。这一步写验证脚本时，这次对话被自动安全审核中断，没能完成，所以 ADR 决定 3 仍是“待验证”。
- 2026-10-16 中午：你同意引入 KaTeX 与 pylatexenc，开始阶段 0。已做：
  - 下载并核对：`katex-0.19.0.tgz`（registry.npmjs.org，1,499,743 字节，sha512 与登记值一致）、`pylatexenc-2.11-py2.py3-none-any.whl`（PyPI，137,533 字节，sha256 一致），放在 `tmp/math-spike-20261016/vendor/`，未装进任何程序环境。KaTeX 的 20 个 woff2 字体合计约 1.2 MB。
  - 读了实时预览服务：`renderer/service.mjs` 用一个常驻无头 Chromium 页面出图（`live_set` 写入 HTML，`live_pause`/`live_frame` 截图），Python 端是 `rendering/renderer_service.py` 的 `RendererService.live_set/live_pause`。页面只允许 `data:font/woff2;base64,` 等内嵌字体（`resource-boundary.mjs` 的 `resourceAllowed`），所以 KaTeX 的 CSS 必须把字体改成内嵌；`SourceHanSansSC-Medium.woff2` 有 11.8 MB，每次 `live_set` 都内嵌一份会很重，验证时要量。
  - 新风险：`TrustedSubtitle.tsx` 的渐变填充用 `background-clip: text`，只对文字字形生效；KaTeX 的分数线是边框、根号是 SVG，渐变填充时可能看不见。阶段 0 要专门看这一项。
  - 你朋友打包的「2ByteASR-知识库」（`D:\Pixcall2\Pixcall\2ByteASR-知识库.zip`，解压在 `tmp/kb-20261016/`）没有数学公式内容，是 0.7.1 平铺目录时的架构笔记；其中“导出文件存在且可解析、文字与工程一致”的验收要点可用于阶段 2 的检查。它提到的 `scripts/dev_harness.py` 不在本仓库。
  - **还没做**：KaTeX 出图验证脚本没写成，没有截图、耗时或像素比对结果；pylatexenc 转换效果、ADR 与 `KNOWN_ISSUES.md` 条目都还没做。
- 2026-10-16：你决定开关放在工程里、每个工程单独开、默认关闭（D4）。核对工程读写代码后定为 `render_settings["math_formulas"]`（理由见 D4）。仍待你同意的：引入 KaTeX 与 pylatexenc、回复 issue #4。
- 2026-10-16：读 issue #4 与回复；盘点字幕文字到画面/导出的全部路径并核对关键代码行（见 Findings）；查候选组件许可；写成本计划。没有写产品代码，没有回复 issue。
