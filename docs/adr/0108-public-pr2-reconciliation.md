# 0108 公开主线 PR #2 与开发线合流：采用字体同步与压缩包忽略，审计模块留在程序包内

日期：2026-10-13　状态：采用

## 背景

公开主线 `main` 在 10 月 12 日合并了外部贡献 PR #2（作者 CODE-A-DUCK，提交 `d79df69c`，合并 `a48f89de`），包含四件事：

1. 把约 4100 行硬编码的界面翻译字典外置为 `twobyteasr/locales/catalog.json`，`i18n_catalog.py` 只留加载器。
2. 把 135 个界面回归审计模块从 `twobyteasr/` 移到 `tests/legacy_audits/`。
3. 不再把 `licenses/source-materials/` 下的第三方 GPL 源码压缩包放进 Git，并加忽略规则。
4. 删除 `renderer/public/fonts/` 下与 `assets/fonts/` 重复的字体，改由 `populate-fonts.mjs` 和渲染服务启动时同步。

开发线（0.7.0）与之分叉：第 1 件在 10 月 12 日的性能审计轮已用另一种方式完成；第 2 件移走的模块里，开发线仍在使用的有 128 个。

## 决定

- **采用第 3、4 件**：`.gitignore` 加入三条压缩包规则（本机文件保留，Setup 照旧随附，公开源码改由发布附件提供）；`renderer/populate-fonts.mjs`、`npm run preflight`、`renderer/public/fonts/.gitignore` 原样采用。渲染服务启动时的字体同步改为**只在字体缺失或大小不同时复制**：安装版和已签名的 macOS `.app` 本来就带着字体，每次启动重写约 30 MB 既浪费，也会改动签名过的包；只读安装时复制失败也不影响渲染。
- **第 1 件以开发线为准**：开发线的 `twobyteasr/locales/en.json`、`ja.json`（每种语言一个文件，由 `scripts/i18n_locales.py` 维护，键、值、顺序与旧表相同）已经取代旧字典与 `catalog.json`，不再引入第二套。
- **第 2 件不采用**：这些模块是打包版程序内验收场景（`TWOBYTEASR_ACCEPTANCE_SCENARIO`，由 `studio_acceptance_audit` 按名称导入）、`quick_start.py` 的几个命令行入口和 `scripts/verify_*_headed.py` 的依赖；移到 `tests/` 后冻结程序里没有它们，公开主线上这些入口已经无法导入。真正无人引用的旧模块已在性能审计轮删除（PR 移动的 135 个里有 7 个开发线已删）。

## 影响

- 下一次用 `release_public_tree.py` 以 `origin/main` 为父生成公开提交时，`tests/legacy_audits/` 与 `catalog.json` 会被移除，审计模块回到 `twobyteasr/`，翻译变为开发线的格式；字体同步与忽略规则保留。发布说明应向贡献者说明原因。
- 若以后要把审计代码移出产品包，需要先给冻结程序提供独立的审计包与导入路径，再移动，并保持验收场景可用。
