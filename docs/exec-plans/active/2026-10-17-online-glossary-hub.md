# 2026-10-17 线上词库（社区词库的浏览、安装、更新与投稿）

## Goal

用户在词库页可以浏览别人整理好的词库，预览后安装，之后跟着线上版本更新，自己改过或删掉的词条不被覆盖；也可以把自己的词库投稿，由维护者审核后发布给所有人。中国大陆用户不翻墙也要能用。

用户原话（2026-10-17）：“各个用户可以上传自定义的词库到上面，而其他用户也能通过这个线上词库下载他们写好的词库……最好也能让中国用户也能普及和使用得了。”

方案页（已由用户确认 5 个选择，全部采用默认）：https://claude.ai/artifact/VHdfAxxkPP8Aq3r6t8gxra

## 用户已确认的选择（2026-10-17）

1. 存放：独立仓库 `2ByteASR-glossaries`，GitHub 为主，自动镜像到 GitCode。
2. 安装后改字规则（A→B）直接生效；普通词和两字以内的规则在预览里默认不勾，用户可逐条改。
3. 投稿：App 打开 GitHub 或 GitCode 的投稿页，用户附上 App 导出的文件；不架服务器。
4. 授权：CC0。
5. 首批内容：用户当天整理好的 7 个个人词库，发布前去掉个人备注和任务编号。

## Non-goals

- 不架服务器、不加账号、不加统计、不自动上传任何东西。
- 不改识别、校对、替换流程；装好的线上词库就是普通个人词库。
- 不改 `game_profiles.json` 和 `lexicons/`。
- 第一版没有评分、留言、排行。
- 未经用户在对话里明确同意：不创建远端仓库、不推送、不公开用户词库、不换入日常程序。

## Acceptance criteria

1. 目录（`index.json` + `index.json.sig`）同时向 GitCode 与 GitHub 获取，先得到有效签名的就用；签名不可信或损坏时拒绝，并说明原因。一天最多联网一次，离线时用上次缓存。
2. 每个词库文件的 SHA-256 必须和已签名目录一致，否则不安装。
3. 安装前预览：热词数、改字规则逐条列出；共享检查标出的普通词和两字规则默认不勾；和用户现有词库冲突的规则列出且不安装。
4. 安装写入个人词库：同名游戏的词库只有一个时合并进去，否则新建；用户已有的同键词条保持不动；只用现有原子写入，所有行由安装程序自己设定 `provenance`。
5. 更新：只替换线上来的、用户没改过的词条；用户改过的、删掉的、在预览里不勾的，更新后保持原样；别名冲突不写入并列出。
6. 移除：只删线上来的、用户没改过的词条；安装时新建且已空的词库一并删除。
7. 投稿：同一套检查挡下冲突、超过 15 字、改字来源是另一条正式写法；普通词/两字规则提醒不挡；导出文件去掉个人字段；打开 GitHub 或 GitCode 的投稿页（只预填标题和说明，不把整个文件放进网址）。
8. 维护者脚本：`check` 检查投稿；`build` 生成目录；`sign` 用独立的线上词库密钥签名（私钥在仓库外，DPAPI 加密）；`publish` 推送 GitHub 与 GitCode（推送前必须用户确认）。
9. 首批 7 个词库生成为仓库内容并通过检查。
10. 自动测试覆盖上述规则；真实程序窗口中打开线上词库、预览、安装、投稿界面并截图；测试与检查全程隔离用户资料。
11. `PROJECT_STATE.md`、`RECENT_CHANGES.md`、架构说明、ADR 更新，文档目录 build/check 通过。

## Current state

- 2026-10-17 开始。上一次社区词库计划（`2026-10-06-switch-updates-community-glossary.md`）是用户当时缩小范围后搁置的，未留下可用代码；本轮沿用其中“浏览/预览/订阅/个人覆盖/维护者发布”的想法。
- 可复用：更新器同时问 GitHub/GitCode（`twobyteasr/app/updater.py` `_stable_manifest`）、Ed25519 签名（`twobyteasr/app/update_manifest.py` `sign_manifest`/`verify_manifest_signature(trusted_keys=…)`）、DPAPI 密钥文件（`scripts/release_signing.py`）、GitCode 推送（`scripts/gitcode_release.py push_refs`）、个人词库原子写入（`subtitle_core.py`）。
- 共享工作区有其他会话的大量未提交改动，另有两个会话在改词库热词顺序和 MCP；本轮新代码放进新模块，`main_ui_glossary.py` 只加入口。

## Tasks

1. 共享检查 `twobyteasr/glossary/glossary_lint.py` + 测试。
2. 客户端 `twobyteasr/glossary/glossary_hub.py`：目录获取与验证、缓存、文件下载与校验、安装/更新/移除、投稿文件与投稿页网址 + 测试。
3. 界面 `twobyteasr/glossary/glossary_hub_ui.py`：线上词库面板、安装预览、投稿对话框；`main_ui_glossary.py` 工具栏加入口；界面文字进 locales。
4. 维护者脚本 `scripts/glossary_hub.py`（check/build/sign/publish）+ 首批内容生成。
5. 线上词库仓库骨架（README、投稿说明、Issue 模板、CI）。
6. 真实窗口验证、文档、ADR、分块提交。
7. 用户确认后：创建 GitHub 与 GitCode 仓库、生成线上词库密钥、签名并推送、换入日常程序。

## Findings

- `edit_learned_mapping` 用 `old.update(...)` 改行，会保留行上的额外字段；因此“用户改过”要靠安装时记录的内容比对，不能只看行上的标记。
- `persist_learned_mappings` 会照抄传入的 `provenance`；安装程序不走它，自己写行。
- GitCode 条款写着未登录访客“不能下载”，但目前匿名下载可用；所以保留 GitHub 和代理作为备用来源。

## Decisions

- 线上词库用独立的 Ed25519 密钥签名（`%USERPROFILE%\.2byteasr-release\glossary-hub-signing-key.dpapi`），不用发版密钥：词库仓库被误改时，伤不到程序更新。
- 安装记录放在词库条目的可省略字段 `hub`：`{id, version, sha256, installed: {"from→to": category}, declined: [...] , created}`；每条线上来的行带 `hub: "<id>@<version>"`。旧版程序忽略这两个字段。
- 用户改过 = 行带 `hub` 标记，但 `from/to/category` 和 `installed` 里记的不同；用户删过 = `installed` 里有、现在没有。

## Blockers

- 公钥要随下一版程序发布，用户才看得到线上词库（打包进日常、发布：等用户决定）。
- 中国大陆网络实测未做。

## Progress

- 2026-10-17：用户确认方案 5 个默认选择；读完写入接口、签名、更新器与界面入口；开始实现。
- 2026-10-17 凌晨：里程碑 1（`5d290de5`）共享检查、客户端、界面与 15 项测试；里程碑 2（`43f1e39e`）维护者工具、线上仓库骨架、首批内容生成、71 条界面文字（en/ja/ko 手写，zh-Hant 只追加本轮键）、预览排序与分类中文化。分支 `claude/online-glossary-hub-20261017`，基底是共享工作区快照 `5108e65c`（不含本轮改动）。
- 检查：`tests/test_glossary_hub.py` 14、`tests/test_glossary_hub_ui.py` 3，另 5 个术语库测试文件与包结构测试逐个通过；`test_i18n_round.py` 有 1 项失败，18 条英文译文含汉字，都在本轮之前（其他会话加的 MCP 文字），不是本轮的键。真实窗口：私人桌面、隔离数据、本机 127.0.0.1 提供草稿仓库、临时测试密钥，打开线上词库（7 个词库、来源 GitCode、签名已验证）、预览（要决定的规则排最前、跳过的变灰、分类中文）、安装《洛克王国：世界》（合并进启动时迁移出的同名库，205 条）、投稿（一条规则一行、标出实际音频核对），截图在 `tmp/online-glossary-hub-20261017/shots/`。
- 首批内容：`scripts/glossary_hub.py seed` 从用户词库的只读副本生成 7 个库（洛克 206、原神 318、终末地 162、绝区零 108、瓦罗兰特 162、我的世界 141、异环 90），没有挡下的问题；草稿仓库在 `tmp/online-glossary-hub-20261017/hub-repo`（未提交、未推送）。
- 文档：ADR 0127（0126 已被 MCP 会话占用）、PROJECT_STATE、RECENT_CHANGES、architecture/recognition.md。
- 未做（等用户同意）：生成线上词库密钥、写入公钥、创建 GitHub/GitCode 仓库、签名推送、打包进日常、发布。
- 2026-10-17 凌晨，用户在对话里要求“产生线上词库签名金钥、建立 GitHub 和 GitCode 仓库，并公开发布首批 7 个词库”：生成密钥 `ca0787882b1f6c4d`（DPAPI，`%USERPROFILE%/.2byteasr-release/glossary-hub-signing-key.dpapi`），公钥写进 `TRUSTED_HUB_KEYS`；`init-repo --force` 刷新 `tools/`，`build`、`sign`；`gh repo create NOTBAD314/2ByteASR-glossaries --public`；GitCode API `POST /user/repos` 建 Notbad314/2ByteASR-glossaries（公开）；`publish --yes` 推送两边（提交 `6854525`）。第一次 `git commit` 时发现全局 `autocrlf` 会在签出时把 LF 改成 CRLF，使本机文件和签名目录里的哈希对不上，加了 `.gitattributes`（`*.json -text`）并写进模板。核对：程序自己的下载代码匿名从 GitCode 和 GitHub 各取目录（签名 OK、serial 1）与 7 个文件（哈希都对）。中国大陆直连测试需要绕过沙盒绑定实体网卡，自动模式拒绝，没做。
