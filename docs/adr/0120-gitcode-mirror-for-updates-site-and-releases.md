# 0120 GitCode 作为第二个正式发布来源：程序内更新同时问两边，官网按地区选，发布后同步

日期：2026-10-14　状态：采用（程序与发布脚本在源码分支，官网待上线；未打包）

## 背景

- 大陆网络下 GitHub 发布文件下载失败（2026-10-14 真实大陆线路：92 秒后断开，更新清单超时）；程序内更新的第三方备援 ghfast.top 约 2 MB/s、ghproxy.net 约 15 KB/s 且超时。
- 用户建立了 GitCode 仓库 `Notbad314/2ByteASR`，已放 v0.7.1 全部文件和 v0.7.0、v0.6.5 中仍被引用的组件包；大陆线路不登录下载约 14 MB/s，日本出口约 17–53 MB/s。
- GitCode 没有 `releases/latest/download/<文件>`（返回网页），“最新”默认是最后建立的发布；GitCode 服务条款写着未注册访客不能下载（目前实际可以）。

## 决定

1. **更新清单仍只写 GitHub 地址、仍由同一把密钥签名**。GitCode 地址由程序按同一标签与文件名换算（`updater.gitcode_url`），所以镜像只能延迟、不能改变更新。
2. **稳定通道同时问两边**：GitHub 用 `releases/latest/download/2ByteASR-update.json`，GitCode 先用接口 `releases/latest` 取标签再下载同名清单。签名不通过的回答作废；先到的有效回答保留，另一边 3 秒内给出更新的版本就改用它。大陆用户不再等 github.com 超时，镜像滞后也挡不住新版本。预发布通道不变（GitHub 接口发现）。
3. **组件下载跟随清单来源**：清单从 GitCode 来，就先从 GitCode 下载，失败再 GitHub、ghfast、ghproxy；每个文件仍按清单 SHA-256 校验。“打开发布页 / 下载安装包”的链接也跟随来源。
4. **官网**：`/download/windows`、`/download/macos` 对 Cloudflare 判定在中国大陆的访客，若 GitCode 同一标签有同名文件就 302 到 GitCode，否则仍去 GitHub；`?source=gitcode|github` 可指定；下载区有“国内下载（GitCode）”链接。
5. **发布**：GitHub Publish 之后运行 `release_pipeline.py gitcode`：推送公开 `main` 与标签、建同名发布、上传全部附件、补齐清单引用的旧版组件包（从 GitHub 取、按签名清单核对）、`PATCH release_status=latest`、匿名下载核对。令牌只在 `%USERPROFILE%\.config\gitcode\token.txt` 或 `GITCODE_TOKEN`，不进仓库与日志。
6. **GitHub 仍是主来源**：GitCode 将来若要求登录才能下载，程序与官网都会回到 GitHub。

## 影响

- 发布多一步，GitCode 上的文件总量与 GitHub 相同量级（每版 2–3 GB）。
- 已安装的 0.7.1 及以前版本不会用 GitCode（旧更新程序）；从包含本决定的版本起生效。
- 测试：`tests/test_update_components.py`（GitHub 不通、镜像滞后、无效回答、慢来源、下载顺序）、`tests/test_gitcode_release.py`、官网 `tests/site-download.test.mjs`；真实网络检查见[本轮计划](../exec-plans/active/2026-10-14-gitcode-updater-site-pipeline-log-scroll.md)。
