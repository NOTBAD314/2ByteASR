# AI 字幕设计机制审计

审计日期：2026-09-10。代码快照：`4bb4f37d7e8f2c8e6765b4541371303d8b489ad1`。本报告只审计已有输入、代码、模型原回复及现成主题，不生成主题、不改生产实现、不打包。本次只读解析脚本和结果为 [audit_theme_evidence.py](../../../../tmp/caption-audit-20260910/audit_theme_evidence.py)、[theme-evidence.json](../../../../tmp/caption-audit-20260910/theme-evidence.json)。初始 git 仅有既存未跟踪 `dist-prev-8f242df-prebuild/`，未处理它。

## 结论

“雪坡探看”的单色填充、单层深色字缘、细雪沿和简化熊图形，已经存在于 Grok 最后一份原始回复中。对同一份 raw 执行当前 `WebThemeDocument.from_dict()`，再与 runtime JSON、最终 HTML 数据岛逐字段对比，`stageHtml/stageCss/cueHtml/cueCss/appearance/palette/motionSpec/concept/notes` 九项全部语义相等。没有证据显示最终丰富视觉被 sanitizer、编译器或运行时剥掉。本案首先是上游设计决策收窄，以及视觉验收错误放行。

还发现一条必须分开的事实：本次实物样例通过临时脚本直接调用 Provider，再解析和渲染，**没有贯穿生产 `compile_theme()` 全流程**。将最后原始 theme 只读送入现有 `code_gate(..., design_version=2)`，会因 CONCEPT 没标实现 `.class` 被拒。已有渲染一致性证据成立，但不能拿它证明生产生成门已通过。

17,346,107 字节 HTML 中，17,244,400 字节是本地嵌入字体的 base64，占 99.4137%。Grok 最后一份回复仅 5,493 字节。字体和 GSAP 已由本地注入，不是模型返回了 17 MB 代码。

真人对主题的否决是本次审美结果。旧助手检查和技术绿灯不能覆盖它。视觉对照见 [VISUAL_AUDIT.md](VISUAL_AUDIT.md) 与该目录 contact sheets；Balatro 的视觉层级可作正参考，但原档案自己的遮字与字体回退也必须保留为缺点。

## 1. 样本身份与证据范围

| 项目 | 已验证内容 |
| --- | --- |
| 失败稿 | `C:/Users/12/Desktop/2ByteASR/tmp/progressive-v2-theme/delivery/雪坡探看.2byte-theme/theme.html`；HTML title 为“雪坡探看 · 2ByteASR 字幕特效档案”；示例正文“啊感觉他就是你看”；17,346,107 B；SHA256 `58085138d44257b37277e8947a8b8c80432275ac605663de6bfc8a8e417f9aad` |
| 正参考 | `C:/Users/12/Desktop/Balatro_CRT_Mult.2byte-theme/theme.html`；title 为“Balatro CRT Mult · 2ByteASR 字幕特效档案”；28,550 B；SHA256 `e3cb14308948bba1629ab213a5b99d8077d77e1e10a44b093418754e1b77f84f` |
| 模型原始资料 | `tmp/progressive-v2-theme/design-request.json`、`hero-request.json`、`hero-revision-*-request.json` 及各 `grok-*/response.txt`；首轮图片失败有 `failure.json`、原 Provider 流 |
| 已有技术资料 | `motion-runtime/snow-slope-look-final/result.json`、`actual-video-comparison.json`、`delivery-manifest.json`、`hyperframes-final/check.json` |
| 审美记录 | `final-proof/visual-review.json` 明确 reviewer=Astra、user_approved=false；不是用户选择或用户验收记录 |

缺失边界：没有在本证据目录找到逐字完整的最初人类对话记录；`design-request.json` 是助手整理后的模型请求，不能冒称未转换的用户原话。现有样例也没有完整生产 `compile_theme` trace、真实用户选择事件或 `user_selected/astra_selected/automation_selected` 字段。下文只对已保存链路归因，不从最终 HTML 反推不存在的中间记录。

## 2. 两条链路必须分开

### 当前生产链

以下路径均相对仓库根，行号对应本报告代码快照。

| 层与责任 | 文件／函数／行 | 输入 → 输出；审计结论 |
| --- | --- | --- |
| 请求入口 | `twobyteasr/studio_ai.py:2346`、`web_theme_compiler.py:116` `compile_theme` | 工程 cue、instruction、scope、冻结配置 → 分阶段请求；新请求被切到 concepts_only |
| 输入 brief | `web_theme_compiler.py:240–248`；`theme_art_direction_v2.py:47–51` `ART_DIRECTION_SYSTEM` | 原 instruction + text + fonts + viewport + safe_area → 17字段 brief；无 PreferenceDelta，未带本次正负参考体系 |
| 三方向 | `web_theme_compiler.py:258–268`；`theme_art_direction_v2.py:53–56,100–129` | brief → 三概念与 design；只验证字段存在、颜色数及字符串不同，不能保证实际构图不同 |
| DESIGN/静态英雄帧 | `web_theme_compiler.py:277–294`；`theme_art_direction_v2.py:58–66` | DESIGN先保存 → 模型返回 hero_theme → `WebThemeDocument`校验；此步不跑完整生成 `code_gate` |
| 静态预览／选择 | `studio_theme_draft.py:132–177` `_render_concepts/_concepts_ready`；`:125–130` `select_concept` | 真1920×1080 PNG → 对话框选ID → 续写动作；只记录selected_concept_id，没有选择主体身份 |
| 动作请求 | `web_theme_compiler.py:298–309`；`theme_art_direction_v2.py:68–97` `V2_CODE_SYSTEM` | 所选hero + brief + text + duration → 原始主题和MotionSpec；未选择会拒绝继续 |
| raw追踪 | `web_theme_compiler.py:181–236` `call` | provider.complete → raw/partial文本、hash、阶段时长落trace；完整prompt仅存在该次调用参数，不等于每份trace都有全部入参快照 |
| parser／schema | `web_theme_compiler.py:30–36,95–114`；`web_theme.py:601–695` | JSON/分节 → WebThemeDocument；结构HTML/CSS与appearance规范化、MotionSpec校验；无VisualDesignGraph转换 |
| sanitizer／生成门 | `web_theme.py:96–218,462–500` | 标签属性白名单／外链拒绝／CONCEPT类名存在检查；V2跳过旧物件数、底板透明度与渐变门，没有新增同等视觉硬门 |
| 编译／字体 | `web_theme.py:1343–1445` `theme_archive_html`；`web_theme_fonts.py:6–22` | 安全theme → 本地字体、GSAP、共享clock/motion、placement与正文注入 → HTML |
| Studio/LIVE | `live_web_preview.py:309–340` `configure` | theme → 同一个theme_archive_html(auto_replay=False) → RendererService真帧；不是把Web图形重新编译成普通Qt文字 |
| Remotion | `renderer/src/components/WebThemeSubtitle.tsx:99–118,307–327` | 同cueHTML/CSS、本地字体、MotionSpec → frame时间seek；CSS scope前缀处理，不负责艺术设计 |
| 共享时间 | `renderer/src/webThemeMotion.js:10–72` | tracks → 单paused timeline；build≤20%、resolve≤15%、结尾硬清除；只动画允许属性，不把正文颜色压平 |
| 视觉门 | `web_theme_compiler.py:311–359`；`theme_art_direction_v2.py:7–12,25–34` | 有图像能力才调用**当前同模型**逐项review；无vision时可继续返回技术可用结果，视觉未审并非阻断状态 |

`VisualDesignGraph` 是项目另一条设计／渲染路线，并未出现在此 Web 主题生成链上。不能把两个结构契约拼成一条不存在的转换过程。

### “雪坡探看”实物生成链

1. `tmp/progressive-v2-theme/design-request.json` → `request_design.py:10–29`：助手构造prompt，直接选择Grok 4.6并调用`provider.complete`；未调用`compile_theme`。
2. `grok-design/response.txt` → 三份DESIGN → `hero-request.json` → `grok-heroes/response.txt`。
3. `render_heroes.py:12–25`：直接强制stage为空、palette数组转字典、bold=false，再`WebThemeDocument.from_dict`、`theme_archive_html`和渲染；未调用`validate_generated_theme`。
4. 三份英雄帧被助手拒收后，`revise_hero_request.py:4–19` **直接写出“雪坡探看”新DESIGN和实现prompt**。第四方向是助手指定，脚本执行属于automation。没有用户UI选择证据。
5. 图片修订请求失败后切到文本反馈请求；r1-text → r2 → Grok MotionSpec → r3完整theme。最终 `grok-hero-revision-3/response.txt` 与runtime/final HTML内容一致。
6. 当前生产code_gate回放失败：`WebThemeValidationError: CONCEPT 必须给每个点名物件标注实现它的类名`。结论是“样例绕过生成门”，并非“安全sanitizer破坏视觉”。

Fallback另有边界：生产`compile_theme`失败时保存checkpoint并抛错（`web_theme_compiler.py:368–376`），不自动替换成别的主题；`studio_theme_draft.py:179–188`的本地模板是单独显式动作，标`output_source=local_template`。`WebThemeDocument.native_mirror_style`（`web_theme.py:699–728`）仅为旧/原生镜像派生有限外观。本例raw、运行时theme、HTML一致且已渲染真Web，没有模型失败后被本地模板换成白字的证据。

## 3. 九个问题逐项答复

### Q1：丰富度在哪一层丢失？

**已证实：上游设计／prompt收窄；最终转换未丢。** 初始design请求已有“不堆厚描边阴影发光”；hero请求要求“一层恰当深色字缘”“不叠厚影外发光”。第四稿本地DESIGN进一步定为“象牙白、1.4px石墨细轮廓、不加字外投影”，雪面是“窄而不规则的薄切面”。第三次修订仍明确“仅用一层”“不叠软阴影/发光”，并保留三段细雪沿。模型按这组具体约束返回单色单边。

最终代码事实：cueCss 989字符，正文`color:#F2EDE4`，一条`-webkit-text-stroke`，无gradient、text-shadow、box-shadow；cueHtml 1,857字符、13条SVG path，未放局部承载底板。熊的SVG有鼻、镜片、阴面、掌部路径，但“存在路径”不等于实际播放尺寸可识别。视觉失败详见独立对照。

9项raw→sanitize→runtime→HTML完全相等，排除本样本在这些层被删掉丰富效果的说法。对最初用户原话→助手brief是否误压缩，因原话链不完整，只能指出已有助手prompt与本次明确偏好相反，不能虚构具体丢失时间点。

### Q2：透明／字幕范围／性能为何变成无底板和无材质？

**代码没有这个必然映射，存在prompt层过度减法。** `canvas transparent`描述整个画布；局部底板可处于cueHtml内，两者兼容。`stageHtml`空是为了所有内容随cue收场，不能解释成“禁止局部板”。`subtitle scope`限制范围，也不等于取消局部材质。`performance`只在旧方向评分中偏向low（`web_theme_compiler.py:76–88`），新有design方向已移除分数；滤镜/阴影超过12处只产生warning（`:110–111`），不删除。

实物prompt中的“字占至少80%视觉重量”“1.4px细轮廓”“不加投影”“雪沿缩成2–4px三段”是足以解释稀薄结果的具体决策。不能说是低性能自动降级，因为没有该样例触发降级的证据。

### Q3：契约是否只能表达color/strokeColor？

**Web appearance窄，整个系统并不窄。** `web_theme.py:519–575`支持font、单色、两层描边数值和字距；V2_HERO示例甚至只列一层描边。没有一等字段表达填充层、渐变停点、阴影层、底板、材质、角色资产、识别尺寸和语义连接。未知appearance字段不会进入clean结果，因此若未来直接加设计层字段，会被丢弃，必须正式版本化契约。

但现有cueCss原样保留合法CSS，SVG白名单含gradient、pattern、filter等（`web_theme.py:55–89,202–218`）。另一路 `VisualDesignGraph.TextLayer`（`visual_design_graph.py:125–225`）已支持2–8停点渐变、最多4条外描边和shadow/glow，`PanelLayer:265–293`支持承载板。它仍不完整支持任意内外层、完整材质栈和资产身份，但“项目完全不能表达渐变多边框”是不实结论。

### Q4：stage为什么空？palette未消费为什么通过？

**stage为空是明确契约和脚本行为**：`V2_CODE_SYSTEM:87`要求所有层在cue；`WebThemeDocument.validate:632–633`对有MotionSpec且非空stageHtml拒收；实物`render_heroes.py:14`也显式清空。这不阻止cue局部底板。

**palette门只查十六进制格式及primary/text非空，不查消费**（`web_theme.py:503–515`）。但本次失败稿五个palette键对应的色值都在cueHTML/CSS中出现：primary/text各4次、secondary4次、background7次、accent1次。金色accent仅用于三个约2px短缝线；“代码出现了颜色”和“形成可见配色层级”差别很大。`background`这个命名在此只是深色轮廓，不能据键名推断有背景板。不能把本例归类为色值完全未消费；确切缺失的是**语义角色、实际可见面积和层级验证**。

### Q5：第四稿由谁选择？

**实证支持astra_selected，不支持user_selected。** `revise_hero_request.py`写死新DESIGN；请求写“采用下面新DESIGN”；active plan记录“三案Astra全部拒收→改雪坡探看”。缺真实用户选择事件。可如实记录`decision_actor=astra`、`execution_actor=automation`、`user_approved=false`，不能倒填user_selected。

当前生产UI也只有ID：`select_concept`不接收actor；对话框accepted和任何自动调用都可触发相同路径。另`choose_concept`对新design返回第一项，`compile_theme:269`把该临时ID写trace，虽然`:271`将concepts_only给UI的selected清空。trace容易把暂存首项误读成真实选择，未来须独立保存candidate_default和selection_event。

### Q6：“截图定向”是否真的给Grok看图？

第一修订请求实际有3个image_url；初次失败记录category=cancelled。retry原流 `grok-hero-revision-1-retry/.../492382ac4c93499b8f1e0922304179d3.jsonl:141–148`证明模型调用image_edit被拒，随后max_turns结束，无成功静态主题回复。不能用“发送图片”证明模型成功读图。

r1-text、r2、r3请求各为0个image_url，内容明确由Astra描述真实截图缺陷。故准确名称是**“Astra看图后，Grok按文字缺陷修订”**。已有active plan其实承认“未冒称Grok读图成功”；若其他交接简称为截图定向，须补上读图主体，不应升级成Grok图像复核完成。未取得可验证的Grok原生读图成功证据。

### Q7：contrast checked=0为什么通过？

**已证实是零覆盖被当作无错误，且本例有可复现跳过机制。** `hyperframes-final/check.json`为enabled=true、ok=true、checked=0、passed=0，说明没有执行有效文字对比度测量。仅凭ok不能算对比通过。

本机HyperFrames 0.8.20 `C:/Users/12/AppData/Roaming/npm/node_modules/hyperframes/dist/commands/contrast-audit.browser.js:115,129–132,209` 用elementFromPoint判定clip-path文字是否被裁掉。现有theme `.wt-cue{pointer-events:none}`使其子字无法命中，尽管稳定帧可见，审计却跳过。

独立Chrome只读渲染临时副本已复现：[visual/contrast-probe.json](../../../../tmp/caption-audit-20260910/visual/contrast-probe.json)。1500ms八个wt-w都pointerEvents=none，探点命中wt-stage，原装`__contrastAuditPrepare()`候选0；仅在临时DOM把八字pointerEvents改auto，候选变8并命中自身；随后恢复none。证明的是**检测覆盖缺陷**，本轮没有把完整contrast ratio测量伪装为通过。

### Q8：技术指标为什么不能替代审美？

MAE、bbox、六帧／90帧相同，回答“多个消费者是否显示同一结果”；不能回答“层级、角色、材质、构图是否成立”。现有active plan和`visual-review.json`已明确user_approved=false，不能无据指控它们记录为用户认可。但助手把bear_contact、static_hero、distinct_silhouette等标true，实际与用户判断相反，说明**自生成自审查和以文字隐喻解释画面失败**，再多技术一致性也不会修复。

生产`can_review=false`可继续完成，十项check也只要求boolean与六字以上evidence，没有可观测的角色盲测、palette消费、多背景覆盖门。技术、审美、用户选择必须有三个独立状态，任一未查不能输出“可交付视觉通过”。

### Q9：17 MB和小型spec的可行性

| 来源 | 精确字节 |
| --- | ---: |
| 最终HTML | 17,346,107 |
| 得意黑WOFF2原字体／base64 | 1,150,924 ／ 1,534,568 |
| 思源黑体完整WOFF2原字体／base64 | 11,782,372 ／ 15,709,832 |
| 两字体base64合计 | 17,244,400（99.4137%） |
| 去掉两字体base64后的HTML全部内容 | 101,707 |
| 本地GSAP源码／共享Motion源码／Clock源码 | 72,927 ／ 4,727 ／ 4,568 |
| Grok最终raw回复 | 5,493 |

本地注入运行时和字体已经存在，V3应保留并完善为版本化resolver。真正需要替换的是模型自由写cueHTML/CSS及难审的手绘角色路径，改成小型DesignSpec＋AssetManifest＋MotionSpec，编译出旧WebTheme兼容产物。主要体积优化来自字体缓存／档案资产去重，而非只缩小模型spec。

动态任意中文不能仅按演示八字子集化：后续换字会丢字。Studio共享完整字体缓存；可携资产目录档案存一次字体；单HTML离线分享若坚持完全自包含仍需携必要完整字体，或明确只适用于锁定正文的子集版本。不能以删除中文回退来冒称优化完成。

## 4. 故障归属与证据缺口

| 判定 | 内容 |
| --- | --- |
| 已证实 | raw本来就是单色单边；9字段后续无丢失；样例绕过完整生成门；第四稿Astra指定；成功修订为文字反馈；contrast零覆盖机制；99.4%体积来自本地字体 |
| 已证实机制缺口 | 无PreferenceDelta／选择actor；palette仅格式检查；角色资产／最小尺寸缺字段；无vision不会阻断；V2取消旧底板门未建立对应丰富度硬门 |
| 仅可推断 | 初始用户偏好如何被助手摘要误压缩；除现有单样本外其他主题是否发生sanitizer丢字段；此前所有自动选择是否都被记为用户选择 |
| 明确不成立的归因 | “Grok返回17MB字体”“GSAP只能做纯白字”“stage为空代表不允许任何底板”“本例所有palette色值均未消费”“技术一致性就是审美通过” |

## 5. 后续方向

完整重构建议见 [AI_CAPTION_PIPELINE_V3_PROPOSAL.md](AI_CAPTION_PIPELINE_V3_PROPOSAL.md)。主题分支建议先验证Balatro视觉丰富度在共享GSAP runtime中可保留，再进入新角色主题。**本轮整体下一步应优先独立完成Stage 9断句路由修复与短验收；V3仅是待用户审阅的后续主题方案。**

IMPLEMENTATION NOT STARTED — WAITING FOR USER REVIEW
