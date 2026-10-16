# 2026-10-16 社区 PR #5：封面图片边框吸附

## 一句话

外部贡献者 Ee1ex 提交的 [PR #5](https://github.com/NOTBAD314/2ByteASR/pull/5) 给封面编辑器加了「边框吸附」开关：开启后，单张图片拖到画布边附近会自动贴齐，按住 Alt 或拖远即可脱离。本轮判断它能否用于当前程序，能用就合并进公开 `main`，并移植到按功能分子套件后的共享工作区。

## Goal

- 核对 PR 代码、测试与当前程序是否相容，给出能否合并的结论与理由。
- 能用：在 GitHub 合并 PR；同时把同一功能移植进共享工作区（`twobyteasr/cover/`），补齐英日韩翻译，让下一次发布不会把它倒回去。

## Non-goals

- 不改封面文件格式（`.2bytecover`）、设置 schema 或撤销模型。
- 不扩大吸附范围（文字、多选、画布中线、图层间对齐都不做）。
- 不修 main 上 CI 早已存在的环境失败（缺 `jsonschema` 等），只记录。

## Acceptance criteria

1. PR 在 `origin/main`（0.7.3）合并后的新测试通过，原有封面测试不新增失败（与未合并的 main 逐项对照）。
2. 共享工作区的移植版：新测试、封面相关测试、`test_package_layout.py` 通过；`scripts/i18n_locales.py missing` 不再列出本功能的字符串。
3. 真实窗口（非 offscreen）看得到按钮，开关文字与吸附辅助线正常显示。
4. PR 已合并；文档、当前状态与近期变化已更新。

## Current state（2026-10-16）

- PR 基于 `37eced50`（0.7.2 文档提交，平铺目录），GitHub 显示可合并、无冲突。
- PR 的 CI 失败与它无关：main 自 10-14 起所有 CI 都在收集测试阶段失败（缺 `jsonschema`、缺 `scripts/prepare_optional_models.py` 等），PR #3 也在同样状态下合并。
- 共享工作区的 `cover/cover_canvas.py` 与 main 的 `cover_canvas.py` 内容相同；`cover/cover_editor.py` 只差导入路径，移植几乎是原样搬入。

## Tasks

- [x] 读 PR 说明与全部改动
- [x] main + PR 合并后在隔离环境跑测试，并与未合并的 main 对照
- [x] 移植到共享工作区：`cover/cover_snap/` 子套件、导入路径、翻译
- [x] 共享工作区测试 + 真实窗口截图
- [x] GitHub 合并 PR
- [x] 更新架构文档、当前状态、近期变化；本计划归档

## Findings

- 代码集中、可拆除：宿主两个文件只多 23 行接入点，几何计算与 Qt 适配放在独立包里；吸附只在单张未锁定图片的拖动手势中生效，键盘微调、数值输入、撤销重做、导出都不受影响。
- 封面图层没有旋转/翻转，按图片外框计算吸附是正确的。
- 需要补的地方都在我们这边：
  - 新目录结构下不能再放 `twobyteasr/cover_snap/`（`test_package_layout.py` 只允许已知功能子套件），移到 `twobyteasr/cover/cover_snap/`。
  - 按钮与提示 4 句中文没有英日韩翻译；不补的话英文、日文、韩文界面会显示中文。
  - PR 把说明放在 `docs/cover-edge-snap.md`；共享工作区按写作约定把实现说明并入 `docs/architecture/studio.md` 的封面段落。
- main 上的 `SHA256SUMS.txt` 停在 0.5.0（README 等早已对不上），合并不会造成新的不一致。
- 封面编辑器右下「等比开关控制缩放 · 滚轮查看」在 1500 宽窗口里被挤成两行。拿掉吸附模块的同一窗口也一样，是原有排版，不是本 PR 造成；本轮不改。
- `test_i18n_round.py::test_no_cjk_left_in_english_translations` 在加翻译前后都失败（其他英文词条还有中文，如“MCP 导出”），与本轮无关。

## Decisions

- 合并方式沿用 PR #3 的先例：GitHub 普通合并提交，保留贡献者原提交。
- 保留 PR 的「可选模块」写法（模块缺失时回到原拖动），只把模块名判断改为按 `__package__` 推算，搬目录后不必再改。
- **下一次发布要注意**：main 现在有 PR 的平铺版本（`twobyteasr/cover_snap/`、改过的 `cover_canvas.py`/`cover_editor.py`、2 个测试、预览脚本、`docs/cover-edge-snap.md`），日常程序与 `tmp/release-073/build-r1/source` 快照都还没有。若下次发布仍从平铺快照制作，发布前按“`git diff --name-only v0.7.3 origin/main` 的每个文件都要保留 main 的内容”检查，否则发布提交会把它倒回去；若改从共享工作区（分功能目录）发布，则用本轮移植版，并删掉 main 上平铺的 `twobyteasr/cover_snap/`。

## Blockers

无。

## Progress

- 2026-10-16：移植进共享工作区。改动：新增 `twobyteasr/cover/cover_snap/`（`__init__`、`geometry`、`qt`，`qt.py` 的导入改为 `from ...i18n`）；`cover/cover_canvas.py` 取 PR 版本（原文件与 main 相同）；`cover/cover_editor.py` 加 7 行接入，模块名按 `__package__` 判断；测试与 `scripts/preview_cover_snap.py` 用 `module_moves.py rewrite` 改成新路径；英日韩各加 3 条翻译（`i18n_locales.py add`）；繁中用 OpenCC 生成后只保留新增 3 条，其余被改回的手调值（“回傳”“依確認”等）与别人新增的代码字面量全部还原。PR 自带的 `docs/cover-edge-snap.md` 不搬，内容并入 `docs/architecture/studio.md`。
- 2026-10-16：共享工作区逐文件测试：新测试 18/18、`test_package_layout` 8/8、封面 9 个测试文件全过（这里有本机工具，main 检查目录里那 3 项也通过）；`i18n_locales.py check` ok、`missing` 为空。
- 2026-10-16：真实窗口（私有桌面、隔离数据、175% 缩放）：开关默认“关闭”，开启后把 700×590 图片拖到离右下边 4 像素处，拖动中即贴齐到 (1220, 490)、两条辅助线出现；放开后位置不变、辅助线消失、撤销记录 1 步；英日韩繁简五种界面按钮与提示文字正确、没被截断。截图在 `tmp/pr5-check/visual/c5a8a034/`。
- 2026-10-16 11:42：GitHub 合并 PR #5（合并提交 `42b38ef8`）。main 的 CI 仍会因原有环境问题失败。
- 2026-10-16：PR 审读完毕；main + PR 隔离运行：新测试 18/18、`test_cover_editor` 9/9 通过；封面 11 个测试文件中失败 3 项（`test_cover_edit_performance` 1 项、`test_cover_transform_psd` 2 项），未合并的 main 同样失败（检查目录缺 ffmpeg 等本机工具），不是 PR 造成。
