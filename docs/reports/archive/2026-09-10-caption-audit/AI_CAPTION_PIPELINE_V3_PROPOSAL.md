# AI 字幕设计 V3 方案（未实施）

本方案依据同目录机制审计与用户正负参考。只提出后续设计机制，不修改生产、不生成主题、不构建。整体任务下一轮优先事项仍是Stage 9断句链路；以下“首个切片”仅指**主题分支获得实施授权之后**的第一项工作。

## 目标与保留边界

目标是让用户已表达的视觉偏好进入每一轮设计，使渐变、层次、局部框、材质、角色识别和真实构图成为可检查合同；保留现有paused GSAP、确定性seek、placement外层、本地字体及Remotion最终合成。不得通过限制美术自由度来换技术通过。

不把VisualDesignGraph和WebTheme路线强行合并，不先改用户工程／settings／Recognition schema。V3先作为创作期独立版本化DesignSpec，经编译输出现有可导入WebTheme v1，旧CSS主题只读兼容。

## 1. 用户偏好参考层

创建持久但可由用户修订的`PreferenceDelta`，每次brief、候选、英雄帧、修订和验收都引用同一版本与hash。

| 字段 | 本次初值／责任 |
| --- | --- |
| positive_references | Balatro CRT Mult：局部牌体、红蓝金层级、材质、文字与主题装置组成完整轮廓；记录具体优点，不把已有遮字等缺点一并继承 |
| negative_references | 雪坡探看：单浅色字＋单黑边、孤立细雪沿、不明角落白形、解释依赖brief |
| required_preferences | 可见但克制渐变，协调多层描边，局部承载框，材质深度，角色和文字整体构图 |
| rejected_patterns | 纯白字黑边当成完成品，角落抽象吉祥物，空泛留白，同一执行者自生成自验收 |
| user_priority | 可读性与主题识别是硬门；精细程度以实际1920×1080和常用预览尺寸判断 |
| provenance | 用户原始评价、来源、采集时间、reference_hash、谁作了摘要；助手新增解释独立列suggested而非写成用户原话 |

每次模型输入必须包含差异和例外：`canvas_transparent=true`允许局部不透明承载框；“不普通黑条”不等于无框；“性能balanced”不等于删除渐变／描边。偏好更新使旧候选失效须显式展示原因，不偷偷改旧已选稿。

## 2. DesignSpec成为可编译视觉合同

建议新创作格式`2byte.caption-design v3`。模型返回纯数据，不回显base64字体、GSAP、任意JavaScript、开放路径或复杂角色SVG。未认识的字段必须拒绝并给出schema错误，不能像当前appearance一样静默丢掉。

| 一等字段 | 语义与验证 |
| --- | --- |
| canvas_transparent | 只约束全画布；根表面必须透明 |
| local_backplate | required/optional/forbidden；required必须有真实承载层及与文字的关系 |
| text_fill_layers | solid/linear/radial/material等有序层；gradient含停点、方向、混合方式、作用对象；不能只在notes描述 |
| outline_layers | 颜色、宽度、内/外位置、顺序；优先借用VisualDesignGraph现有多层经验，新增内描边需单独验证浏览器一致性 |
| shadow_layers | 有序接触阴影、投影与高光；按尺寸预算，不用“任何阴影禁止”规则 |
| material_stack | 纹理、哑光、高光、边缘磨损、深浅关系；可复用本地已审组件，效果须绑定部件 |
| palette_roles | 每个色值的职责、消费者ID、预期视觉权重；代码出现不等于消费，需实际像素／可见层检查 |
| motif_assets | asset_id、角色身份、方向、轮廓、锚点；角色不接受临时SVG假冒 |
| asset_source | 授权素材库／用户自有／已验收生成资产，以及许可证、hash、取得方式 |
| asset_min_display_size | 角色含眼鼻镜片的最小播放像素与最小预览像素；实际小于阈值拒收或换纯字体方案 |
| composition_silhouette | 主次轮廓、占用区、组件相对位置；比较三方向结构，而不是字符串是否不同 |
| semantic_integration | 物件与文字／板体的接触点、遮挡顺序、承重或连接关系；“熊扣住字脊”须能从画面识别 |
| motion_beats | Build/Breathe/Resolve主题动作目标；编译为MotionSpec，一条paused timeline |
| density_level | 稀疏／中等／丰富＋可见预算；不能用物件数量或无限循环数量冒充设计 |
| safe_area | 主体安全区、禁占区域、基准viewport、扩展到长短句的规则；与用户placement作用域分开 |

AssetManifest记录binary hash、尺寸、alpha、许可、角色盲测版本和锚点。MotionSpec继续使用现有有限track结构；颜色／材质是静态设计数据，动作编译不应把它们压成基础appearance。

## 3. 本地注入与真实资产

字体、GSAP、共享clock/motion已经本地拥有，继续由版本锁定的AssetResolver注入。模型只请求已知font_id、component_id、asset_id；resolver输出内容hash、真实来源和编译消费清单，不允许模型提供任意URL或本机绝对路径。

角色优先次序：用户已有授权透明素材 → 已通过实际尺寸验收的资产库 → 经授权调用图像模型生成并验收的PNG/WebP。北极熊、滑雪镜等主角色不得再用复杂手写SVG、CSS几何、emoji或未知白块占位。图像生成是单独阶段，完成并获得视觉认可后才能进入字幕设计；本轮不调用。

若角色资产不合格，状态是`asset_missing`，提供明确“纯字体主题”方向供选择，不能擅自用抽象符号继续。普通装饰如冰沿、牌框、刻度可用经过验收的本地参数化组件，关键身份资产不可借此规避。

安全实现须注意当前WebTheme白名单不支持img，CSS禁止外部/data URL。后续应让模型只输出asset slot，由可信resolver在sanitize之后插入受控本地资产；不要简单全局放开img/src/url。导入时验证hash、尺寸、格式、路径归属，避免外部加载与路径穿越。允许的扩展在独立作者格式完成，不悄悄改变现有工程格式。

## 4. 静态设计先行与选择身份

流程：用户要求＋PreferenceDelta → 三份不同DESIGN → 三张实际静态英雄帧 → 用户选择冻结hero hash → MotionSpec → 技术QA与独立审美QA → 用户确认可应用。

三张英雄帧必须在构图轮廓、局部板形、层级、角色相对位置上真实不同。只有颜色或名称不同不能放行。候选全部被拒绝时，回到候选阶段；助手可提出新方向，但不能将第四稿自行标为用户选定并推进。

选择记录建议独立为`SelectionEvent`：`concept_id/hero_hash/preference_version/actor_kind/actor_id/input_origin/time/evidence_id`。actor_kind至少有user、astra、automation、unknown；默认unknown，不能因为收到Qt accepted信号就认定真人。工具触发的点击属于automation；用户对方向的文字确认可以由助手引用明确原话生成已确认事件。区分“助手建议”“自动预选”“用户已选”，不将候选第一项临时默认值写进selected字段。

任何之后改动轮廓、主要角色、渐变或局部板体都使hero批准失效，重新呈现给用户；纯动作编排仍应保持已选静态hero的可比截图与hash链。

## 5. 审美fail-closed，技术独立

三条状态并列保存：`technical_qa`、`aesthetic_qa`、`user_acceptance`。技术passed不能提升另外两条；unknown/未执行不是pass。无vision能力应显示`aesthetic_not_reviewed`并保留可预览草稿，而非标为视觉可交付。

以下各门必须独立通过，禁止平均分：

1. 要求底板而实际没有、要求渐变但实际纯色、要求多层彩色边而只有黑边：直接失败。
2. 角色盲测先不展示brief，问“是什么动物、戴了什么、主视觉是什么”。无法识别北极熊和滑雪镜失败；回答不能以类名或说明书代替像素证据。
3. 角色／装饰在接触关系上像后贴图案，或实际尺寸低于asset_min_display_size：失败。
4. palette角色无真实可见消费、最主要层级和比例不成立：失败。对1–2px缝线不能声称形成金色层级。
5. 同游戏／亮／暗背景对比测量未执行或覆盖为0：失败。当前HyperFrames指针命中漏检需有适配检查；完整ratio与描边边界应分别验证。
6. 文字、主角、局部板越安全区、长句遮挡内容或临时字体回退改变版式：失败。
7. 与已认可正参考相比明显完成度下降：失败，保留对照证据与用户评价。

技术QA单独检查schema、安全、字体加载、资产hash、DOM选择器、共享seek、短cue≥65%阅读、结束清空、placement保存重开、HTML／LIVE／导出图形一致。MAE和bbox仅放这里。审美评审与生成者至少使用独立上下文，主角色盲测不得带生成者解释；用户验收始终另列。

## 6. 主题分支第一个垂直切片

**先迁移Balatro的视觉丰富度到新版GSAP，不先再做一只熊。** 这是验证新机制能保留美术，而不是强制所有主题套Balatro外观。

范围：保留红蓝金层级、局部牌体、文字填充／边缘、CRT材质、筹码与MULT等语义装置；纠正原参考实物中已知遮字，不复用CSS infinite、setInterval、旧WAAPI scrub或旧placement。静态hero先与原参考同句、同背景、同1920×1080、同安全区并排审阅。通过后用一条paused GSAP设计有限入场、静读、退场；最后做Studio位置／HTML／3秒导出一致性。

不改既有Balatro原件、不影响用户工程。新增内部fixture和作者spec，并编译兼容WebTheme v1。若静态完成度丢失即停在该层，不通过添加动画掩盖。

第二个主题切片才是北极熊：先验收真实透明角色和护目镜，再设计克制冰白—冰蓝填充、霜白／冰蓝／深蓝灰多层边、贴字局部雪板，共同形成轮廓；动作服务滑入、刹停、积雪、离场。没有角色资产不继续此步。

## 7. 最小实现地图、风险与回滚

以下仅是实施建议，未创建生产文件。

| 文件／函数边界 | 最小改动 | 风险 | 回滚 |
| --- | --- | --- | --- |
| 新`caption_design_spec.py`／validate_design_spec | 新创作合同、PreferenceDelta引用、未知字段拒绝、消费清单 | 与既有WebTheme误耦合 | 作为独立模块；停V3入口，旧主题继续可读 |
| 新`caption_asset_resolver.py` | 白名单font/component/asset id→本地字节与hash | 安全、许可、角色尺寸、中文回退 | 关V3资产入口；保留旧内置字体机制 |
| `theme_art_direction_v2.py` prompt常量；`web_theme_compiler.py:compile_theme` | 接新版合同、输入快照、fail-closed独立状态 | 把一次所有功能同时改掉 | 新workflow分支；先让单fixture贯穿，再接用户生成 |
| `studio_theme_draft.py:select_concept/_concepts_ready`；concept dialog | SelectionEvent、全拒绝回候选、三状态显示 | 自动UI点击被误标真人 | 默认unknown；旧草稿显示“身份未记录”，不补造 |
| `web_theme.py:theme_archive_html`／新可信编译函数 | 编译丰富spec、受控资产slot、保留v1消费 | CSS多层文字重复、资产范围泄漏 | 原导出函数保持旧输入分支；V3产物可丢弃重编 |
| `web_theme_fonts.py:offline_font_css` 与档案writer | Studio共享字体、携目录档案去重；单HTML模式显式保留 | 子集缺字、离线失效 | 退回现有完整字体嵌入，不删旧档案 |
| theme视觉检查／HyperFrames适配 | checked>0硬门、指针命中漏检适配、参考A/B证据 | 对描边文字用普通填充ratio误判 | 分离coverage与ratio；保留原日志并显示未测 |
| `theme_motion.py`、`webThemeMotion.js`、`WebThemeSubtitle.tsx` | 首切片尽量原样复用，必要时只增加已验证track能力 | 第二权威时钟、seek偏差 | 不碰旧兼容路径；回到现有MotionSpec能力 |

## 8. 短验收矩阵

| 层 | 验收 | 限时／停止条件 |
| --- | --- | --- |
| 合同 | 1个丰富正fixture，缺gradient／asset／palette consumer／unknown字段的明确拒绝 | 单元秒级；不新增镜像实现的空测试 |
| 静态 | 同背景同句1920全帧＋1:1裁切；梯度、层边、局部板、材质、遮挡逐项 | 先看图；失败停此层 |
| 资产 | 实际尺寸无标签角色盲测；许可与hash；长句不会把角色挤出画布 | 缺资产则asset_missing |
| 对比 | 亮／暗／游戏各有效文字覆盖>0；记录ratio方法与描边影响 | 零覆盖必须失败 |
| 选择 | 未选择／全拒绝不可开始动作；astra/automation不能标user | UI一次短流程，不长测 |
| 动作 | 0／100／320／1500／2850／3000ms＋逆向seek；300ms短cue阅读、硬清场 | 单个3秒主题 |
| 消费者 | HTML/LIVE/Remotion同背景同帧；一次保存重开与位置拖动；3秒静音导出 | 技术结果与审美分开 |
| 回归 | 现有主题导入、原参考只读、普通字幕与旧CSS主题仍可用 | 不构建EXE，除非后续单独授权 |

完成定义：静态审美和资产门先成立，技术一致性随后通过，用户确认单独留证；缺任一项不报告主题完成。整体工作中先解决Stage 9可靠性问题，V3不作为本轮审计后的自动续作。

IMPLEMENTATION NOT STARTED — WAITING FOR USER REVIEW
