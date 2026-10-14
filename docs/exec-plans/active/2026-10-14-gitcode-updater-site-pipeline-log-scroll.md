# 2026-10-14 GitCode 接入程序内更新、官网、发布脚本；下载窗口日志不再强制滚到底

## Goal

1. **程序内更新**：大陆网络下 GitHub 下载失败（实测 92 秒后断开），第三方备援 ghfast.top 约 2 MB/s、ghproxy.net 约 15 KB/s。GitCode（`Notbad314/2ByteASR`，已有 v0.7.1 全部文件与 v0.7.0/v0.6.5 的组件包）约 14 MB/s。让更新检查与组件下载使用 GitCode，大陆用户不再等 GitHub 超时。
2. **官网**：`/download/windows` 对大陆访客直接给 GitCode 的同版本 Setup；下载区加“国内下载（GitCode）”按钮；可用 `?source=gitcode|github` 指定。
3. **发布脚本**：GitHub 发布后一步同步到 GitCode（推送标签、建发布、上传文件和被新清单引用的旧组件包、标为最新、匿名下载回来核对）。
4. **用户反馈**：下载 MOSS 时日志一直强制滚到底部，无法向上查看。

## Non-goals

- 不改更新清单格式与签名（清单里仍只写 GitHub 地址，GitCode 地址由程序按同一标签/文件名换算）。
- 不改预发布通道（仍只用 GitHub 接口发现，下载可用 GitCode 换算地址）。
- 不发布新版本；官网是否上线需你决定（推送到 GitHub `main` 才会部署）。
- 不动 `reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`。

## Acceptance criteria

- 更新检查：GitHub 与 GitCode 同时取清单，取到的都要过签名；两边都成功时用版本较新的；只有一边成功也能完成。真实大陆线路（GitHub 不通）下检查与组件下载都从 GitCode 完成、校验通过；GitHub 可用时行为不变。
- 组件下载：上次检查由哪个来源先给出清单，就先从哪里下载；失败再换其他来源；每个文件仍按清单 SHA-256 校验。
- 官网：函数测试覆盖大陆访客→GitCode、指定来源、GitCode 没有该版本时回到 GitHub；页面构建与现有测试通过；本地预览截图。
- 发布脚本：`gitcode` 子命令对 v0.7.1 重跑时不重复上传、核对全部通过（幂等）；有测试。
- 日志：用户向上滚动后，新日志不再把视图拉回底部；滚回底部后恢复自动跟随；真实窗口验证。

## Current state（开工前）

- `updater.py`、`release_pipeline.py` 与 v0.7.1 相同；`model_workshop.py` 含本日 PyTorch 进度修订（分支 `fix/runtime-pytorch-progress-20261014`）与主题会话的配色修改（已在其分支提交）。
- 官网下载函数与公开 `main` 相同；另一会话的 Mac 下载入口在未合并分支 `claude/website-macos-download`（`5dceb5c6`），改了同一批文件。
- GitCode：`releases/latest/download/<文件>` 不可用（返回网页），要先用接口 `GET /api/v5/repos/{owner}/{repo}/releases/latest` 取标签；“最新”默认按创建时间，需 `PATCH release_status=latest`。

## Tasks

- [x] M1 下载窗口日志：只在已位于底部时自动跟随；测试 + 真实窗口
- [x] M2 程序内更新：清单双来源并行、签名后取较新者、记住先成功的来源；组件下载按来源排序并换算 GitCode 地址；测试 + 真实大陆线路
- [x] M3 发布脚本 `gitcode` 子命令与 RELEASING.md；测试；对 v0.7.1 幂等重跑
- [x] M4 官网函数与下载按钮；测试；本地预览
- [x] M5 文档、提交
- [x] 官网上线（你同意后连同 Mac 下载入口推送 `main` = `38f5aad7`）
- [ ] 打包进日常 / 下一个安装包：需要你决定

## Findings

- GitCode 不支持 `releases/latest/download/<文件>`；`releases/latest` 接口与 `releases/download/<标签>/<文件>` 可匿名使用。
- 日本出口时 GitCode 也比 GitHub 先给出清单（2.1 秒），所以海外用户多数也会从 GitCode 下载（实测 53 MB/s）；GitHub 仍作备用。
- 旧日志写法每次都把光标移到末尾并 `ensureCursorVisible`，因此每来一行就把视图拉回底部，也会丢掉读者的选区。

## Decisions

- 见[决定 0120](../../adr/0120-gitcode-mirror-for-updates-site-and-releases.md)：清单只写 GitHub 地址，GitCode 按同一标签/文件名换算；两边同时问、签名作准、3 秒内更新的版本优先；下载跟随清单来源。
- 官网改动建在另一会话未合并的 Mac 下载分支之上（同一批文件），两者一起上线。

## Blockers

## Progress

- 2026-10-14 深夜：计划建立。
- 2026-10-14 深夜：M1–M5 完成。
  - 日志：`_read_output` 先记下滚动条位置，在底部才跟随；用独立光标追加，不动读者选区。单元测试 + 私有桌面真实窗口（程序主题与字体）：滚轮向上后再来 100 行，视图仍停在原位（130/266），回到底部后恢复跟随。
  - 更新：`_stable_manifest` 并行问 GitHub 与 GitCode；`download_asset(prefer_gitcode=)`；`UpdateCheck.from_gitcode` / `release_url` / `installer_url`。新增 5 项测试，原有更新测试全部通过。真实网络：大陆线路（GitHub 不通）4.1 秒取得 GitCode 清单，组件包 25.8 MB/s 校验通过；日本出口 2.1 秒、53 MB/s。
  - 发布：`scripts/gitcode_release.py` + `release_pipeline.py gitcode`；5 项测试（首次镜像、重跑不重复上传、未发布或标签不符拒绝、旧组件包识别、令牌不外露）。对 v0.7.1 真实重跑：push “Everything up-to-date”，13 个附件全部跳过，重新标为最新，经大陆线路核对 all_ok。
  - 官网：分支 `claude/website-gitcode-download`（`3bb2df9a`，在 Mac 下载 `5dceb5c6` 之上）；38 项测试通过（新增 4 项），字体子集补“像镜陆”，本地预览截图与手机宽度无横向溢出。
  - 提交：程序与脚本在 `feat/gitcode-mirror-20261014`（`92bf326e`，父为 PyTorch 进度分支 `907aa907`，只含本轮文件；`model_workshop.py` 只多日志一段，不含主题会话的配色改动）；干净检出里相关 8 个测试文件全部通过。未推送。
- 2026-10-14 深夜：按你的指示官网上线。在 `origin/main`（`2cf71a43`，此后 `website/` 没有别的改动）上依次拣选 Mac 下载 `5dceb5c6` → `586f8413`、GitCode `3bb2df9a` → `38f5aad7`；推送前在该树上构建并跑 38 项测试全部通过；`git push origin site-publish-20261014:main`（快进 `2cf71a43..38f5aad7`）。Cloudflare Pages 检查 `completed success`，约 60 秒后线上脚本含 `source=gitcode`。线上核对：海外线路 `/download/windows`、`/download/macos` → GitHub v0.7.1；`?source=gitcode` → GitCode；`/api/release` 含 `macos`；HEAD 同样 302。真实大陆线路（`loc=CN`）：两个地址 → GitCode，跟到底 Setup 1,028,721,578 字节 36 秒；部署后第一分钟 3 次无回应，之后 24/24 正常（带与不带 GitCode 查询的耗时相近，0.7–3.9 秒），静态页面 30/30。
