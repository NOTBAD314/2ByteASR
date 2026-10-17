# 2026-10-17 中国大陆下载：GitCode 与 gh-proxy 链接、程序下载备援加 gh-proxy.org

## 一句话

你（2026-10-17 上午）：“又有用户下载不下来了，我朋友给我推荐这个网站来让人能下载下来，你看看怎么操作 https://gh-proxy.com/”。看过之后你同意：“把 GitCode（第一）和 gh-proxy（备用）的大陆下载链接加进四种语言 README、v0.7.5 发布说明和 GitCode 页面；程序的下载备援也加上 gh-proxy.org（下一版生效）。”

## Goal

- 大陆用户在 GitHub 首页、Release 页、GitCode 页都能直接看到能用的下载地址：先 GitCode 国内镜像，不行再用 gh-proxy。
- 已安装程序的更新与线上词库，在 GitHub、GitCode 之后多一个第三方代理可试。

## Non-goals

- 不重新打包、不发新版本；程序那一处要等下一版才生效。
- 不改官网下载按钮（`website/functions/download/`，中国大陆访客本来就会转到 GitCode）。
- 不改共享工作区的 README（那是其他会话的版本，与公开的 `origin/main` 不同；README_KO.md 在共享工作区里不存在）。

## Acceptance criteria

1. 四种语言 README 的下载表下面、`docs/releases/0.7.5.md` 四种语言的“下载哪一个”下面各有一行大陆下载链接，链接匿名能下载、内容与发布文件一致。
2. GitHub v0.7.5 Release 说明与 GitCode v0.7.5 Release 说明换成新说明，仍是 Latest、13 个附件、标签与目标提交不变；GitCode `main` 同步。
3. `GITHUB_MIRRORS`（更新）与 `GITHUB_PROXIES`（线上词库）末尾加 `https://gh-proxy.org/`，相关测试通过。

## Progress

- 上午：gh-proxy.com 的用法是在 GitHub 地址前加 `https://gh-proxy.com/`。从本机日常网络（日本出口）实测：经 gh-proxy.com 下载整个 Setup（1,030,809,324 字节，约 58 MB/s）SHA-256 与发布文件相同；gh-proxy.org 下载整个 DMG 相同；gh-proxy.org、hk/cdn/edgeone/v6 子域名、ghfast.top、ghproxy.net 与 GitCode 各取前 1 MiB 都相同。GitCode 发布文件不登录就能下载（302 到 `file-cdn.gitcode.com`）。
- 公开文档：提交 `85f74f9a`（父提交 `a31f4ba1`，`[skip ci]`）加了四种语言 README 与 `docs/releases/0.7.5.md` 的大陆下载行，以及“已知限制”里“只从本仓库 Releases（或上面的 GitCode 镜像、gh-proxy 链接）下载”；快进推送 `origin/main`。推送前四个新链接都匿名下载核对过。
- GitHub Release 415230609 的说明 PATCH 成新说明（核对与文件一致，仍是 Latest、13 个附件、tag `v0.7.5`、目标 `64328aa5`）。GitCode：`main` 推送 `a31f4ba1..85f74f9a`；v0.7.5 说明更新，仍是最新、13 个附件。共享工作区的 `docs/releases/0.7.5.md` 换成同样内容。
- 程序：`twobyteasr/app/updater.py` 的 `GITHUB_MIRRORS` 与 `twobyteasr/glossary/glossary_hub.py` 的 `GITHUB_PROXIES` 末尾加 `https://gh-proxy.org/`。另存分支 `claude/gh-proxy-mirror-20261017`（`f03d0762`，基于线上词库分支 `df0511d0`，两个文件与共享工作区改前逐字相同）。经 gh-proxy.org 取线上词库的 `index.json`、`index.json.sig`、原神词库，与 GitHub 原始文件相同（四次请求里一次临时失败）。测试（每个文件一个进程，数据目录隔离）：`test_updater` 7、`test_update_components` 20、`test_update_dialog` 2、`test_glossary_hub` 14、`test_glossary_hub_ui` 3 全过；你的数据目录只有你自己的兔白 10:35 关闭时写的日志与删除的 `mcp/access.key`。

## Decisions

- gh-proxy.org 放在代理列表**最后**：两处都是 GitHub（与 GitCode）失败后才按顺序试代理；ghfast.top 是唯一在大陆线路测过的代理（10-14 约 2 MB/s），新代理没在大陆测过，放前面若连不上会多等。用 `.org` 不用 `.com`：网站公告业务域名已改为 gh-proxy.org，且 `.com` 主站对 Range 请求常直接回整个文件。
- README 里写版本号固定的链接：GitCode 没有 `releases/latest/download`，只能按标签给地址。

## Findings

- **下一次发布要一起改这些链接。** README 与发布说明里的大陆下载行是按 v0.7.5 写死的 GitCode 与 gh-proxy 地址；0.7.5 用的 `tmp/release-075/edit_readmes_075.py` 对每个下载链接要求只出现一次，现在 GitHub 地址会出现两次（直链 + gh-proxy 里那份），照抄会报错，要改成两处一起换。
- GitCode 服务条款写着未注册访客不能下载；今天能下，以后可能变。
- 这台电脑走实体网卡的大陆直连测试要放开命令沙箱，两次被拒，没有绕过：**gh-proxy 与 GitCode 在大陆浏览器里的实际速度没测**，要靠用户反馈。
- gh-proxy 是带广告的第三方网站；说明里都写了用 `SHA256SUMS.txt` 核对。
