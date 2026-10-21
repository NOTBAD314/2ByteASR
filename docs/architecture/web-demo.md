# 产品介绍网站

## 先读这段

`website/` 是兔白字幕的纵向产品介绍页，有中文、英文、日文三个版本（2026-10-09 加上英日两版）。2026-10-09 按新版桌面界面整体重做：软件界面用 HTML 复刻，颜色、识别方案和模型目录从桌面源码抽取，示例画面是自有矢量图。网页只在浏览器里演示，不运行模型、不调用在线服务；页面检查不能证明字幕准确率。项目进展看[当前状态](../PROJECT_STATE.md)，本轮做法与证据看[改版计划](../exec-plans/completed/2026-10-09-product-page-redesign.md)与[英日版计划](../exec-plans/completed/2026-10-09-product-page-en-ja.md)。

## 页面由什么组成

这是产品宣传页，不是操作教学。`website/product/page.jsx` 依次组装：首屏（`hero.jsx`：主页窗口 `home-window.jsx` 与字幕工作台窗口 `studio.jsx` 组成一个 3D 组，按鼠标位置写 CSS 变量 `--rx/--ry` 倾斜，不触发 React 重绘）、前后对比（`hero.jsx` 的 `Compare`），然后是五个各讲一件事的能力区块（`features.jsx`）——候选字幕 / 优先审核、AI 词库校对、术语库、字级时间轴 / 分轨、导出字幕与压制成片——最后是免费开源本地运行与模型（`models.jsx` + `plans.jsx`）和下载。候选比较与词库校对是两个独立区块，各用软件里对应的界面。所有区块与首屏同一版心（最宽 1520px）。`chapter.jsx` 的 `Section` 统一为“标题 + 说明在左、3 个要点在右，下面全宽演示”；五个演示都用 `AppFrame design={1280}`、高 700 的同一尺寸，可放大到 1.3 倍。

- `tokens.css`：页面设计令牌（底色、文字、品牌莓果色、区块色、状态色、字体、间距）。不用装饰性渐变、渐变文字和光晕，`tests/product-site.test.mjs` 会检查。
- `kit.jsx` / `kit.css`：桌面界面的复刻组件，颜色全是 `--a-*` 变量（`data.js` 的 `themeStyle()` 可映射五套主题）。`AppFrame` 按设计宽度整体缩放，比例低于阈值时改为重新排版（`is-fluid`）。媒体画面统一用 `SignalArt`“无信号”测试卡占位。
- `icons.jsx`：统一的线性图标。字体由 `scripts/subset-fonts.py` 裁出 “2B Sans” 子集并内嵌。

## 三种语言

语言在构建时确定：`scripts/build-product.mjs` 用 `scripts/lang-plugin.mjs` 为每种语言打一个包（`product.js`、`product-en.js`、`product-ja.js`），产出 `index.html`、`en.html`、`ja.html` 和三个离线单文件，样式共用 `product.css`。页面文案（标题、说明、要点、下载、页脚）在 `product/i18n/copy.{zh,en,ja}.js`，结构一致，用 `rich()` 渲染简单标记。界面复刻与模型目录的文字在代码里写 `t("中文原文")`，以中文为键，与桌面程序的 `twobyteasr/i18n.py` 相同：`scripts/extract_i18n.py` 把页面用到的键在桌面合并词表里查出英日译文，写入 `product/i18n/app-strings.json`；桌面没有的、或因版面和语境需要改写的，写在 `product/i18n/ui.js` 并优先使用。示例字幕和词条也按语言换（`product/i18n/sample.{zh,en,ja}.js`，经 `product/sample.js` 进入各演示）：英日各 26 个字词，分句与时间沿用 `edit-model.js`，切分规则因此三种语言一致；页脚注明软件识别的是中文语音。日文页用访客系统的日文字体，只有拉丁字母、数字与引号来自页面字体（`tokens.css` 的 “2B Latin”）。

## 数据从哪里来

`scripts/extract_catalog.py` 只读桌面源码的 AST（不导入程序），写出 `public/data/catalog.json`：模型目录（`model_workshop.py` 等，当前 18 项）、六种“先选目标”（`recognition_plans.py`）、五套主题与角色色卡（`ui_theme.py`）、2ByteASR 参考指数（`model_benchmarks.py`，场景规则与模型工坊卡片一致）。参考指数在页面上都附“不是识别正确率”。

示例字幕仍用 `edit-model.js` 的 26 个非均匀字词时间；`demo.js` 的 `RECOGNIZED_CUTS` 是演示起点（像识别与 AI 断句的结果），`DEMO_CUTS` 是剃刀演示的目标。`Page` 持有同一份切分状态与审核结果：校对章采用的候选会出现在 Studio 列表和画面里。

## 动效

区块进入视口时淡入上移（`motion.js` 的 `useReveal`）。每个演示是时间驱动的短循环（`useLoop`）：进入画面才播放，鼠标停在上面暂停，点一下交给访客，之后可点“继续自动演示”。不用滚动固定画面，不拦截滚轮。减少动态效果时演示停在完成状态，仍可手动操作。首屏叠层是静止画面，只有轻微 3D 倾斜。

## 构建、检查与交付

`npm run build` 先清空 `product-build/`，再输出三种语言的静态页与内嵌全部资源的单文件页（`portable.html` = `打开产品介绍.html`、`portable-en.html`、`portable-ja.html`）。`npm test` 跑切分规则、目录抽取、三语文案结构与译文覆盖、各语言包只含本语言、字体覆盖（先解码 esbuild 的 `\uXXXX` 转义）、无渐变与离线单文件检查。`npm run verify`（`scripts/verify-product.mjs`）通过系统 Chrome/Edge 的 DevTools 协议，对三种语言各做一遍真实点击与滚动检查，并检查英文页没有未翻译的中文、中文示例字都在字体子集里，不需要 npm 包。`scripts/package-product.py` 打包本轮成品与源码（`deliverables/*-v3-20261009-*.zip`），旧包保留为改前快照。证据在 `website/review-20261009/`。

README 场景入口 `readme.jsx` 已改用新组件，但 `docs/assets/readme/` 的动图没有重新录制。

## 以前的记录（2026-09-30）

以下是旧版连续舞台时期的说明，只用于追溯；其中提到的 `ProductStory`、`storyboard.js`、`story.css`、`interaction.js`、`glossary.jsx`、`clips.jsx`、木刻 / CRT 作品播放等已在 2026-10-09 从页面移除（作品源文件仍在 `public/assets/themes`）。

2026-09-30 产品文档现有中文、英文、日文三套README/演示/指南，媒体共享 `docs/assets/readme`。英日文以 `cb44e9c1` 更新GitHub main。`preview-readme.mjs` 支持 `README_SOURCE`、`README_LANG`、`README_PREVIEW_PREFIX`，`verify-readme.mjs` 共用对应前缀；源码ZIP包含三语文档。图像内的界面仍沿用原中文示例，未创建重复媒体。

2026-09-30 中文产品介绍已以独立文档/图片提交 `d5db5a42` 更新至 GitHub main。固定镜头入口保留单一“示例演示”标识，去除重复页脚；README 首图 PNG、五功能 GIF，总计3.61MiB。首页、演示及指南的相对链接按实际发布树检查，远端对象/下载字节与GitHub渲染HTML通过。网站组件源码及桌面源码仍由本地审核分支保存；本次远端更新只含3份产品文档和16份展示图像。

2026-09-30 README 已拆为独立固定镜头录制入口 `readme.jsx/readme.css`，共用原 SpeakerReadout、RazorDemo、ReviewStrip、ClipAssistant；不改变正式长页。`build-readme-scenes.mjs` 单独构建，`capture-readme-fixed.mjs` 固定1080px/25fps并执行真实点击、状态和scrollY检查。首图PNG；五个功能GIF全局调色板/40ms/不透明差分帧，旧17秒滚动总览撤下。原作品只重采样不改美术。浅深1200/390预览、1045帧解码、四功能顶栏逐帧固定通过；未推送或声称GitHub线上验收。

2026-09-30 本轮只调整 ProductStory 左品牌列的 left/top：1440×900时右移44px、上移28px，按视口插值；flow/手机不采用偏移。现有scroll transform与右主UI尺寸保持原逻辑。根README现在使用 docs/assets/readme 的4张GIF/PNG，capture-readme.mjs真实操作最终网页，encode-readme.py按帧时间戳转换；原木刻/CRT按24fps时钟采样，不改美术。桌面截图来自新冻结EXE，其余均明确交互示例。长视频/安装器/原始帧仅本地交付，README不含JS/iframe/video运行时；本地浅深窄预览不等于远端GitHub验收。
