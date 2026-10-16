# 0124 字幕里的数学公式：`$…$` 写法、开关存在工程里、只用一套 KaTeX 排版、含公式的字幕不走 ASS

日期：2026-10-16　状态：提议（写法、开关位置、引入 KaTeX 与 pylatexenc 已由用户同意；决定 3 的排版引擎要等阶段 0 出图验证后改为“采用”）

## 背景

- GitHub [issue #4](https://github.com/NOTBAD314/2ByteASR/issues/4)（2026-10-14）：给数学科普视频做字幕，要排好版的公式（分数、上下标、根号、积分号），不要 `x^2`、`sqrt(x)` 这种 ASCII 写法。
- 字幕现在只有纯文字。三条画面路线各排各的：普通字幕走 ASS（压制导出用 ffmpeg 的 libass，实时预览用 mpv 的 libass）；静态图形字幕用 Qt 画；高级与网页主题字幕用 Chromium（Remotion 导出、无头 Chromium 实时预览）。没有一条能排二维公式。
- ASS 路线对 `\` 和 `{}` 的处理本身就错（`\neq` 显示成反斜杠加换行，见[已知问题](../KNOWN_ISSUES.md) 2026-10-16 一节）；识别后整理（`text_rules.clean_subtitle_text`）会删掉 `{}`；断行和 16 字上限按字数算。
- 工程读写（`projects/studio_project.py`）：`SubtitleProject.from_dict` 只读认识的顶层键，新顶层字段会被旧版本在下次保存时丢掉；`StudioCue(**item)` 遇到不认识的键直接报错；`render_settings` 是原样深拷贝往返的自由字典，重新识别时也沿用原工程的值。
- 计划与路径盘点：[2026-10-16 字幕里显示数学公式](../exec-plans/active/2026-10-16-subtitle-math-formulas.md)。

## 决定

1. **写法**：字幕文字里 `$…$` 是一段行内公式，`\$` 是美元符号，没闭合的 `$` 原样显示。不支持 `$$…$$`、`\(…\)` 和多行公式。字幕文字仍是纯文本，不另存富文本结构。
2. **开关**（用户 2026-10-16 决定）：每个工程单独开、默认关闭，存为 `render_settings["math_formulas"] = {"enabled": true}`，没有这个键就是关闭。不改 `PROJECT_SCHEMA_VERSION`，不给字幕加字段。开关关闭时，所有画面与导出和现在逐字节相同。
3. **排版只用 KaTeX，在 Chromium 里排**（待验证）：KaTeX 0.19.0（MIT，字体仓库 katex-fonts 也是 MIT）。Remotion 导出和程序已有的无头 Chromium 实时预览共用同一份 KaTeX、CSS 与字体；字体内嵌成 `data:font/woff2;base64,`，符合实时页的 CSP 与 `resource-boundary.mjs`；KaTeX 设 `trust: false`，不允许链接与外部资源。不在 Python 里另接 ziamath 或 matplotlib 排第二遍，否则预览和成片会是两种样子。改为“采用”前要验证：两条 Chromium 路线出图一致；单条字幕实时出图的耗时可以接受；描边、阴影对分数线和根号有效，渐变填充（`background-clip: text` 只作用于字形）下分数线与根号仍可见。若实时出图太慢，另写 ADR 再评估预览用别的引擎。
4. **含公式的字幕整条离开 ASS 路线**：像现在的高级字幕一样，由 `advanced_renderer.split_renderer_cues` 分到高保真路线，实时预览走网页像素缓存，并从 ASS 里拿掉（`ASS_ADVANCED_SUPPRESS` 的做法）。不靠修 ASS 转义来显示公式。
5. **文字导出转成 Unicode**：SRT、TXT、剪映文稿、主播分轨、双语导出写 `α≠β`、`∫₀¹ x² dx = 1/3` 这样的文字。以 pylatexenc 2.11（MIT，纯 Python）的解析器与符号表为底，上下标、分数、二项式、`\bmod`、`\operatorname` 等由我们在它的语法树上转换；遇到它和我们都不认识的命令（例如拼错的 `\fracc`），这个公式整段保留 `$…$` 原文，不悄悄丢字。JSON 同时保存原文和转换结果。不用 unicodeit（GitHub 仓库另附 LPPL-1.3c，适用范围不清）。
6. **公式是不可拆的整体**：断行、长度上限（按排出来的宽度，不按字数）、剃刀切分、逐字效果、AI 重新断句与质检都不进入公式内部；识别后整理、标点样式、AI 校对与术语库校对把公式当受保护片段，发给 AI 时换成占位符，回来再换回。

## 影响

- 新依赖：`renderer/` 加 katex（解包约 4 MB，其中 woff2 字体约 1.2 MB），随安装包分发；主程序加 pylatexenc（137 KB 的 wheel）。第三方声明、`licenses/` 与分发材料要补；Mac 构建同样要带上。
- 旧版本打开开了公式的工程：看到 `$…$` 原文，存回去开关仍在。
- 含公式的字幕导出走高保真路线，比 ASS 慢；只影响打开开关并确实写了公式的字幕。
- ASS 路线的反斜杠与大括号问题另行处理，不在本 ADR 里修。
